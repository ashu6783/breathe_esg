"""
Unit normalization.

Sources speak many dialects for the same physical quantity. We normalize
every measurement to ONE canonical unit per activity family before any
emission factor is applied. The canonical units are deliberately the units
our factor library is published in:

    fuel volume   -> litre   (DEFRA fuel factors are per-litre)
    energy        -> kWh     (grid factors are per-kWh)
    distance      -> km      (travel factors are per passenger-km)
    nights        -> night   (hotel factors are per room-night)

Anything we cannot map is NOT silently coerced. The parser raises
UnknownUnit, the row still loads, and it gets an UNKNOWN_UNIT block-flag so a
human decides. Guessing a unit is how you ship a 3.78x error (gallons vs
litres) into an audited report.
"""
from decimal import Decimal


class UnknownUnit(Exception):
    pass


# multiplier to convert {family: {raw_unit: factor_to_canonical}}
_CONVERSIONS = {
    "volume": {  # -> litre
        "l": Decimal("1"), "litre": Decimal("1"), "litres": Decimal("1"),
        "liter": Decimal("1"), "ltr": Decimal("1"),
        "gal": Decimal("3.785411784"), "gallon": Decimal("3.785411784"),
        "us_gal": Decimal("3.785411784"),
        "m3": Decimal("1000"),  # cubic metre of liquid fuel
    },
    "energy": {  # -> kWh
        "kwh": Decimal("1"),
        "wh": Decimal("0.001"),
        "mwh": Decimal("1000"),
        "gj": Decimal("277.7778"),   # 1 GJ = 277.78 kWh
        "mj": Decimal("0.277778"),
    },
    "distance": {  # -> km
        "km": Decimal("1"), "kms": Decimal("1"), "kilometer": Decimal("1"),
        "kilometre": Decimal("1"),
        "mi": Decimal("1.609344"), "mile": Decimal("1.609344"), "miles": Decimal("1.609344"),
        "m": Decimal("0.001"),
    },
    "nights": {  # -> night
        "night": Decimal("1"), "nights": Decimal("1"), "rn": Decimal("1"),
    },
}

CANONICAL = {"volume": "litre", "energy": "kWh", "distance": "km", "nights": "night"}


def normalize_quantity(value, raw_unit, family):
    """Return (normalized_value: Decimal, canonical_unit: str). Raises UnknownUnit."""
    key = (raw_unit or "").strip().lower()
    table = _CONVERSIONS.get(family, {})
    if key not in table:
        raise UnknownUnit(f"unit {raw_unit!r} not recognized for {family}")
    return (Decimal(str(value)) * table[key]), CANONICAL[family]
