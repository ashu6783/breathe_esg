"""
Multi-tenancy enforcement.

Every request resolves an "active organization" and we verify the user has a
Membership in it. Querysets are then filtered by that org. This is the single
chokepoint for tenant isolation: if a view forgets to scope, it inherits
get_active_org()'s guarantee that the user at least belongs to the org, and
the queryset mixin does the row filtering.

Active org is taken from the X-Org-Id header, falling back to the user's first
membership. A real product would bind org to a subdomain or path; header is the
prototype-honest choice and is documented in DECISIONS.md.
"""
from rest_framework.exceptions import PermissionDenied, NotAuthenticated

from .models import Membership, Organization


def get_active_org(request) -> Organization:
    user = request.user
    if not user or not user.is_authenticated:
        raise NotAuthenticated()

    org_id = request.headers.get("X-Org-Id")
    memberships = Membership.objects.filter(user=user).select_related("organization")
    if org_id:
        m = memberships.filter(organization_id=org_id).first()
        if not m:
            raise PermissionDenied("you are not a member of that organization")
        return m.organization
    m = memberships.first()
    if not m:
        raise PermissionDenied("user has no organization membership")
    return m.organization


def get_role(request, org) -> str:
    m = Membership.objects.filter(user=request.user, organization=org).first()
    return m.role if m else ""


class OrgScopedMixin:
    """Mixin for viewsets: exposes self.active_org and filters by it."""
    org_field = "organization"

    @property
    def active_org(self):
        if not hasattr(self, "_active_org"):
            self._active_org = get_active_org(self.request)
        return self._active_org

    def get_queryset(self):
        return super().get_queryset().filter(**{self.org_field: self.active_org})
