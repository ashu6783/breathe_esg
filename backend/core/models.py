"""
Core domain model for the Breathe ESG ingestion prototype.

Design spine (the thing to defend):

1.  RAW vs CANONICAL are SEPARATE TABLES, not two columns on one row.
    RawRecord is an immutable, verbatim copy of what a source produced.
    ActivityRecord is the normalized, computable row analysts review.
    This is what makes "which source produced this row, when, was it
    edited" answerable forever, even after an analyst corrects a value.

2.  Tenancy is enforced at the row level (Organization FK on every
    business table) and at the query level (see core/permissions.py).
    We did NOT use Postgres schemas / one-DB-per-tenant: a prototype
    onboarding ONE client does not justify that operational cost, and
    cross-tenant emission-factor sharing is easier with a shared schema.

3.  Emission factors are versioned reference data, never hard-coded into
    the compute. A factor is identified by (activity_type, region, year,
    source). The chosen factor id is STAMPED onto each ActivityRecord, so
    an audit two years later reproduces the exact number even if we later
    publish DEFRA 2027 factors.

4.  The audit trail is an append-only AuditEvent table. We did not reach
    for django-simple-history because we want full control over what a
    "before/after" snapshot looks like and to guarantee append-only
    semantics at the API layer. Approval LOCKS a row (immutable) by rule,
    not by a flag we trust the frontend to respect.
"""
from django.conf import settings
from django.db import models


# ---------------------------------------------------------------------------
# Tenancy
# ---------------------------------------------------------------------------
class Organization(models.Model):
    """A client company. The tenant boundary for every business row."""
    name = models.CharField(max_length=200)
    slug = models.SlugField(unique=True)
    # Default grid region drives Scope 2 factor selection when an electricity
    # row does not carry its own region. Real deployments would resolve this
    # per facility; we keep one default per org for the prototype.
    default_region = models.CharField(max_length=32, default="IN")
    reporting_currency = models.CharField(max_length=3, default="USD")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class Membership(models.Model):
    """
    User <-> Organization with a role. A user can be a member of several
    client orgs (an internal Breathe analyst onboarding many clients), which
    is why this is a join table and not an FK on the user.
    """
    ROLE_ANALYST = "analyst"        # can review, edit pending rows, approve/reject
    ROLE_ADMIN = "admin"            # analyst + can reopen locked rows
    ROLE_VIEWER = "viewer"          # read only
    ROLE_CHOICES = [
        (ROLE_ANALYST, "Analyst"),
        (ROLE_ADMIN, "Admin"),
        (ROLE_VIEWER, "Viewer"),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="memberships")
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE,
                                     related_name="memberships")
    role = models.CharField(max_length=16, choices=ROLE_CHOICES, default=ROLE_ANALYST)

    class Meta:
        unique_together = ("user", "organization")

    def __str__(self):
        return f"{self.user} @ {self.organization} ({self.role})"


# ---------------------------------------------------------------------------
# Reference data: emission factors
# ---------------------------------------------------------------------------
class EmissionFactor(models.Model):
    """
    Versioned factor library. Each factor converts ONE canonical unit of an
    activity into kgCO2e. A row is uniquely a (activity_type, region, valid
    year range, source). We never edit a published factor; we publish a new
    one and let new ingestions pick it up. Old ActivityRecords keep their
    stamped factor.
    """
    BASIS_ACTIVITY = "activity"   # factor per physical unit (litre, kWh, km)
    BASIS_SPEND = "spend"         # factor per currency unit (Scope 3 spend-based)
    BASIS_CHOICES = [(BASIS_ACTIVITY, "Activity-based"), (BASIS_SPEND, "Spend-based")]

    activity_type = models.CharField(max_length=64)        # e.g. "diesel", "grid_electricity", "flight_long_haul"
    scope = models.PositiveSmallIntegerField()             # 1, 2, or 3
    ghg_category = models.CharField(max_length=64, blank=True)  # e.g. "3.1 Purchased goods", "3.6 Business travel"
    region = models.CharField(max_length=32, default="GLOBAL")  # ISO country or grid region
    canonical_unit = models.CharField(max_length=16)       # the unit the factor expects: "litre", "kWh", "km", "USD"
    kgco2e_per_unit = models.DecimalField(max_digits=18, decimal_places=8)
    basis = models.CharField(max_length=16, choices=BASIS_CHOICES, default=BASIS_ACTIVITY)
    source = models.CharField(max_length=120)              # "DEFRA 2024", "IEA 2023", "EXIOBASE 3.8"
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)     # null = current

    class Meta:
        indexes = [models.Index(fields=["activity_type", "region", "valid_from"])]

    def __str__(self):
        return f"{self.activity_type}/{self.region} {self.kgco2e_per_unit} ({self.source})"


# ---------------------------------------------------------------------------
# Ingestion provenance
# ---------------------------------------------------------------------------
class SourceSystem(models.TextChoices):
    SAP = "sap", "SAP (fuel & procurement)"
    UTILITY = "utility", "Utility portal (electricity)"
    TRAVEL = "travel", "Corporate travel platform"


class IngestionBatch(models.Model):
    """
    One upload / pull event. Holds the file we received, who triggered it,
    and the counts that let the dashboard show 'what came in, what failed'
    without re-parsing. A batch is the unit a row's provenance points at.
    """
    STATUS_PENDING = "processing"
    STATUS_DONE = "completed"
    STATUS_FAILED = "failed"
    STATUS_CHOICES = [
        (STATUS_PENDING, "Processing"),
        (STATUS_DONE, "Completed"),
        (STATUS_FAILED, "Failed"),
    ]

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE,
                                     related_name="batches")
    source_system = models.CharField(max_length=16, choices=SourceSystem.choices)
    original_filename = models.CharField(max_length=255)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                    null=True, related_name="uploaded_batches")
    uploaded_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_PENDING)

    rows_received = models.PositiveIntegerField(default=0)
    rows_loaded = models.PositiveIntegerField(default=0)     # became ActivityRecords
    rows_failed = models.PositiveIntegerField(default=0)     # could not be parsed at all
    rows_flagged = models.PositiveIntegerField(default=0)    # loaded but suspicious
    error_summary = models.TextField(blank=True)             # batch-level failure reason

    def __str__(self):
        return f"{self.source_system} {self.original_filename} ({self.uploaded_at:%Y-%m-%d})"


class RawRecord(models.Model):
    """
    Verbatim source row, stored as JSON exactly as parsed from the file BEFORE
    any normalization. Immutable. This is the source of truth: if an analyst
    later edits the canonical value, we can always show what the source said.
    `row_number` is the source's line for analyst traceability ("row 47 of
    the SAP export").
    """
    batch = models.ForeignKey(IngestionBatch, on_delete=models.CASCADE,
                              related_name="raw_records")
    row_number = models.PositiveIntegerField()
    payload = models.JSONField()                 # original columns/values, untouched
    parse_error = models.TextField(blank=True)   # non-empty if this row could not be normalized

    class Meta:
        indexes = [models.Index(fields=["batch", "row_number"])]


# ---------------------------------------------------------------------------
# Canonical, computable activity data
# ---------------------------------------------------------------------------
class ActivityRecord(models.Model):
    """
    The normalized row an analyst reviews and signs off. One per usable raw
    row. Carries BOTH the original (quantity_original/unit_original) and the
    normalized (quantity, unit) values so a reviewer can see what changed
    during normalization, and carries the stamped emission factor so the
    number is reproducible.
    """
    STATUS_PENDING = "pending"
    STATUS_FLAGGED = "flagged"      # auto-flagged as suspicious; still needs a human
    STATUS_APPROVED = "approved"    # locked for audit
    STATUS_REJECTED = "rejected"
    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending review"),
        (STATUS_FLAGGED, "Flagged"),
        (STATUS_APPROVED, "Approved"),
        (STATUS_REJECTED, "Rejected"),
    ]

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE,
                                     related_name="activity_records")

    # --- provenance (source of truth) ---
    source_system = models.CharField(max_length=16, choices=SourceSystem.choices)
    batch = models.ForeignKey(IngestionBatch, on_delete=models.PROTECT,
                              related_name="activity_records")
    raw_record = models.OneToOneField(RawRecord, on_delete=models.PROTECT,
                                       related_name="activity_record")
    source_ref = models.CharField(max_length=128, blank=True)  # source's own id (invoice no, expense id, doc no)

    # --- classification ---
    scope = models.PositiveSmallIntegerField()                 # 1 / 2 / 3
    ghg_category = models.CharField(max_length=64, blank=True)
    activity_type = models.CharField(max_length=64)            # ties to EmissionFactor.activity_type
    description = models.CharField(max_length=255, blank=True) # human label: "Diesel - Plant Pune", "DEL->LHR"

    # --- the measurement: original vs normalized ---
    quantity_original = models.DecimalField(max_digits=20, decimal_places=6)
    unit_original = models.CharField(max_length=24)
    quantity = models.DecimalField(max_digits=20, decimal_places=6)   # normalized
    unit = models.CharField(max_length=16)                            # canonical unit
    region = models.CharField(max_length=32, default="GLOBAL")

    # --- the period this activity covers (NOT calendar months) ---
    period_start = models.DateField()
    period_end = models.DateField()

    # --- computed emissions + the factor that produced them ---
    emission_factor = models.ForeignKey(EmissionFactor, on_delete=models.PROTECT,
                                         null=True, blank=True, related_name="records")
    co2e_kg = models.DecimalField(max_digits=20, decimal_places=4, null=True, blank=True)

    # --- review state ---
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=STATUS_PENDING)
    is_edited = models.BooleanField(default=False)
    edit_count = models.PositiveIntegerField(default=0)
    ingested_at = models.DateTimeField(auto_now_add=True)
    last_edited_at = models.DateTimeField(null=True, blank=True)
    last_edited_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                       null=True, blank=True, related_name="edited_records")
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                    null=True, blank=True, related_name="reviewed_records")
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["organization", "status"]),
            models.Index(fields=["organization", "scope"]),
            models.Index(fields=["organization", "source_system"]),
        ]

    @property
    def is_locked(self):
        return self.status == self.STATUS_APPROVED

    def __str__(self):
        return f"[{self.get_status_display()}] {self.activity_type} {self.quantity}{self.unit}"


class ValidationFlag(models.Model):
    """
    A specific reason a row is suspicious or uncomputable. A record can carry
    several. Kept as rows (not a JSON blob) so the dashboard can filter
    'show me everything with a MISSING_FACTOR flag' cheaply.
    """
    MISSING_FACTOR = "missing_factor"
    UNKNOWN_UNIT = "unknown_unit"
    NON_POSITIVE = "non_positive_quantity"
    OUTLIER = "outlier_quantity"
    DUPLICATE = "duplicate_source_ref"
    LONG_PERIOD = "billing_period_too_long"
    BAD_DATE = "unparseable_date"
    SEVERITY = {  # info-only vs blocks emissions compute
        MISSING_FACTOR: "block", UNKNOWN_UNIT: "block", NON_POSITIVE: "block",
        BAD_DATE: "block", OUTLIER: "warn", DUPLICATE: "warn", LONG_PERIOD: "warn",
    }

    record = models.ForeignKey(ActivityRecord, on_delete=models.CASCADE, related_name="flags")
    code = models.CharField(max_length=32)
    message = models.CharField(max_length=255)
    severity = models.CharField(max_length=8, default="warn")  # "warn" | "block"

    def __str__(self):
        return f"{self.code}: {self.message}"


class AuditEvent(models.Model):
    """
    Append-only ledger. Every state change on a record is one row here.
    The API never updates or deletes these. before/after hold field-level
    snapshots so an auditor can reconstruct the row's full history.
    """
    INGESTED = "ingested"
    EDITED = "edited"
    FLAGGED = "flagged"
    APPROVED = "approved"
    REJECTED = "rejected"
    REOPENED = "reopened"

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="audit_events")
    record = models.ForeignKey(ActivityRecord, on_delete=models.CASCADE, related_name="audit_events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                              null=True, related_name="audit_events")
    action = models.CharField(max_length=16)
    before = models.JSONField(null=True, blank=True)
    after = models.JSONField(null=True, blank=True)
    note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["record", "created_at"])]

    def __str__(self):
        return f"{self.action} on {self.record_id} by {self.actor} @ {self.created_at:%Y-%m-%d %H:%M}"
