from unittest.mock import patch

from django.contrib.auth.models import Group, Permission
from django.core.cache import cache
from django.forms.models import model_to_dict
from django.test import Client
from django.urls import reverse

from allianceauth.authentication.models import CharacterOwnership
from allianceauth.eveonline.models import EveCorporationInfo

from corptools.access_log import logger
from corptools.alliance_audit import alliance_coverage
from corptools.auth_hooks import register_alliance_audit
from corptools.models import CharacterAudit, CorporationAudit, CorptoolsConfiguration

from . import CorptoolsTestCase


class TestAllianceAudit(CorptoolsTestCase):
    def setUp(self):
        super().setUp()
        self.page = reverse("corptools:alliance_audit")
        self.refresh = reverse("corptools:refresh_alliance_roster", args=[self.alli2.alliance_id])
        self.view_audit = Permission.objects.get_by_natural_key(
            "view_alliance_audit", "corptools", "corporationaudit",
        )
        self.client.force_login(self.user3)
        cache.clear()
        self.config = CorptoolsConfiguration.get_solo()
        self.config.alliance_audit_alliances.set([self.alli1, self.alli2])

    def grant(self):
        self.user3.user_permissions.add(self.view_audit, self.alliance_corp_manager, self.view_alliance_permission)

    def test_admin_can_select_by_name_or_ticker_and_clear_the_list(self):
        self.user3.is_staff = self.user3.is_superuser = True
        self.user3.save()
        url = reverse("admin:corptools_corptoolsconfiguration_change", args=[self.config.pk])
        page = self.client.get(url)
        self.assertContains(page, "Alliances shown in Alliance Audit")
        self.assertContains(page, f"{self.alli1.alliance_name} [{self.alli1.alliance_ticker}]")
        data = {k: v for k, v in model_to_dict(self.config).items() if v is not None}
        data["holding_corps"] = [self.corp1.pk]
        for selected in ([self.alli1], [self.alli1, self.alli2], []):
            data["alliance_audit_alliances"] = [a.pk for a in selected]
            self.assertEqual(self.client.post(url, data).status_code, 302)
            self.assertCountEqual(self.config.alliance_audit_alliances.all(), selected)
            self.assertEqual(list(self.config.holding_corps.all()), [self.corp1])

    @patch("corptools.alliance_audit.update_alliance.apply_async")
    def test_unselected_alliance_is_blocked_even_for_global_managers(self, queue):
        self.user3.user_permissions.add(self.view_audit, self.global_corp_manager, self.view_all_permission)
        self.config.alliance_audit_alliances.remove(self.alli2)
        page = self.client.get(self.page)
        self.assertEqual(page.context["alliances"], [self.alli1])
        self.assertEqual(page.context["alliance"], self.alli1)
        # Auth's profile card still shows the user's own alliance.
        self.assertNotContains(page, self.refresh)
        self.assertNotContains(page, self.corp4.corporation_name)
        self.assertEqual(self.client.get(self.page, {"alliance_id": self.alli2.alliance_id}).status_code, 404)
        self.assertEqual(self.client.post(self.refresh).status_code, 404)
        queue.assert_not_called()

    def test_alliance_manager_cannot_see_another_alliance_if_own_is_unselected(self):
        self.grant()
        self.config.alliance_audit_alliances.remove(self.alli2)
        page = self.client.get(self.page)
        self.assertEqual(page.context["alliances"], [])
        self.assertFalse(register_alliance_audit().render(page.wsgi_request))
        self.assertNotContains(self.client.get("/audit/api/corp/menu"), self.page)

    @patch("corptools.alliance_audit.update_alliance.apply_async")
    def test_empty_selection_hides_navigation_and_disables_refresh_even_for_superusers(self, queue):
        self.user3.is_superuser = True
        self.user3.save()
        self.config.alliance_audit_alliances.clear()
        page = self.client.get(self.page)
        self.assertContains(page, "No alliances are available")
        self.assertNotContains(page, "Refresh roster")
        self.assertFalse(register_alliance_audit().render(page.wsgi_request))
        self.assertNotContains(self.client.get("/audit/api/corp/menu"), self.page)
        self.assertEqual(self.client.get(self.page, {"alliance_id": self.alli2.alliance_id}).status_code, 404)
        self.assertEqual(self.client.post(self.refresh).status_code, 404)
        queue.assert_not_called()

    @patch("corptools.alliance_audit.update_alliance.apply_async")
    def test_managers_need_the_audit_permission_for_navigation_page_and_refresh(self, queue):
        for manager in (self.alliance_corp_manager, self.global_corp_manager):
            with self.subTest(manager=manager.codename):
                self.user3.user_permissions.set([manager, self.view_all_permission])
                response = self.client.get(self.page)
                self.assertEqual(response.status_code, 403)
                self.assertEqual(self.client.post(self.refresh).status_code, 403)
                self.assertFalse(register_alliance_audit().render(response.wsgi_request))
                self.assertNotContains(self.client.get("/audit/api/corp/menu"), self.page)
        queue.assert_not_called()

    def test_group_grant_and_revocation_take_effect_on_the_next_request(self):
        group = Group.objects.create(name="Alliance leadership")
        group.permissions.add(self.global_corp_manager, self.view_all_permission, self.view_audit)
        self.user3.groups.add(group)
        response = self.client.get(self.page)
        self.assertTrue(response.context["show_members"])
        self.assertIn(self.page, register_alliance_audit().render(response.wsgi_request))
        self.assertContains(self.client.get("/audit/api/corp/menu"), self.page)
        group.permissions.remove(self.view_audit)
        self.assertEqual(self.client.get(self.page).status_code, 403)
        self.assertNotContains(self.client.get("/audit/api/corp/menu"), self.page)

    def test_requires_an_alliance_scope_for_page_and_navigation(self):
        self.user3.user_permissions.add(
            self.view_audit, self.director_manager, self.own_corp_manager, self.view_all_permission,
        )
        response = self.client.get(self.page)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.head(self.page).status_code, 403)
        self.assertFalse(register_alliance_audit().render(response.wsgi_request))
        self.assertNotContains(self.client.get("/audit/api/corp/menu"), self.page)
        self.client.logout()
        self.assertEqual(self.client.get(self.page).status_code, 302)

    def test_alliance_manager_is_limited_to_main_alliance(self):
        self.grant()
        with self.assertLogs(logger, level="INFO") as logs:
            response = self.client.get(self.page)
        self.assertIn("event=audit_page", logs.output[0])
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertContains(response, self.alli2.alliance_name)
        self.assertNotContains(response, self.alli1.alliance_name)
        self.assertIn(self.page, register_alliance_audit().render(response.wsgi_request))
        self.assertContains(self.client.get("/audit/api/corp/menu"), self.page)
        for value in (self.alli1.alliance_id, "bad", ""):
            self.assertEqual(self.client.get(self.page, {"alliance_id": value}).status_code, 404)

    def test_global_manager_may_switch_rosters_but_hr_is_scoped_separately(self):
        self.user3.user_permissions.add(self.view_audit, self.global_corp_manager, self.view_alliance_permission)
        own = self.client.get(self.page)
        self.assertTrue(own.context["show_members"])
        self.assertEqual(own.context["alliance"], self.alli2)
        other = self.client.get(self.page, {"alliance_id": self.alli1.alliance_id})
        self.assertContains(other, self.corp2.corporation_name)
        self.assertFalse(other.context["show_members"])
        self.assertNotContains(other, "Not loading")
        self.assertNotContains(other, "data-failures")
        self.user3.user_permissions.add(self.view_all_permission)
        other = self.client.get(self.page, {"alliance_id": self.alli1.alliance_id})
        self.assertTrue(other.context["show_members"])
        # Ignore unlinked characters and ownerships without a main.
        self.assertEqual(other.context["summary"]["known"], 1)

    def test_counts_only_direct_members_and_discovers_unregistered_empty_corps(self):
        self.grant()
        self.ca5.active = True
        self.ca5.save()
        self.corp4.member_count = 3
        self.corp4.save()
        CharacterOwnership.objects.create(user=self.user3, character=self.char8, owner_hash="another")
        self.ca8.delete()
        EveCorporationInfo.objects.create(
            alliance=self.alli2, corporation_id=101, corporation_name="New Arrivals",
            corporation_ticker="NEW", member_count=6,
        )
        with patch.object(CharacterAudit, "is_active", side_effect=AssertionError("read-only")), \
                patch("corptools.alliance_audit.update_alliance.apply_async") as queue:
            response = self.client.get(self.page)
        queue.assert_not_called()
        self.assertContains(response, "New Arrivals")
        self.assertFalse(CorporationAudit.objects.filter(corporation__corporation_id=101).exists())
        self.assertContains(response, reverse("corptools:add_corp_options"))
        self.assertContains(response, "/audit/r/corp/glance?cid=4")
        rows = {r.corporation_id: r for r in response.context["corporations"]}
        self.assertEqual(rows[101].known, 0)
        self.assertFalse(rows[101].registered)
        self.assertEqual(rows[3].known, 1)
        self.assertTrue(rows[3].complete)
        self.assertEqual(rows[4].percent, 66.7)
        self.assertEqual((rows[4].missing, rows[4].inactive, rows[4].failing), (1, 1, 2))
        self.assertFalse(rows[4].complete)
        self.assertEqual(response.context["summary"], {
            "registered": 2, "total": 3, "unregistered": 1, "complete": 1,
            "members": 10, "known": 3, "percent": 30, "excluded": 0,
            "inactive": 1, "missing": 1, "failing": 2,
        })

    def test_missing_and_stale_headcounts_do_not_inflate_coverage(self):
        self.grant()
        self.corp3.member_count = None
        self.corp3.save()
        CharacterOwnership.objects.create(user=self.user3, character=self.char8, owner_hash="more")
        page = self.client.get(self.page)
        self.assertEqual(page.context["summary"]["excluded"], 2)
        self.assertIsNone(page.context["summary"]["percent"])
        self.assertEqual(page.context["summary"]["failing"], 3)
        self.assertContains(page, "Check headcount")
        self.assertContains(page, "No headcount")
        self.assertNotContains(page, "200%")

    def test_character_only_corporation_is_discovered_without_overriding_the_roster(self):
        self.grant()
        self.corp4.delete()
        page = self.client.get(self.page)
        self.assertEqual(page.context["summary"]["unregistered"], 1)
        self.assertEqual(page.context["summary"]["excluded"], 1)
        self.assertContains(page, self.char7.corporation_name)
        EveCorporationInfo.objects.create(
            corporation_id=self.char7.corporation_id, alliance=self.alli1,
            corporation_name="Moved away", corporation_ticker="AWAY",
        )
        self.assertEqual(self.client.get(self.page).context["summary"]["total"], 1)

    def test_bulk_queries_without_per_corporation_or_per_character_reads(self):
        self.grant()
        # The request has already resolved the main and checked permissions.
        self.assertTrue(self.user3.has_perm("corptools.alliance_hr"))
        self.assertEqual(self.user3.profile.main_character, self.char5)
        with self.assertNumQueries(2):
            data = alliance_coverage(self.user3, self.alli2)
        self.assertEqual(data["summary"]["total"], 2)

    @patch("corptools.alliance_audit.update_alliance.apply_async")
    def test_refresh_requires_scoped_post_and_is_throttled(self, queue):
        self.assertEqual(self.client.post(self.refresh).status_code, 403)
        self.grant()
        self.assertEqual(self.client.get(self.refresh).status_code, 405)
        wrong = reverse("corptools:refresh_alliance_roster", args=[self.alli1.alliance_id])
        self.assertEqual(self.client.post(wrong).status_code, 404)
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.user3)
        self.assertEqual(csrf.post(self.refresh).status_code, 403)
        queue.assert_not_called()
        for _ in range(2):
            self.assertRedirects(self.client.post(self.refresh), f"{self.page}?alliance_id=4")
        queue.assert_called_once_with(args=[self.alli2.alliance_id], priority=7)

    @patch("corptools.alliance_audit.update_alliance.apply_async", side_effect=[RuntimeError(), None])
    def test_queue_failure_allows_retry(self, queue):
        self.grant()
        response = self.client.post(self.refresh, follow=True)
        self.assertContains(response, "Could not queue")
        self.assertContains(self.client.post(self.refresh, follow=True), "Roster refresh queued")
        self.assertEqual(queue.call_count, 2)
