"""Global industry activity, read entirely from the two audit job tables."""

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone as dt_timezone
from heapq import heappush, heappushpop
from itertools import groupby
from operator import itemgetter
from typing import Optional

from eve_sde.models import ItemType, NPCStation
from ninja import Field, NinjaAPI, Query, Schema

from django.db.models import F, Q, Value
from django.utils import timezone
from django.utils.translation import gettext as _

from allianceauth.eveonline.models import EveCharacter

from corptools import models
from corptools.api import schema
from corptools.api.helpers import can_view_industry, has_corp_manager_permission

PAGE_SIZE = 25
OPEN = ("active", "ready", "paused")
JOB_FIELDS = (
    "pk", "job_id", "activity_id", "product_type_id", "blueprint_type_id",
    "facility_id", "installer_id", "status", "runs", "successful_runs",
    "start_date", "end_date", "completed_date",
)


class IndustryFilters(Schema):
    days: int = Field(30, ge=0, le=365)  # 0 selects all stored history
    page: int = Field(1, ge=1)
    activity_id: Optional[int] = None
    product_type_id: Optional[int] = None
    blueprint_type_id: Optional[int] = None
    facility_id: Optional[int] = None
    system_id: Optional[int] = None
    corporation_id: Optional[int] = None
    installer_id: Optional[int] = None
    state: Optional[str] = Field(None, max_length=32)
    source: Optional[str] = Field(None, max_length=16)


def _checks(audits, key):
    """Include checks of visible audits with no jobs in the coverage figures."""
    checks = {}
    visible = 0
    for audit in audits.only("update_timestamps").iterator():
        visible += 1
        try:
            checked = audit.get_update_time(key)
        except (ValueError, TypeError):
            continue
        if checked and timezone.is_aware(checked):
            checks[audit.pk] = checked
    return checks, {
        "visible": visible, "checked": len(checks),
        "oldest": min(checks.values(), default=None),
        "latest": max(checks.values(), default=None),
    }


def _visible_rows(user, since, now):
    """Constrain both sides before looking for overlapping EVE job IDs."""
    personal = models.CharacterIndustryJob.objects.none()
    corporate = models.CorporationIndustryJob.objects.none()
    checks = {}
    coverage = {"characters": None, "corporations": None}
    corp_info = {}
    if user.has_perm("corptools.view_characteraudit"):
        characters = models.CharacterAudit.objects.visible_to(user)
        checks["character"], coverage["characters"] = _checks(characters, "indy")
        personal = models.CharacterIndustryJob.objects.filter(character__in=characters, start_date__lte=now)
    if has_corp_manager_permission(user):
        corporations = models.CorporationAudit.objects.visible_to(user)
        checks["corporation"], coverage["corporations"] = _checks(corporations, "industry_jobs")
        corp_info = {
            pk: (eve_id, name) for pk, eve_id, name in corporations.values_list(
                "pk", "corporation__corporation_id", "corporation__corporation_name",
            )
        }
        corporate = models.CorporationIndustryJob.objects.filter(corporation__in=corporations, start_date__lte=now)

    # Resolve distinct facility IDs once so even the full history can be
    # summarized without retaining every job to perform the location join.
    facility_ids = personal.values_list("facility_id", flat=True).distinct().union(
        corporate.values_list("facility_id", flat=True).distinct(),
    )
    if since:
        # Select candidate IDs, not individual rows. An old delivered copy
        # can settle a stale active job even outside the reporting period.
        recent = (
            Q(status__in=OPEN) | Q(start_date__gte=since) | Q(completed_date__gte=since)
            | Q(completed_date__isnull=True, end_date__range=(since, now))
        )
        candidates = personal.filter(recent).values("job_id").union(
            corporate.filter(recent).values("job_id"), all=True,
        )
        personal = personal.filter(job_id__in=candidates)
        corporate = corporate.filter(job_id__in=candidates)

    rows = personal.values(*JOB_FIELDS, audit_pk=F("character_id"), source=Value("character")).union(
        corporate.values(*JOB_FIELDS, audit_pk=F("corporation_id"), source=Value("corporation")), all=True,
    ).order_by("job_id")
    return rows, checks, coverage, corp_info, set(facility_ids)


def _merge(copies, checks, corp_info):
    def rank(row):
        # A stale open copy must never reopen a closed job. Prefer recorded
        # results, then the most recently checked audit, with stable tie breaks.
        checked = checks[row["source"]].get(row["audit_pk"])
        return (
            row["status"] in ("delivered", "cancelled", "reverted"),
            row["status"] == "ready",
            row["completed_date"] is not None,
            row["successful_runs"] is not None,
            checked or datetime.min.replace(tzinfo=dt_timezone.utc),
            row["source"] == "corporation", row["pk"],
        )

    if len(copies) > 1:
        copies.sort(key=rank, reverse=True)
    job = copies[0]
    corporate = next((row for row in copies if row["source"] == "corporation"), None)
    job["corporation_id"] = corp_info[corporate["audit_pk"]][0] if corporate else None
    if corporate and any(row["source"] == "character" for row in copies):
        job["source"] = "both"
    # Two visible delivered copies may carry complementary fields. Zero is
    # a reported result, whereas a missing result says nothing about output.
    if job["status"] != "delivered":
        job["successful_runs"] = None
    elif job["successful_runs"] is None:
        job["successful_runs"] = next((
            row["successful_runs"] for row in copies
            if row["status"] == "delivered" and row["successful_runs"] is not None
        ), None)
    return job


def _jobs_in_period(rows, checks, corp_info, since, now):
    for _, copies in groupby(rows.iterator(), itemgetter("job_id")):
        job = _merge(list(copies), checks, corp_info)
        status = job["status"]
        completed = job["completed_date"]
        if since and status not in OPEN and job["start_date"] < since:
            if not since <= (completed or job["end_date"]) <= now:
                continue
        if status == "active" and job["end_date"] <= now:
            job["state"] = "past_due"
        elif status == "delivered" and (not completed or completed > now):
            job["state"] = "undated"
        else:
            job["state"] = status
        yield job


def _locations(ids):
    facilities, systems, by_facility = {}, {}, {}
    cached = models.EveLocation.objects.filter(location_id__in=ids).values_list(
        "location_id", "location_name", "system_id", "system__name",
    )
    for facility, name, system, system_name in cached:
        facilities[facility] = name
        if system:
            by_facility[facility] = system
            systems[system] = system_name

    # NPC stations may exist only in the local SDE. Never infer a facility
    # from an output container, the installer's current location or ownership.
    stations = NPCStation.objects.filter(pk__in=ids - by_facility.keys()).values_list(
        "pk", "name", "solar_system_id", "solar_system__name",
    )
    for facility, name, system, system_name in stations:
        facilities.setdefault(facility, name)
        if system:
            by_facility[facility] = system
            systems[system] = system_name
    return facilities, systems, by_facility


def _labels(groups, facilities, systems, corporations):
    types = groups["product_type_id"].keys() | groups["blueprint_type_id"].keys()
    type_names = dict(ItemType.objects.filter(pk__in=types).values_list("pk", "name"))
    installer_ids = groups["installer_id"].keys()
    # The installer ID is part of the visible job. Only resolve that public
    # name, never the character's main, account or current corporation.
    installers = dict(models.EveName.objects.filter(
        eve_id__in=installer_ids, category=models.EveName.CHARACTER,
    ).values_list("eve_id", "name"))
    installers.update(EveCharacter.objects.filter(
        character_id__in=installer_ids,
    ).values_list("character_id", "character_name"))
    return {
        "activity_id": ({
            1: _("Manufacturing"), 3: _("Time efficiency research"),
            4: _("Material efficiency research"), 5: _("Copying"),
            7: _("Reverse engineering"), 8: _("Invention"),
            9: _("Reactions"), 11: _("Reactions"),
        }, _("Activity")),
        "product_type_id": (type_names, _("Unknown product")),
        "blueprint_type_id": (type_names, _("Unknown blueprint")),
        "facility_id": (facilities, _("Unknown facility")),
        "system_id": (systems, _("Unknown system")),
        "installer_id": (installers, _("Unknown installer")),
        "corporation_id": (corporations, _("No visible corporation record")),
        "source": ({
            "character": _("Character"), "corporation": _("Corporation"), "both": _("Both"),
        }, _("Unknown source")),
        "state": ({
            "active": _("In progress"), "past_due": _("Active past end"),
            "paused": _("Paused"), "ready": _("Ready for delivery"),
            "delivered": _("Delivered"), "undated": _("Delivery date unknown"),
            "cancelled": _("Cancelled"), "reverted": _("Reverted"),
        }, _("Status")),
    }


def _counts():
    return {"jobs": 0, "runs": 0, "successful_runs": None, "reporting_jobs": 0}


def _add(counts, job):
    counts["jobs"] += 1
    counts["runs"] += job["runs"]
    if job["successful_runs"] is not None:
        counts["successful_runs"] = (counts["successful_runs"] or 0) + job["successful_runs"]
        counts["reporting_jobs"] += 1


def _breakdowns(groups, labels):
    breakdowns = {}
    for field, counts in groups.items():
        names, fallback = labels[field]
        rows = []
        for key, values in counts.items():
            name = names.get(key) or (f"{fallback} #{key}" if key else fallback)
            rows.append({"key": key, "name": name, **values})
        breakdowns[field] = sorted(rows, key=lambda row: (-row["jobs"], row["name"], row["key"]))
    return breakdowns


def _trend(started, delivered, since, today, monthly):
    # Include quiet periods. The first and last month may be partial.
    day = since.replace(day=1) if monthly else since
    periods = []
    while day <= today:
        periods.append({"start": day, "started": started[day], "delivered": delivered[day]})
        day = (day + timedelta(days=32)).replace(day=1) if monthly else day + timedelta(days=1)
    return periods


def industry_dashboard(user, filters, now):
    since = None
    if filters.days:
        since = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=filters.days - 1)
    monthly = not filters.days or filters.days > 90

    def bucket(timestamp):
        day = timestamp.date()
        return day.replace(day=1) if monthly else day

    rows, checks, coverage, corp_info, facility_ids = _visible_rows(user, since, now)
    facilities, systems, by_facility = _locations(facility_ids)
    criteria = filters.model_dump(exclude_none=True, exclude={"days", "page"})
    first_day = since.date() if since else now.date()
    totals = _counts()
    groups = {field: defaultdict(_counts) for field in schema.IndustryBreakdowns.model_fields}
    started, delivered = Counter(), Counter()
    latest = []
    limit = filters.page * PAGE_SIZE
    for job in _jobs_in_period(rows, checks, corp_info, since, now):
        job["system_id"] = by_facility.get(job["facility_id"])
        if any((job[key] or 0) != value for key, value in criteria.items()):
            continue

        _add(totals, job)
        for field, counts in groups.items():
            _add(counts[job[field] or 0], job)
        if not since:
            first_day = min(first_day, job["start_date"].date())
        if not since or job["start_date"] >= since:
            started[bucket(job["start_date"])] += 1
        if job["state"] == "delivered" and (not since or job["completed_date"] >= since):
            delivered[bucket(job["completed_date"])] += 1

        # Keep only the newest rows needed for the requested page. The job
        # ID breaks timestamp ties deterministically across page requests.
        entry = (job["completed_date"] or job["start_date"], job["job_id"], job)
        if len(latest) < limit:
            heappush(latest, entry)
        else:
            heappushpop(latest, entry)

    labels = _labels(groups, facilities, systems, dict(corp_info.values()))
    page = sorted(latest, reverse=True)[limit - PAGE_SIZE:]
    return {
        "as_of": now, "since": first_day, **coverage,
        "totals": totals, "breakdowns": _breakdowns(groups, labels),
        "trend": _trend(started, delivered, first_day, now.date(), monthly),
        "jobs": [entry[2] for entry in page], "page": filters.page, "page_size": PAGE_SIZE,
    }


class IndustryApiEndpoints:
    def __init__(self, api: NinjaAPI):
        @api.get(
            "dash/industry", response={200: schema.IndustryDashboard, 403: schema.ErrorDetail},
            tags=["Industry"],
        )
        def get_industry_dashboard(request, filters: Query[IndustryFilters]):
            if not can_view_industry(request.user):
                return 403, {"detail": _("Permission Denied")}
            return industry_dashboard(request.user, filters, timezone.now())
