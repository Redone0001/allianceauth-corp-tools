# Standard Library
from datetime import timedelta
from unittest.mock import patch

# Django
from django.contrib.auth.models import Group, Permission
from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone

# AA Example App
from corptools.auth_hooks import CorporationAudit as CorporationMenu
from corptools.auth_hooks import register_fuel_dashboard, register_skyhook_dashboard
from corptools.models import (
    CorporationAudit,
    CorptoolsConfiguration,
    DashboardAccess,
    Structure,
    StructureService,
)
from corptools.skyhooks import silo_cache_key

from . import CorptoolsTestCase
from .test_skyhooks import SkyhookPlanetTestCase


def permission(dashboard):
    return Permission.objects.get_by_natural_key(
        f"view_{dashboard}_dashboard", "corptools", "dashboardaccess")


class TestDashboardAccess(SkyhookPlanetTestCase):
    def setUp(self):
        super().setUp()
        self.fuel = reverse("corptools:fuel_dashboard")
        self.skyhooks = reverse("corptools:skyhook_dashboard")
        self.group = Group.objects.create(name="Logistics")
        self.user1.groups.add(self.group)
        for i, audit in enumerate((self.cp1, self.cp2, self.cp3, self.cp4), 1):
            audit.update_timestamps["structures"] = timezone.now().isoformat()
            audit.save()
            structure = Structure.objects.create(
                corporation=audit, structure_id=10000+i, name=f"Station {i}", system_id=self.system.pk,
                system_name=self.system, type_id=35833, profile_id=1, reinforce_hour=0, state="shield_vulnerable",
            )
            StructureService.objects.create(structure=structure, name="Market", state="online")
            self.planet(10+i, reagent_type=self.gas, reagent_amount_per_cycle=i, reagent_cycle_period=3600)
            self.listing({1000+i: 10+i}, audit=audit)

    def grant(self, dashboard, *corps, group=None, all_corps=False):
        group = group or self.group
        group.permissions.add(permission(dashboard))
        rule = DashboardAccess.objects.create(group=group, dashboard=dashboard, all_corporations=all_corps)
        rule.corporations.set(corps)
        return rule

    def assert_fuel(self, *expected):
        response = self.client.get(self.fuel)
        self.assertEqual(response.status_code, 200)
        self.assertCountEqual([row["structure"].corporation for row in response.context["structures"]], expected)
        self.assertEqual(response.context["total_hourly_fuel"], 30 * len(expected))
        return response

    def assert_skyhooks(self, *expected):
        response = self.client.get(self.skyhooks)
        self.assertEqual(response.status_code, 200)
        self.assertCountEqual([row["corp_id"] for row in response.context["skyhooks"]],
                              [audit.corporation.corporation_id for audit in expected])
        self.assertEqual(response.context["missing"], [])
        return response

    def test_dashboard_only_group_has_direct_navigation_but_no_other_audit_access(self):
        self.grant("fuel", self.cp2, self.cp3)
        response = self.assert_fuel(self.cp2, self.cp3)
        self.assertNotContains(response, "Station 1")
        self.assertNotContains(response, "Corporate Audit")
        request = response.wsgi_request
        self.assertIn(self.fuel, register_fuel_dashboard().render(request))
        self.assertFalse(register_skyhook_dashboard().render(request))
        self.assertFalse(CorporationMenu().render(request))
        menu = self.client.get("/audit/api/corp/menu").json()
        self.assertEqual([item["name"] for item in menu], ["Dashboards"])
        self.assertEqual([link["link"] for link in menu[0]["links"]], [self.fuel])
        self.assertFalse(CorporationAudit.objects.visible_to(request.user).exists())
        self.assertFalse(Structure.get_visible(request.user).exists())
        for path in (self.skyhooks, reverse("corptools:corp_react"), reverse("corptools:drill_dashboard"),
                     "/audit/api/corp/structures", "/audit/api/corporation/wallettypes",
                     f"/audit/api/corporation/{self.corp2.corporation_id}/asset/locations"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 403)

    def test_same_group_can_have_different_scopes_and_overlapping_groups_combine(self):
        self.grant("fuel", self.cp2, self.cp3)
        self.grant("skyhook", self.cp4)
        other = Group.objects.create(name="Refueling")
        self.grant("fuel", self.cp1, self.cp2, group=other)
        page = self.assert_fuel(self.cp2, self.cp3)
        self.assertContains(page, f'href="{self.fuel}"')
        self.assertContains(page, f'href="{self.skyhooks}"')
        self.user1.groups.add(other)
        self.assert_fuel(self.cp1, self.cp2, self.cp3)
        self.assert_skyhooks(self.cp4)
        self.user1.groups.remove(self.group)
        self.assert_fuel(self.cp1, self.cp2)
        self.assertEqual(self.client.get(self.skyhooks).status_code, 403)

    def test_explicit_all_stays_dashboard_specific_and_preserves_fuel_freshness(self):
        self.grant("skyhook", all_corps=True)
        response = self.assert_skyhooks(self.cp1, self.cp2, self.cp3, self.cp4)
        self.assertIn(self.skyhooks, register_skyhook_dashboard().render(response.wsgi_request))
        self.assertEqual(self.client.get(self.fuel).status_code, 403)
        self.grant("fuel", all_corps=True)
        self.cp4.update_timestamps["structures"] = (timezone.now() - timedelta(days=8)).isoformat()
        self.cp4.save()
        self.assert_fuel(self.cp1, self.cp2, self.cp3)

    def test_group_and_permission_must_match_even_after_revocation(self):
        self.group.permissions.add(permission("fuel"))
        self.assertEqual(self.client.get(self.fuel).status_code, 403)
        rule = self.grant("fuel", self.cp2)
        self.assert_fuel(self.cp2)
        other = Group.objects.create(name="Other")
        other.permissions.add(permission("fuel"))
        self.user1.groups.add(other)
        self.user1.user_permissions.add(permission("fuel"))
        self.group.permissions.remove(permission("fuel"))
        self.assertEqual(self.client.get(self.fuel).status_code, 403)
        self.assertEqual(self.client.get("/audit/api/corp/menu").json(), [])
        self.group.permissions.add(permission("fuel"))
        rule.corporations.clear()
        self.assertEqual(self.client.get(self.fuel).status_code, 403)

    def test_manager_and_holding_access_are_additive_without_granting_other_data(self):
        self.user1.user_permissions.add(self.own_corp_manager, Permission.objects.get_by_natural_key(
            "holding_corp_structures", "corptools", "corptoolsconfiguration"))
        CorptoolsConfiguration.get_solo().holding_corps.add(self.corp2)
        self.grant("fuel", self.cp2, self.cp3)
        self.grant("skyhook", self.cp4)
        self.assert_skyhooks(self.cp1, self.cp2, self.cp4)
        request = self.assert_fuel(self.cp1, self.cp2, self.cp3).wsgi_request
        self.assertCountEqual(Structure.get_visible(request.user).values_list("corporation", flat=True),
                              [self.cp1.pk, self.cp2.pk])
        self.assertFalse(register_fuel_dashboard().render(request))
        self.assertIn(reverse("corptools:corp_react"), CorporationMenu().render(request))

    @patch("corptools.views.update_corp_skyhook_silo.apply_async")
    def test_silo_access_follows_skyhook_rules_and_revocation(self, queue):
        rule = self.grant("skyhook", self.cp2)
        self.grant("fuel", all_corps=True)
        url = reverse("corptools:skyhook_silo", args=[self.corp2.corporation_id, 1002])
        pending = silo_cache_key(self.corp2.corporation_id, self.cp2.pk, 1002) + ":pending"
        self.addCleanup(cache.delete, pending)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.post(url).status_code, 202)
        rule.corporations.set([self.cp3])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url).status_code, 404)
        rule.delete()
        self.assertEqual(self.client.post(url).status_code, 403)
        queue.assert_called_once_with(args=[self.corp2.corporation_id, self.cp2.pk, 1002, True], priority=4)


class TestDashboardAccessAdmin(CorptoolsTestCase):
    def setUp(self):
        super().setUp()
        self.user1.is_superuser = self.user1.is_staff = True
        self.user1.save()
        self.client.force_login(self.user1)
        self.group = Group.objects.create(name="Logistics")
        self.group.permissions.add(permission("fuel"))
        self.url = reverse("admin:corptools_dashboardaccess_add")

    def test_admin_can_assign_multiple_corporations_or_all_on_separate_dashboards(self):
        self.group.permissions.add(permission("skyhook"))
        other = Group.objects.create(name="Unrelated")
        page = self.client.get(self.url)
        self.assertContains(page, self.group.name)
        self.assertNotContains(page, other.name)
        response = self.client.post(self.url, {
            "group": self.group.pk, "dashboard": "fuel", "corporations": [self.cp1.pk, self.cp2.pk],
        })
        self.assertEqual(response.status_code, 302)
        rule = DashboardAccess.objects.get(group=self.group, dashboard="fuel")
        self.assertCountEqual(rule.corporations.all(), [self.cp1, self.cp2])
        response = self.client.post(self.url, {
            "group": self.group.pk, "dashboard": "skyhook", "all_corporations": "on",
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(DashboardAccess.objects.get(group=self.group, dashboard="skyhook").all_corporations)
        listing = self.client.get(reverse("admin:corptools_dashboardaccess_changelist"))
        self.assertContains(listing, self.corp2.corporation_name)
        self.assertContains(listing, "All audited corporations")

    def test_admin_rejects_mismatched_permission_empty_and_ambiguous_scopes(self):
        for field, values in (
            ("group", {"dashboard": "skyhook", "all_corporations": "on"}),
            ("corporations", {"dashboard": "fuel"}),
            ("corporations", {"dashboard": "fuel", "all_corporations": "on", "corporations": [self.cp1.pk]}),
        ):
            with self.subTest(values=values):
                response = self.client.post(self.url, {"group": self.group.pk, **values})
                self.assertIn(field, response.context["adminform"].form.errors)
        self.assertFalse(DashboardAccess.objects.exists())
