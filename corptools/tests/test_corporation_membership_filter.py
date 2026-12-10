from unittest import skipUnless

from django.apps import apps
from django.contrib.auth.models import Group, User
from django.contrib.contenttypes.models import ContentType
from django.urls import reverse

from allianceauth.eveonline.models import EveCharacter

from corptools.models import CorporationMembershipFilter

from . import CorptoolsTestCase


class TestCorporationMembershipFilter(CorptoolsTestCase):
    def test_single_and_bulk_checks_use_all_linked_characters(self):
        membership_filter = CorporationMembershipFilter.objects.create(
            name="Fleet access", description="Member of an eligible corporation",
        )
        membership_filter.corporations.set([self.corp2, self.corp4])
        unlinked_user = User.objects.create_user(username="unlinked")
        expected = {
            self.user1.pk: {"check": False, "message": ""},
            self.user2.pk: {"check": True, "message": self.char3.character_name},
            self.user3.pk: {"check": True, "message": self.char7.character_name},
            self.user4.pk: {"check": True, "message": f"{self.char10.character_name}, {self.char9.character_name}"},
            unlinked_user.pk: {"check": False, "message": ""},
        }
        users = User.objects.filter(pk__in=expected)
        self.assertEqual(membership_filter.audit_filter(users), expected)
        for user in users:
            with self.subTest(user=user):
                self.assertEqual(membership_filter.process_filter(user), expected[user.pk]["check"])

        EveCharacter.objects.filter(pk=self.char7.pk).update(corporation_id=self.corp3.corporation_id)
        self.assertFalse(membership_filter.process_filter(self.user3))
        self.assertEqual(
            membership_filter.audit_filter([self.user3])[self.user3.pk], {"check": False, "message": ""},
        )

        membership_filter.corporations.clear()
        self.assertFalse(membership_filter.process_filter(self.user2))
        self.assertEqual(
            membership_filter.audit_filter([self.user2])[self.user2.pk], {"check": False, "message": ""},
        )

    @skipUnless(apps.is_installed("securegroups"), "requires Secure Groups")
    def test_admin_creates_filter_for_smart_group(self):
        from securegroups.models import SmartFilter, SmartGroup

        self.user1.is_superuser = self.user1.is_staff = True
        self.user1.save()
        self.client.force_login(self.user1)

        results = self.client.get(reverse("admin:autocomplete"), {
            "app_label": "corptools",
            "model_name": "corporationmembershipfilter",
            "field_name": "corporations",
            "term": self.corp4.corporation_name,
        }).json()["results"]
        self.assertEqual([result["id"] for result in results], [str(self.corp4.pk)])

        url = reverse("admin:corptools_corporationmembershipfilter_add")
        data = {"name": "Fleet access", "description": "Member of an eligible corporation"}

        response = self.client.post(url, data)
        self.assertIn("corporations", response.context["adminform"].form.errors)
        response = self.client.post(url, {**data, "corporations": [self.corp2.pk, self.corp4.pk]})
        self.assertEqual(response.status_code, 302)

        membership_filter = CorporationMembershipFilter.objects.get(name=data["name"])
        binding = SmartFilter.objects.get(
            content_type=ContentType.objects.get_for_model(membership_filter),
            object_id=membership_filter.pk,
        )
        smart_group = SmartGroup.objects.create(group=Group.objects.create(name="Fleet"))
        smart_group.filters.add(binding)
        self.assertTrue(smart_group.check_user(self.user2))
        self.assertTrue(smart_group.check_user(self.user3))
        self.assertFalse(smart_group.check_user(self.user1))
