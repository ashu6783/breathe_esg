from rest_framework import serializers

from .models import (
    ActivityRecord, AuditEvent, EmissionFactor, IngestionBatch,
    Organization, RawRecord, ValidationFlag,
)


class OrganizationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Organization
        fields = ["id", "name", "slug", "default_region", "reporting_currency"]


class ValidationFlagSerializer(serializers.ModelSerializer):
    class Meta:
        model = ValidationFlag
        fields = ["code", "message", "severity"]


class EmissionFactorSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmissionFactor
        fields = ["id", "activity_type", "scope", "region", "canonical_unit",
                  "kgco2e_per_unit", "basis", "source"]


class RawRecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = RawRecord
        fields = ["id", "row_number", "payload", "parse_error"]


class ActivityRecordSerializer(serializers.ModelSerializer):
    flags = ValidationFlagSerializer(many=True, read_only=True)
    factor = EmissionFactorSerializer(source="emission_factor", read_only=True)
    raw = RawRecordSerializer(source="raw_record", read_only=True)
    is_locked = serializers.BooleanField(read_only=True)
    has_blocking_flag = serializers.SerializerMethodField()

    class Meta:
        model = ActivityRecord
        fields = [
            "id", "source_system", "batch", "source_ref",
            "scope", "ghg_category", "activity_type", "description",
            "quantity_original", "unit_original", "quantity", "unit", "region",
            "period_start", "period_end",
            "co2e_kg", "factor",
            "status", "is_locked", "is_edited", "edit_count",
            "ingested_at", "last_edited_at", "reviewed_at",
            "flags", "has_blocking_flag", "raw",
        ]
        read_only_fields = fields  # writes go through explicit actions, not PATCH

    def get_has_blocking_flag(self, obj):
        return any(f.severity == "block" for f in obj.flags.all())


class ActivityRecordListSerializer(ActivityRecordSerializer):
    """Lighter payload for the table (no raw payload blob)."""
    class Meta(ActivityRecordSerializer.Meta):
        fields = [f for f in ActivityRecordSerializer.Meta.fields if f != "raw"]


class IngestionBatchSerializer(serializers.ModelSerializer):
    uploaded_by = serializers.StringRelatedField()

    class Meta:
        model = IngestionBatch
        fields = ["id", "source_system", "original_filename", "uploaded_by",
                  "uploaded_at", "status", "rows_received", "rows_loaded",
                  "rows_failed", "rows_flagged", "error_summary"]


class AuditEventSerializer(serializers.ModelSerializer):
    actor = serializers.StringRelatedField()

    class Meta:
        model = AuditEvent
        fields = ["id", "action", "actor", "before", "after", "note", "created_at"]
