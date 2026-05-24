"""
Utility electricity parser.

WHAT WE HANDLE: a portal CSV export (the most common artifact a facilities team
can self-serve; PDF bills would need OCR/layout parsing and an API exists for
almost no Indian DISCOM, so CSV is the realistic week-one mode -> justified in
SOURCES.md).

UTILITY REALITY WE HANDLE:
- Billing periods that DO NOT align to calendar months (e.g. 18 Jan - 16 Feb).
  We keep period_start/period_end verbatim; we never snap to month boundaries.
  Allocating a cross-month bill into reporting months is a downstream concern,
  not something to fake during ingest.
- Meter units: kWh / MWh / Wh. Normalized via the energy family.
- Tariff/slab columns exist but do not change emissions (a kWh emits the same
  whether billed at peak or off-peak), so we read consumption only and ignore
  tariff money for the Scope 2 number. We DO keep the bill amount in payload.
- A "meter_id" / "account_id" used as source_ref for duplicate detection.

Scope 2: purchased electricity. Region drives the grid factor.
"""
from __future__ import annotations
import csv
import io
from datetime import datetime

from .base import Extracted, SourceRow, ParserError

ALIASES = {
    "account": "account", "account_id": "account", "account_no": "account",
    "meter": "meter", "meter_id": "meter", "meter_no": "meter",
    "consumption": "kwh", "usage": "kwh", "units": "kwh", "consumption_kwh": "kwh", "kwh": "kwh",
    "uom": "uom", "unit": "uom",
    "period_start": "start", "from": "start", "bill_from": "start", "read_from": "start",
    "period_end": "end", "to": "end", "bill_to": "end", "read_to": "end",
    "region": "region", "state": "region", "grid_region": "region",
    "amount": "amount", "bill_amount": "amount", "total": "amount",
    "site": "site", "facility": "site", "location": "site",
}


def _hdr(h):
    return ALIASES.get(h.strip().lower().lstrip("\ufeff"), h.strip().lower())


def _date(raw):
    s = (raw or "").strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%m/%d/%Y", "%d %b %Y", "%d-%b-%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unparseable billing date {raw!r}")


def parse(file_bytes: bytes):
    text = file_bytes.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ParserError("Utility file has no header row")
    headmap = {o: _hdr(o) for o in reader.fieldnames}

    for i, row in enumerate(reader, start=1):
        payload = dict(row)
        rec = {headmap[k]: v for k, v in row.items()}
        try:
            start = _date(rec.get("start"))
            end = _date(rec.get("end"))
            kwh = (rec.get("kwh") or "").replace(",", "").strip()
            unit = (rec.get("uom") or "kWh").strip()
            region = (rec.get("region") or "").strip() or "GLOBAL"
            site = (rec.get("site") or "").strip()
            ref = (rec.get("meter") or rec.get("account") or "").strip()
            ext = Extracted(
                scope=2, activity_type="grid_electricity",
                ghg_category="2 Purchased electricity",
                quantity=kwh, unit=unit, unit_family="energy",
                period_start=start, period_end=end,
                region=region, source_ref=ref,
                description=f"Electricity {site}".strip(),
            )
            yield SourceRow(row_number=i, payload=payload, extracted=ext)
        except Exception as e:
            yield SourceRow(row_number=i, payload=payload, parse_error=str(e))
