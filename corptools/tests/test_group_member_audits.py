from django.contrib.auth.models import Group, Permission
from django.test import override_settings
from django.urls import reverse

from allianceauth.authentication.models import CharacterOwnership
from allianceauth.groupmanagement.models import GroupRequest

from . import CorptoolsTestCase


class TestGroupMemberAudits(CorptoolsTestCase):
    def setUp(self):
        super().setUp()
        self.view_audit = Permission.objects.get_by_natural_key(
            "view_characteraudit", "corptools", "characteraudit",
        )
        self.view_members = Permission.objects.get_by_natural_key(
            "view_group_member_audits", "corptools", "characteraudit",
        )
        self.view_applicants = Permission.objects.get_by_natural_key(
            "view_pending_group_applicants", "corptools", "characteraudit",
        )
        self.group = Group.objects.create(name="Exploration")
        self.group.authgroup.internal = False
        self.group.authgroup.save(update_fields=["internal"])
        self.group.authgroup.group_leaders.add(self.user1)
        self.user3.groups.add(self.group)
        self.user1.user_permissions.add(self.view_audit, self.view_members)
        self.client.force_login(self.user1)
        self.account = f"/audit/api/account/{self.char5.character_id}"
        self.members_url = reverse("groupmanagement:membership", args=[self.group.pk])

    def listed_accounts(self):
        response = self.client.get("/audit/api/account/list")
        self.assertEqual(response.status_code, 200)
        rows = response.json()
        accounts = {row["main"]["character_id"]: row for row in rows}
        self.assertEqual(len(accounts), len(rows))
        return accounts

    def test_leader_can_read_members_and_linked_alts_only_in_led_groups(self):
        other = Group.objects.create(name="Other group")
        self.user1.groups.add(other)
        self.user2.groups.add(other)
        self.user4.groups.add(self.group)  # No main character.

        accounts = self.listed_accounts()
        self.assertEqual(set(accounts), {self.char1.character_id, self.char5.character_id})
        self.assertFalse(accounts[self.char1.character_id]["led_group_member"])
        self.assertTrue(accounts[self.char5.character_id]["led_group_member"])
        self.assertFalse(accounts[self.char5.character_id]["pending_group_applicant"])

        response = self.client.get(f"/audit/api/account/{self.char7.character_id}/status")
        self.assertEqual(response.status_code, 200)
        status = response.json()
        self.assertEqual(status["main"]["character_id"], self.char5.character_id)
        self.assertEqual(
            {item["character"]["character_id"] for item in status["characters"]},
            {self.char5.character_id, self.char7.character_id},
        )
        self.assertFalse(status["can_refresh"])
        self.assertEqual(self.client.get(f"{self.account}/wallet").status_code, 200)
        for character in (self.char3, self.char9):
            self.assertEqual(self.client.get(f"/audit/api/account/{character.character_id}/status").status_code, 403)

    def test_both_permissions_are_required_and_applicant_access_is_independent(self):
        GroupRequest.objects.create(group=self.group, user=self.user2)
        applicant_status = f"/audit/api/account/{self.char3.character_id}/status"
        self.assertEqual(self.client.get(applicant_status).status_code, 403)
        self.assertNotIn(self.char3.character_id, self.listed_accounts())

        for permission in (self.view_members, self.view_audit):
            with self.subTest(permission=permission.codename):
                self.user1.user_permissions.set([permission])
                self.assertEqual(self.client.get(f"{self.account}/status").status_code, 403)
                self.assertNotIn(self.char5.character_id, self.listed_accounts())

        self.user1.user_permissions.set([self.view_audit, self.view_applicants])
        self.assertEqual(self.client.get(applicant_status).status_code, 200)
        self.assertEqual(self.client.get(f"{self.account}/status").status_code, 403)
        self.assertNotIn(self.char5.character_id, self.listed_accounts())

    def test_approval_moves_access_from_applicant_to_member(self):
        self.user1.user_permissions.add(self.view_applicants)
        self.user3.groups.remove(self.group)
        pending = GroupRequest.objects.create(group=self.group, user=self.user3)
        before = self.listed_accounts()[self.char5.character_id]
        self.assertTrue(before["pending_group_applicant"])
        self.assertFalse(before["led_group_member"])
        self.user3.groups.add(self.group)
        pending.delete()
        after = self.listed_accounts()[self.char5.character_id]
        self.assertFalse(after["pending_group_applicant"])
        self.assertTrue(after["led_group_member"])
        self.assertEqual(self.client.get(f"{self.account}/status").status_code, 200)

    def test_access_expires_after_last_membership_or_leadership_ends(self):
        second = Group.objects.create(name="Industry")
        second.authgroup.group_leaders.add(self.user1)
        self.user3.groups.add(second)
        self.assertTrue(self.listed_accounts()[self.char5.character_id]["led_group_member"])
        self.user3.groups.remove(self.group)
        self.assertEqual(self.client.get(f"{self.account}/status").status_code, 200)
        second.authgroup.group_leaders.remove(self.user1)
        self.assertEqual(self.client.get(f"{self.account}/status").status_code, 403)
        self.assertNotIn(self.char5.character_id, self.listed_accounts())

        self.user3.groups.add(self.group)
        self.assertEqual(self.client.get(f"{self.account}/status").status_code, 200)
        self.user3.groups.remove(self.group)
        self.assertEqual(self.client.get(f"/audit/api/account/{self.char7.character_id}/skills").status_code, 403)
        self.assertNotIn(self.char5.character_id, self.listed_accounts())

    def test_membership_in_a_leader_group_grants_access(self):
        self.group.authgroup.group_leaders.clear()
        self.user1.user_permissions.clear()
        leaders = Group.objects.create(name="Exploration leaders")
        leaders.permissions.add(self.view_audit, self.view_members)
        self.group.authgroup.group_leader_groups.add(leaders.pk)
        self.user1.groups.add(leaders)
        self.assertTrue(self.listed_accounts()[self.char5.character_id]["led_group_member"])
        self.assertEqual(self.client.get(f"{self.account}/status").status_code, 200)
        self.user1.user_permissions.add(self.view_audit, self.view_members)
        self.user1.groups.remove(leaders)
        self.assertEqual(self.client.get(f"{self.account}/status").status_code, 403)

    def test_group_access_requires_current_ownership_of_the_main(self):
        CharacterOwnership.objects.filter(character=self.char5).delete()
        self.assertNotIn(self.char5.character_id, self.listed_accounts())
        self.assertEqual(self.client.get(f"{self.account}/wallet").status_code, 403)
        self.assertEqual(self.client.get(f"/audit/api/account/{self.char7.character_id}/wallet").status_code, 403)
        self.assertNotContains(self.client.get(self.members_url), 'id="corptools-group-member-audit"')

    def test_read_only_access_preserves_other_grants(self):
        self.assertEqual(self.client.get(f"{self.account}/wallet/activity").status_code, 403)
        self.assertFalse(self.client.get(f"{self.account}/groups").json()["can_edit"])
        for path in (
            f"/audit/api/characters/refresh?character_id={self.char7.character_id}",
            f"/audit/api/account/refresh?character_id={self.char5.character_id}",
            f"{self.account}/contract/123/items/refresh",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.post(path).status_code, 403)
        self.user1.user_permissions.add(self.view_all_permission)
        self.assertTrue(self.client.get(f"{self.account}/status").json()["can_refresh"])
        self.user3.groups.remove(self.group)
        self.assertFalse(self.listed_accounts()[self.char5.character_id]["led_group_member"])
        self.assertTrue(self.client.get(f"{self.account}/status").json()["can_refresh"])

    def test_membership_table_links_to_the_correct_main_and_skips_users_without_one(self):
        self.user4.groups.add(self.group)
        response = self.client.get(self.members_url)
        self.assertContains(response, 'id="corptools-group-member-audit"')
        action = reverse("groupmanagement:membership_remove", args=[self.group.pk, self.user3.pk])
        self.assertContains(response, f'data-key="{action}"')
        self.assertContains(response, f'href="/audit/r/{self.char5.character_id}/account/overview"')
        self.assertNotContains(response, 'href="/audit/r/0/account/overview"')
        self.user1.user_permissions.remove(self.view_members)
        self.assertNotContains(self.client.get(self.members_url), 'id="corptools-group-member-audit"')

    @override_settings(CT_GROUP_MANAGEMENT_AUDIT_LINKS=False)
    def test_membership_links_respect_the_group_management_setting(self):
        response = self.client.get(self.members_url)
        self.assertContains(response, 'id="tab_group_members"')
        self.assertNotContains(response, 'id="corptools-group-member-audit"')
