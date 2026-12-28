"""Global industry activity, read entirely from the two audit job tables."""

import logging
from array import array
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from hashlib import sha256
from itertools import groupby, islice
from operator import itemgetter
from typing import Optional
from uuid import uuid4

from eve_sde.models import ItemType, NPCStation
from ninja import Field, NinjaAPI, Query, Schema
from pydantic import field_validator

from django.core.cache import cache
from django.db import DatabaseError, connection
from django.db.models import F, Q, Subquery, Value
from django.utils import timezone
from django.utils.translation import get_language, gettext as _

from allianceauth.eveonline.models import EveCharacter

from corptools import models
from corptools.api import schema
from corptools.api.helpers import can_view_industry, has_corp_manager_permission

from .industry_fees import planner_for

logger = logging.getLogger(__name__)

CACHE_SECONDS = 60
MARIADB_READ_SECONDS = 10
PAGE_SIZE = 25
GROUP_SIZE = 25
BATCH_SIZE = 4096
OPEN = ("active", "ready", "paused")
JOB_FIELDS = (
    "pk", "job_id", "activity_id", "product_type_id", "blueprint_type_id",
    "facility_id", "installer_id", "status", "runs", "successful_runs",
    "start_date", "end_date", "completed_date", "cost",
)


class IndustryFilters(Schema):
    days: int = Field(30, ge=0, le=365)  # 0 selects all stored history
    installed_since: Optional[date] = None
    page: int = Field(1, ge=1)
    group_by: str = Field("activity_id", max_length=32)
    group_page: int = Field(1, ge=1)
    search: str = Field("", max_length=100)
    activity_id: Optional[int] = None
    product_type_id: Optional[int] = None
    blueprint_type_id: Optional[int] = None
    facility_id: Optional[int] = None
    facility_ids: list[int] = Field(default_factory=list, max_length=100)
    system_id: Optional[int] = None
    corporation_id: Optional[int] = None
    installer_id: Optional[int] = None
    state: Optional[str] = Field(None, max_length=32)
    source: Optional[str] = Field(None, max_length=16)

    @field_validator("installed_since")
    @classmethod
    def validate_install_date(cls, value):
        if value and not date(2003, 1, 1) <= value <= timezone.now().date():
            raise ValueError("Choose a date in EVE's history through today (UTC).")
        return value


class _DashboardBusy(Exception):
    pass


@contextmanager
def _limit_reads():
    # A browser or web worker timeout need not cancel a running SQL query.
    # Limit only this request's MariaDB SELECTs, including parenthesized
    # unions. Keep any tighter site limit and leave pooled sessions alone.
    if connection.vendor != "mysql" or not connection.mysql_is_mariadb:
        yield
        return

    with connection.cursor() as cursor:
        cursor.execute("SELECT @@SESSION.max_statement_time")
        current = cursor.fetchone()[0]

    def limit(execute, sql, params, many, context):
        if not many and sql.lstrip(" (").startswith("SELECT"):
            sql = f"SET STATEMENT max_statement_time={MARIADB_READ_SECONDS} FOR {sql}"
        return execute(sql, params, many, context)

    try:
        if current and current <= MARIADB_READ_SECONDS:
            yield
        else:
            with connection.execute_wrapper(limit):
                yield
    except DatabaseError as exc:
        if not exc.args or exc.args[0] != 1969:  # ER_STATEMENT_TIMEOUT
            raise
        logger.warning("MariaDB stopped a slow Industry Dashboard read")
        raise _DashboardBusy from exc


@contextmanager
def _building_summary(key):
    # A second tab or retry can arrive before the first summary is cached.
    # Use the same viewer and permission scope as the result, with an expiry
    # in case a worker exits. A failed cache must not disable the dashboard.
    lock = f"{key}:building"
    token = uuid4().hex
    try:
        acquired = cache.add(lock, token, timeout=CACHE_SECONDS)
    except Exception:
        logger.warning("Industry summary lock unavailable", exc_info=True)
        acquired = None
    if acquired is False:
        raise _DashboardBusy
    try:
        yield
    finally:
        if acquired:
            try:
                if cache.get(lock) == token:
                    cache.delete(lock)
            except Exception:
                logger.warning("Could not release industry summary lock", exc_info=True)


def _checks(audits, key):
    """Include checks of visible audits with no jobs in the coverage figures."""
    checks = {}
    for pk, value in audits.values_list("pk", f"update_timestamps__{key}").iterator():
        try:
            checked = datetime.fromisoformat(value) if value else None
        except (ValueError, TypeError):
            checked = None
        # The cache scope must include audits without a recorded sync too.
        checks[pk] = checked if checked and timezone.is_aware(checked) else None
    known = [stamp for stamp in checks.values() if stamp]
    return checks, {
        "visible": len(checks), "checked": len(known),
        "oldest": min(known, default=None), "latest": max(known, default=None),
    }


def _visible_sources(user, now):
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

    return personal, corporate, checks, coverage, corp_info


def _batches(items):
    batch_size = min(BATCH_SIZE, connection.features.max_query_params or BATCH_SIZE)
    items = iter(items)
    while batch := list(islice(items, batch_size)):
        yield batch


class _CandidateIDs(Subquery):
    # Put the UNION behind a derived table. MySQL/MariaDB can materialize it
    # independently of the outer row. IN already handles repeated IDs.
    template = "(SELECT * FROM (%(subquery)s) AS industry_candidates)"


def _candidate_ids(personal, corporate, since, now, filters):
    # Restrict candidate IDs early. Recheck all filters after merging so a
    # conflicting duplicate can never change the meaning of a filter.
    criteria = Q()
    if filters.installed_since:
        criteria &= Q(start_date__gte=since)
    elif since:
        criteria &= (
            Q(status__in=OPEN) | Q(start_date__gte=since) | Q(completed_date__gte=since)
            | Q(completed_date__isnull=True, end_date__range=(since, now))
        )
    for field in ("activity_id", "product_type_id", "blueprint_type_id", "facility_id", "installer_id"):
        value = getattr(filters, field)
        if value is not None:
            criteria &= Q(**{field: value})
    if filters.facility_ids:
        criteria &= Q(facility_id__in=filters.facility_ids)
    if not criteria:
        return None
    ids = personal.filter(criteria).values_list("job_id", flat=True).union(
        corporate.filter(criteria).values_list("job_id", flat=True), all=True,
    )
    return _CandidateIDs(ids)


def _rows(personal, corporate, ids):
    # Every visible copy of each selected ID participates, including old
    # deliveries which supersede an apparently open job in the other source.
    if ids is not None:
        personal = personal.filter(job_id__in=ids)
        corporate = corporate.filter(job_id__in=ids)
    return personal.values(
        *JOB_FIELDS, audit_pk=F("character_id"), source=Value("character"),
    ).union(
        corporate.values(
            *JOB_FIELDS, audit_pk=F("corporation_id"), source=Value("corporation"),
        ), all=True,
    ).order_by("job_id")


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
    if job["cost"] is None and len(copies) > 1:
        job["cost"] = next((row["cost"] for row in copies if row["cost"] is not None), None)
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
    type_names = {}
    for batch in _batches(types):
        type_names.update(ItemType.objects.filter(pk__in=batch).values_list("pk", "name"))
    installer_ids = groups["installer_id"].keys()
    # The installer ID is part of the visible job. Only resolve that public
    # name, never the character's main, account or current corporation.
    installers = {}
    for batch in _batches(installer_ids):
        installers.update(models.EveName.objects.filter(
            eve_id__in=batch, category=models.EveName.CHARACTER,
        ).values_list("eve_id", "name"))
        installers.update(EveCharacter.objects.filter(
            character_id__in=batch,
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


def _name(labels, field, key):
    names, fallback = labels[field]
    return names.get(key) or (f"{fallback} #{key}" if key else fallback)


def _breakdowns(summary, filters):
    # Return only one display page per dimension. Search still covers all
    # authorized groups, including the ones beyond the first page.
    result = {}
    term = filters.search.strip().casefold()
    labels = summary["labels"]
    for field, counts in summary["groups"].items():
        offset = 0
        if field == filters.group_by and not term:
            offset = min(len(counts), (filters.group_page - 1) * GROUP_SIZE)
        keys = summary["order"][field]
        if term:
            keys = (
                key for key in keys
                if term in str(key).casefold() or term in _name(labels, field, key).casefold()
            )
        result[field] = [
            {"key": key, "name": _name(labels, field, key), **counts[key]}
            for key in islice(keys, offset, offset + GROUP_SIZE)
        ]
    return result


def _trend(started, delivered, since, today, monthly):
    # Include quiet periods. The first and last month may be partial.
    day = since.replace(day=1) if monthly else since
    periods = []
    while day <= today:
        periods.append({"start": day, "started": started[day], "delivered": delivered[day]})
        day = (day + timedelta(days=32)).replace(day=1) if monthly else day + timedelta(days=1)
    return periods


def _summarize(personal, corporate, checks, corp_info, filters, criteria, now, planner):
    since = None
    if filters.installed_since:
        since = datetime.combine(filters.installed_since, datetime.min.time(), tzinfo=dt_timezone.utc)
    elif filters.days:
        since = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=filters.days - 1)
    monthly = not since or (now.date() - since.date()).days >= 90

    def bucket(timestamp):
        day = timestamp.date()
        return day.replace(day=1) if monthly else day

    ids = _candidate_ids(personal, corporate, since, now, filters)
    selected_facilities = set(filters.facility_ids)
    rows = _rows(personal, corporate, ids)
    first_day = since.date() if since else now.date()
    totals = _counts()
    recorded_cost = Decimal(0)
    recorded_jobs = 0
    groups = {field: defaultdict(_counts) for field in schema.IndustryBreakdowns.model_fields}
    started, delivered = Counter(), Counter()
    facilities, systems, by_facility = {}, {}, {}
    ordered = []
    for jobs in _batches(_jobs_in_period(rows, checks, corp_info, since, now)):
        # Resolve only facilities present in the selected window, once per
        # request even for unresolved structures.
        missing = {job["facility_id"] for job in jobs} - by_facility.keys()
        if missing:
            names, system_names, mapping = _locations(missing)
            facilities.update(names)
            systems.update(system_names)
            by_facility.update(dict.fromkeys(missing))
            by_facility.update(mapping)

        for job in jobs:
            # The winning copy of a job can have an earlier start than the
            # candidate. Installation reporting always uses the merged start.
            if filters.installed_since and job["start_date"] < since:
                continue
            if selected_facilities and job["facility_id"] not in selected_facilities:
                continue
            job["system_id"] = by_facility[job["facility_id"]]
            if criteria and any((job[key] or 0) != value for key, value in criteria.items()):
                continue
            _add(totals, job)
            if job["cost"] is not None:
                recorded_cost += job["cost"]
                recorded_jobs += 1
            if planner:
                planner.add(job)
            for field, counts in groups.items():
                _add(counts[job[field] or 0], job)
            if not since:
                first_day = min(first_day, job["start_date"].date())
            if not since or job["start_date"] >= since:
                started[bucket(job["start_date"])] += 1
            if job["state"] == "delivered" and (not since or job["completed_date"] >= since):
                delivered[bucket(job["completed_date"])] += 1
            ordered.append((job["completed_date"] or job["start_date"], job["job_id"]))

    # Only compact IDs survive pagination. Fetch the 25 detail rows through
    # the current visibility querysets, even on a cache hit.
    ordered.sort(reverse=True)
    job_ids = array("q", (job_id for _, job_id in ordered))
    del ordered
    fees = {
        "recorded_jobs": recorded_jobs,
        "recorded_cost": format(recorded_cost, ".2f") if recorded_jobs else None,
        "planner": None,
    }
    quotes = {}
    if planner:
        fees["planner"], quotes = planner.summarize(now, _batches, groups["facility_id"])
    labels = _labels(groups, facilities, systems, dict(corp_info.values()))
    order = {
        field: sorted(counts, key=lambda key: (-counts[key]["jobs"], _name(labels, field, key), key))
        for field, counts in groups.items()
    }
    return {
        "as_of": now, "since": first_day, "totals": totals, "groups": groups,
        "fees": fees, "quotes": quotes, "monthly": monthly,
        "trend": _trend(started, delivered, first_day, now.date(), monthly),
        "job_ids": job_ids, "by_facility": by_facility, "labels": labels, "order": order,
    }


def _cache_key(user, checks, corp_info, filters, criteria, now, planner):
    # Recompute membership every time. Include the precise visible owners,
    # their industry sync times and the UTC day. Pages and search share totals.
    scope = [(source, sorted(owners.items())) for source, owners in checks.items()]
    key = (user.pk, get_language(), now.date(), filters.days, filters.installed_since,
           sorted(set(filters.facility_ids)), criteria, scope, sorted(corp_info.items()),
           planner.scope if planner else None)
    return "corptools:industry:v2:" + sha256(repr(key).encode()).hexdigest()


def industry_dashboard(user, filters, now, *, reuse=False):
    personal, corporate, checks, coverage, corp_info = _visible_sources(user, now)
    criteria = filters.model_dump(include=set(schema.IndustryBreakdowns.model_fields), exclude_none=True)
    planner = planner_for(user)
    key = _cache_key(user, checks, corp_info, filters, criteria, now, planner)
    summary = None
    if reuse:
        try:
            summary = cache.get(key)
        except Exception:
            logger.warning("Industry summary cache unavailable", exc_info=True)
    if summary is None:
        with _building_summary(key):
            summary = _summarize(personal, corporate, checks, corp_info, filters, criteria, now, planner)
            try:
                cache.set(key, summary, CACHE_SECONDS)
            except Exception:
                logger.warning("Could not cache industry summary", exc_info=True)

    offset = (filters.page - 1) * PAGE_SIZE
    ids = summary["job_ids"][offset:offset + PAGE_SIZE]
    page = {}
    if ids and not filters.search:
        rows = _rows(personal, corporate, list(ids))
        for job in _jobs_in_period(rows, checks, corp_info, None, summary["as_of"]):
            job["system_id"] = summary["by_facility"].get(job["facility_id"])
            job["recorded_cost"] = format(job["cost"], ".2f") if job["cost"] is not None else None
            if planner:
                planner.detail(job, summary["quotes"])
            job["names"] = {
                field: _name(summary["labels"], field, job[field] or 0) for field in summary["groups"]
            }
            page[job["job_id"]] = job
    return {
        "as_of": summary["as_of"], "since": summary["since"], **coverage,
        "totals": summary["totals"], "trend": summary["trend"], "monthly": summary["monthly"],
        "fees": summary["fees"],
        "breakdowns": _breakdowns(summary, filters),
        "group_counts": {field: len(counts) for field, counts in summary["groups"].items()},
        "group_size": GROUP_SIZE,
        "jobs": [page[job_id] for job_id in ids if job_id in page],
        "page": filters.page, "page_size": PAGE_SIZE,
    }


class IndustryApiEndpoints:
    def __init__(self, api: NinjaAPI):
        @api.get(
            "dash/industry",
            response={200: schema.IndustryDashboard, 403: schema.ErrorDetail, 503: schema.ErrorDetail},
            tags=["Industry"],
        )
        def get_industry_dashboard(request, filters: Query[IndustryFilters]):
            if not can_view_industry(request.user):
                return 403, {"detail": _("Permission Denied")}
            try:
                with _limit_reads():
                    return industry_dashboard(
                        request.user, filters, timezone.now(),
                        reuse=request.headers.get("X-Industry-Reuse") == "1",
                    )
            except _DashboardBusy:
                return 503, {"detail": _("Industry data is busy. Try again shortly or choose a shorter period.")}
