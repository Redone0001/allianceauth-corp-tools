# Third Party
from celery import shared_task
from django_celery_beat.models import IntervalSchedule, PeriodicTask

# Django
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

# Alliance Auth
from allianceauth.authentication.models import CharacterOwnership
from allianceauth.services.tasks import QueueOnce

from .. import providers
from ..models.tracking import (
    TRACKING_INTERVAL_SECONDS,
    TRACKING_MAX_GAP,
    CharacterTrackingInitialLocation,
    CharacterTrackingObservation,
    tracking_roster,
)
from ..task_helpers.char_tasks import get_token
from .utils import esi_error_retry

TRACKING_SCOPES = [
    "esi-location.read_online.v1",
    "esi-location.read_location.v1",
    "esi-location.read_ship_type.v1",
]
INITIAL_LOCATION_RETRY_SECONDS = 300


def ensure_tracking_schedule():
    interval, _ = IntervalSchedule.objects.get_or_create(
        every=TRACKING_INTERVAL_SECONDS, period=IntervalSchedule.SECONDS,
    )
    PeriodicTask.objects.get_or_create(
        name="Character Tracking Refresh",
        defaults={"task": refresh_character_tracking.name, "interval": interval},
    )


@shared_task(name="corptools.tasks.refresh_character_tracking")
def refresh_character_tracking():
    for ownership_id in tracking_roster().values_list("pk", flat=True).iterator():
        refresh_tracked_character.apply_async(
            args=[ownership_id], countdown=ownership_id % 15,
            expires=TRACKING_INTERVAL_SECONDS, priority=6,
        )


def _read_location_and_ship(esi, character_id, token):
    location = esi.char_location(character_id, token)
    captured_at = timezone.now().replace(microsecond=0)
    ship = esi.client.Location.GetCharactersCharacterIdShip(
        character_id=character_id, token=token,
    ).result(use_etag=False)
    return captured_at, location.solar_system_id, ship.ship_type_id, ship.ship_name


def _capture_initial_location(esi, ownership, token):
    if CharacterTrackingInitialLocation.objects.filter(ownership=ownership).exists():
        return
    if CharacterTrackingObservation.objects.filter(ownership=ownership, system_id__isnull=False).exists():
        return

    # Space out retries when ESI cannot return an initial location while offline.
    cache_key = f"corptools:tracking-initial-location:{ownership.pk}"
    if not cache.add(cache_key, 1, timeout=INITIAL_LOCATION_RETRY_SECONDS):
        return
    captured_at, system_id, ship_type_id, ship_name = _read_location_and_ship(
        esi, ownership.character.character_id, token,
    )
    if not (system_id and ship_type_id):
        return

    with transaction.atomic():
        if not _lock_tracked_ownership(ownership):
            return
        CharacterTrackingInitialLocation.objects.get_or_create(
            ownership=ownership,
            defaults={
                "captured_at": captured_at, "system_id": system_id,
                "ship_type_id": ship_type_id, "ship_name": ship_name,
            },
        )


def _lock_tracked_ownership(ownership):
    # Serialize writes for this pilot and check eligibility again after the ESI calls.
    pilot = CharacterOwnership.objects.select_for_update().filter(pk=ownership.pk).first()
    return pilot is not None and tracking_roster().filter(pk=ownership.pk, user_id=ownership.user_id).exists()


@shared_task(
    bind=True, base=QueueOnce, name="corptools.tasks.refresh_tracked_character",
    once={"graceful": True, "timeout": 2 * TRACKING_INTERVAL_SECONDS},
)
@esi_error_retry
def refresh_tracked_character(self, ownership_id):
    ownership = tracking_roster().select_related("character").filter(pk=ownership_id).first()
    if ownership is None:
        return

    character_id = ownership.character.character_id
    token = get_token(character_id, TRACKING_SCOPES, user_id=ownership.user_id)
    if not token:
        return

    esi = providers.esi_openapi
    online = esi.client.Location.GetCharactersCharacterIdOnline(
        character_id=character_id, token=token,
    ).result(use_etag=False)
    if online.online:
        observed_at, system_id, ship_type_id, ship_name = _read_location_and_ship(esi, character_id, token)
    else:
        observed_at = timezone.now().replace(microsecond=0)
        system_id, ship_type_id, ship_name = None, None, ""

    with transaction.atomic():
        if not _lock_tracked_ownership(ownership):
            return

        observations = CharacterTrackingObservation.objects.filter(ownership_id=ownership_id)
        latest = observations.order_by("-last_seen", "-pk").first()
        if latest and latest.last_seen >= observed_at:
            return
        state = (system_id, ship_type_id, ship_name)
        if (
            latest
            and state == (latest.system_id, latest.ship_type_id, latest.ship_name)
            and observed_at - latest.last_seen <= TRACKING_MAX_GAP
            and (not online.last_login or online.last_login <= latest.last_seen)
        ):
            latest.last_seen = observed_at
            latest.save(update_fields=["last_seen"])
        else:
            observations.create(
                ownership_id=ownership_id, first_seen=observed_at, last_seen=observed_at,
                system_id=system_id, ship_type_id=ship_type_id, ship_name=ship_name,
            )

    if not online.online:
        _capture_initial_location(esi, ownership, token)
