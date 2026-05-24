"""
Corporate travel parser.

WHAT WE HANDLE: a JSON export shaped like a Concur/Navan expense/booking feed.
We model the FILE form of the API response (an analyst exports JSON) rather
than a live OAuth pull, because a 4-day prototype that demos a live Concur
integration is mostly OAuth plumbing, not ESG logic. The JSON shape mirrors
the API so swapping to a live pull later only changes the transport.

TRAVEL REALITY WE HANDLE (Scope 3.6 Business travel):
- Three categories with different emission factors: FLIGHT, HOTEL, GROUND.
- Flights often give ONLY airport codes and no distance. We resolve IATA codes
  to coordinates and compute great-circle distance + a routing uplift, then
  bin into short/medium/long-haul factors. Unknown airport -> row loads with a
  parse note so the analyst can supply the distance.
- Hotels give nights, not energy -> per-room-night factor.
- Ground transport gives distance (km/mi) or, sometimes, only a fare; we handle
  the distance case and flag fare-only rows.
- expense_id is the source_ref for dedup.

WHAT WE IGNORE: rail (no factor seeded), per-diem, currency conversion of fares.
"""
from __future__ import annotations
import json
from datetime import datetime
from decimal import Decimal

from .base import Extracted, SourceRow, ParserError
from ..reference.airports import great_circle_km, haul_activity_type, UnknownAirport


def _date(raw):
    s = (raw or "").strip()
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%SZ", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unparseable travel date {raw!r}")


def parse(file_bytes: bytes):
    try:
        doc = json.loads(file_bytes.decode("utf-8-sig", errors="replace"))
    except json.JSONDecodeError as e:
        raise ParserError(f"travel file is not valid JSON: {e}")

    # Accept either {"expenses": [...]} (Concur-ish) or a bare list.
    items = doc.get("expenses") if isinstance(doc, dict) else doc
    if not isinstance(items, list):
        raise ParserError("expected a list of travel expenses")

    for i, item in enumerate(items, start=1):
        payload = item if isinstance(item, dict) else {"value": item}
        try:
            category = (payload.get("category") or "").strip().upper()
            ref = str(payload.get("expense_id") or payload.get("id") or "").strip()
            d = _date(payload.get("date") or payload.get("start_date"))
            pax = int(payload.get("passengers") or 1)

            if category == "FLIGHT":
                origin = (payload.get("origin") or "").strip().upper()
                dest = (payload.get("destination") or "").strip().upper()
                # Distance may be given; if not, compute from airport codes.
                if payload.get("distance_km"):
                    km = Decimal(str(payload["distance_km"]))
                    atype = haul_activity_type(float(km))
                else:
                    km = Decimal(str(round(great_circle_km(origin, dest), 2)))
                    atype = haul_activity_type(float(km))
                ext = Extracted(
                    scope=3, activity_type=atype,
                    ghg_category="3.6 Business travel",
                    quantity=km * pax, unit="km", unit_family="distance",
                    period_start=d, period_end=d, source_ref=ref,
                    description=f"Flight {origin}-{dest}"
                                + (f" x{pax} pax" if pax > 1 else ""),
                )
            elif category == "HOTEL":
                nights = Decimal(str(payload.get("nights") or 1))
                ext = Extracted(
                    scope=3, activity_type="hotel_night",
                    ghg_category="3.6 Business travel",
                    quantity=nights, unit="night", unit_family="nights",
                    period_start=d, period_end=d, source_ref=ref,
                    region=(payload.get("country") or "GLOBAL").strip().upper(),
                    description=f"Hotel {payload.get('city', '')}".strip(),
                )
            elif category == "GROUND":
                dist = payload.get("distance_km") or payload.get("distance")
                if dist in (None, ""):
                    # fare-only ground rows can't be activity-computed -> let it
                    # load and be flagged for unknown unit downstream.
                    raise ValueError("ground transport row has no distance")
                unit = "mi" if payload.get("distance_unit", "").lower().startswith("mi") else "km"
                ext = Extracted(
                    scope=3, activity_type="ground_transport",
                    ghg_category="3.6 Business travel",
                    quantity=Decimal(str(dist)), unit=unit, unit_family="distance",
                    period_start=d, period_end=d, source_ref=ref,
                    description=f"Ground {payload.get('mode', '')}".strip(),
                )
            else:
                raise ValueError(f"unhandled travel category {category!r}")

            yield SourceRow(row_number=i, payload=payload, extracted=ext)
        except UnknownAirport as e:
            yield SourceRow(row_number=i, payload=payload,
                            parse_error=f"unknown airport code: {e}")
        except Exception as e:
            yield SourceRow(row_number=i, payload=payload, parse_error=str(e))
