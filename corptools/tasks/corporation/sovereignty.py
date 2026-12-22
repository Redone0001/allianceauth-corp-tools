# Standard Library
from datetime import timedelta

# Third Party
from eve_sde.models import PlanetResource

# Django
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

# Alliance Auth
from allianceauth.services.hooks import get_extension_logger
from esi.exceptions import (
    ESIBucketLimitException,
    ESIErrorLimitException,
    HTTPClientError,
    HTTPNotModified,
)

# AA Example App
from corptools.models import CorporationAudit
from corptools.models.sovereignty import (
    SovereigntyHub,
    SovereigntyHubReagent,
    SovereigntyHubUpgrade,
)
from corptools.skyhooks import (
    SILO_AUTO_INTERVAL,
    silo_cache_key,
    silo_is_fresh,
    skyhook_cache_key,
)

from ... import providers
from .utils import NoTokens, get_corp_token, update_corp_audit

logger = get_extension_logger(__name__)

_SOV_SCOPES = ['esi-structures.read_corporation.v1']
_SOV_ROLES = ['Station_Manager']


def _refresh_skyhooks(corp_id, audit_id, token):
    """Keep the ownership listing separate from the per-silo stock checks."""
    key = skyhook_cache_key(corp_id, audit_id)
    previous = cache.get(key)
    now = timezone.now()
    if previous and previous["checked"] > now - timedelta(days=1):
        return
    # Bound retries after an outage, including repeated manual updates.
    if not cache.add(f"{key}:attempt", True, timeout=3600):
        return

    try:
        listing = providers.esi_openapi.client.Structures.GetCorporationsStructuresSkyhooksListing(
            corporation_id=corp_id, token=token
        ).result(use_etag=previous is not None, store_cache=False)
        planets = {hook.id: hook.planet_id for hook in listing.skyhooks}
    except HTTPNotModified:
        # A cold cache needs a full response, even if django-esi still has an ETag.
        if previous is None:
            return
        planets = previous["planets"]
    except HTTPClientError as error:
        if error.status_code in (420, 429):
            # Pause the shared corporation structures bucket before polling hubs.
            raise ESIErrorLimitException(reset=60) from error
        raise

    # Keep the last good listing through temporary failures and cache empty
    # listings too. A forced hub refresh still observes the daily limit.
    cache.set(key, {"checked": now, "planets": planets}, timeout=7 * 86400)


def due_skyhook_silos(corp_id):
    """Only enqueue reagent planets with a current listing and no recent check."""
    audit_id = CorporationAudit.objects.values_list("pk", flat=True).get(
        corporation__corporation_id=corp_id)
    listing = cache.get(skyhook_cache_key(corp_id, audit_id))
    if not listing or listing["checked"] <= timezone.now() - SILO_AUTO_INTERVAL:
        return []
    planets = listing["planets"]
    producers = set(PlanetResource.objects.filter(
        planet_id__in=planets.values(), reagent_type__isnull=False,
    ).values_list("planet_id", flat=True))
    keys = {
        silo_cache_key(corp_id, audit_id, hook_id): hook_id
        for hook_id, planet_id in planets.items() if planet_id in producers
    }
    snapshots = cache.get_many(keys)
    return [(audit_id, hook_id) for key, hook_id in keys.items() if not silo_is_fresh(snapshots.get(key))]


def _read_silo(corp_id, skyhook_id, planet_id, reagent_id, previous):
    token = get_corp_token(corp_id, _SOV_SCOPES, _SOV_ROLES)
    if not token:
        raise NoTokens("Skyhook silo")
    try:
        detail = providers.esi_openapi.client.Structures.GetCorporationsStructuresSkyhooksDetail(
            corporation_id=corp_id, skyhook_id=skyhook_id, token=token,
        ).result(use_etag=previous is not None, store_cache=False)
    except HTTPNotModified:
        if previous is None:
            raise
        return previous

    if detail.id != skyhook_id or detail.planet_id != planet_id:
        raise ValueError("Skyhook detail does not match the listed planet")
    stock = next((r for r in detail.reagents or [] if r.type_id == reagent_id), None)
    # Missing reagent data is different from two reported zeroes.
    return {
        "active": detail.is_active,
        "secured": stock.secured_stock if stock else None,
        "unsecured": stock.unsecured_stock if stock else None,
        "last_cycle": stock.last_cycle if stock else None,
    }


def corp_skyhook_silo_update(corp_id, audit_id, skyhook_id, manual=False):
    """Recheck eligibility and freshness after waiting in the worker queue."""
    key = silo_cache_key(corp_id, audit_id, skyhook_id)
    previous = cache.get(key)
    if silo_is_fresh(previous, manual=manual) or cache.get(f"{key}:failed"):
        return
    listing = cache.get(skyhook_cache_key(corp_id, audit_id))
    planet_id = listing and listing["planets"].get(skyhook_id)
    if not planet_id or not CorporationAudit.objects.filter(
        pk=audit_id, corporation__corporation_id=corp_id,
    ).exists():
        return
    reagent_id = PlanetResource.objects.filter(planet_id=planet_id).values_list(
        "reagent_type_id", flat=True).first()
    if not reagent_id or not cache.add(f"{key}:running", True, timeout=300):
        return
    try:
        # A manual check and a queued automatic check can race each other.
        previous = cache.get(key)
        if silo_is_fresh(previous, manual=manual):
            return
        snapshot = _read_silo(corp_id, skyhook_id, planet_id, reagent_id, previous)
        cache.set(key, {**snapshot, "checked": timezone.now()}, timeout=7 * 86400)
    except (ESIBucketLimitException, ESIErrorLimitException):
        raise  # Let the shared Celery retry handler respect ESI's reset time.
    except HTTPClientError as error:
        if error.status_code in (420, 429):
            raise
        cache.set(f"{key}:failed", True, timeout=300)
        logger.warning("CT: Skyhook %s in corp %s returned HTTP %s", skyhook_id, corp_id, error.status_code)
    except Exception:
        cache.set(f"{key}:failed", True, timeout=300)
        logger.exception("CT: Failed to check skyhook %s in corp %s", skyhook_id, corp_id)
    finally:
        cache.delete(f"{key}:running")


@update_corp_audit(update_field="sovereignty_hubs")
def corp_sovereignty_hub_update(corp_id, force_refresh=False):
    """Fetch hub listing, prune stale records, return ESI hub IDs for detail tasks."""
    token = get_corp_token(corp_id, _SOV_SCOPES, _SOV_ROLES)
    if not token:
        raise NoTokens("Sovereignty Hubs")

    _corporation = CorporationAudit.objects.get(
        corporation__corporation_id=corp_id)

    # Share the already verified token, including on days the hub list is
    # unchanged or empty. A skyhook-specific failure must not block hub updates.
    try:
        _refresh_skyhooks(corp_id, _corporation.pk, token)
    except (ESIBucketLimitException, ESIErrorLimitException):
        raise
    except Exception:
        logger.exception("CT: Failed to refresh skyhooks for corp %s", corp_id)

    try:
        hub_listing = providers.esi_openapi.client.Structures.GetCorporationsStructuresSovereigntyHubsListing(
            corporation_id=_corporation.corporation.corporation_id,
            token=token
        ).result(
            force_refresh=force_refresh,
            store_cache=False
        )
    except HTTPNotModified:
        # Listing unchanged — resources/vulnerability windows etc are only in the
        # detail endpoint so we still need to refresh those for known hubs.
        logger.info(
            f"CT: Sovereignty hub listing unchanged for corp {corp_id}, refreshing details for known hubs"
        )
        return list(
            SovereigntyHub.objects.filter(
                corporation=_corporation
            ).values_list('hub_id', flat=True)
        )

    if hub_listing.sovereignty_hubs is None:
        logger.info(f"CT: No sovereignty hubs found for corp {corp_id}")
        SovereigntyHub.objects.filter(corporation=_corporation).delete()
        return []

    hub_ids = [h.id for h in hub_listing.sovereignty_hubs]

    SovereigntyHub.objects.filter(
        corporation=_corporation
    ).exclude(
        hub_id__in=hub_ids
    ).delete()

    return hub_ids


def corp_sovereignty_hub_detail_update(corp_id, hub_id, force_refresh=False):
    """Fetch and store full detail for a single sovereignty hub."""
    token = get_corp_token(corp_id, _SOV_SCOPES, _SOV_ROLES)
    if not token:
        raise NoTokens("Sovereignty Hub Detail")

    _corporation = CorporationAudit.objects.get(
        corporation__corporation_id=corp_id)

    hub_detail = providers.esi_openapi.client.Structures.GetCorporationsStructuresSovereigntyHubsDetail(
        corporation_id=_corporation.corporation.corporation_id,
        sovereignty_hub_id=hub_id,
        token=token
    ).result(
        force_refresh=force_refresh,
        store_cache=False
    )

    defaults = {
        'solar_system_id': hub_detail.solar_system_id,
        'solar_system_name_id': hub_detail.solar_system_id,
        'fuel_access_list_id': getattr(hub_detail, 'fuel_access_list_id', None),
    }

    if hub_detail.resources:
        defaults.update({
            'power_allocated': hub_detail.resources.power.allocated,
            'power_available': hub_detail.resources.power.available,
            'workforce_allocated': hub_detail.resources.workforce.allocated,
            'workforce_available': hub_detail.resources.workforce.available,
        })

    if hub_detail.vulnerability_window:
        defaults.update({
            'vuln_window_start': hub_detail.vulnerability_window.start,
            'vuln_window_end': hub_detail.vulnerability_window.end,
        })

    if hub_detail.reagent_bay:
        defaults['reagent_last_updated'] = hub_detail.reagent_bay.last_updated

    if hub_detail.workforce_transport:
        defaults['workforce_transport'] = hub_detail.workforce_transport.model_dump()

    # Hub + reagents + upgrades in one transaction so readers never see a hub
    # with its reagents/upgrades missing mid-refresh.
    with transaction.atomic():
        hub_ob, _ = SovereigntyHub.objects.update_or_create(
            corporation=_corporation,
            hub_id=hub_detail.id,
            defaults=defaults
        )

        hub_ob.reagents.all().delete()
        if hub_detail.reagent_bay and hub_detail.reagent_bay.reagents:
            SovereigntyHubReagent.objects.bulk_create([
                SovereigntyHubReagent(
                    hub=hub_ob,
                    type_name_id=reagent.type_id,
                    amount=reagent.amount,
                    burning_per_hour=reagent.burning_per_hour,
                )
                for reagent in hub_detail.reagent_bay.reagents
            ])

        hub_ob.upgrades.all().delete()
        if hub_detail.upgrades:
            SovereigntyHubUpgrade.objects.bulk_create([
                SovereigntyHubUpgrade(
                    hub=hub_ob,
                    type_name_id=upgrade.type_id,
                    power_state=upgrade.power_state,
                )
                for upgrade in hub_detail.upgrades
            ])

    return f"CT: Updated sovereignty hub {hub_id} for {_corporation.corporation.corporation_name}"
