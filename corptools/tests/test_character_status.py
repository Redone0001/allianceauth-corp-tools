from io import StringIO

from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.utils import timezone

from allianceauth.authentication.models import CharacterOwnership, OwnershipRecord
from esi.models import Token

from corptools import app_settings
from corptools.auth_hooks import MemberAudit
from corptools.models import FullyLoadedFilter

from . import CorptoolsTestCase


class TestUnlinkedCharacterStatus(CorptoolsTestCase):
    def setUp(self):
        super().setUp()
        self.view_audit = Permission.objects.get_by_natural_key(
            "view_characteraudit", "corptools", "characteraudit",
        )
        self.user1.user_permissions.add(self.view_audit)
        self.client.force_login(self.user1)
        for audit in (self.ca1, self.ca2):
            audit.update_timestamps = {
                key: timezone.now().isoformat()
                for _, key in app_settings.get_character_update_attributes()
            }
            audit.balance = 123456
            audit.active = True
            audit.save()

    def add_alt_token(self):
        return Token.objects.create(
            user=self.user1,
            character_id=self.char2.character_id,
            character_name=self.char2.character_name,
            character_owner_hash="cba123",
            access_token="access-token",
            refresh_token="refresh-token",
        )

    def account_status(self):
        response = self.client.get("/audit/api/account/0/status")
        self.assertEqual(response.status_code, 200)
        return response, {
            row["character"]["character_id"]: row for row in response.json()["characters"]
        }

    def test_last_token_deleted_keeps_character_visible_as_an_issue(self):
        token = self.add_alt_token()
        _, before = self.account_status()
        self.assertTrue(before[self.char2.character_id]["active"])

        # This is the deletion performed by django-esi when refresh is rejected.
        token.delete()
        self.assertFalse(CharacterOwnership.objects.filter(character=self.char2).exists())
        response, after = self.account_status()
        missing = after[self.char2.character_id]
        self.assertEqual(set(after), {self.char1.character_id, self.char2.character_id})
        self.assertFalse(missing["active"])
        self.assertTrue(missing["unlinked"])
        self.assertIsNone(missing["isk"])
        self.assertIsNone(missing["sp"])
        self.assertIsNone(missing["last_updates"])
        self.assertIsNone(missing["last_login"])

        accounts = self.client.get("/audit/api/account/list").json()
        account, = accounts
        self.assertIn(missing, account["characters"])
        menu = MemberAudit()
        menu.render(response.wsgi_request)
        self.assertEqual(menu.count, 1)

        # Historical association does not authorize requests for private data.
        self.assertEqual(self.client.get(f"/audit/api/account/{self.char2.character_id}/wallet").status_code, 403)

        self.add_alt_token()
        response, restored = self.account_status()
        self.assertEqual(set(restored), set(before))
        self.assertFalse(restored[self.char2.character_id]["unlinked"])
        self.assertTrue(restored[self.char2.character_id]["active"])
        menu.render(response.wsgi_request)
        self.assertIsNone(menu.count)

    def test_history_only_applies_to_the_most_recent_account(self):
        self.add_alt_token().delete()
        # A previous account may have several history rows for one character.
        OwnershipRecord.objects.create(user=self.user1, character=self.char2, owner_hash="previous")
        _, missing = self.account_status()
        self.assertTrue(missing[self.char2.character_id]["unlinked"])

        transferred = CharacterOwnership.objects.create(
            user=self.user2, character=self.char2, owner_hash="new-owner",
        )
        _, status = self.account_status()
        self.assertNotIn(self.char2.character_id, status)

        transferred.delete()
        _, status = self.account_status()
        self.assertNotIn(self.char2.character_id, status)

        self.user2.user_permissions.add(self.view_audit)
        self.client.force_login(self.user2)
        _, status = self.account_status()
        self.assertTrue(status[self.char2.character_id]["unlinked"])

    def test_preview_reports_missing_characters_without_changing_filter_results(self):
        fully_loaded = FullyLoadedFilter.objects.create(name="ESI loaded", description="Test")
        self.assertTrue(fully_loaded.process_filter(self.user1))
        self.add_alt_token().delete()

        output = StringIO()
        call_command("ct_preview_missing_esi", stdout=output)
        report = output.getvalue()
        self.assertIn(f"{self.user1.username} (active) | {self.char1.character_name}", report)
        self.assertIn(f"{self.char2.character_name} ({self.char2.character_id})", report)
        self.assertIn("Total: 1 account(s), 1 character(s) with missing ESI.", report)
        self.assertNotIn(self.user2.username, report)

        self.assertFalse(CharacterOwnership.objects.filter(character=self.char2).exists())
        self.assertTrue(fully_loaded.process_filter(self.user1))
        self.assertTrue(fully_loaded.audit_filter([self.user1])[self.user1.pk]["check"])
