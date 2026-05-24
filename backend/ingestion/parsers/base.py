"""
Parser layer.

Each source speaks its own dialect. A parser's ONLY job is to read that
dialect and emit a uniform intermediate (`Extracted`) per row, OR a
`parse_error` for rows it cannot interpret at all. Unit conversion, factor
lookup, and emissions math live downstream (normalize.py / service.py) so that
logic is written once, not three times.

Splitting it this way is deliberate: when SAP ships a new German header next
quarter, only sap.py changes. The normalization and audit machinery is
untouched.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Optional


@dataclass
class Extracted:
    """Source-agnostic interpretation of one row, pre-normalization."""
    scope: int
    activity_type: str            # must match an EmissionFactor.activity_type
    ghg_category: str
    quantity: Decimal             # original magnitude
    unit: str                     # original unit string
    unit_family: str              # "volume" | "energy" | "distance" | "nights" | "spend"
    period_start: date
    period_end: date
    region: str = "GLOBAL"
    source_ref: str = ""
    description: str = ""
    # spend-based rows already carry currency in `unit`; physical rows carry a real unit.


@dataclass
class SourceRow:
    """What a parser yields per input row. Exactly one of extracted/parse_error is set."""
    row_number: int
    payload: dict                 # verbatim source columns -> stored on RawRecord
    extracted: Optional[Extracted] = None
    parse_error: str = ""


class ParserError(Exception):
    """Raised for batch-level failures (wrong file type, unreadable, no rows)."""
