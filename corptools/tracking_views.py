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
    ).values("pk")[:1]
    roster = list(tracking_roster().select_related("character").annotate(
        latest_id=Subquery(latest),
    ).order_by("character__character_name"))
    latest_by_id = CharacterTrackingObservation.objects.in_bulk(
        {pilot.latest_id for pilot in roster if pilot.latest_id is not None},
    )
    cutoff = timezone.now() - TRACKING_MAX_GAP
    online = []
    unavailable = []
    for pilot in roster:
        observation = latest_by_id.get(pilot.latest_id)
        if observation and observation.last_seen >= cutoff and observation.system_id is not None:
            observation.ownership = pilot
            online.append(observation)
        else:
            unavailable.append({
                "name": pilot.character.character_name,
                "checked_at": observation.last_seen if observation else None,
                "offline": bool(observation and observation.last_seen >= cutoff),
            })

    groups = defaultdict(list)
    for row in observation_details(online):
        groups[(row["observation"].system_id, row["system"])].append(row)
    return {
        "pilot_count": len(roster),
        "online_count": len(online),
        "systems": sorted(groups.items(), key=lambda group: (-len(group[1]), str(group[0][1]))),
        "unavailable": unavailable,
    }


@login_required
@permission_required(VIEW_CHARACTER_TRACKING, raise_exception=True)
@require_safe
@never_cache
@log_audit_page
def character_tracking(request):
    context = tracking_overview()
    now = timezone.now().astimezone(dt_timezone.utc)
    context["last_hour"] = (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S")
    context["now"] = now.strftime("%Y-%m-%dT%H:%M:%S")
    form = TrackingSearchForm(request.GET or None)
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
        query = request.GET.copy()
        query.pop("page", None)
        context["history_query"] = query.urlencode()

    return render(request, "corptools/tracking.html", context)
