"""
Seed the prototype so a fresh deploy has something to review.

Creates:
- one client org (Acme Manufacturing) + a second org to prove tenant isolation
- an admin user and an analyst user, each with a membership and an API token
- a small but real emission-factor library (DEFRA/IEA-style values)
- ingests the three sample files so the dashboard is populated

Idempotent: safe to run more than once (skips existing users/factors).
Run: python manage.py seed
"""
from datetime import date
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from rest_framework.authtoken.models import Token

from core.models import EmissionFactor, Membership, Organization
from ingestion.service import ingest_file

User = get_user_model()

# (activity_type, scope, ghg_category, region, canonical_unit, kgco2e_per_unit, basis, source)
FACTORS = [
    ("diesel", 1, "1 Combustion", "GLOBAL", "litre", "2.68000000", "activity", "DEFRA 2024"),
    ("petrol", 1, "1 Combustion", "GLOBAL", "litre", "2.31000000", "activity", "DEFRA 2024"),
    ("cng", 1, "1 Combustion", "GLOBAL", "litre", "0.44000000", "activity", "DEFRA 2024"),
    ("grid_electricity", 2, "2 Purchased electricity", "IN", "kWh", "0.71000000", "activity", "CEA 2023 (India grid)"),
    ("grid_electricity", 2, "2 Purchased electricity", "DE", "kWh", "0.38000000", "activity", "IEA 2023 (Germany)"),
    ("grid_electricity", 2, "2 Purchased electricity", "US", "kWh", "0.37000000", "activity", "EPA eGRID 2023"),
    ("grid_electricity", 2, "2 Purchased electricity", "GLOBAL", "kWh", "0.48000000", "activity", "IEA 2023 (world avg)"),
    ("flight_short_haul", 3, "3.6 Business travel", "GLOBAL", "km", "0.15800000", "activity", "DEFRA 2024 (incl RF)"),
    ("flight_medium_haul", 3, "3.6 Business travel", "GLOBAL", "km", "0.09400000", "activity", "DEFRA 2024 (incl RF)"),
    ("flight_long_haul", 3, "3.6 Business travel", "GLOBAL", "km", "0.14800000", "activity", "DEFRA 2024 (incl RF)"),
    ("hotel_night", 3, "3.6 Business travel", "GB", "night", "10.40000000", "activity", "DEFRA 2024 (UK hotel)"),
    ("hotel_night", 3, "3.6 Business travel", "GLOBAL", "night", "20.00000000", "activity", "DEFRA 2024 (intl avg)"),
    ("ground_transport", 3, "3.6 Business travel", "GLOBAL", "km", "0.17000000", "activity", "DEFRA 2024 (avg car)"),
    # spend-based Scope 3.1 (kgCO2e per currency unit; crude EEIO-style placeholder)
    ("procurement_generic", 3, "3.1 Purchased goods & services", "GLOBAL", "INR", "0.00050000", "spend", "EXIOBASE-style placeholder"),
]


class Command(BaseCommand):
    help = "Seed demo orgs, users, emission factors, and ingest sample data."

    def handle(self, *args, **opts):
        org, _ = Organization.objects.get_or_create(
            slug="acme", defaults={"name": "Acme Manufacturing",
                                    "default_region": "IN", "reporting_currency": "INR"})
        other, _ = Organization.objects.get_or_create(
            slug="globex", defaults={"name": "Globex Corp",
                                     "default_region": "US", "reporting_currency": "USD"})

        admin = self._user("admin", "admin@breathe.test", "admin12345", staff=True, superuser=True)
        analyst = self._user("analyst", "analyst@breathe.test", "analyst12345")

        Membership.objects.get_or_create(user=admin, organization=org,
                                         defaults={"role": Membership.ROLE_ADMIN})
        Membership.objects.get_or_create(user=analyst, organization=org,
                                         defaults={"role": Membership.ROLE_ANALYST})
        # analyst is NOT a member of Globex -> proves isolation in review

        for token_user in (admin, analyst):
            t, _ = Token.objects.get_or_create(user=token_user)
            self.stdout.write(f"  token {token_user.username}: {t.key}")

        # factors
        for at, scope, cat, region, unit, rate, basis, src in FACTORS:
            EmissionFactor.objects.get_or_create(
                activity_type=at, region=region, source=src,
                defaults={"scope": scope, "ghg_category": cat, "canonical_unit": unit,
                          "kgco2e_per_unit": rate, "basis": basis,
                          "valid_from": date(2024, 1, 1)})
        self.stdout.write(f"  factors: {EmissionFactor.objects.count()}")

        # ingest samples (only if org has no batches yet)
        if org.batches.exists():
            self.stdout.write("  samples already ingested, skipping")
            return
        samples = Path(settings.BASE_DIR) / "samples"
        plan = [("sap", "sap_fuel_procurement.csv"),
                ("utility", "utility_electricity.csv"),
                ("travel", "travel_expenses.json")]
        for source, fname in plan:
            path = samples / fname
            batch = ingest_file(organization=org, source_system=source,
                                filename=fname, file_bytes=path.read_bytes(), user=analyst)
            self.stdout.write(
                f"  {source}: received={batch.rows_received} loaded={batch.rows_loaded} "
                f"failed={batch.rows_failed} flagged={batch.rows_flagged}")
        self.stdout.write(self.style.SUCCESS("seed complete"))

    def _user(self, username, email, pw, staff=False, superuser=False):
        u = User.objects.filter(username=username).first()
        if u:
            return u
        if superuser:
            return User.objects.create_superuser(username, email, pw)
        u = User.objects.create_user(username, email, pw)
        u.is_staff = staff
        u.save()
        return u
