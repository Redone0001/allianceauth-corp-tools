# Standard Library
from collections import defaultdict
from datetime import timedelta
from datetime import timezone as dt_timezone

# Third Party
from eve_sde.models import ItemType, SolarSystem

# Django
from django.contrib.auth.decorators import login_required, permission_required
from django.core.paginator import Paginator
from django.db.models import OuterRef, Subquery
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .access_log import log_audit_page
from .forms import TrackingSearchForm
from .models.tracking import (
    TRACKING_MAX_GAP,
    VIEW_CHARACTER_TRACKING,
    CharacterTrackingObservation,
    tracking_roster,
)


def observation_details(observations):
    system_ids = {row.system_id for row in observations if row.system_id is not None}
    ship_ids = {row.ship_type_id for row in observations if row.ship_type_id is not None}
    systems = SolarSystem.objects.only("name").in_bulk(system_ids)
    ships = ItemType.objects.only("name").in_bulk(ship_ids)
    return [
        {
            "observation": row,
            "system": systems[row.system_id].name if row.system_id in systems else row.system_id,
            "ship": ships[row.ship_type_id].name if row.ship_type_id in ships else row.ship_type_id,
        }
        for row in observations
    ]


def tracking_overview():
    latest = CharacterTrackingObservation.objects.filter(ownership_id=OuterRef("pk")).order_by(
        "-last_seen", "-pk",
    )
    roster = list(tracking_roster().select_related("character", "tracking_initial_location").annotate(
        latest_id=Subquery(latest.values("pk")[:1]),
        last_sighting_id=Subquery(latest.filter(system_id__isnull=False).values("pk")[:1]),
    ).order_by("character__character_name"))
    latest_by_id = CharacterTrackingObservation.objects.in_bulk(
        {pk for pilot in roster for pk in (pilot.latest_id, pilot.last_sighting_id) if pk is not None},
    )
    cutoff = timezone.now() - TRACKING_MAX_GAP
    online = []
    unavailable = {}
    last_known = []
    for pilot in roster:
        observation = latest_by_id.get(pilot.latest_id)
        if observation and observation.last_seen >= cutoff and observation.system_id is not None:
            observation.ownership = pilot
            online.append(observation)
        else:
            unavailable[pilot.pk] = {
                "name": pilot.character.character_name,
                "checked_at": observation.last_seen if observation else None,
                "offline": bool(observation and observation.last_seen >= cutoff),
            }
            last_sighting = latest_by_id.get(pilot.last_sighting_id)
            if last_sighting:
                last_known.append(last_sighting)
                unavailable[pilot.pk]["location_at"] = last_sighting.last_seen
            elif initial := getattr(pilot, "tracking_initial_location", None):
                last_known.append(initial)
                unavailable[pilot.pk]["location_at"] = initial.captured_at

    for row in observation_details(last_known):
        unavailable[row["observation"].ownership_id]["location"] = row

    groups = defaultdict(list)
    for row in observation_details(online):
        groups[(row["observation"].system_id, row["system"])].append(row)
    return {
        "pilot_count": len(roster),
        "online_count": len(online),
        "systems": sorted(groups.items(), key=lambda group: (-len(group[1]), str(group[0][1]))),
        "unavailable": list(unavailable.values()),
    }


@login_required
@permission_required(VIEW_CHARACTER_TRACKING, raise_exception=True)
@require_safe
@never_cache
@log_audit_page
def character_tracking(request):
    context = tracking_overview()
    if request.GET.get("fragment") == "overview":
        return render(request, "corptools/tracking_overview.html", context)

    query = request.GET.copy()
    if query.get("recent") == "hour":
        now = timezone.now().astimezone(dt_timezone.utc)
        query["start"] = (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S")
        query["end"] = now.strftime("%Y-%m-%dT%H:%M:%S")
        query.pop("recent")
    form = TrackingSearchForm(query or None)
    context["form"] = form
    if form.is_valid():
        start = form.cleaned_data["start"]
        end = form.cleaned_data["end"] or start
        observations = CharacterTrackingObservation.objects.filter(
            system_id__isnull=False, first_seen__lte=end, last_seen__gte=start,
        )
        system_id = form.cleaned_data["system"]
        if system_id is not None:
            observations = observations.filter(system_id=system_id)

        context["matching_pilots"] = observations.values("ownership_id").distinct().count()
        observations = observations.select_related("ownership__character").order_by("-last_seen", "-pk")
        page = Paginator(observations, 50).get_page(request.GET.get("page"))
        context["page"] = page
        context["results"] = observation_details(list(page))
        query.pop("page", None)
        context["history_query"] = query.urlencode()

    return render(request, "corptools/tracking.html", context)
