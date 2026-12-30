"""Alliance membership and CorpTools coverage from the local Auth snapshot."""

from dataclasses import dataclass

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Exists, Max, OuterRef, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe

from allianceauth.eveonline.models import (
    DOOMHEIM_CORPORATION_ID,
    EveAllianceInfo,
    EveCorporationInfo,
)
from allianceauth.eveonline.tasks import update_alliance
from allianceauth.services.hooks import get_extension_logger

from .access_log import log_audit_page
from .models import CharacterAudit, CorptoolsConfiguration

logger = get_extension_logger(__name__)


def _own_alliance(user):
    return getattr(user.profile.main_character, "alliance_id", None)


def _alliances(user):
    if not user.has_perm("corptools.view_alliance_audit"):
        raise PermissionDenied
    alliances = EveAllianceInfo.objects.filter(
        corptools_audit_configurations=CorptoolsConfiguration.singleton_instance_id,
    ).order_by("alliance_name", "alliance_id")
    if user.has_perm("corptools.global_corp_manager"):
        return alliances
    if user.has_perm("corptools.alliance_corp_manager") and (own := _own_alliance(user)):
        return alliances.filter(alliance_id=own)
    raise PermissionDenied


def can_view_alliance_audit(user):
    try:
        return _alliances(user).exists()
    except PermissionDenied:
        return False


def _percentage(known, members):
    # A missing or stale ESI headcount cannot give a meaningful percentage.
    if not members or known > members:
        return None
    return round(100 * known / members, 1)


@dataclass
class CorporationCoverage:
    corporation_id: int
    name: str
    ticker: str
    members: int | None = None
    registered: bool = False
    known: int = 0
    missing: int = 0
    inactive: int = 0

    @property
    def logo(self):
        return EveCorporationInfo.generic_logo_url(self.corporation_id, 32)

    @property
    def percent(self):
        return _percentage(self.known, self.members)

    @property
    def failing(self):
        return self.missing + self.inactive

    @property
    def complete(self):
        return self.registered and bool(self.members) and self.known == self.members and not self.failing


def _member_counts(user, alliance, corp_ids):
    # Prefer the stored roster. A linked character can also identify a new
    # corporation before Auth has created its EveCorporationInfo record.
    recorded = EveCorporationInfo.objects.filter(corporation_id=OuterRef("corporation_id"))
    members = CharacterAudit.objects.visible_eve_characters(user).filter(
        Q(corporation_id__in=corp_ids) | (Q(alliance_id=alliance.alliance_id) & ~Exists(recorded)),
        character_ownership__user__profile__main_character__isnull=False,
    ).exclude(corporation_id=DOOMHEIM_CORPORATION_ID)
    # Use the saved audit state. is_active() recomputes and may save each row.
    return members.order_by().values("corporation_id").annotate(
        name=Max("corporation_name"), ticker=Max("corporation_ticker"),
        known=Count("pk"), audited=Count("characteraudit"),
        active=Count("characteraudit", filter=Q(characteraudit__active=True)),
    )


def alliance_coverage(user, alliance):
    roster = EveCorporationInfo.objects.filter(alliance=alliance).values(
        "corporation_id", "corporation_name", "corporation_ticker", "member_count", "corporationaudit__pk",
    )
    by_id = {
        row["corporation_id"]: CorporationCoverage(
            row["corporation_id"], row["corporation_name"], row["corporation_ticker"],
            row["member_count"], row["corporationaudit__pk"] is not None,
        )
        for row in roster
    }
    # Partial permissions would make unviewable characters look unregistered.
    show_members = user.has_perm("corptools.global_hr") or (
        user.has_perm("corptools.alliance_hr") and _own_alliance(user) == alliance.alliance_id
    )
    if show_members:
        for counts in _member_counts(user, alliance, list(by_id)):
            cid = counts["corporation_id"]
            if cid not in by_id:
                by_id[cid] = CorporationCoverage(cid, counts["name"] or str(cid), counts["ticker"])
            row = by_id[cid]
            row.known = counts["known"]
            row.missing = row.known - counts["audited"]
            row.inactive = counts["audited"] - counts["active"]

    rows = sorted(by_id.values(), key=lambda c: (c.registered, c.complete, -c.failing, c.name.casefold()))
    registered = sum(c.registered for c in rows)
    summary = {"total": len(rows), "registered": registered, "unregistered": len(rows) - registered}
    if show_members:
        measured = [c for c in rows if c.percent is not None]
        known = sum(c.known for c in measured)
        members = sum(c.members for c in measured)
        summary.update(
            known=known, members=members, percent=_percentage(known, members),
            excluded=len(rows) - len(measured), complete=sum(c.complete for c in rows),
            failing=sum(c.failing for c in rows), inactive=sum(c.inactive for c in rows),
            missing=sum(c.missing for c in rows),
        )
    return {"corporations": rows, "summary": summary, "show_members": show_members}


@login_required
@require_safe
@never_cache
def alliance_audit(request):
    choices = list(_alliances(request.user).only("alliance_id", "alliance_name", "alliance_ticker"))
    selected = request.GET.get("alliance_id")
    if selected is not None:
        alliance = next((a for a in choices if str(a.alliance_id) == selected), None)
        if alliance is None:
            raise Http404
    else:
        own = _own_alliance(request.user)
        alliance = next((a for a in choices if a.alliance_id == own), choices[0] if choices else None)
    return _render_alliance(request, choices, alliance)


@log_audit_page
def _render_alliance(request, choices, alliance):
    context = {"alliances": choices, "alliance": alliance}
    if alliance:
        context.update(alliance_coverage(request.user, alliance))
    return render(request, "corptools/alliance_audit.html", context)


@login_required
@require_POST
def refresh_alliance_roster(request, alliance_id):
    alliance = get_object_or_404(_alliances(request.user), alliance_id=alliance_id)
    key = f"corptools:refresh-alliance:{alliance.alliance_id}"
    if not cache.add(key, True, timeout=300):
        messages.info(request, _("A roster refresh was requested recently. Reload the page in a few minutes."))
    else:
        try:
            update_alliance.apply_async(args=[alliance.alliance_id], priority=7)
        except Exception:
            cache.delete(key)
            logger.exception("Could not queue roster refresh for alliance %s", alliance.alliance_id)
            messages.error(request, _("Could not queue the roster refresh. Please try again."))
        else:
            messages.success(request, _("Roster refresh queued. Reload in a few minutes to see any new corporations."))
    return redirect(f"{reverse('corptools:alliance_audit')}?alliance_id={alliance.alliance_id}")
