# Standard Library
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

# Third Party
from django_celery_beat.models import PeriodicTask
from eve_sde.models import Constellation, Region, SolarSystem

# Django
from django.contrib.auth.models import Group, Permission
from django.urls import reverse
from django.utils import timezone

# Alliance Auth
from esi.exceptions import HTTPClientError

# AA Example App
from corptools.auth_hooks import CharacterTracking
from corptools.models import (
    CharacterTrackingInitialLocation,
    CharacterTrackingObservation,
    CorptoolsConfiguration,
)
from corptools.tasks.tracking import (
    TRACKING_SCOPES,
    ensure_tracking_schedule,
    refresh_character_tracking,
    refresh_tracked_character,
)

from . import CorptoolsTestCase


class TestCharacterTracking(CorptoolsTestCase):
    def setUp(self):
        super().setUp()
        self.tracked_group = Group.objects.create(name="Tracked Pilots")
        self.user1.groups.add(self.tracked_group)
        self.config = CorptoolsConfiguration.objects.create(character_tracking_group=self.tracked_group)
        self.pilot = self.char1.character_ownership
        self.alt = self.char2.character_ownership
        self.outsider = self.char3.character_ownership
        self.now = timezone.now().replace(microsecond=0)
        self.url = reverse("corptools:character_tracking")
        self.overview_url = f"{self.url}?fragment=overview"

    def grant_tracking_access(self):
        viewers = Group.objects.create(name="Tracking Officers")
        permission = Permission.objects.get_by_natural_key(
            "view_character_tracking", "corptools", "charactertrackingobservation",
        )
        viewers.permissions.add(permission)
        self.user2.groups.add(viewers)
        self.client.force_login(self.user2)

    def record(self, pilot, first_seen, last_seen, system_id=30000142):
        return CharacterTrackingObservation.objects.create(
            ownership=pilot, first_seen=first_seen, last_seen=last_seen, system_id=system_id,
            ship_type_id=587 if system_id else None, ship_name="Patrol" if system_id else "",
        )

    def search(self, start, end=None, system="30000142"):
        params = {"start": start.strftime("%Y-%m-%dT%H:%M:%S"), "system": system}
        if end:
            params["end"] = end.strftime("%Y-%m-%dT%H:%M:%S")
        return self.client.get(self.url, params)

    def test_view_and_menu_require_the_dedicated_permission(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.assertEqual(self.client.get(self.overview_url).status_code, 302)
        self.user1.user_permissions.add(self.view_all_permission, self.global_corp_manager)
        self.client.force_login(self.user1)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(CharacterTracking().render(response.wsgi_request), "")
        self.assertEqual(self.client.head(self.url).status_code, 403)
        self.assertEqual(self.client.get(self.overview_url).status_code, 403)

        self.grant_tracking_access()
        response = self.client.get(self.url)
        self.assertContains(response, "Latest locations")
        self.assertIn(self.url, CharacterTracking().render(response.wsgi_request))
        self.assertIn("no-store", response["Cache-Control"])

    def test_overview_refresh_returns_the_latest_data_without_the_search(self):
        self.grant_tracking_access()
        full_page = self.client.get(self.url)
        self.assertContains(full_page, self.overview_url)
        self.assertContains(full_page, "0 of 2 tracked pilots")

        self.record(self.pilot, self.now, self.now)
        fragment = self.client.get(self.overview_url)
        self.assertContains(fragment, 'id="tracking-overview-content"')
        self.assertContains(fragment, "1 of 2 tracked pilots")
        self.assertContains(fragment, "Patrol")
        self.assertNotContains(fragment, "Search sightings")
        self.assertIn("no-store", fragment["Cache-Control"])

    def test_last_hour_search_uses_the_time_the_link_is_opened(self):
        self.grant_tracking_access()
        with patch("corptools.tracking_views.timezone.now", return_value=self.now):
            response = self.client.get(self.url, {"recent": "hour"})

        form = response.context["form"]
        self.assertEqual(form.cleaned_data["start"], self.now - timedelta(hours=1))
        self.assertEqual(form.cleaned_data["end"], self.now)
        self.assertNotIn("recent=", response.context["history_query"])

    @patch("corptools.tasks.tracking.refresh_tracked_character.apply_async")
    def test_refresh_dispatches_only_active_audited_members_of_the_configured_group(self, dispatch):
        self.user3.groups.add(self.tracked_group)
        self.user3.is_active = False
        self.user3.save(update_fields=["is_active"])
        self.user4.groups.add(self.tracked_group)
        refresh_character_tracking()
        self.assertEqual({call.kwargs["args"][0] for call in dispatch.call_args_list}, {
            self.pilot.pk, self.alt.pk, self.char10.character_ownership.pk,
        })

        dispatch.reset_mock()
        self.config.character_tracking_group = None
        self.config.save()
        refresh_character_tracking()
        dispatch.assert_not_called()

    def test_schedule_is_created_once_and_keeps_admin_settings(self):
        ensure_tracking_schedule()
        task = PeriodicTask.objects.get(task=refresh_character_tracking.name)
        self.assertEqual((task.interval.every, task.interval.period), (60, "seconds"))
        task.enabled = False
        task.save()

        ensure_tracking_schedule()
        task.refresh_from_db()
        self.assertFalse(task.enabled)

    @patch("corptools.tasks.tracking.get_token")
    @patch("corptools.tasks.tracking.providers.esi_openapi")
    @patch("corptools.tasks.tracking.timezone")
    def test_refresh_merges_matching_sightings_and_splits_on_ship_gap_and_offline(self, clock, esi, token):
        api = esi.client.Location
        online = SimpleNamespace(online=True, last_login=self.now - timedelta(hours=1))
        api.GetCharactersCharacterIdOnline.return_value.result.return_value = online
        esi.char_location.return_value = SimpleNamespace(solar_system_id=30000142)
        ship = SimpleNamespace(ship_type_id=587, ship_name="Patrol")
        api.GetCharactersCharacterIdShip.return_value.result.return_value = ship

        def refresh(seconds):
            clock.now.return_value = self.now + timedelta(seconds=seconds)
            refresh_tracked_character.run(self.pilot.pk)

        refresh_tracked_character.run(self.outsider.pk)
        token.assert_not_called()
        refresh(0)
        token.assert_called_once_with(self.char1.character_id, TRACKING_SCOPES, user_id=self.user1.pk)
        refresh(60)
        first = CharacterTrackingObservation.objects.get()
        self.assertEqual(first.first_seen, self.now)
        self.assertEqual(first.last_seen, self.now + timedelta(minutes=1))

        ship.ship_type_id = 588
        refresh(120)
        refresh(240)
        online.online = False
        refresh(300)
        self.assertEqual(esi.char_location.call_count, 4)
        self.assertEqual(list(CharacterTrackingObservation.objects.order_by("first_seen").values_list(
            "ship_type_id", flat=True,
        )), [587, 588, 588, None])

        self.user1.groups.remove(self.tracked_group)
        api.GetCharactersCharacterIdOnline.reset_mock()
        refresh(360)
        api.GetCharactersCharacterIdOnline.assert_not_called()

    @patch("corptools.tasks.tracking.get_token")
    @patch("corptools.tasks.tracking.providers.esi_openapi")
    @patch("corptools.tasks.tracking.timezone")
    @patch("corptools.tasks.tracking.cache")
    def test_offline_pilot_gets_one_initial_location_without_adding_a_sighting(self, cache, clock, esi, token):
        already_checked = self.now - timedelta(minutes=3)
        self.record(self.pilot, already_checked, already_checked, system_id=None)
        api = esi.client.Location
        api.GetCharactersCharacterIdOnline.return_value.result.return_value = SimpleNamespace(online=False, last_login=None)
        esi.char_location.return_value = SimpleNamespace(solar_system_id=30000142)
        api.GetCharactersCharacterIdShip.return_value.result.return_value = SimpleNamespace(
            ship_type_id=587, ship_name="First Ship",
        )

        checked_at = self.now - timedelta(seconds=60)
        clock.now.return_value = checked_at
        refresh_tracked_character.run(self.pilot.pk)
        clock.now.return_value = self.now
        refresh_tracked_character.run(self.pilot.pk)

        initial = CharacterTrackingInitialLocation.objects.get(ownership=self.pilot)
        self.assertEqual((initial.captured_at, initial.system_id, initial.ship_type_id), (checked_at, 30000142, 587))
        self.assertFalse(CharacterTrackingObservation.objects.filter(system_id__isnull=False).exists())
        esi.char_location.assert_called_once()
        api.GetCharactersCharacterIdShip.assert_called_once()

        self.grant_tracking_access()
        response = self.client.get(self.url)
        self.assertContains(response, "0 of 2 tracked pilots")
        self.assertContains(response, "Last known system")
        self.assertContains(response, "First Ship")
        self.assertContains(response, "Offline")
        result = self.search(checked_at, self.now)
        self.assertContains(result, "No sightings match")

    @patch("corptools.tasks.tracking.get_token")
    @patch("corptools.tasks.tracking.providers.esi_openapi")
    @patch("corptools.tasks.tracking.timezone")
    @patch("corptools.tasks.tracking.cache")
    def test_offline_check_is_saved_when_an_initial_location_is_unavailable(self, cache, clock, esi, token):
        api = esi.client.Location
        api.GetCharactersCharacterIdOnline.return_value.result.return_value = SimpleNamespace(online=False, last_login=None)
        esi.char_location.side_effect = HTTPClientError(status_code=404, headers={}, data={})
        cache.add.side_effect = [True, False]

        clock.now.return_value = self.now - timedelta(minutes=1)
        with self.assertRaises(HTTPClientError):
            refresh_tracked_character.run(self.pilot.pk)
        clock.now.return_value = self.now
        refresh_tracked_character.run(self.pilot.pk)

        observation = CharacterTrackingObservation.objects.get(ownership=self.pilot)
        self.assertEqual(observation.last_seen, self.now)
        self.assertIsNone(observation.system_id)
        self.assertFalse(CharacterTrackingInitialLocation.objects.exists())
        esi.char_location.assert_called_once()

    def test_overview_groups_recent_online_pilots_and_shows_last_known_offline_locations(self):
        self.grant_tracking_access()
        recent = self.now - timedelta(seconds=20)
        self.record(self.pilot, recent, recent)
        self.record(self.alt, recent, recent, system_id=None)
        self.record(self.alt, recent - timedelta(minutes=3), recent - timedelta(minutes=3), system_id=30002659)
        CharacterTrackingInitialLocation.objects.create(
            ownership=self.alt, captured_at=recent - timedelta(minutes=5),
            system_id=30000001, ship_type_id=587, ship_name="Earlier Ship",
        )

        response = self.client.get(self.url)
        self.assertContains(response, "1 of 2 tracked pilots")
        self.assertContains(response, self.char1.character_name)
        self.assertContains(response, "Patrol")
        self.assertContains(response, "Offline")
        self.assertEqual(response.context["unavailable"][0]["location"]["system"], 30002659)
        self.assertNotContains(response, "Earlier Ship")

    def test_history_search_matches_point_range_and_all_systems_in_utc(self):
        self.grant_tracking_access()
        start = self.now - timedelta(hours=2)
        region = Region.objects.create(id=10000002, name="The Forge")
        constellation = Constellation.objects.create(id=20000020, name="Kimotoro", region=region)
        SolarSystem.objects.create(
            id=30000142, name="Jita", constellation=constellation, x=0, y=0, z=0, x_2d=0, y_2d=0,
        )
        self.record(self.pilot, start, start + timedelta(minutes=3))
        self.record(self.alt, start + timedelta(minutes=5), start + timedelta(minutes=7))
        self.record(self.pilot, start + timedelta(minutes=5), start + timedelta(minutes=5), system_id=30002659)
        self.record(self.alt, start + timedelta(minutes=4), start + timedelta(minutes=4), system_id=None)

        with timezone.override("Europe/Brussels"):
            point = self.search(start + timedelta(minutes=1), system="jita")
        self.assertEqual(point.context["matching_pilots"], 1)
        self.assertEqual(point.context["results"][0]["observation"].ownership, self.pilot)
        self.assertContains(point, "Historical sightings")

        gap = self.search(start + timedelta(minutes=4))
        self.assertContains(gap, "No sightings match")

        interval = self.search(start, start + timedelta(minutes=7))
        self.assertEqual(interval.context["matching_pilots"], 2)
        self.assertEqual(interval.context["page"].paginator.count, 2)

        all_systems = self.search(start, start + timedelta(minutes=7), system="")
        self.assertEqual(all_systems.context["page"].paginator.count, 3)

        invalid = self.search(start, start - timedelta(minutes=1))
        self.assertContains(invalid, "Enter a time at or after the From time.")
