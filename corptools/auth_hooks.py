# Django
from django.utils.translation import gettext_lazy as _

# Alliance Auth
from allianceauth import hooks
from allianceauth.services.hooks import MenuItemHook, UrlHook

from . import app_settings, models, urls
from .alliance_audit import can_view_alliance_audit
from .api.helpers import can_view_industry
from .managers import unlinked_character_records
from .models.dashboard_access import CorporationDashboard, has_corp_audit_access
from .models.tracking import VIEW_CHARACTER_TRACKING


class MemberAudit(MenuItemHook):
    def __init__(self):

        MenuItemHook.__init__(
            self,
            app_settings.CORPTOOLS_APP_NAME,
            'far fa-eye fa-fw',
            'corptools:react',
            navactive=[
                'corptools:reactmain',
                'corptools:view',
                'corptools:react',
            ]
        )

    def render(self, request):
        if request.user.has_perm('corptools.view_characteraudit'):
            chars = request.user.character_ownerships.all(

            ).select_related('character__characteraudit')

            inactive_count = unlinked_character_records([request.user.pk]).count()
            for c in chars:
                if c.character.is_biomassed:
                    continue
                try:
                    if not c.character.characteraudit.is_active():
                        inactive_count += 1
                except models.CharacterAudit.DoesNotExist:
                    inactive_count += 1
            self.count = inactive_count or None
            return MenuItemHook.render(self, request)
        return ''


class CorporationAudit(MenuItemHook):
    def __init__(self):

        MenuItemHook.__init__(self,
                              "Corporation Audit",
                              'far fa-building fa-fw',
                              'corptools:corp_react',
                              navactive=['corptools:corp_react'])

    def render(self, request):
        return super().render(request) if has_corp_audit_access(request.user) else ""


class AllianceAudit(MenuItemHook):
    def __init__(self):
        super().__init__(
            _("Alliance Audit"), "fas fa-sitemap fa-fw", "corptools:alliance_audit",
            navactive=["corptools:alliance_audit"],
        )

    def render(self, request):
        return super().render(request) if can_view_alliance_audit(request.user) else ""


@hooks.register("menu_item_hook")
def register_alliance_audit():
    return AllianceAudit()


class DashboardLink(MenuItemHook):
    """Direct sidebar links for members without the Corporation Audit menu."""

    def render(self, request):
        if has_corp_audit_access(request.user) or not self.dashboard.can_view(request.user):
            return ""
        return super().render(request)


# Alliance Auth identifies each menu item by its hook class.
class FuelDashboard(DashboardLink):
    dashboard = CorporationDashboard.FUEL

    def __init__(self):
        super().__init__(_("Fuel Dashboard"), "fas fa-gas-pump fa-fw", "corptools:fuel_dashboard")


class SkyhookDashboard(DashboardLink):
    dashboard = CorporationDashboard.SKYHOOK

    def __init__(self):
        super().__init__(_("Skyhook Dashboard"), "fas fa-satellite fa-fw", "corptools:skyhook_dashboard")


@hooks.register("menu_item_hook")
def register_fuel_dashboard():
    return FuelDashboard()


@hooks.register("menu_item_hook")
def register_skyhook_dashboard():
    return SkyhookDashboard()


class SovereigntyDashboard(MenuItemHook):
    def __init__(self):

        MenuItemHook.__init__(self,
                              "Sovereignty Dashboard",
                              'far fa-flag fa-fw',
                              'corptools:dash_react',
                              navactive=['corptools:dash_react'])

    def render(self, request):
        # Deliberately the same low bar as the dashboard API itself
        # (corptools.view_characteraudit) - this is the public, read-only
        # view, not gated behind the corp-manager perms Corporation Audit
        # requires.
        if not request.user.has_perm("corptools.view_characteraudit"):
            return ''
        # The dashboard shows every tracked hub regardless of viewer - if
        # there are none at all yet, the link would just lead to an empty
        # page, so don't show it.
        if not models.SovereigntyHub.objects.exists():
            return ''
        return MenuItemHook.render(self, request)


class IndustryDashboard(MenuItemHook):
    def __init__(self):
        super().__init__(
            _("Industry Dashboard"), "fas fa-industry fa-fw", "corptools:industry_dashboard",
            navactive=["corptools:industry_dashboard"],
        )

    def render(self, request):
        return super().render(request) if can_view_industry(request.user) else ""


@hooks.register('menu_item_hook')
def register_industry_dashboard():
    return IndustryDashboard()


class CharacterTracking(MenuItemHook):
    def __init__(self):
        super().__init__(
            _("Character Tracking"), "fas fa-location-arrow fa-fw", "corptools:character_tracking",
        )

    def render(self, request):
        if request.user.has_perm(VIEW_CHARACTER_TRACKING):
            return super().render(request)
        return ""


@hooks.register('menu_item_hook')
def register_character_tracking():
    return CharacterTracking()


@hooks.register('menu_item_hook')
def register_menu():
    return MemberAudit()


@hooks.register('menu_item_hook')
def register_corp():
    return CorporationAudit()


@hooks.register('menu_item_hook')
def register_sov_dashboard():
    return SovereigntyDashboard()


@hooks.register('url_hook')
def register_url():
    return UrlHook(urls, 'corptools', r'^audit/')


@hooks.register("secure_group_filters")
def filters():
    # Hey nerd, if you create a filter BEFORE its registered here. It wont appear until you edit and save it.
    return [
        models.AssetsFilter,
        models.CombinedFilter,
        models.CorporationMembershipFilter,
        models.DoctrineFitFilter,
        models.LastLoginfilter,
        models.FullyLoadedFilter,
        models.UpdateSectionFilter,
        models.Skillfilter,
        models.TimeInCorpFilter,
        models.CharacterAgeFilter,
        models.PVEIskFilter,
        models.Rolefilter,
        models.Titlefilter,
        models.HighestSPFilter,
        models.CurrentShipFilter,
        models.HomeStationFilter,
        models.JumpCloneFilter,
        models.JumpCloneImplantSetFilter,
        models.MiningFilter,
    ]


@hooks.register('discord_cogs_hook')
def register_cogs():
    return app_settings.CORPTOOLS_DISCORD_BOT_COGS
