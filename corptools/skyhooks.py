"""Skyhook production from cached corporation listings and planet resources."""

# Standard Library
from datetime import timedelta
from math import ceil

# Third Party
from eve_sde.models import Planet, PlanetResource

# Django
from django.core.cache import cache
from django.utils import timezone
from django.utils.translation import gettext as _

from .models import CorporationDashboard

DEFAULT_PROJECTION_DAYS = 30
SILO_MANUAL_INTERVAL = timedelta(hours=1)
SILO_AUTO_INTERVAL = timedelta(days=1)


def skyhook_cache_key(corp_id, audit_id):
    # Removing and re-adding a corporation must not resurrect its old listing.
    return f"ct:skyhooks:{corp_id}:{audit_id}"


def silo_cache_key(corp_id, audit_id, skyhook_id):
    return f"{skyhook_cache_key(corp_id, audit_id)}:silo:{skyhook_id}"


def silo_is_fresh(snapshot, *, manual=False):
    interval = SILO_MANUAL_INTERVAL if manual else SILO_AUTO_INTERVAL
    return snapshot is not None and snapshot["checked"] > timezone.now() - interval


def silo_context(resource, snapshot):
    """Use the same stock and cycle-based forecasts on page load and a single-silo refresh."""
    reported = bool(snapshot and snapshot["last_cycle"] and
                    snapshot["secured"] is not None and snapshot["unsecured"] is not None)
    amount = resource.reagent_amount_per_cycle
    seconds = resource.reagent_cycle_period
    secured = resource.reagent_secured_capacity
    unsecured = resource.reagent_unsecured_capacity
    now = timezone.now()
    bays = []
    for key, label, capacity in (
        ("secured", _("Secured"), secured),
        ("unsecured", _("Unsecured"), unsecured),
    ):
        stock = snapshot[key] if reported else None
        bay = {"label": label, "capacity": capacity, "stock": stock}
        if reported and capacity and capacity > 0:
            if stock >= capacity:
                bay["full"] = True
            elif snapshot["active"] and (amount or 0) > 0 and (seconds or 0) > 0:
                # Each bay gets half the yield. The reported quantities already
                # include last_cycle, so count only subsequent whole cycles.
                cycles = ceil(2 * (capacity - stock) / amount)
                full_at = snapshot["last_cycle"] + timedelta(seconds=cycles * seconds)
                bay.update(full_at=full_at, due=full_at <= now)
        bays.append(bay)
    return {
        "silo": snapshot,
        "silo_capacity": secured + unsecured if secured is not None and unsecured is not None else None,
        "silo_stale": snapshot is not None and not silo_is_fresh(snapshot),
        "reported": reported,
        "bays": bays,
    }


def _production(planet):
    resource = getattr(planet, "resource", None)
    if resource is None:
        return {}

    output = {"power": resource.power, "workforce": resource.workforce}
    if not resource.reagent_type_id:
        return output

    # A missing production rate does not invalidate reported stock.
    output["reagent"] = resource.reagent_type
    amount = resource.reagent_amount_per_cycle
    seconds = resource.reagent_cycle_period
    if amount is None or amount < 0 or seconds is None or seconds <= 0:
        return output

    hourly = amount * 3600 / seconds
    output.update({
        "hourly": hourly,
        "daily": hourly * 24,
        "projected": hourly * 24 * DEFAULT_PROJECTION_DAYS,
    })
    return output


def _visible_skyhooks(user):
    audits = CorporationDashboard.SKYHOOK.corporations_for(user)

    # Scope the cache read itself. Never cache a user's access or the rendered page.
    owners = {
        skyhook_cache_key(corp_id, pk): (corp_id, pk, name)
        for pk, corp_id, name in audits.values_list(
            "pk", "corporation__corporation_id", "corporation__corporation_name"
        )
    }
    listings = cache.get_many(owners)
    # Two corporations can be checked on opposite sides of an ownership
    # change. Only the most recent listing for a planet should contribute.
    hooks = {}
    for key, listing in sorted(listings.items(), key=lambda item: item[1]["checked"]):
        corp_id, audit_id, owner = owners[key]
        for hook_id, planet_id in listing["planets"].items():
            hooks[planet_id] = {
                "id": hook_id, "planet_id": planet_id, "owner": owner,
                "corp_id": corp_id, "audit_id": audit_id, "checked": listing["checked"],
            }
    oldest = min((item["checked"] for item in listings.values()), default=None)
    missing = sorted(owners[key][2] for key in owners.keys() - listings.keys())
    return hooks, oldest, missing


def visible_silo(user, corp_id, skyhook_id):
    """Resolve the same owner and planet as the dashboard, including transfers."""
    hooks, _, _ = _visible_skyhooks(user)
    for hook in hooks.values():
        if hook["corp_id"] != corp_id or hook["id"] != skyhook_id:
            continue
        resource = PlanetResource.objects.filter(
            planet_id=hook["planet_id"], reagent_type__isnull=False,
        ).first()
        if resource:
            return {**hook, "resource": resource}
    return None


def skyhook_dashboard_context(user):
    hooks, oldest, missing = _visible_skyhooks(user)

    # Fetch each reagent type once. Selecting only its name across the reverse
    # resource relation would defer translated names and query per skyhook.
    planets = Planet.objects.select_related(
        "item_type", "solar_system__constellation__region", "resource"
    ).only(
        "name", "item_type__name", "resource", "solar_system__name",
        "solar_system__constellation__name", "solar_system__constellation__region__name",
    ).prefetch_related("resource__reagent_type").in_bulk(hooks)
    rows = []
    reagents = {}
    systems = set()
    silos = {}
    for planet_id, hook in hooks.items():
        planet = planets.get(planet_id)
        if planet and planet.solar_system_id:
            systems.add(planet.solar_system_id)
        production = _production(planet)
        reagent = production.get("reagent")
        if reagent:
            resource_name = reagent.name
        elif production.get("power"):
            resource_name = _("Power")
        elif production.get("workforce"):
            resource_name = _("Workforce")
        else:
            resource_name = _("Unknown")
        row = {
            **hook, "planet": planet, "resource_name": resource_name, **production,
            "unknown": not ("hourly" in production or production.get("power") or production.get("workforce")),
        }
        if reagent:
            silos[silo_cache_key(hook["corp_id"], hook["audit_id"], hook["id"])] = row
        rows.append(row)

    snapshots = cache.get_many(silos)
    for key, row in silos.items():
        row.update(silo_context(row["planet"].resource, snapshots.get(key)))
        reagent = row["reagent"]
        summary = reagents.setdefault(reagent.pk, {
            "type": reagent, "count": 0, "rates": 0, "hourly": 0, "daily": 0, "projected": 0,
            "reported": 0, "stale": 0, "secured": 0, "unsecured": 0,
        })
        summary["count"] += 1
        if "hourly" in row:
            summary["rates"] += 1
            for period in ("hourly", "daily", "projected"):
                summary[period] += row[period]
        if row["reported"]:
            summary["reported"] += 1
            summary["stale"] += row["silo_stale"]
            summary["secured"] += row["silo"]["secured"]
            summary["unsecured"] += row["silo"]["unsecured"]
    return {
        "projection_days": DEFAULT_PROJECTION_DAYS,
        "has_rates": any(reagent["rates"] for reagent in reagents.values()),
        "skyhooks": rows,
        "reagents": [reagents[key] for key in sorted(reagents)],
        "systems": len(systems),
        "power": sum(row.get("power") or 0 for row in rows),
        "workforce": sum(row.get("workforce") or 0 for row in rows),
        "unknown": sum(row["unknown"] for row in rows),
        "oldest": oldest,
        "stale": oldest and oldest < timezone.now() - timedelta(days=2),
        "missing": missing,
    }
