from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class PersonalizationMigrationTests(TransactionTestCase):
    old = ("core", "0021_ai_operation_and_audit_cancellation")
    new = ("core", "0022_assistant_personalization")

    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.migrate([target])
        return executor.loader.project_state([target]).apps

    def setUp(self):
        super().setUp()
        self.old_apps = self.migrate(self.old)

    def tearDown(self):
        self.migrate(self.new)
        super().tearDown()

    def test_strategy_and_outcome_context_are_preserved_only_for_their_owner(self):
        User = get_user_model()
        owner = User.objects.create(username="migration-owner")
        other = User.objects.create(username="migration-other")
        Memory = self.old_apps.get_model("core", "StrategyMemory")
        Prospect = self.old_apps.get_model("core", "Prospect")
        Outcome = self.old_apps.get_model("core", "ProspectOutcome")
        Memory.objects.create(owner_id=owner.id, kind="outreach", title="یادداشت مالک", channel="email", lesson="درس خصوصی")
        Memory.objects.create(owner_id=other.id, kind="outreach", title="یادداشت دیگر", lesson="محرمانه")
        prospect = Prospect.objects.create(owner_id=owner.id, company_name="مشتری حذف‌شونده")
        Outcome.objects.create(prospect_id=prospect.id, result="lost")
        Outcome.objects.create(prospect_id=prospect.id, result="won", value_amount=Decimal("1250.00"), currency="USD")
        WebsiteAudit = self.old_apps.get_model("core", "WebsiteAudit")
        audit = WebsiteAudit.objects.create(owner_id=owner.id, prospect_id=prospect.id, submitted_url="https://example.test/")
        apps = self.migrate(self.new)
        Profile = apps.get_model("core", "OwnerProfile")
        profile = Profile.objects.get(owner_id=owner.id)
        self.assertTrue(any("یادداشت مالک" in note and "درس خصوصی" in note for note in profile.personal_notes))
        self.assertTrue(any("موفق: 1" in note and "1250.00 USD" in note and "ناموفق" not in note for note in profile.personal_notes))
        self.assertNotIn("یادداشت دیگر", " ".join(profile.personal_notes))
        other_profile = Profile.objects.get(owner_id=other.id)
        self.assertTrue(any("یادداشت دیگر" in note for note in other_profile.personal_notes))
        self.assertFalse(any("یادداشت مالک" in note for note in other_profile.personal_notes))
        self.assertTrue(apps.get_model("core", "WebsiteAudit").objects.filter(id=audit.id).exists())
        tables = set(connection.introspection.table_names())
        self.assertFalse({"core_prospect", "core_strategymemory", "core_prospectoutcome"} & tables)
