"""
Review API.

The important rule lives here, not in the frontend: an APPROVED record is
LOCKED. The only mutation allowed on a locked row is `reopen`, and only by an
admin. Every mutation writes an AuditEvent. Edits are blocked on rows that
still carry a BLOCKING flag only when those flags would make the number wrong
(missing factor / unknown unit) unless the edit fixes them — for the prototype
we allow edits to quantity/unit/factor and recompute, then re-flag.
"""
from decimal import Decimal, InvalidOperation

from django.utils import timezone
from django.db.models import Count, Sum, Q
from rest_framework import viewsets, status
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import (
    ActivityRecord, AuditEvent, EmissionFactor, IngestionBatch, Membership,
)
from .permissions import OrgScopedMixin, get_active_org, get_role
from .serializers import (
    ActivityRecordSerializer, ActivityRecordListSerializer, AuditEventSerializer,
    IngestionBatchSerializer, OrganizationSerializer,
)


def _snapshot(rec):
    return {"quantity": str(rec.quantity), "unit": rec.unit,
            "co2e_kg": str(rec.co2e_kg) if rec.co2e_kg is not None else None,
            "status": rec.status}


class ActivityRecordViewSet(OrgScopedMixin, viewsets.ReadOnlyModelViewSet):
    queryset = ActivityRecord.objects.all().select_related(
        "emission_factor", "batch", "raw_record"
    ).prefetch_related("flags")

    def get_serializer_class(self):
        return ActivityRecordSerializer if self.action == "retrieve" else ActivityRecordListSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        p = self.request.query_params
        if p.get("status"):
            qs = qs.filter(status=p["status"])
        if p.get("scope"):
            qs = qs.filter(scope=p["scope"])
        if p.get("source"):
            qs = qs.filter(source_system=p["source"])
        if p.get("batch"):
            qs = qs.filter(batch_id=p["batch"])
        if p.get("flagged") == "true":
            qs = qs.filter(flags__isnull=False).distinct()
        return qs.order_by("-ingested_at")

    # ---- review actions ----
    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        rec = self.get_object()
        if rec.is_locked:
            return Response({"detail": "already approved"}, status=409)
        if rec.flags.filter(severity="block").exists():
            return Response(
                {"detail": "row has blocking flags; resolve before approving"},
                status=422,
            )
        before = _snapshot(rec)
        rec.status = ActivityRecord.STATUS_APPROVED
        rec.reviewed_by = request.user
        rec.reviewed_at = timezone.now()
        rec.save(update_fields=["status", "reviewed_by", "reviewed_at"])
        AuditEvent.objects.create(organization=rec.organization, record=rec,
                                  actor=request.user, action=AuditEvent.APPROVED,
                                  before=before, after=_snapshot(rec))
        return Response(ActivityRecordSerializer(rec).data)

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        rec = self.get_object()
        if rec.is_locked:
            return Response({"detail": "approved rows must be reopened first"}, status=409)
        before = _snapshot(rec)
        rec.status = ActivityRecord.STATUS_REJECTED
        rec.reviewed_by = request.user
        rec.reviewed_at = timezone.now()
        rec.save(update_fields=["status", "reviewed_by", "reviewed_at"])
        AuditEvent.objects.create(organization=rec.organization, record=rec,
                                  actor=request.user, action=AuditEvent.REJECTED,
                                  before=before, after=_snapshot(rec),
                                  note=request.data.get("note", ""))
        return Response(ActivityRecordSerializer(rec).data)

    @action(detail=True, methods=["post"])
    def reopen(self, request, pk=None):
        rec = self.get_object()
        if get_role(request, self.active_org) != Membership.ROLE_ADMIN:
            return Response({"detail": "only an admin can reopen a locked row"}, status=403)
        before = _snapshot(rec)
        rec.status = ActivityRecord.STATUS_PENDING
        rec.reviewed_by = None
        rec.reviewed_at = None
        rec.save(update_fields=["status", "reviewed_by", "reviewed_at"])
        AuditEvent.objects.create(organization=rec.organization, record=rec,
                                  actor=request.user, action=AuditEvent.REOPENED,
                                  before=before, after=_snapshot(rec),
                                  note=request.data.get("note", ""))
        return Response(ActivityRecordSerializer(rec).data)

    @action(detail=True, methods=["post"])
    def edit(self, request, pk=None):
        """
        Correct quantity / unit / factor on a NON-locked row and recompute.
        Recording the edit keeps source-of-truth honest: the RawRecord still
        shows what the source said; is_edited marks divergence.
        """
        rec = self.get_object()
        if rec.is_locked:
            return Response({"detail": "approved rows are locked; reopen first"}, status=409)

        before = _snapshot(rec)
        data = request.data
        try:
            if "quantity" in data:
                rec.quantity = Decimal(str(data["quantity"]))
            if "unit" in data:
                rec.unit = data["unit"]
            if "factor_id" in data:
                f = EmissionFactor.objects.filter(id=data["factor_id"]).first()
                if not f:
                    return Response({"detail": "factor not found"}, status=404)
                rec.emission_factor = f
        except (InvalidOperation, ValueError):
            return Response({"detail": "invalid numeric value"}, status=400)

        # recompute if we now have both a factor and a positive quantity
        if rec.emission_factor and rec.quantity and rec.quantity > 0:
            rec.co2e_kg = (rec.quantity * rec.emission_factor.kgco2e_per_unit).quantize(Decimal("0.0001"))
        rec.is_edited = True
        rec.edit_count += 1
        rec.last_edited_at = timezone.now()
        rec.last_edited_by = request.user
        # an edit that resolves the issue can move a flagged row back to pending
        if rec.status == ActivityRecord.STATUS_FLAGGED and not rec.flags.filter(severity="block").exists():
            rec.status = ActivityRecord.STATUS_PENDING
        rec.save()
        AuditEvent.objects.create(organization=rec.organization, record=rec,
                                  actor=request.user, action=AuditEvent.EDITED,
                                  before=before, after=_snapshot(rec),
                                  note=data.get("note", ""))
        return Response(ActivityRecordSerializer(rec).data)

    @action(detail=True, methods=["get"])
    def audit(self, request, pk=None):
        rec = self.get_object()
        events = rec.audit_events.all()
        return Response(AuditEventSerializer(events, many=True).data)


class IngestionBatchViewSet(OrgScopedMixin, viewsets.ReadOnlyModelViewSet):
    queryset = IngestionBatch.objects.all().order_by("-uploaded_at")
    serializer_class = IngestionBatchSerializer


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def summary(request):
    """Dashboard header numbers: counts by status and total approved emissions."""
    org = get_active_org(request)
    qs = ActivityRecord.objects.filter(organization=org)
    by_status = dict(qs.values_list("status").annotate(n=Count("id")))
    by_scope = {
        f"scope_{r['scope']}": float(r["t"] or 0)
        for r in qs.filter(status=ActivityRecord.STATUS_APPROVED)
                   .values("scope").annotate(t=Sum("co2e_kg"))
    }
    return Response({
        "organization": OrganizationSerializer(org).data,
        "counts": {
            "total": qs.count(),
            "pending": by_status.get("pending", 0),
            "flagged": by_status.get("flagged", 0),
            "approved": by_status.get("approved", 0),
            "rejected": by_status.get("rejected", 0),
        },
        "approved_co2e_kg_by_scope": by_scope,
        "approved_co2e_kg_total": sum(by_scope.values()),
    })


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def my_orgs(request):
    orgs = [m.organization for m in Membership.objects.filter(user=request.user)
            .select_related("organization")]
    return Response(OrganizationSerializer(orgs, many=True).data)
