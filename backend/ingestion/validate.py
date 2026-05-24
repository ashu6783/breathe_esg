"""
Cross-row / contextual validation that normalize.py can't do alone, because it
needs to look at the whole batch (duplicates) or at period spans.

These produce WARN flags (the row still computes and can be approved), as
opposed to the BLOCK flags from normalize.py (which stop emissions compute).
The distinction matters for the analyst: BLOCK = "you must fix or it's wrong",
WARN = "this is unusual, eyeball it".
"""
from __future__ import annotations
from decimal import Decimal

from core.models import ValidationFlag

# Per-activity "this is implausibly large for a single source row" ceilings.
# Deliberately crude: a real system would use a rolling stat per facility, but
# a fixed sanity ceiling catches the unit-mistake class of error (e.g. someone
# enters kWh where MWh was meant) which is the common case.
OUTLIER_CEILINGS = {
    "diesel": Decimal("100000"),        # litres in one document line
    "petrol": Decimal("100000"),
    "grid_electricity": Decimal("5000000"),  # kWh in one billing period
    "flight_long_haul": Decimal("80000"),    # passenger-km on one ticket
    "flight_medium_haul": Decimal("40000"),
    "flight_short_haul": Decimal("10000"),
    "ground_transport": Decimal("5000"),
    "hotel_night": Decimal("60"),
}

# Long billing period: utility bills longer than this are worth a look.
LONG_PERIOD_DAYS = 45


def contextual_flags(ext, normalized, seen_refs: set):
    """Return list of (code, message, severity). Mutates seen_refs for dedup."""
    flags = []

    # Duplicate detection. The key is (source_ref + period), NOT source_ref
    # alone: a utility meter emits one bill per period, so the same meter in two
    # consecutive periods is two legitimate bills, not a duplicate. A genuine
    # duplicate is the same document/meter for the SAME period.
    if ext.source_ref:
        dedup_key = (ext.source_ref, ext.period_start, ext.period_end)
        if dedup_key in seen_refs:
            flags.append((ValidationFlag.DUPLICATE,
                          f"duplicate {ext.source_ref} for {ext.period_start}..{ext.period_end}",
                          "warn"))
        seen_refs.add(dedup_key)

    # outlier magnitude (only if we have a normalized quantity)
    if normalized.quantity_norm is not None:
        ceiling = OUTLIER_CEILINGS.get(ext.activity_type)
        if ceiling and normalized.quantity_norm > ceiling:
            flags.append((ValidationFlag.OUTLIER,
                          f"{normalized.quantity_norm} {normalized.unit_canonical} "
                          f"exceeds sanity ceiling {ceiling}", "warn"))

    # long / inverted billing period
    span = (ext.period_end - ext.period_start).days
    if span < 0:
        flags.append((ValidationFlag.BAD_DATE, "period_end before period_start", "block"))
    elif span > LONG_PERIOD_DAYS:
        flags.append((ValidationFlag.LONG_PERIOD,
                      f"billing period spans {span} days", "warn"))

    return flags
