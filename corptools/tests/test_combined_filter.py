import json
from unittest import skipUnless
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth.models import Group, User
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase
from django.urls import reverse

from corptools.admin import CombinedFilterForm
from corptools.models import CombinedFilter
from corptools.models.combined_filters import _input_ids

from . import CorptoolsTestCase


class TestCombinedFilterStructure(SimpleTestCase):
    def test_group_requires_known_operator_and_children(self):
        for expression in (
            {"operator": "and", "children": []},
            {"operator": "xor", "children": [{"filter": 1}]},
            {"operator": "or", "children": [{"filter": None}]},
            {"operator": "and", "children": [{"filter": True}]},
            {"operator": "and", "children": [{"filter": 2**63}]},
            {"operator": "and", "children": [{"operator": "or", "children": []}]},
        ):
            with self.subTest(expression=expression):
                with self.assertRaises(ValidationError):
                    _input_ids(expression)


@skipUnless(apps.is_installed("securegroups"), "requires Secure Groups")
class TestCombinedFilter(CorptoolsTestCase):
    def setUp(self):
        super().setUp()
        from securegroups.models import UserInGroupFilter

        binding_ids = []
        for name, members in (
            ("<X>", [self.user1, self.user3]),
            ("Y", [self.user2]),
            ("Z", [self.user1, self.user2, self.user4]),
        ):
            group = Group.objects.create(name=name)
            group.user_set.add(*members)
            filter_object = UserInGroupFilter.objects.create(name=name, description="Membership")
            filter_object.groups.add(group)
            binding_ids.append(self.binding(filter_object).pk)
        self.x, self.y, self.z = binding_ids
        self.expression = {
            "operator": "and",
            "children": [
                {"operator": "or", "children": [{"filter": self.x}, {"filter": self.y}]},
                {"filter": self.z},
            ],
        }
        self.filter = CombinedFilter.objects.create(
            name="Fleet access", description="Check membership", expression=self.expression,
        )

    def binding(self, filter_object):
        from securegroups.models import SmartFilter

        return SmartFilter.objects.get(
            content_type=ContentType.objects.get_for_model(filter_object), object_id=filter_object.pk,
        )

    def test_nested_rule_for_audit_and_secure_group(self):
        from securegroups.models import SmartGroup

        group = SmartGroup.objects.create(group=Group.objects.create(name="Fleet"))
        group.filters.add(self.binding(self.filter))
        users = [self.user1, self.user2, self.user3, self.user4]
        checks = self.filter.audit_filter(iter(users))
        for user, expected in zip(users, [True, True, False, False]):
            with self.subTest(user=user):
                self.assertEqual(self.filter.process_filter(user), expected)
                self.assertEqual(checks[user.pk]["check"], expected)
                self.assertEqual(group.check_user(user), expected)
        self.assertEqual(self.filter.explain(), "((&lt;X&gt; OR Y) AND Z)")
        self.assertEqual(checks[self.user1.pk]["message"], "((&lt;X&gt; (pass) OR Y (fail)) AND Z (pass))")

    def test_falls_back_to_single_user_check(self):
        from securegroups.models import UserInGroupFilter

        with patch.object(UserInGroupFilter, "audit_filter", side_effect=NotImplementedError):
            checks = self.filter.audit_filter(User.objects.filter(pk__in=[self.user1.pk, self.user3.pk]))
        self.assertTrue(checks[self.user1.pk]["check"])
        self.assertFalse(checks[self.user3.pk]["check"])

    def test_admin_saves_rule_and_rejects_cycles_through_native_expression(self):
        from securegroups.models import FilterExpression

        self.user1.is_superuser = self.user1.is_staff = True
        self.user1.save()
        self.client.force_login(self.user1)
        url = reverse("admin:corptools_combinedfilter_add")
        response = self.client.get(url)
        self.assertContains(response, "data-filter-options")
        self.assertContains(response, "combined_filter.js")
        self.assertContains(response, "&lt;X&gt;")

        data = {"name": "New filter", "description": "From admin", "expression": json.dumps(self.expression)}
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302)
        combined = CombinedFilter.objects.get(name="New filter")
        self.assertEqual(combined.expression, self.expression)
        self.assertTrue(self.binding(combined).filter_object.process_filter(self.user1))

        first_term = self.binding(combined)
        native = FilterExpression.objects.create(
            name="Native expression", first_term=first_term, second_term_id=self.z, operator="or",
        )
        cycle = {"operator": "or", "children": [{"filter": self.x}, {"filter": self.binding(native).pk}]}
        form = CombinedFilterForm(data={**data, "expression": json.dumps(cycle)}, instance=combined)
        self.assertFalse(form.is_valid())
        self.assertIn("cannot depend on itself", form.errors["expression"][0])
        combined.expression = cycle
        combined.save(update_fields=["expression"])
        self.assertFalse(combined.process_filter(self.user1))
        self.assertFalse(combined.audit_filter([self.user1])[self.user1.pk]["check"])

    def test_missing_binding_fails_closed_even_when_an_or_input_passes(self):
        from securegroups.models import SmartFilter

        self.filter.expression = {"operator": "or", "children": [{"filter": self.x}, {"filter": self.y}]}
        SmartFilter.objects.filter(pk=self.y).delete()
        self.assertFalse(self.filter.process_filter(self.user1))
        self.assertEqual(
            self.filter.audit_filter([self.user1])[self.user1.pk],
            {"check": False, "message": "One or more selected smart filters are unavailable."},
        )
