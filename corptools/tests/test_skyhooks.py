# Standard Library
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

# Third Party
from eve_sde import models as sde

# Django
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

# Alliance Auth
from esi.exceptions import ESIErrorLimitException, HTTPClientError, HTTPNotModified

# AA Example App
from corptools.models import CorptoolsConfiguration
from corptools.skyhooks import silo_cache_key, skyhook_cache_key, skyhook_dashboard_context
from corptools.tasks.corporation import update_corp_skyhook_silo, update_corp_sovereignty_hubs
from corptools.tasks.corporation.sovereignty import (
    corp_skyhook_silo_update,
    corp_sovereignty_hub_update,
    due_skyhook_silos,
)

from . import CorptoolsTestCase


class SkyhookTestCase(CorptoolsTestCase):
    def setUp(self):
        super().setUp()
        CorptoolsConfiguration.clear_cache()
        self.addCleanup(CorptoolsConfiguration.clear_cache)
        self.corp_id = self.corp1.corporation_id
        self.key = skyhook_cache_key(self.corp_id, self.cp1.pk)
        keys = [skyhook_cache_key(audit.corporation.corporation_id, audit.pk)
                for audit in (self.cp1, self.cp2, self.cp3, self.cp4)]
        keys += [f"{key}:attempt" for key in keys]
        cache.delete_many(keys)
        self.addCleanup(cache.delete_many, keys)

    def listing(self, planets, audit=None, days_ago=0):
        audit = audit or self.cp1
        key = skyhook_cache_key(audit.corporation.corporation_id, audit.pk)
        cache.set(key, {"checked": timezone.now() - timedelta(days=days_ago), "planets": planets})


class TestSkyhookRefresh(SkyhookTestCase):
    def setUp(self):
        super().setUp()
        module = "corptools.tasks.corporation.sovereignty"
        token = patch(f"{module}.get_corp_token")
        self.token = token.start()
        self.addCleanup(token.stop)
        provider = patch(f"{module}.providers")
        self.structures = provider.start().esi_openapi.client.Structures
        self.addCleanup(provider.stop)
        self.hubs = self.structures.GetCorporationsStructuresSovereigntyHubsListing.return_value.result
        self.hubs.return_value = SimpleNamespace(sovereignty_hubs=[])
        self.skyhooks = self.structures.GetCorporationsStructuresSkyhooksListing
        self.result = self.skyhooks.return_value.result
        self.result.return_value = SimpleNamespace(skyhooks=[
            SimpleNamespace(id=1001, planet_id=11), SimpleNamespace(id=1002, planet_id=12),
        ])

    def test_one_listing_with_hub_token_no_inline_details_even_on_forced_refresh(self):
        self.hubs.side_effect = HTTPNotModified(304, {})
        self.assertEqual(corp_sovereignty_hub_update(self.corp_id), [])
        self.token.assert_called_once_with(self.corp_id, ["esi-structures.read_corporation.v1"], ["Station_Manager"])
        self.assertEqual(cache.get(self.key)["planets"], {1001: 11, 1002: 12})
        corp_sovereignty_hub_update(self.corp_id, force_refresh=True)
        self.skyhooks.assert_called_once_with(corporation_id=self.corp_id, token=self.token.return_value)
        self.result.assert_called_once_with(use_etag=False, store_cache=False)
        self.structures.GetCorporationsStructuresSkyhooksDetail.assert_not_called()

    def test_empty_listing_replaces_old_data_and_is_cached(self):
        self.listing({1001: 11}, days_ago=2)
        self.result.return_value = SimpleNamespace(skyhooks=[])
        corp_sovereignty_hub_update(self.corp_id)
        corp_sovereignty_hub_update(self.corp_id)
        self.assertEqual(cache.get(self.key)["planets"], {})
        self.result.assert_called_once_with(use_etag=True, store_cache=False)

    def test_304_extends_the_last_good_listing(self):
        self.listing({1001: 11}, days_ago=3)
        self.result.side_effect = HTTPNotModified(304, {})
        corp_sovereignty_hub_update(self.corp_id)
        corp_sovereignty_hub_update(self.corp_id)
        self.result.assert_called_once()
        self.assertEqual(cache.get(self.key)["planets"], {1001: 11})
        self.assertGreater(cache.get(self.key)["checked"], timezone.now() - timedelta(minutes=1))

    def test_failure_retains_the_original_snapshot_and_hub_updates(self):
        self.listing({1001: 11}, days_ago=3)
        previous = cache.get(self.key)
        self.result.side_effect = RuntimeError("listing failed")
        self.hubs.return_value = SimpleNamespace(sovereignty_hubs=[SimpleNamespace(id=8)])
        self.assertEqual(corp_sovereignty_hub_update(self.corp_id), [8])
        self.assertEqual(corp_sovereignty_hub_update(self.corp_id, force_refresh=True), [8])
        self.result.assert_called_once()
        self.assertEqual(cache.get(self.key), previous)

    def test_structure_rate_limit_pauses_hub_requests(self):
        self.result.side_effect = HTTPClientError(429, {}, None)
        with self.assertRaises(ESIErrorLimitException):
            corp_sovereignty_hub_update(self.corp_id)
        self.hubs.assert_not_called()

    def test_no_sov_token_no_requests(self):
        self.token.return_value = None
        corp_sovereignty_hub_update(self.corp_id)
        self.skyhooks.assert_not_called()
        self.assertIsNone(cache.get(self.key))


class SkyhookPlanetTestCase(SkyhookTestCase):
    def setUp(self):
        super().setUp()
        self.url = reverse("corptools:skyhook_dashboard")
        self.client.force_login(self.user1)
        region = sde.Region.objects.create(id=1, name="Delve")
        constellation = sde.Constellation.objects.create(id=2, name="O-EIMK", region=region)
        self.system = sde.SolarSystem.objects.create(
            id=3, name="1DQ1-A", security_status=-0.3, constellation=constellation)
        self.gas = sde.ItemType.objects.create(id=81143, name="Magmatic Gas", published=True)
        self.ice = sde.ItemType.objects.create(id=81144, name="Superionic Ice", published=True)

    def planet(self, pk, **resources):
        planet = sde.Planet.objects.create(id=pk, name=f"Planet {pk}", solar_system=self.system)
        if resources:
            sde.PlanetResource.objects.create(planet=planet, **resources)


class TestSkyhookDashboard(SkyhookPlanetTestCase):
    def test_manager_sees_local_estimates_by_type_and_no_other_corporations(self):
        self.user1.user_permissions.add(self.own_corp_manager)
        self.planet(11, reagent_type=self.gas, reagent_amount_per_cycle=100, reagent_cycle_period=3600,
                    reagent_secured_capacity=146000, reagent_unsecured_capacity=146000)
        self.planet(12, reagent_type=self.gas, reagent_amount_per_cycle=20, reagent_cycle_period=1800)
        self.planet(13, reagent_type=self.ice, reagent_amount_per_cycle=15, reagent_cycle_period=7200)
        self.planet(14, power=340)
        self.planet(15, workforce=5000)
        self.planet(16, power=999)
        self.listing({1000 + i: i for i in range(11, 16)})
        self.listing({1016: 16}, audit=self.cp2)

        with patch("corptools.providers.esi_openapi") as esi:
            with CaptureQueriesContext(connection) as queries:
                response = self.client.get(self.url)
            self.assertFalse(esi.mock_calls)
        # Include the render so accessing translated names can't query per row.
        self.assertLessEqual(sum("eve_sde_" in query["sql"] for query in queries), 2)
        self.assertContains(response, "Magmatic Gas")
        self.assertContains(response, "Superionic Ice")
        self.assertContains(response, "146,000")
        self.assertContains(response, "Delve")
        self.assertNotContains(response, "Planet 16")
        self.assertNotContains(response, self.corp2.corporation_name)
        context = response.context
        self.assertEqual(context["systems"], 1)
        self.assertEqual(context["power"], 340)
        self.assertEqual(context["workforce"], 5000)
        self.assertEqual(context["unknown"], 0)
        self.assertEqual(context["reagents"], [
            {"type": self.gas, "count": 2, "rates": 2, "hourly": 140, "daily": 3360, "projected": 100800,
             "reported": 0, "stale": 0, "secured": 0, "unsecured": 0},
            {"type": self.ice, "count": 1, "rates": 1, "hourly": 7.5, "daily": 180, "projected": 5400,
             "reported": 0, "stale": 0, "secured": 0, "unsecured": 0},
        ])
        self.assertContains(response, "data-stock-secured>—", count=2)
        self.assertContains(response, "data-stock-unsecured>—", count=2)

    def test_default_projection_is_gross_output_even_when_it_exceeds_silo_limits(self):
        self.user1.user_permissions.add(self.own_corp_manager)
        self.planet(11, reagent_type=self.gas, reagent_amount_per_cycle=100, reagent_cycle_period=3600,
                    reagent_secured_capacity=20000, reagent_unsecured_capacity=10000)
        self.listing({1001: 11})
        response = self.client.get(self.url)
        self.assertEqual(response.context["projection_days"], 30)
        self.assertContains(response, 'id="skyhook-duration"')
        self.assertContains(response, 'value="30"')
        self.assertContains(response, 'data-duration-label>30 days', count=2)
        self.assertContains(response, 'data-projected>72,000')
        self.assertContains(response, '>72,000</td>')
        self.assertContains(response, "Silo stock / capacity")
        self.assertContains(response, 'data-order="30000"')
        self.assertContains(response, "/ 20,000")
        self.assertContains(response, "/ 10,000")
        self.assertContains(response, "Not checked")

    def test_silo_sort_uses_combined_capacity_independent_of_stock(self):
        self.user1.user_permissions.add(self.own_corp_manager)
        self.planet(11, reagent_type=self.gas, reagent_amount_per_cycle=100, reagent_cycle_period=3600,
                    reagent_secured_capacity=1000000, reagent_unsecured_capacity=234567)
        self.planet(12, reagent_type=self.ice, reagent_amount_per_cycle=300, reagent_cycle_period=3600,
                    reagent_secured_capacity=10000)
        self.planet(13, power=340)
        self.listing({1001: 11, 1002: 12, 1003: 13})
        response = self.client.get(self.url)
        self.assertContains(response, 'class="px-2" data-order="1234567"', count=1)
        self.assertContains(response, 'class="px-2" data-order=""', count=2)

    def test_missing_planets_and_invalid_cycles_are_visible_but_excluded(self):
        self.user1.user_permissions.add(self.own_corp_manager)
        self.planet(11)
        self.planet(12, reagent_type=self.gas, reagent_amount_per_cycle=50, reagent_cycle_period=0)
        self.listing({1001: 11, 1002: 12, 1003: 9999}, days_ago=3)
        response = self.client.get(self.url)
        self.assertContains(response, "incomplete resource data")
        self.assertContains(response, "over two days old")
        self.assertContains(response, "#1003")
        self.assertNotContains(response, 'id="skyhook-duration"')
        self.assertEqual(response.context["unknown"], 3)
        self.assertEqual(response.context["reagents"][0]["rates"], 0)
        self.assertContains(response, "data-projected>—")

    def test_holding_structures_only_sees_configured_corporations(self):
        self.user1.user_permissions.add(Permission.objects.get_by_natural_key(
            "holding_corp_structures", "corptools", "corptoolsconfiguration"))
        config = CorptoolsConfiguration.get_solo()
        config.holding_corps.add(self.corp2)
        self.listing({1001: 11})
        self.listing({1002: 12}, audit=self.cp2)
        response = self.client.get(self.url)
        self.assertContains(response, "#1002")
        self.assertNotContains(response, "#1001")

    def test_transfer_between_visible_corps_counts_the_planet_once(self):
        self.user1.user_permissions.add(self.global_corp_manager)
        self.planet(11, workforce=4500)
        self.listing({1001: 11}, days_ago=1)
        self.listing({1001: 11}, audit=self.cp2)
        context = skyhook_dashboard_context(self.user1)
        self.assertEqual(context["workforce"], 4500)
        self.assertEqual(context["skyhooks"][0]["owner"], self.corp2.corporation_name)

    def test_empty_and_unchecked_listings_are_distinct(self):
        self.user1.user_permissions.add(self.own_corp_manager)
        self.assertContains(self.client.get(self.url), "Sov Structures")
        self.listing({})
        response = self.client.get(self.url)
        self.assertContains(response, "No skyhooks were reported")
        self.assertNotContains(response, "Sov Structures")

    def test_no_access_returns_403(self):
        self.assertEqual(self.client.get(self.url).status_code, 403)


class TestSkyhookSilos(SkyhookPlanetTestCase):
    def setUp(self):
        super().setUp()
        self.user1.user_permissions.add(self.own_corp_manager)
        self.planet(11, reagent_type=self.gas, reagent_amount_per_cycle=100, reagent_cycle_period=3600,
                    reagent_secured_capacity=146000, reagent_unsecured_capacity=146000)
        self.planet(12, power=340)
        self.planet(13, workforce=5000)
        self.planet(14, reagent_type=self.ice, reagent_amount_per_cycle=10, reagent_cycle_period=3600)
        self.listing({1001: 11, 1002: 12, 1003: 13, 1004: 14, 1005: 9999})
        self.args = (self.corp_id, self.cp1.pk, 1001)
        self.stock_key = silo_cache_key(*self.args)
        keys = [f"{silo_cache_key(self.corp_id, self.cp1.pk, id_)}{suffix}"
                for id_ in (1001, 1004, 1006) for suffix in ("", ":pending", ":running", ":failed")]
        cache.delete_many(keys)
        self.addCleanup(cache.delete_many, keys)
        self.silo_url = reverse("corptools:skyhook_silo", args=[self.corp_id, 1001])
        self.last_cycle = timezone.now() - timedelta(hours=2)
        module = "corptools.tasks.corporation.sovereignty"
        token = patch(f"{module}.get_corp_token")
        self.token = token.start()
        self.addCleanup(token.stop)
        provider = patch(f"{module}.providers")
        self.structures = provider.start().esi_openapi.client.Structures
        self.addCleanup(provider.stop)
        self.detail = self.structures.GetCorporationsStructuresSkyhooksDetail
        self.result = self.detail.return_value.result
        self.result.return_value = SimpleNamespace(
            id=1001, planet_id=11, is_active=True,
            reagents=[SimpleNamespace(type_id=self.gas.pk, secured_stock=1234,
                                      unsecured_stock=0, last_cycle=self.last_cycle)])

    def save_snapshot(self, hours_ago=0):
        cache.set(self.stock_key, {
            "checked": timezone.now() - timedelta(hours=hours_ago),
            "active": True, "secured": 4567, "unsecured": 89, "last_cycle": self.last_cycle,
        })

    def test_stock_totals_are_per_reagent_with_coverage_and_no_new_requests(self):
        self.planet(16, reagent_type=self.gas, reagent_amount_per_cycle=100, reagent_cycle_period=3600)
        self.planet(17, reagent_type=self.gas, reagent_amount_per_cycle=100, reagent_cycle_period=3600)
        self.listing({1001: 11, 1004: 14, 1006: 16, 1007: 17})
        self.save_snapshot(hours_ago=26)
        for hook_id, secured, unsecured in [(1004, 0, 130), (1006, 2000, 87)]:
            cache.set(silo_cache_key(self.corp_id, self.cp1.pk, hook_id), {
                "checked": timezone.now(), "last_cycle": self.last_cycle,
                "active": True, "secured": secured, "unsecured": unsecured,
            })
        with patch.object(update_corp_skyhook_silo, "apply_async") as queue:
            response = self.client.get(self.url)
            queue.assert_not_called()
        self.detail.assert_not_called()
        gas, ice = response.context["reagents"]
        self.assertEqual((gas["secured"], gas["unsecured"], gas["reported"], gas["stale"]), (6567, 176, 2, 1))
        self.assertEqual((ice["secured"], ice["unsecured"], ice["reported"], ice["stale"]), (0, 130, 1, 0))
        self.assertContains(response, "data-coverage>2 / 3")
        self.assertContains(response, "data-stock-secured>6,567")
        self.assertContains(response, "data-stock-secured>0")
        self.assertContains(response, "data-stock-unsecured>176")
        self.assertContains(response, "data-stock-unsecured>130")

    def test_each_bay_uses_half_yield_and_whole_cycles_from_last_cycle(self):
        sde.PlanetResource.objects.filter(planet_id=11).update(
            reagent_amount_per_cycle=15, reagent_cycle_period=1800,
            reagent_secured_capacity=100, reagent_unsecured_capacity=150)
        cache.set(self.stock_key, {
            "checked": timezone.now(), "last_cycle": self.last_cycle,
            "active": True, "secured": 85, "unsecured": 112,
        })
        # 15 units remaining takes 2 cycles. 38 units takes 6, rounded up.
        dashboard = self.client.get(self.url)
        fragment = self.client.get(self.silo_url)
        hook = next(h for h in dashboard.context["skyhooks"] if h["id"] == 1001)
        self.assertEqual(hook["bays"], fragment.context["hook"]["bays"])
        secured, unsecured = hook["bays"]
        self.assertEqual(secured["full_at"], self.last_cycle + timedelta(hours=1))
        self.assertEqual(unsecured["full_at"], self.last_cycle + timedelta(hours=3))
        self.assertTrue(secured["due"])
        self.assertFalse(unsecured["due"])
        self.assertContains(fragment, "Est. full since")
        self.assertContains(fragment, "<time ", count=2)
        self.assertContains(fragment, 'data-secured="85" data-unsecured="112"')

    def test_full_and_inactive_bays_keep_actual_stock_without_future_times(self):
        cache.set(self.stock_key, {
            "checked": timezone.now(), "last_cycle": self.last_cycle,
            "active": False, "secured": 146000, "unsecured": 12,
        })
        response = self.client.get(self.url)
        self.assertContains(response, "Full at last cycle", count=1)
        self.assertContains(response, "Inactive")
        self.assertNotContains(response, "<time ")
        self.assertContains(response, "data-stock-secured>146,000")

    def test_unavailable_rate_or_capacity_never_fabricates_a_fill_date(self):
        self.save_snapshot()
        for changes in ({"reagent_amount_per_cycle": 0}, {"reagent_amount_per_cycle": 100,
                                                          "reagent_cycle_period": 0},
                        {"reagent_cycle_period": 3600, "reagent_secured_capacity": None,
                         "reagent_unsecured_capacity": 0}):
            with self.subTest(changes=changes):
                sde.PlanetResource.objects.filter(planet_id=11).update(**changes)
                response = self.client.get(self.url)
                self.assertNotContains(response, "<time ")
                self.assertContains(response, "data-stock-secured>4,567")

    def test_on_demand_reuses_cache_and_never_queues_on_read(self):
        with patch.object(update_corp_skyhook_silo, "apply_async") as queue:
            response = self.client.get(self.url)
            self.assertContains(response, "data-silo-url=", count=2)
            self.assertContains(self.client.get(self.silo_url), "Not checked")
            queue.assert_not_called()
            for method in (self.client.post, self.client.post, self.client.get):
                self.assertEqual(method(self.silo_url).status_code, 202)
            queue.assert_called_once_with(args=[*self.args, True], priority=4)
            self.token.assert_not_called()
            with patch("corptools.tasks.utils.rate_limiter.check_bucket"):
                update_corp_skyhook_silo.run(*self.args, True)
            self.assertIsNone(cache.get(f"{self.stock_key}:pending"))
            self.assertContains(self.client.get(self.silo_url), "<strong>0</strong>")
            self.assertContains(self.client.post(self.silo_url), "Cached")
            self.assertContains(self.client.get(self.url), "1,234")
            self.assertEqual(queue.call_count, 1)
        self.detail.assert_called_once_with(
            corporation_id=self.corp_id, skyhook_id=1001, token=self.token.return_value)
        self.result.assert_called_once_with(use_etag=False, store_cache=False)
        self.assertEqual(cache.get(self.stock_key)["last_cycle"], self.last_cycle)

    def test_csrf_required_for_queueing(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user1)
        with patch.object(update_corp_skyhook_silo, "apply_async") as queue:
            self.assertEqual(client.post(self.silo_url).status_code, 403)
            queue.assert_not_called()
            token = str(client.get(self.url).context["csrf_token"])
            self.assertEqual(client.post(self.silo_url, HTTP_X_CSRFTOKEN=token).status_code, 202)
            queue.assert_called_once()

    def test_manual_check_after_an_hour_shares_next_daily_refresh(self):
        self.save_snapshot(hours_ago=2)
        with patch.object(update_corp_skyhook_silo, "apply_async") as queue:
            self.assertEqual(self.client.post(self.silo_url).status_code, 202)
            queue.assert_called_once()
        corp_skyhook_silo_update(*self.args, manual=True)
        self.assertNotIn((self.cp1.pk, 1001), due_skyhook_silos(self.corp_id))
        self.assertContains(self.client.get(self.silo_url), "1,234")
        self.detail.assert_called_once()

    def test_queue_outage_releases_pending_marker_and_preserves_cached_reading(self):
        self.save_snapshot(hours_ago=2)
        with patch.object(update_corp_skyhook_silo, "apply_async", side_effect=RuntimeError("queue unavailable")):
            self.assertEqual(self.client.post(self.silo_url).status_code, 503)
        self.assertIsNone(cache.get(f"{self.stock_key}:pending"))
        self.assertContains(self.client.get(self.silo_url), "4,567")
        self.detail.assert_not_called()

    def test_scoped_to_authorized_reagent_skyhooks_even_on_cache_hits(self):
        other = self.corp2.corporation_id
        self.listing({1011: 11}, audit=self.cp2)
        self.save_snapshot()
        with patch.object(update_corp_skyhook_silo, "apply_async") as queue:
            for args in [(self.corp_id, i) for i in (1002, 1003, 1005, 9999)] + [(other, 1011)]:
                url = reverse("corptools:skyhook_silo", args=args)
                self.assertEqual(self.client.post(url).status_code, 404)
                self.assertEqual(self.client.get(url).status_code, 404)
            self.user1.user_permissions.remove(self.own_corp_manager)
            self.assertEqual(self.client.post(self.silo_url).status_code, 403)
            self.assertEqual(self.client.get(self.silo_url).status_code, 403)
            queue.assert_not_called()

    def test_holding_access_and_ownership_changes_use_separate_snapshots(self):
        self.save_snapshot()
        self.user1.user_permissions.add(Permission.objects.get_by_natural_key(
            "holding_corp_structures", "corptools", "corptoolsconfiguration"))
        CorptoolsConfiguration.get_solo().holding_corps.add(self.corp2)
        self.listing({1001: 11}, audit=self.cp2)
        other_url = reverse("corptools:skyhook_silo", args=[self.corp2.corporation_id, 1001])
        with patch.object(update_corp_skyhook_silo, "apply_async") as queue:
            self.assertEqual(self.client.get(self.silo_url).status_code, 404)
            self.assertNotContains(self.client.get(other_url), "4,567")
            self.assertEqual(self.client.post(other_url).status_code, 202)
            queue.assert_called_once_with(args=[self.corp2.corporation_id, self.cp2.pk, 1001, True], priority=4)

    def test_hourly_audit_queues_only_due_producers_even_with_unchanged_hubs(self):
        self.structures.GetCorporationsStructuresSovereigntyHubsListing.return_value.result.side_effect = (
            HTTPNotModified(304, {}))
        with patch.object(update_corp_skyhook_silo, "apply_async") as queue:
            update_corp_sovereignty_hubs.run(self.corp_id)
            self.assertEqual(queue.call_count, 2)
            queue.assert_any_call(args=[*self.args, False], priority=8, countdown=0)
            queue.assert_any_call(args=[self.corp_id, self.cp1.pk, 1004, False], priority=8, countdown=15)
            self.save_snapshot(hours_ago=23)
            queue.reset_mock()
            update_corp_sovereignty_hubs.run(self.corp_id, force_refresh=True)
            queue.assert_called_once_with(args=[self.corp_id, self.cp1.pk, 1004, False], priority=8, countdown=0)
        self.detail.assert_not_called()
        self.save_snapshot(hours_ago=25)
        self.assertIn((self.cp1.pk, 1001), due_skyhook_silos(self.corp_id))
        self.listing({1001: 11}, days_ago=2)
        self.assertEqual(due_skyhook_silos(self.corp_id), [])

    def test_worker_rechecks_listing_type_lock_and_cache_before_calling_esi(self):
        corp_skyhook_silo_update(self.corp_id, self.cp1.pk, 1002)
        corp_skyhook_silo_update(self.corp_id, self.cp1.pk, 9999)
        cache.set(f"{self.stock_key}:running", True)
        corp_skyhook_silo_update(*self.args, manual=True)
        cache.delete(f"{self.stock_key}:running")
        self.save_snapshot(hours_ago=2)
        corp_skyhook_silo_update(*self.args)
        self.token.assert_not_called()
        corp_skyhook_silo_update(*self.args, manual=True)
        corp_skyhook_silo_update(*self.args, manual=True)
        corp_skyhook_silo_update(*self.args)
        self.result.assert_called_once_with(use_etag=True, store_cache=False)
        self.assertEqual(cache.get(self.stock_key)["secured"], 1234)

    def test_not_modified_keeps_cycle_and_renews_check(self):
        self.save_snapshot(hours_ago=26)
        self.result.side_effect = HTTPNotModified(304, {})
        corp_skyhook_silo_update(*self.args)
        snapshot = cache.get(self.stock_key)
        self.assertEqual(snapshot["secured"], 4567)
        self.assertEqual(snapshot["last_cycle"], self.last_cycle)
        self.assertGreater(snapshot["checked"], timezone.now() - timedelta(minutes=1))

    def test_token_loss_after_queueing_does_not_replace_stock(self):
        self.save_snapshot(hours_ago=25)
        self.token.return_value = None
        corp_skyhook_silo_update(*self.args)
        self.detail.assert_not_called()
        self.assertEqual(cache.get(self.stock_key)["secured"], 4567)
        self.assertContains(self.client.get(self.silo_url), "Check failed")

    def test_absent_reagent_is_unknown_and_cached(self):
        self.result.return_value.reagents = None
        self.result.return_value.is_active = False
        corp_skyhook_silo_update(*self.args)
        self.assertIsNone(cache.get(self.stock_key)["secured"])
        response = self.client.get(self.silo_url)
        self.assertContains(response, "No stock reported")
        self.assertContains(response, "Inactive")
        self.assertNotContains(response, "<strong>0</strong>")
        corp_skyhook_silo_update(*self.args, manual=True)
        self.assertEqual(self.detail.call_count, 1)

    def test_failure_retains_last_good_stock_and_throttles_retries(self):
        self.save_snapshot(hours_ago=26)
        previous = cache.get(self.stock_key)
        self.result.side_effect = HTTPClientError(404, {}, None)
        corp_skyhook_silo_update(*self.args)
        self.assertEqual(cache.get(self.stock_key), previous)
        with patch.object(update_corp_skyhook_silo, "apply_async") as queue:
            response = self.client.post(self.silo_url)
            self.assertContains(response, "Check failed")
            self.assertContains(response, "Stale")
            self.assertContains(response, "4,567")
            queue.assert_not_called()

    def test_rate_limit_propagates_to_shared_retry_handler(self):
        self.result.side_effect = ESIErrorLimitException(reset=90)
        with self.assertRaises(ESIErrorLimitException):
            corp_skyhook_silo_update(*self.args)
        self.assertIsNone(cache.get(f"{self.stock_key}:running"))
        self.assertIsNone(cache.get(f"{self.stock_key}:failed"))
