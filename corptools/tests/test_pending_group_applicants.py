from unittest.mock import patch

from eve_sde.models import ItemType

from django.contrib.auth.models import Group, Permission
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from allianceauth.authentication.models import State
from allianceauth.groupmanagement.models import GroupRequest

from corptools.models import Contract, ContractItem, EveName, MailMessage

from . import CorptoolsTestCase


class TestPendingGroupApplicants(CorptoolsTestCase):
    def setUp(self):
        super().setUp()
        self.view_audit = Permission.objects.get_by_natural_key(
            "view_characteraudit", "corptools", "characteraudit",
        )
        self.view_applicants = Permission.objects.get_by_natural_key(
            "view_pending_group_applicants", "corptools", "characteraudit",
        )
        self.recruitment = Group.objects.create(name="Recruitment")
        self.other_group = Group.objects.create(name="Other group")
        self.applicant = self.user3
        self.pending = GroupRequest.objects.create(group=self.recruitment, user=self.applicant)
        self.account_url = f"/audit/api/account/{self.char5.character_id}"
        self.client.force_login(self.user1)

    def listed_accounts(self):
        response = self.client.get("/audit/api/account/list")
        self.assertEqual(response.status_code, 200)
        return {row["main"]["character_id"]: row for row in response.json()}

    def test_group_management_links_to_visible_main_characters(self):
        main = self.create_char(123456789, "Applicant Main", corp=self.corp3)
        self.applicant.character_ownerships.create(character=main, owner_hash="new-main")
        self.applicant.profile.main_character = main
        self.applicant.profile.save(update_fields=["main_character"])
        self.user1.user_permissions.add(self.view_audit, self.view_applicants)
        self.recruitment.authgroup.group_leaders.add(self.user1)
        GroupRequest.objects.create(group=self.recruitment, user=self.user1, leave_request=True)
        GroupRequest.objects.create(group=self.recruitment, user=self.user2, leave_request=True)
        GroupRequest.objects.create(group=self.recruitment, user=self.user4)

        response = self.client.get(reverse("groupmanagement:management"))

        self.assertContains(response, 'id="corptools-group-request-audit"')
        self.assertContains(response, f'href="/audit/r/{main.character_id}/account/overview"')
        self.assertContains(response, f'href="/audit/r/{self.char1.character_id}/account/overview"')
        self.assertNotContains(response, f'href="/audit/r/{self.char3.character_id}/account/overview"')
        self.assertNotContains(response, 'href="/audit/r/0/account/overview"')

    @override_settings(CT_GROUP_MANAGEMENT_AUDIT_LINKS=False)
    def test_group_management_uses_regular_view_when_links_are_disabled(self):
        self.user1.user_permissions.add(self.view_audit, self.view_applicants)
        self.recruitment.authgroup.group_leaders.add(self.user1)

        response = self.client.get(reverse("groupmanagement:management"))

        self.assertContains(response, 'id="table-add"')
        self.assertNotContains(response, 'id="corptools-group-request-audit"')

    def test_direct_leader_can_list_and_read_applicant_and_linked_alt(self):
        self.user1.user_permissions.add(self.view_audit, self.view_applicants)
        self.recruitment.authgroup.group_leaders.add(self.user1)
        GroupRequest.objects.create(group=self.other_group, user=self.user2)

        accounts = self.listed_accounts()
        self.assertEqual(set(accounts), {self.char1.character_id, self.char5.character_id})
        self.assertFalse(accounts[self.char1.character_id]["pending_group_applicant"])
        self.assertTrue(accounts[self.char5.character_id]["pending_group_applicant"])

        response = self.client.get(f"/audit/api/account/{self.char7.character_id}/status")
        self.assertEqual(response.status_code, 200)
        status = response.json()
        self.assertEqual(status["main"]["character_id"], self.char5.character_id)
        self.assertEqual(
            {item["character"]["character_id"] for item in status["characters"]},
            {self.char5.character_id, self.char7.character_id},
        )
        self.assertFalse(status["can_refresh"])
        self.assertEqual(self.client.get(f"/audit/api/account/{self.char3.character_id}/status").status_code, 403)

    def test_both_permissions_and_group_leadership_are_required(self):
        self.recruitment.authgroup.group_leaders.add(self.user1)
        for permission in (self.view_audit, self.view_applicants):
            with self.subTest(permission=permission.codename):
                self.user1.user_permissions.set([permission])
                self.assertEqual(self.client.get(f"{self.account_url}/status").status_code, 403)
                self.assertNotIn(self.char5.character_id, self.listed_accounts())

        self.user1.user_permissions.set([self.view_audit, self.view_applicants])
        self.recruitment.authgroup.group_leaders.remove(self.user1)
        self.other_group.authgroup.group_leaders.add(self.user1)
        self.assertEqual(self.client.get(f"{self.account_url}/status").status_code, 403)
        self.assertNotIn(self.char5.character_id, self.listed_accounts())

    def test_member_audit_reads_follow_applicant_scope(self):
        self.user1.user_permissions.add(self.view_audit, self.view_applicants)
        self.recruitment.authgroup.group_leaders.add(self.user1)
        GroupRequest.objects.create(group=self.other_group, user=self.user2)

        for path in (
            "pubdata", "groups", "asset/locations", "asset/0/list", "asset/0/groups",
            "asset/123/contents", "activitymap/assets", "clones", "roles", "skills",
            "skillqueues", "skillgraph", "doctrines", "wallet", "contracts", "market",
            "loyalty", "mining", "contacts", "notifications", "mail",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(f"{self.account_url}/{path}").status_code, 200)
                self.assertEqual(
                    self.client.get(f"/audit/api/account/{self.char3.character_id}/{path}").status_code,
                    403,
                )

        self.assertEqual(self.client.get(f"{self.account_url}/wallet/activity").status_code, 403)

    def test_membership_in_leader_group_scopes_group_granted_permissions(self):
        reviewers = Group.objects.create(name="Recruitment reviewers")
        reviewers.permissions.add(self.view_audit, self.view_applicants)
        self.recruitment.authgroup.group_leader_groups.add(reviewers.pk)
        self.user1.groups.add(reviewers)
        self.assertEqual(self.client.get(f"{self.account_url}/status").status_code, 200)

        self.user1.groups.remove(reviewers)
        self.assertEqual(self.client.get(f"{self.account_url}/status").status_code, 403)

    def test_state_granted_permissions_with_state_based_leader_group(self):
        original_state = self.user1.profile.state
        state = State.objects.create(name="Recruiter", priority=30)
        state.permissions.add(self.view_audit.pk, self.view_applicants.pk)
        self.user1.profile.assign_state(state)

        reviewers = Group.objects.create(name="Recruitment reviewers")
        reviewers.authgroup.states.add(state)
        self.recruitment.authgroup.group_leader_groups.add(reviewers.pk)
        self.user1.groups.add(reviewers)
        self.assertEqual(self.client.get(f"{self.account_url}/status").status_code, 200)

        self.user1.profile.assign_state(original_state)
        self.assertEqual(self.client.get(f"{self.account_url}/status").status_code, 403)

    def test_access_expires_after_last_managed_join_request_closes(self):
        self.user1.user_permissions.add(self.view_audit, self.view_applicants)
        self.recruitment.authgroup.group_leaders.add(self.user1)
        second_managed_group = Group.objects.create(name="Second recruitment group")
        second_managed_group.authgroup.group_leaders.add(self.user1)
        second_pending = GroupRequest.objects.create(group=second_managed_group, user=self.applicant)
        GroupRequest.objects.create(group=self.other_group, user=self.applicant)

        self.pending.delete()
        self.assertTrue(self.listed_accounts()[self.char5.character_id]["pending_group_applicant"])
        self.assertEqual(self.client.get(f"{self.account_url}/status").status_code, 200)

        second_pending.delete()
        GroupRequest.objects.create(group=self.recruitment, user=self.applicant, leave_request=True)
        self.assertNotIn(self.char5.character_id, self.listed_accounts())
        self.assertEqual(self.client.get(f"{self.account_url}/status").status_code, 403)

    def test_pending_access_is_read_only(self):
        self.user1.user_permissions.add(self.view_audit, self.view_applicants)
        self.recruitment.authgroup.group_leaders.add(self.user1)
        self.assertEqual(self.client.get(f"{self.account_url}/groups").status_code, 200)

        refresh_paths = (
            f"/audit/api/characters/refresh?character_id={self.char5.character_id}",
            f"/audit/api/account/refresh?character_id={self.char5.character_id}",
            f"{self.account_url}/contract/123/items/refresh",
        )
        for path in refresh_paths:
            with self.subTest(path=path):
                self.assertEqual(self.client.post(path).status_code, 403)
        self.assertEqual(
            self.client.post(f"{self.account_url}/groups", {"name": "New group"}, content_type="application/json").status_code,
            403,
        )

        self.user1.user_permissions.add(self.view_all_permission)
        self.assertTrue(self.client.get(f"{self.account_url}/status").json()["can_refresh"])

    def test_reviewer_can_read_uncached_mail_body_for_linked_alt(self):
        self.user1.user_permissions.add(self.view_audit, self.view_applicants)
        self.recruitment.authgroup.group_leaders.add(self.user1)
        mail = MailMessage.objects.create(id_key=799, character=self.ca7, mail_id=123)

        headers = self.client.get(f"{self.account_url}/mail")
        self.assertEqual(headers.status_code, 200)
        header, = headers.json()
        detail_url = f"/audit/api/account/{header['character_id']}/mail/{header['mail_id']}"

        def fetch_body(character_id, mail_message):
            mail_message.body = "Applicant's mail body"
            return mail_message

        with patch("corptools.api.character.interactions.update_character_mail_body", side_effect=fetch_body) as fetch:
            for _ in range(2):
                response = self.client.get(detail_url)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), {"body": "Applicant's mail body"})
            fetch.assert_called_once_with(character_id=self.char7.character_id, mail_message=mail)

        self.pending.delete()
        self.assertEqual(self.client.get(detail_url).status_code, 403)

    def test_reviewer_can_submit_a_fit_check_while_applicant_is_pending(self):
        self.user1.user_permissions.add(self.view_audit, self.view_applicants)
        self.recruitment.authgroup.group_leaders.add(self.user1)
        path = f"/audit/api/extras/fitting2skills/{self.char5.character_id}"

        response = self.client.post(path, "[Rifter, Test]", content_type="text/plain")
        self.assertEqual(response.status_code, 200)

        self.pending.delete()
        response = self.client.post(path, "[Rifter, Test]", content_type="text/plain")
        self.assertEqual(response.status_code, 403)

    def test_reviewer_can_read_contract_items_for_linked_alt(self):
        self.user1.user_permissions.add(self.view_audit, self.view_applicants)
        self.recruitment.authgroup.group_leaders.add(self.user1)
        issuer = EveName.objects.create(eve_id=77, name="Issuer", category="character")
        contract = Contract.objects.create(
            id=Contract.build_pk(self.ca7.pk, 123), character=self.ca7, contract_id=123,
            acceptor_id=0, acceptor_name=issuer, assignee_id=0, assignee_name=issuer,
            issuer_id=issuer.pk, issuer_name=issuer,
            issuer_corporation_id=issuer.pk, issuer_corporation_name=issuer,
            date_expired=timezone.now(), date_issued=timezone.now(), for_corporation=False,
            status="outstanding", contract_type="item_exchange", availability="private", title="",
        )
        ContractItem.objects.create(
            contract=contract, type_name=ItemType.objects.create(id=42, name="Contract item"),
            quantity=1, record_id=1, is_included=True, is_singleton=False,
        )

        response = self.client.get(f"{self.account_url}/contracts")
        self.assertEqual(response.status_code, 200)
        item, = response.json()
        self.assertEqual(item["character_id"], self.char7.character_id)
        self.assertEqual(item["availbility"], "private")
        self.assertEqual(item["items"][0]["type_name"], "Contract item")

        refresh_url = f"/audit/api/account/{item['character_id']}/contract/{contract.contract_id}/items/refresh"
        self.assertEqual(self.client.post(refresh_url).status_code, 403)
        self.pending.delete()
        self.assertEqual(self.client.get(f"{self.account_url}/contracts").status_code, 403)
