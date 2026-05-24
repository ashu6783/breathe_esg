from django.contrib import admin

from .models import (
    ActivityRecord, AuditEvent, EmissionFactor, IngestionBatch, Membership,
    Organization, RawRecord, ValidationFlag,
)


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "default_region", "reporting_currency")


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
    list_display = ("user", "organization", "role")
    list_filter = ("role", "organization")


@admin.register(EmissionFactor)
class EmissionFactorAdmin(admin.ModelAdmin):
    list_display = ("activity_type", "scope", "region", "canonical_unit",
                    "kgco2e_per_unit", "source", "valid_from")
    list_filter = ("scope", "region", "source")


@admin.register(IngestionBatch)
class IngestionBatchAdmin(admin.ModelAdmin):
    list_display = ("id", "organization", "source_system", "original_filename",
                    "status", "rows_received", "rows_loaded", "rows_failed",
                    "rows_flagged", "uploaded_at")
    list_filter = ("source_system", "status", "organization")


class ValidationFlagInline(admin.TabularInline):
    model = ValidationFlag
    extra = 0


@admin.register(ActivityRecord)
class ActivityRecordAdmin(admin.ModelAdmin):
    list_display = ("id", "organization", "source_system", "scope",
                    "activity_type", "quantity", "unit", "co2e_kg", "status",
                    "is_edited")
    list_filter = ("status", "scope", "source_system", "organization")
    search_fields = ("description", "source_ref")
    inlines = [ValidationFlagInline]


@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    list_display = ("id", "record", "action", "actor", "created_at")
    list_filter = ("action",)


admin.site.register(RawRecord)
