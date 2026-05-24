"""
The orchestration that ties the pipeline together for one uploaded file:

    file bytes
      -> parser yields SourceRow (verbatim payload + Extracted | parse_error)
        -> persist RawRecord (immutable provenance)
          -> normalize (units + factor + co2e)
            -> contextual validation (dupes, outliers, periods)
              -> persist ActivityRecord + ValidationFlags
                -> AuditEvent(INGESTED) [+ FLAGGED]
      -> roll up batch counts

The whole batch is one DB transaction: a half-loaded batch is worse than a
failed one for audit integrity. If anything blows up we mark the batch failed
and raise; nothing partial is committed.
"""
from __future__ import annotations
from decimal import Decimal

from django.db import transaction

from core.models import (
    ActivityRecord, AuditEvent, IngestionBatch, RawRecord, ValidationFlag,
)
from .parsers import PARSERS
from .parsers.base import ParserError
from .normalize import normalize
from .validate import contextual_flags


def _record_snapshot(rec: ActivityRecord) -> dict:
    return {
        "scope": rec.scope, "activity_type": rec.activity_type,
        "quantity": str(rec.quantity), "unit": rec.unit,
        "co2e_kg": str(rec.co2e_kg) if rec.co2e_kg is not None else None,
        "status": rec.status,
    }


@transaction.atomic
def ingest_file(*, organization, source_system, filename, file_bytes, user):
    parse_fn = PARSERS.get(source_system)
    if not parse_fn:
        raise ParserError(f"no parser for source {source_system!r}")

    batch = IngestionBatch.objects.create(
        organization=organization, source_system=source_system,
        original_filename=filename, uploaded_by=user,
    )

    received = loaded = failed = flagged = 0
    seen_refs: set = set()

    try:
        rows = list(parse_fn(file_bytes))
    except ParserError as e:
        batch.status = IngestionBatch.STATUS_FAILED
        batch.error_summary = str(e)
        batch.save(update_fields=["status", "error_summary"])
        raise

    for sr in rows:
        received += 1
        raw = RawRecord.objects.create(
            batch=batch, row_number=sr.row_number,
            payload=sr.payload, parse_error=sr.parse_error or "",
        )

        if sr.parse_error or sr.extracted is None:
            failed += 1
            continue

        ext = sr.extracted
        norm = normalize(ext)
        ctx = contextual_flags(ext, norm, seen_refs)
        all_flags = list(norm.flags) + ctx
        has_block = any(sev == "block" for _, _, sev in all_flags)

        record = ActivityRecord.objects.create(
            organization=organization,
            source_system=source_system,
            batch=batch,
            raw_record=raw,
            source_ref=ext.source_ref,
            scope=ext.scope,
            ghg_category=ext.ghg_category,
            activity_type=ext.activity_type,
            description=ext.description,
            quantity_original=Decimal(str(ext.quantity)),
            unit_original=ext.unit,
            quantity=norm.quantity_norm if norm.quantity_norm is not None else Decimal(str(ext.quantity)),
            unit=norm.unit_canonical or ext.unit,
            region=ext.region,
            period_start=ext.period_start,
            period_end=ext.period_end,
            emission_factor=norm.factor,
            co2e_kg=norm.co2e_kg,
            status=ActivityRecord.STATUS_FLAGGED if all_flags else ActivityRecord.STATUS_PENDING,
        )

        for code, msg, sev in all_flags:
            ValidationFlag.objects.create(record=record, code=code, message=msg, severity=sev)

        AuditEvent.objects.create(
            organization=organization, record=record, actor=user,
            action=AuditEvent.INGESTED, before=None, after=_record_snapshot(record),
            note=f"from {filename} row {sr.row_number}",
        )
        if all_flags:
            flagged += 1
            AuditEvent.objects.create(
                organization=organization, record=record, actor=None,
                action=AuditEvent.FLAGGED, after={"flags": [c for c, _, _ in all_flags]},
                note=("blocking" if has_block else "warning"),
            )
        loaded += 1

    batch.rows_received = received
    batch.rows_loaded = loaded
    batch.rows_failed = failed
    batch.rows_flagged = flagged
    batch.status = IngestionBatch.STATUS_DONE
    batch.save()
    return batch
