"""
SAP fuel & procurement parser.

WHAT WE HANDLE (the subset, justified in SOURCES.md):
A delimited FLAT-FILE export, not IDoc/OData. Rationale: a sustainability team
realistically receives a periodic SE16 / spool export as a semicolon-delimited
file from a SAP analyst. Standing up an OData/BAPI live connection is an IT
project, not something an onboarding analyst pastes in week one. So the
realistic week-one artifact is a file, and that is what we ingest.

SAP REALITY WE SIMULATE AND HANDLE:
- Semicolon delimiter (German SAP default) and comma decimals ("1.234,56").
- Mixed German / English headers. We map both via HEADER_ALIASES.
- Plant codes (WERKS) that are meaningless without a lookup -> PLANTS table
  resolves them to a region for factor selection. Unknown plant -> region
  falls back to org default, with a description note.
- Material/movement type splits fuel (consumption) from procurement (spend).
- SAP date format DDMMYYYY or YYYYMMDD with no separators.

WHAT WE IGNORE: IDoc segments, multi-currency procurement beyond the org
currency, tax/condition rows. Documented in SOURCES.md.
"""
from __future__ import annotations
import csv
import io
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from .base import Extracted, SourceRow, ParserError

# Plant (WERKS) -> ISO region. In production this is a client-provided lookup.
PLANTS = {
    "1000": "IN", "1010": "IN", "2000": "DE", "2100": "DE", "3000": "US",
}

# Fuel materials -> (activity_type, scope, ghg_category, unit_family).
# Scope 1: direct combustion of fuel the company owns/controls.
FUEL_MATERIALS = {
    "DIESEL": ("diesel", 1, "1 Stationary/mobile combustion", "volume"),
    "PETROL": ("petrol", 1, "1 Stationary/mobile combustion", "volume"),
    "CNG": ("cng", 1, "1 Stationary/mobile combustion", "volume"),
    "HSD": ("diesel", 1, "1 Stationary/mobile combustion", "volume"),  # High Speed Diesel alias
}

# Header aliases: maps many possible SAP column names -> our internal keys.
HEADER_ALIASES = {
    "werks": "plant", "plant": "plant", "werk": "plant",
    "matnr": "material", "material": "material", "materialnr": "material",
    "menge": "qty", "quantity": "qty", "menge_bme": "qty",
    "meins": "uom", "uom": "uom", "einheit": "uom", "unit": "uom",
    "budat": "doc_date", "datum": "doc_date", "posting_date": "doc_date", "date": "doc_date",
    "belnr": "doc_no", "document": "doc_no", "doc_no": "doc_no", "belegnummer": "doc_no",
    "dmbtr": "amount", "amount": "amount", "betrag": "amount", "netwr": "amount",
    "waers": "currency", "currency": "currency", "waehrung": "currency",
    "txz01": "text", "text": "text", "bezeichnung": "text", "description": "text",
    "bewart": "movement", "movement": "movement",
}


def _norm_header(h: str) -> str:
    return HEADER_ALIASES.get(h.strip().lower().lstrip("\ufeff"), h.strip().lower())


def _parse_amount(raw: str) -> Decimal:
    """SAP German numbers: '1.234.567,89' -> 1234567.89. Also handles plain '12.5'."""
    s = (raw or "").strip()
    if not s:
        raise InvalidOperation("empty")
    if "," in s and "." in s:           # 1.234,56 -> remove thousands dot, comma -> dot
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:                       # 1234,56 -> comma is decimal
        s = s.replace(",", ".")
    return Decimal(s)


def _parse_sap_date(raw: str) -> date:
    s = (raw or "").strip()
    for fmt in ("%Y%m%d", "%d%m%Y", "%d.%m.%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unparseable SAP date {raw!r}")


def parse(file_bytes: bytes):
    text = file_bytes.decode("utf-8-sig", errors="replace")
    # SAP exports are usually semicolon-delimited; sniff but default to ';'.
    sample = text[:2000]
    delim = ";" if sample.count(";") >= sample.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delim)
    if not reader.fieldnames:
        raise ParserError("SAP file has no header row")

    # Build a header map: original field name -> internal key.
    headmap = {orig: _norm_header(orig) for orig in reader.fieldnames}

    for i, row in enumerate(reader, start=1):
        payload = {k: v for k, v in row.items()}        # verbatim
        rec = {headmap[k]: v for k, v in row.items()}    # internal keys

        try:
            material = (rec.get("material") or "").strip().upper()
            doc_date = _parse_sap_date(rec.get("doc_date"))
            plant = (rec.get("plant") or "").strip()
            region = PLANTS.get(plant, None)
            doc_no = (rec.get("doc_no") or "").strip()

            if material in FUEL_MATERIALS:
                # --- Scope 1 fuel consumption ---
                activity_type, scope, cat, family = FUEL_MATERIALS[material]
                qty = _parse_amount(rec.get("qty"))
                unit = (rec.get("uom") or "").strip()
                ext = Extracted(
                    scope=scope, activity_type=activity_type, ghg_category=cat,
                    quantity=qty, unit=unit, unit_family=family,
                    period_start=doc_date, period_end=doc_date,
                    region=region or "GLOBAL", source_ref=doc_no,
                    description=f"{material} @ plant {plant or '?'}"
                    + ("" if region else " (plant not in lookup)"),
                )
            else:
                # --- Scope 3.1 spend-based procurement ---
                amount = _parse_amount(rec.get("amount"))
                currency = (rec.get("currency") or "USD").strip().upper()
                ext = Extracted(
                    scope=3, activity_type="procurement_generic",
                    ghg_category="3.1 Purchased goods & services",
                    quantity=amount, unit=currency, unit_family="spend",
                    period_start=doc_date, period_end=doc_date,
                    region=region or "GLOBAL", source_ref=doc_no,
                    description=(rec.get("text") or material or "Procurement").strip()[:240],
                )
            yield SourceRow(row_number=i, payload=payload, extracted=ext)
        except Exception as e:  # row-level: keep going, record the failure
            yield SourceRow(row_number=i, payload=payload, parse_error=str(e))
