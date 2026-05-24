"""
Normalize an Extracted row into the values an ActivityRecord stores, and
compute emissions IF a factor is resolvable. Returns a result object the
service persists. Never raises for business problems — it returns block-flags
so the row still loads and a human can act.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Optional

from django.utils import timezone

from .reference.units import normalize_quantity, UnknownUnit
from core.models import EmissionFactor, ValidationFlag


@dataclass
class Normalized:
    quantity_norm: Optional[Decimal] = None
    unit_canonical: str = ""
    factor: Optional[EmissionFactor] = None
    co2e_kg: Optional[Decimal] = None
    # each flag is (code, message, severity)
    flags: list = field(default_factory=list)

    def add_flag(self, code, message, severity="warn"):
        self.flags.append((code, message, severity))


def _select_factor(activity_type: str, region: str, on_date: date) -> Optional[EmissionFactor]:
    """
    Pick the factor for this activity, preferring an exact region match and the
    most recent one valid on the activity date. Falls back to GLOBAL region.
    """
    base = EmissionFactor.objects.filter(
        activity_type=activity_type, valid_from__lte=on_date,
    ).filter(models_q_valid_to(on_date))
    for region_try in (region, "GLOBAL"):
        f = base.filter(region=region_try).order_by("-valid_from").first()
        if f:
            return f
    return None


def models_q_valid_to(on_date):
    from django.db.models import Q
    return Q(valid_to__isnull=True) | Q(valid_to__gte=on_date)


def normalize(ext) -> Normalized:
    out = Normalized()

    # 1. unit normalization (spend rows pass through; their "unit" is a currency)
    if ext.unit_family == "spend":
        out.quantity_norm = Decimal(str(ext.quantity))
        out.unit_canonical = ext.unit  # currency code
    else:
        try:
            out.quantity_norm, out.unit_canonical = normalize_quantity(
                ext.quantity, ext.unit, ext.unit_family
            )
        except UnknownUnit as e:
            out.add_flag(ValidationFlag.UNKNOWN_UNIT, str(e), "block")
            out.quantity_norm = Decimal(str(ext.quantity))
            out.unit_canonical = ext.unit
            return out  # cannot compute without a known unit

    # 2. sanity on magnitude
    if out.quantity_norm is None or out.quantity_norm <= 0:
        out.add_flag(ValidationFlag.NON_POSITIVE,
                     f"non-positive quantity {out.quantity_norm}", "block")
        return out

    # 3. factor selection + emissions
    factor = _select_factor(ext.activity_type, ext.region, ext.period_end)
    if not factor:
        out.add_flag(ValidationFlag.MISSING_FACTOR,
                     f"no emission factor for {ext.activity_type} / {ext.region}", "block")
        return out

    out.factor = factor
    out.co2e_kg = (out.quantity_norm * factor.kgco2e_per_unit).quantize(Decimal("0.0001"))
    return out
