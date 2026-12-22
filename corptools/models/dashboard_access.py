"""Corporation access granted only on the Fuel and Skyhook dashboards."""

# Django
from django.contrib.auth.models import Group
from django.db import models
from django.utils.translation import gettext_lazy as _

from .audits import CorporationAudit, CorptoolsConfiguration


def has_corp_manager_permission(user):
    return any(user.has_perm(permission) for permission in (
        "corptools.global_corp_manager",
        "corptools.state_corp_manager",
        "corptools.alliance_corp_manager",
        "corptools.own_corp_manager",
        "corptools.show_if_director",
    ))


def has_structure_access(user):
    return has_corp_manager_permission(user) or user.has_perm("corptools.holding_corp_structures")


def has_corp_audit_access(user):
    return (has_structure_access(user) or user.has_perm("corptools.holding_corp_assets")
            or user.has_perm("corptools.holding_corp_wallets"))


class CorporationDashboard(models.TextChoices):
    FUEL = "fuel", _("Fuel")
    SKYHOOK = "skyhook", _("Skyhooks")

    @property
    def codename(self):
        return f"view_{self.value}_dashboard"

    def groups(self):
        return Group.objects.filter(
            permissions__content_type__app_label="corptools",
            permissions__codename=self.codename,
        )

    def rules_for(self, user):
        # A permission from another group, state or direct grant must never
        # activate a rule belonging to a group that lost its permission.
        if not user.has_perm(f"corptools.{self.codename}"):
            return DashboardAccess.objects.none()
        groups = self.groups().filter(pk__in=user.groups.all())
        return DashboardAccess.objects.filter(group__in=groups, dashboard=self)

    def can_view(self, user):
        return has_structure_access(user) or self.rules_for(user).filter(
            models.Q(all_corporations=True) | models.Q(corporations__isnull=False)
        ).exists()

    def corporations_for(self, user):
        """Add grants to normal structure visibility only for this dashboard."""
        audits = CorporationAudit.objects.visible_to(user)
        if user.has_perm("corptools.global_corp_manager"):
            return audits
        if user.has_perm("corptools.holding_corp_structures"):
            audits = audits | CorptoolsConfiguration.get_solo().holding_corp_qs()
        rules = self.rules_for(user)
        if rules.filter(all_corporations=True).exists():
            return CorporationAudit.objects.all()
        return audits | CorporationAudit.objects.filter(pk__in=rules.values("corporations"))


class DashboardAccess(models.Model):
    group = models.ForeignKey(
        Group, on_delete=models.CASCADE, related_name="+",
        help_text="First grant the matching dashboard permission to this Auth group.",
    )
    dashboard = models.CharField(max_length=16, choices=CorporationDashboard.choices)
    all_corporations = models.BooleanField(
        "All audited corporations", default=False,
        help_text="Includes future corporation audits. Leave unchecked to select specific corporations below.",
    )
    corporations = models.ManyToManyField(CorporationAudit, blank=True, related_name="+")

    class Meta:
        verbose_name = "dashboard access rule"
        constraints = [
            models.UniqueConstraint(fields=["group", "dashboard"], name="ct_unique_dashboard_group"),
        ]
        permissions = (
            ("view_fuel_dashboard", "Can view the Fuel dashboard for the group's assigned corporations."),
            ("view_skyhook_dashboard", "Can view the Skyhook dashboard and check silos for the group's assigned corporations."),
        )

    def __str__(self):
        return f"{self.group} – {self.get_dashboard_display()}"
