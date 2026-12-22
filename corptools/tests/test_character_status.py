from io import StringIO

from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.utils import timezone

from allianceauth.authentication.models import CharacterOwnership, OwnershipRecord
from allianceauth.eveonline.models import DOOMHEIM_CORPORATION_ID
from esi.models import Token

from corptools import app_settings
from corptools.auth_hooks import MemberAudit
from corptools.models import CharacterAudit, CorporationHistory, EveName, FullyLoadedFilter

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

    def test_public_history_matches_owned_alt_by_primary_key(self):
        # The ownership FK and the API's EVE ID differ on Auth 5.
        alt = self.create_char(95001234, "History Alt", corp=self.corp1)
        self.user1.character_ownerships.create(character=alt, owner_hash="history-alt")
        former_corp = EveName.objects.create(
            eve_id=98001234, name="Former Corp", category=EveName.CORPORATION,
        )
        CorporationHistory.objects.create(
            character=CharacterAudit.objects.create(character=alt),
            corporation_id=former_corp.eve_id, corporation_name=former_corp,
            record_id=1, start_date=timezone.now(),
        )

        response = self.client.get(f"/audit/api/account/{alt.character_id}/pubdata")
        self.assertEqual(response.status_code, 200)
        histories = {row["character"]["character_id"]: row["history"] for row in response.json()}
        self.assertEqual(set(histories), {self.char1.character_id, self.char2.character_id, alt.character_id})
        self.assertIsNone(histories[self.char1.character_id])
        self.assertEqual(histories[alt.character_id][0]["corporation"]["corporation_id"], former_corp.eve_id)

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

    def test_preview_and_fully_loaded_filter_report_missing_characters(self):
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
        self.assertFalse(fully_loaded.process_filter(self.user1))
        audit = fully_loaded.audit_filter([self.user1])[self.user1.pk]
        self.assertFalse(audit["check"])
        self.assertEqual(audit["message"], f"{self.char2.character_name} (Character ESI missing)")

        fully_loaded.reversed_logic = True
        self.assertTrue(fully_loaded.process_filter(self.user1))
        self.assertTrue(fully_loaded.audit_filter([self.user1])[self.user1.pk]["check"])

        fully_loaded.reversed_logic = False
        self.add_alt_token()
        self.assertTrue(fully_loaded.process_filter(self.user1))
        self.assertTrue(fully_loaded.audit_filter([self.user1])[self.user1.pk]["check"])

    def test_biomassed_character_status_and_missing_esi_exemption(self):
        fully_loaded = FullyLoadedFilter.objects.create(name="ESI loaded", description="Test")
        self.add_alt_token().delete()
        _, missing = self.account_status()
        self.assertTrue(missing[self.char2.character_id]["unlinked"])
        self.assertFalse(fully_loaded.process_filter(self.user1))
        self.assertFalse(fully_loaded.audit_filter([self.user1])[self.user1.pk]["check"])

        # Auth's next public affiliation update confirms the character has been biomassed.
        self.char2.corporation_id = DOOMHEIM_CORPORATION_ID
        self.char2.corporation_name = "Doomheim"
        self.char2.save(update_fields=["corporation_id", "corporation_name"])
        self.assertTrue(self.char2.is_biomassed)

        response, status = self.account_status()
        self.assertNotIn(self.char2.character_id, status)
        biomassed, = response.json()["biomassed_characters"]
        self.assertEqual(biomassed["character"]["character_id"], self.char2.character_id)
        self.assertTrue(biomassed["biomassed"])
        self.assertFalse(biomassed["active"])
        self.assertFalse(biomassed["unlinked"])
        self.assertIsNone(biomassed["isk"])
        self.assertIsNone(biomassed["last_updates"])
        account, = self.client.get("/audit/api/account/list").json()
        self.assertEqual(len(account["characters"]), 1)
        self.assertEqual(account["biomassed_characters"], [biomassed])
        menu = MemberAudit()
        menu.render(response.wsgi_request)
        self.assertIsNone(menu.count)

        self.assertTrue(fully_loaded.process_filter(self.user1))
        self.assertTrue(fully_loaded.audit_filter([self.user1])[self.user1.pk]["check"])
        fully_loaded.reversed_logic = True
        self.assertFalse(fully_loaded.process_filter(self.user1))
        self.assertFalse(fully_loaded.audit_filter([self.user1])[self.user1.pk]["check"])

        output = StringIO()
        call_command("ct_preview_missing_esi", stdout=output)
        self.assertIn("Total: 0 account(s), 0 character(s) with missing ESI.", output.getvalue())
        self.assertTrue(OwnershipRecord.objects.filter(user=self.user1, character=self.char2).exists())

    def test_biomassed_character_is_exempt_even_before_token_cleanup(self):
        fully_loaded = FullyLoadedFilter.objects.create(name="ESI loaded", description="Test")
        token = self.add_alt_token()
        self.ca2.update_timestamps = {}
        self.ca2.save()
        self.char2.corporation_id = DOOMHEIM_CORPORATION_ID
        self.char2.save(update_fields=["corporation_id"])

        response, status = self.account_status()
        self.assertNotIn(self.char2.character_id, status)
        biomassed, = response.json()["biomassed_characters"]
        self.assertTrue(biomassed["biomassed"])
        self.assertTrue(fully_loaded.process_filter(self.user1))
        self.assertTrue(fully_loaded.audit_filter([self.user1])[self.user1.pk]["check"])
        token.delete()
        response, status = self.account_status()
        self.assertEqual(response.json()["biomassed_characters"], [biomassed])

    def test_fully_loaded_bulk_audit_counts_missing_and_stale_characters(self):
        fully_loaded = FullyLoadedFilter.objects.create(
            name="ESI loaded", description="Test", count_message_only=True,
        )
        self.add_alt_token().delete()
        self.ca1.update_timestamps = {}
        self.ca1.save()
        self.ca3.update_timestamps = self.ca2.update_timestamps.copy()
        self.ca3.save()

        results = fully_loaded.audit_filter([self.user1, self.user2])
        self.assertEqual(results[self.user1.pk], {"check": False, "message": 2})
        self.assertEqual(results[self.user2.pk], {"check": True, "message": "All Characters Loaded"})

        # Loss of the remaining ownership still fails the account.
        self.char1.character_ownership.delete()
        self.assertFalse(fully_loaded.process_filter(self.user1))
        self.assertEqual(fully_loaded.audit_filter([self.user1])[self.user1.pk], {"check": False, "message": 2})

    def test_fully_loaded_only_flags_the_last_account_to_own_a_character(self):
        fully_loaded = FullyLoadedFilter.objects.create(name="ESI loaded", description="Test")
        self.ca3.update_timestamps = self.ca2.update_timestamps.copy()
        self.ca3.save()
        self.add_alt_token().delete()
        transferred = CharacterOwnership.objects.create(
            user=self.user2, character=self.char2, owner_hash="new-owner",
        )
        self.assertTrue(fully_loaded.process_filter(self.user1))
        self.assertTrue(fully_loaded.process_filter(self.user2))

        transferred.delete()
        results = fully_loaded.audit_filter([self.user1, self.user2])
        self.assertTrue(results[self.user1.pk]["check"])
        self.assertFalse(results[self.user2.pk]["check"])
        self.assertTrue(fully_loaded.process_filter(self.user1))
        self.assertFalse(fully_loaded.process_filter(self.user2))
