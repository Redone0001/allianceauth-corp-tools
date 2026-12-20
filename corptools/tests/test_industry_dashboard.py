from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from eve_sde.models import ItemType, NPCStation, SolarSystem

from django.contrib.auth.models import Permission
from django.core.cache.backends.locmem import LocMemCache
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from allianceauth.authentication.models import CharacterOwnership

from corptools import models
from corptools.api.character import industry
from corptools.api.character.industry import PAGE_SIZE, IndustryFilters, industry_dashboard
from corptools.auth_hooks import IndustryDashboard

from . import CorptoolsTestCase

NOW = datetime(2026, 4, 3, 10, 30, tzinfo=timezone.utc)
DAY = timedelta(days=1)
API = "/audit/api/dash/industry"
PAGE = "/audit/r/dash/industry"


class TestIndustryDashboard(CorptoolsTestCase):
    def setUp(self):
        super().setUp()
        # The test DB reuses audit and viewer IDs across rolled-back tests.
        storage = LocMemCache(self.id(), {})
        cache_patch = patch("corptools.api.character.industry.cache", storage)
        cache_patch.start()
        self.addCleanup(cache_patch.stop)
        self.addCleanup(storage.clear)
        self.view = Permission.objects.get_by_natural_key("view_characteraudit", "corptools", "characteraudit")
        self.client.force_login(self.user1)

    def job(self, job_id, audit=None, **changes):
        audit = audit or self.ca1
        fields = dict(
            job_id=job_id, activity_id=1, blueprint_id=10, blueprint_type_id=20,
            blueprint_location_id=30, output_location_id=30, facility_id=40, installer_id=1,
            product_type_id=50, runs=10, duration=3600, status="active",
            start_date=NOW - DAY, end_date=NOW + DAY,
        )
        fields.update(changes)
        if isinstance(audit, models.CharacterAudit):
            return models.CharacterIndustryJob.objects.create(character=audit, station_id=30, **fields)
        return models.CorporationIndustryJob.objects.create(corporation=audit, location_id=30, **fields)

    def dashboard(self, **params):
        with patch("corptools.api.character.industry.timezone.now", return_value=NOW):
            response = self.client.get(API, params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def menu(self, area):
        return [item["link"] for section in self.client.get(f"/audit/api/{area}/menu").json()
                for item in section["links"] or []]

    def test_denials_and_navigation(self):
        self.assertEqual(reverse("corptools:industry_dashboard"), PAGE)
        self.user1.user_permissions.add(self.view_all_permission, Permission.objects.get_by_natural_key(
            "holding_corp_structures", "corptools", "corptoolsconfiguration",
        ))
        self.assertEqual(self.client.get(API).status_code, 403)
        self.assertEqual(self.client.head(PAGE).status_code, 403)
        self.assertEqual(self.client.get(PAGE + "/").status_code, 403)
        self.assertNotIn(PAGE, self.menu("account"))
        self.assertNotIn(PAGE, self.menu("corp"))
        self.assertFalse(IndustryDashboard().render(self.client.get(PAGE).wsgi_request))

        self.user1.user_permissions.add(self.view)
        self.assertIn(PAGE, self.menu("account"))
        page = self.client.get(PAGE)
        self.assertEqual(page.status_code, 200)
        self.assertIn(PAGE, IndustryDashboard().render(page.wsgi_request))
        self.user1.user_permissions.add(self.own_corp_manager)
        self.assertIn(PAGE, self.menu("corp"))
        self.client.logout()
        self.assertEqual(self.client.get(API).status_code, 302)

    def test_character_scope_precedes_dedup_filters_and_freshness(self):
        self.user1.user_permissions.add(self.view)
        self.job(10, self.ca2, installer_id=2)
        self.job(10, self.cp1, status="delivered", completed_date=NOW, successful_runs=9, facility_id=999)
        self.job(20, self.ca3, installer_id=3, product_type_id=999)
        self.cp1.update_timestamps = {"industry_jobs": NOW.isoformat()}
        self.cp1.save()
        self.ca3.update_timestamps = {"indy": NOW.isoformat()}
        self.ca3.save()
        self.ca2.update_timestamps = {"indy": (NOW - DAY).isoformat()}
        self.ca2.save()
        data = self.dashboard()
        self.assertEqual(data["totals"], {"jobs": 1, "runs": 10, "successful_runs": None, "reporting_jobs": 0})
        self.assertEqual(data["jobs"][0]["source"], "character")
        self.assertIsNone(data["jobs"][0]["corporation_id"])
        self.assertEqual(data["characters"], {
            "visible": 2, "checked": 1, "oldest": "2026-04-02T10:30:00Z", "latest": "2026-04-02T10:30:00Z",
        })
        self.assertIsNone(data["corporations"])
        self.assertNotIn("999", str(data["breakdowns"]))
        self.assertNotIn(self.corp1.corporation_name, str(data))
        for query in ({"corporation_id": 123}, {"installer_id": 3}, {"facility_id": 999}, {"source": "both"}):
            filtered = self.dashboard(**query)
            self.assertEqual(filtered["totals"]["jobs"], 0)
            self.assertFalse(any(filtered["breakdowns"].values()))
            self.assertEqual(filtered["jobs"], [])
            self.assertFalse(any(period["started"] for period in filtered["trend"]))
        self.user1.user_permissions.add(self.view_all_permission)
        self.assertEqual(self.dashboard()["totals"]["jobs"], 2)

    def test_manager_without_character_access_only_sees_scoped_corporations(self):
        self.user1.user_permissions.add(self.own_corp_manager)
        self.job(1, self.ca1, status="delivered", completed_date=NOW)
        self.job(1, self.cp1, installer_id=3)
        self.job(2, self.cp2)
        self.job(3, self.ca2)
        self.cp1.update_timestamps = {"industry_jobs": (NOW - DAY).isoformat()}
        self.cp1.save()
        data = self.dashboard()
        self.assertIsNone(data["characters"])
        self.assertEqual(data["corporations"]["visible"], 1)
        self.assertEqual(data["corporations"]["latest"], "2026-04-02T10:30:00Z")
        self.assertEqual(data["totals"]["jobs"], 1)
        job = data["jobs"][0]
        self.assertEqual((job["status"], job["source"], job["corporation_id"]), ("active", "corporation", 123))
        self.assertEqual(data["breakdowns"]["installer_id"][0]["name"], self.char3.character_name)
        self.assertNotIn(self.corp2.corporation_name, str(data))
        self.assertEqual(self.dashboard(corporation_id=2)["jobs"], [])

    def test_director_and_hr_scopes_are_independent(self):
        self.user3.user_permissions.add(self.director_manager, self.view, self.view_corp_permission)
        self.client.force_login(self.user3)
        self.job(1, self.cp3)
        self.job(2, self.cp4)
        self.job(3, self.ca6)
        self.job(4, self.ca8)
        self.assertEqual({job["job_id"] for job in self.dashboard()["jobs"]}, {2, 3})

    def test_no_main_does_not_fall_back_to_global_access(self):
        self.user4.user_permissions.add(self.view, self.own_corp_manager)
        self.job(1, self.ca10)
        self.job(2, self.cp2)
        # Auth can redirect users without a main before the API is reached.
        # Check the data scope itself independently of that middleware.
        data = industry_dashboard(self.user4, IndustryFilters(), NOW)
        self.assertEqual(data["characters"]["visible"], 0)
        self.assertEqual(data["corporations"]["visible"], 0)
        self.assertEqual(data["totals"]["jobs"], 0)
        self.assertFalse(any(data["breakdowns"].values()))

    def test_duplicates_use_closed_record_and_only_count_known_successes(self):
        self.user1.user_permissions.add(self.view, self.own_corp_manager)
        self.job(1, self.cp1)
        self.job(1, self.ca1, status="delivered", completed_date=NOW, successful_runs=3)
        self.job(1, self.ca2, status="delivered", completed_date=NOW)
        self.job(2, self.ca2, status="active")
        self.job(2, self.cp1, status="delivered", completed_date=NOW, successful_runs=0)
        self.job(3, self.ca1, status="delivered", completed_date=NOW)
        self.job(4, self.ca1, status="cancelled", completed_date=NOW, successful_runs=7)
        data = self.dashboard()
        self.assertEqual(data["totals"], {"jobs": 4, "runs": 40, "successful_runs": 3, "reporting_jobs": 2})
        self.assertEqual(data["trend"][-1]["delivered"], 3)
        both = self.dashboard(corporation_id=123, source="both", state="delivered")
        self.assertEqual(both["totals"]["jobs"], 2)
        self.assertEqual([job["successful_runs"] for job in both["jobs"]], [0, 3])
        self.assertEqual(both["breakdowns"]["corporation_id"][0]["name"], self.corp1.corporation_name)

    def test_complementary_delivery_fields_and_open_status_conflicts(self):
        self.user1.user_permissions.add(self.view, self.own_corp_manager)
        self.ca1.update_timestamps = {"indy": NOW.isoformat()}
        self.ca1.save()
        self.cp1.update_timestamps = {"industry_jobs": (NOW - DAY).isoformat()}
        self.cp1.save()
        self.job(1, self.ca1, status="delivered", completed_date=NOW)
        self.job(1, self.cp1, status="delivered", successful_runs=0)
        self.job(2, self.ca1, status="paused")
        self.job(2, self.cp1, status="active")
        self.job(3, self.ca1, status="active")
        self.job(3, self.cp1, status="ready")
        data = self.dashboard()
        self.assertEqual(data["totals"]["successful_runs"], 0)
        self.assertEqual(data["totals"]["reporting_jobs"], 1)
        self.assertEqual(data["trend"][-1]["delivered"], 1)
        self.assertEqual({row["job_id"]: row["state"] for row in data["jobs"]}, {
            1: "delivered", 2: "paused", 3: "ready",
        })

    def test_query_count_is_independent_of_the_number_of_jobs(self):
        self.user1.user_permissions.add(self.view, self.own_corp_manager)
        # Compare dashboard reads after the same viewer and permission setup.
        viewer = type(self.user1).objects.select_related("profile__main_character").get(pk=self.user1.pk)
        viewer.get_all_permissions()
        self.job(1)
        self.job(1, self.cp1)
        with CaptureQueriesContext(connection) as few:
            industry_dashboard(viewer, IndustryFilters(), NOW)
        for i in range(2, 55):
            self.job(i, self.cp1, installer_id=1000 + i, facility_id=5000 + i, product_type_id=4000 + i)
        with CaptureQueriesContext(connection) as many:
            result = industry_dashboard(viewer, IndustryFilters(), NOW)
        self.assertEqual(result["totals"]["jobs"], 54)
        self.assertEqual(len(few), len(many))

    def test_utc_window_open_jobs_and_dated_deliveries(self):
        self.user1.user_permissions.add(self.view, self.own_corp_manager)
        cutoff = datetime(2026, 3, 28, tzinfo=timezone.utc)
        old = cutoff - 10 * DAY
        self.job(1, start_date=cutoff)
        self.job(2, start_date=old, status="ready")
        self.job(3, start_date=old, status="paused", end_date=old + DAY)
        self.job(4, start_date=old, end_date=NOW)
        self.job(5, start_date=old, status="delivered", completed_date=cutoff)
        self.job(6, status="delivered", end_date=NOW)
        self.job(7, status="reverted", completed_date=NOW)
        self.job(8, start_date=old)
        self.job(8, self.cp1, start_date=old, status="delivered", completed_date=cutoff - timedelta(seconds=1))
        self.job(9, start_date=NOW + DAY)
        data = self.dashboard(days=7)
        self.assertEqual(data["since"], "2026-03-28")
        self.assertEqual(len(data["trend"]), 7)
        self.assertEqual(data["trend"][0], {"start": "2026-03-28", "started": 1, "delivered": 1})
        self.assertEqual(sum(period["delivered"] for period in data["trend"]), 1)
        self.assertEqual(sum(period["started"] for period in data["trend"]), 3)
        self.assertEqual({job["job_id"]: job["state"] for job in data["jobs"]}, {
            1: "active", 2: "ready", 3: "paused", 4: "past_due", 5: "delivered", 6: "undated", 7: "reverted",
        })
        self.assertEqual(self.dashboard(days=7, state="ready")["jobs"][0]["job_id"], 2)
        all_time = self.dashboard(days=0)
        self.assertEqual(all_time["totals"]["jobs"], 8)
        self.assertEqual([row["delivered"] for row in all_time["trend"]], [2, 0])

    def test_local_names_external_locations_unknowns_and_combined_filters(self):
        self.user1.user_permissions.add(self.view)
        system = SolarSystem.objects.create(pk=30001, name="Test system")
        models.EveLocation.objects.create(location_id=40, location_name="External facility", system=system)
        NPCStation.objects.create(pk=60001, name="NPC station", solar_system=system)
        ItemType.objects.create(pk=20, name="Local blueprint")
        ItemType.objects.create(pk=50, name="Local product")
        models.EveName.objects.create(eve_id=70, name="Test installer", category=models.EveName.CHARACTER)
        self.job(1, activity_id=8, installer_id=70)
        self.job(2, activity_id=11, facility_id=60001)
        self.job(3, activity_id=99, facility_id=1000000000001, product_type_id=0)
        data = self.dashboard()
        self.assertEqual(data["totals"]["jobs"], 3)
        groups = data["breakdowns"]
        self.assertEqual({g["name"] for g in groups["activity_id"]}, {"Invention", "Reactions", "Activity #99"})
        self.assertEqual(groups["blueprint_type_id"][0]["name"], "Local blueprint")
        self.assertEqual(groups["product_type_id"][0]["name"], "Local product")
        self.assertEqual(groups["system_id"][0]["jobs"], 2)
        self.assertEqual(groups["system_id"][0]["name"], "Test system")
        self.assertIn("NPC station", str(groups["facility_id"]))
        selection = self.dashboard(activity_id=8, installer_id=70, system_id=30001, facility_id=40,
                                   blueprint_type_id=20, product_type_id=50)
        self.assertEqual(selection["totals"]["jobs"], 1)
        self.assertEqual(selection["breakdowns"]["installer_id"][0]["name"], "Test installer")
        self.assertEqual(selection["breakdowns"]["facility_id"][0]["name"], "External facility")
        unknown = self.dashboard(system_id=0, product_type_id=0)
        self.assertEqual(unknown["jobs"][0]["job_id"], 3)
        self.assertIsNone(unknown["jobs"][0]["system_id"])
        self.assertEqual(unknown["breakdowns"]["facility_id"][0]["name"], "Unknown facility #1000000000001")

    def test_monthly_trend_excludes_starts_before_the_window_and_future_completions(self):
        self.user1.user_permissions.add(self.view)
        cutoff = datetime(2025, 4, 4, tzinfo=timezone.utc)
        self.job(1, start_date=cutoff - DAY, status="delivered", completed_date=cutoff)
        self.job(2, start_date=cutoff, status="delivered", completed_date=NOW)
        self.job(3, status="delivered", completed_date=NOW + DAY)
        trend = self.dashboard(days=365)["trend"]
        self.assertEqual(len(trend), 13)
        self.assertEqual(trend[0], {"start": "2025-04-01", "started": 1, "delivered": 1})
        self.assertEqual(trend[-1], {"start": "2026-04-01", "started": 1, "delivered": 1})
        self.assertTrue(all(not row["started"] and not row["delivered"] for row in trend[1:-1]))

    def test_validation_empty_and_pagination(self):
        self.user1.user_permissions.add(self.view)
        for params in ({"days": -1}, {"days": 366}, {"page": 0}, {"installer_id": "invalid"}):
            self.assertEqual(self.client.get(API, params).status_code, 422)
        self.assertEqual(self.dashboard()["jobs"], [])
        for i in range(PAGE_SIZE + 1):
            self.job(i + 1)
        first = self.dashboard()
        second = self.dashboard(page=2)
        self.assertEqual(len(first["jobs"]), PAGE_SIZE)
        self.assertEqual([row["job_id"] for row in second["jobs"]], [1])
        self.assertEqual(first["totals"]["jobs"], PAGE_SIZE + 1)
        self.assertEqual(second["breakdowns"], first["breakdowns"])

    def test_large_groups_are_paged_searchable_and_independent_of_job_labels(self):
        self.user1.user_permissions.add(self.view)
        for i in range(60):
            self.job(1000 + i, installer_id=1000 + i, product_type_id=1000 + i)
        self.job(3000, self.ca3, installer_id=123456)
        data = self.dashboard()
        self.assertEqual(data["totals"]["jobs"], 60)
        self.assertEqual(data["group_counts"]["installer_id"], 60)
        self.assertEqual(len(data["breakdowns"]["installer_id"]), data["group_size"])
        self.assertEqual(data["jobs"][0]["names"]["installer_id"], "Unknown installer #1059")
        page2 = self.dashboard(group_by="installer_id", group_page=2)
        self.assertEqual(page2["jobs"], data["jobs"])
        self.assertEqual(page2["breakdowns"]["installer_id"][0]["key"], 1025)
        search = self.dashboard(search="1059")
        self.assertEqual([row["key"] for row in search["breakdowns"]["installer_id"]], [1059])
        self.assertEqual(search["totals"], data["totals"])
        self.assertNotIn("123456", str(self.dashboard(search="123456")))
        self.assertEqual(self.dashboard(installer_id=1059)["totals"]["jobs"], 1)

    def test_reuse_checks_visibility_and_sync_timestamps_before_using_summary(self):
        self.user1.user_permissions.add(self.view, self.own_corp_manager)
        self.job(1, self.ca1)
        self.job(2, self.cp1)
        self.job(3, self.ca3)
        self.job(4, self.cp2)
        # Warm the summary without a cache read. No timestamps exist yet.
        data = self.dashboard()

        def reuse(**query):
            with patch("corptools.api.character.industry.timezone.now", return_value=NOW):
                response = self.client.get(API, query, HTTP_X_INDUSTRY_REUSE="1")
            self.assertEqual(response.status_code, 200)
            return response.json()

        with patch("corptools.api.character.industry._summarize", side_effect=AssertionError("cache miss")):
            self.assertEqual(reuse()["jobs"], data["jobs"])
            self.assertEqual(reuse(search="active")["totals"], data["totals"])
            self.assertEqual(reuse(page=2)["jobs"], [])

        self.user1.user_permissions.remove(self.own_corp_manager)
        self.assertEqual(reuse()["totals"]["jobs"], 1)
        self.assertEqual(reuse(source="corporation")["totals"]["jobs"], 0)
        self.assertIsNone(reuse()["corporations"])
        self.job(5, self.ca1)
        self.ca1.update_timestamps = {"indy": NOW.isoformat()}
        self.ca1.save()
        self.assertEqual(reuse()["totals"]["jobs"], 2)
        self.job(6, self.ca1)
        self.assertEqual(self.dashboard()["totals"]["jobs"], 3)
        self.assertEqual(reuse()["totals"]["jobs"], 3)
        self.user1.user_permissions.remove(self.view)
        self.assertEqual(self.client.get(API, HTTP_X_INDUSTRY_REUSE="1").status_code, 403)

    def test_unchanged_audit_count_cannot_reuse_another_scope(self):
        self.user1.user_permissions.add(self.view)
        self.job(1, self.ca2, installer_id=2)
        self.job(2, self.ca4, installer_id=4)
        self.assertEqual(self.dashboard()["jobs"][0]["job_id"], 1)
        CharacterOwnership.objects.filter(user=self.user1, character=self.char2).delete()
        CharacterOwnership.objects.create(user=self.user1, character=self.char4, owner_hash="new-alt")
        with patch("corptools.api.character.industry.timezone.now", return_value=NOW):
            data = self.client.get(API, HTTP_X_INDUSTRY_REUSE="1").json()
        self.assertEqual(data["characters"]["visible"], 2)
        self.assertEqual([job["job_id"] for job in data["jobs"]], [2])
        self.assertEqual([row["key"] for row in data["breakdowns"]["installer_id"]], [4])

    def test_duplicate_with_conflicting_fields_is_filtered_after_merge(self):
        self.user1.user_permissions.add(self.view, self.own_corp_manager)
        self.job(1, self.ca1, installer_id=1)
        self.job(1, self.cp1, installer_id=2, status="delivered", completed_date=NOW)
        self.assertEqual(self.dashboard(installer_id=1)["totals"]["jobs"], 0)
        self.assertEqual(self.dashboard(installer_id=2)["jobs"][0]["source"], "both")

    def test_in_flight_summary_blocks_duplicates_and_releases_after_failure(self):
        self.user1.user_permissions.add(self.view)
        self.job(1)

        def in_progress(*args):
            with patch.object(industry, "_summarize", wraps=original) as nested:
                # The page, filter picker and reload all request the same summary.
                for params in ({"page": 2}, {"search": "ready"}, {}):
                    response = self.client.get(API, params)
                    self.assertEqual(response.status_code, 503)
                    self.assertEqual(set(response.json()), {"detail"})
                nested.assert_not_called()
                self.assertEqual(self.dashboard(days=7)["totals"]["jobs"], 1)
            raise RuntimeError("interrupted")

        original = industry._summarize
        with patch.object(industry, "_summarize", side_effect=in_progress), patch.object(
            industry.timezone, "now", return_value=NOW,
        ):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                industry_dashboard(self.user1, IndustryFilters(), NOW)
        self.assertEqual(self.dashboard()["jobs"][0]["job_id"], 1)

    def test_summary_guard_allows_reads_when_cache_is_unavailable(self):
        self.user1.user_permissions.add(self.view)
        self.job(1)
        with patch.object(industry.cache, "add", side_effect=ConnectionError), self.assertLogs(
            industry.logger, level="WARNING",
        ):
            self.assertEqual(self.dashboard()["totals"]["jobs"], 1)

    def test_mariadb_stops_slow_union_and_preserves_session_limit(self):
        if connection.vendor != "mysql" or not connection.mysql_is_mariadb:
            self.skipTest("MariaDB statement timeouts")
        self.user1.user_permissions.add(self.view)
        self.job(1)

        def slow_union(*args):
            with connection.cursor() as cursor:
                cursor.execute("(SELECT SLEEP(1)) UNION ALL (SELECT 0)")
            self.fail("Slow query ran to completion")

        with connection.cursor() as cursor:
            cursor.execute("SELECT @@SESSION.max_statement_time")
            original = cursor.fetchone()[0]
            try:
                for configured, limit in ((0, 0.05), (0.05, 10)):
                    cursor.execute("SET SESSION max_statement_time = %s", [configured])
                    with patch.object(industry, "MARIADB_READ_SECONDS", limit), patch.object(
                        industry, "_summarize", side_effect=slow_union,
                    ) as called, self.assertLogs(industry.logger, level="WARNING"):
                        response = self.client.get(API)
                        self.assertEqual(response.status_code, 503)
                        called.assert_called_once()
                    cursor.execute("SELECT @@SESSION.max_statement_time")
                    self.assertAlmostEqual(cursor.fetchone()[0], configured)
            finally:
                cursor.execute("SET SESSION max_statement_time = %s", [original])
        self.assertEqual(self.dashboard()["totals"]["jobs"], 1)
