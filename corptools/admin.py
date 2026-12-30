# Third Party
from solo.admin import SingletonModelAdmin

# Django
from django import forms
from django.apps import apps
from django.contrib import admin
from django.db import transaction
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext

from . import app_settings, models
from .constants.assets import LOCATION_FLAG_CHOICES
from .models.combined_filters import get_bound_filters

admin.site.register(models.CharacterAudit)
admin.site.register(models.CorporationAudit)


class AutocompleteMediaMixin:
    class Media:
        css = {"all": ("corptools/admin/admin.css",)}

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        field = super().formfield_for_manytomany(db_field, request, **kwargs)
        if db_field.name in getattr(self, "autocomplete_fields", []):
            field.help_text = _(
                "Search by name. Supports multiple selections.")
            field.widget.can_add_related = False
            field.widget.can_change_related = False
            field.widget.can_delete_related = False
        return field


@admin.register(models.EveLocation)
class EveLocationAdmin(admin.ModelAdmin):
    search_fields = ['location_name']

    def get_search_results(self, request, queryset, search_term):
        queryset, use_distinct = super().get_search_results(request, queryset, search_term)
        return queryset.filter(managed=False), use_distinct

    def get_model_perms(self, request):
        return {}


@admin.register(models.CorptoolsConfiguration)
class ConfigAdmin(AutocompleteMediaMixin, SingletonModelAdmin):
    autocomplete_fields = ["holding_corps"]
    filter_horizontal = ("alliance_audit_alliances",)

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        field = super().formfield_for_manytomany(db_field, request, **kwargs)
        if db_field.name == "alliance_audit_alliances":
            field.queryset = field.queryset.order_by("alliance_name", "alliance_id")
            field.label_from_instance = lambda alliance: f"{alliance.alliance_name} [{alliance.alliance_ticker}]"
        return field


class DashboardAccessForm(forms.ModelForm):
    class Meta:
        model = models.DashboardAccess
        fields = ("group", "dashboard", "all_corporations", "corporations")

    def clean(self):
        data = super().clean()
        group, name = data.get("group"), data.get("dashboard")
        if group and name:
            dashboard = models.CorporationDashboard(name)
            if not dashboard.groups().filter(pk=group.pk).exists():
                self.add_error("group", _("Grant corptools.%(permission)s to this group first.") % {
                    "permission": dashboard.codename,
                })
        if "corporations" in data:
            if data.get("all_corporations") and data["corporations"]:
                self.add_error("corporations", _("Clear the selection to grant access to all audited corporations."))
            elif not data.get("all_corporations") and not data["corporations"]:
                self.add_error("corporations", _("Select at least one corporation or check All audited corporations."))
        return data


@admin.register(models.DashboardAccess)
class DashboardAccessAdmin(admin.ModelAdmin):
    form = DashboardAccessForm
    filter_horizontal = ("corporations",)
    list_display = ("group", "dashboard", "scope")
    list_filter = ("dashboard", "all_corporations")
    search_fields = ("group__name", "corporations__corporation__corporation_name")
    list_select_related = ("group",)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "group":
            dashboard = models.CorporationDashboard
            groups = dashboard.FUEL.groups() | dashboard.SKYHOOK.groups()
            kwargs["queryset"] = groups.distinct().order_by("name")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        field = super().formfield_for_manytomany(db_field, request, **kwargs)
        if db_field.name == "corporations":
            field.queryset = models.CorporationAudit.objects.select_related("corporation").order_by(
                "corporation__corporation_name")
            field.label_from_instance = lambda audit: audit.corporation.corporation_name
            field.help_text = _("Choose the audited corporations this group can see on this dashboard.")
        return field

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("corporations__corporation")

    @admin.display(description=_("Corporations"))
    def scope(self, obj):
        if obj.all_corporations:
            return _("All audited corporations")
        return ", ".join(sorted(a.corporation.corporation_name for a in obj.corporations.all())) or _("None")


# @admin.register(models.MapSystem)
# class SystemAdmin(admin.ModelAdmin):
#     list_display = ['name', 'get_region', 'get_constellation']
#     search_fields = [
#         'name', 'constellation__region__name', 'constellation__name']

#     def get_region(self, obj):
#         return obj.constellation.region.name

#     def get_constellation(self, obj):
#         return obj.constellation.name

#     def get_queryset(self, request):
#         return super().get_queryset(request).select_related('constellation', 'constellation__region')

#     def get_model_perms(self, request):
#         return {}


# @admin.register(models.MapRegion)
# class MapRegionAdmin(admin.ModelAdmin):
#     list_display = ['name']
#     search_fields = ['name']

#     def get_model_perms(self, request):
#         return {}


# @admin.register(models.MapConstellation)
# class MapConstellationAdmin(admin.ModelAdmin):
#     list_display = ['name', 'get_region']
#     search_fields = ['name', 'region__name']

#     def get_region(self, obj):
#         return obj.region.name

#     def get_queryset(self, request):
#         return super().get_queryset(request).select_related('region')

#     def get_model_perms(self, request):
#         return {}


# @admin.register(models.MapSystemMoon)
# class MapSystemMoonAdmin(admin.ModelAdmin):
#     list_display = ['name', 'get_region', 'get_constellation', 'get_system']
#     search_fields = ['name', 'system__constellation__region__name',
#                      'system__constellation__name', 'system__name']

#     def get_region(self, obj):
#         return obj.system.constellation.region.name

#     def get_constellation(self, obj):
#         return obj.system.constellation.name

#     def get_system(self, obj):
#         return obj.system.name

#     def get_queryset(self, request):
#         return super().get_queryset(request).select_related('system__constellation__region', 'system__constellation', 'system')

#     def get_model_perms(self, request):
#         return {}


# @admin.register(models.MapSystemPlanet)
# class PlanetSystemMoonAdmin(admin.ModelAdmin):
#     list_display = ['name', 'get_region', 'get_constellation', 'get_system']
#     search_fields = ['name', 'system__constellation__region__name',
#                      'system__constellation__name', 'system__name']

#     def get_region(self, obj):
#         return obj.system.constellation.region.name

#     def get_constellation(self, obj):
#         return obj.system.constellation.name

#     def get_system(self, obj):
#         return obj.system.name

#     def get_queryset(self, request):
#         return super().get_queryset(request).select_related('system__constellation__region', 'system__constellation', 'system')

#     def get_model_perms(self, request):
#         return {}


@admin.register(models.EveName)
class EveNameAdmin(admin.ModelAdmin):
    search_fields = ['name']


@admin.register(models.CorporationWalletJournalEntry)
class CorporationWalletJournalEntryAdmin(admin.ModelAdmin):
    list_display = ['date', 'first_party_name', 'second_party_name',
                    'entry_id', 'ref_type', 'reason', 'amount']
    search_fields = ['description', 'entry_id', 'reason',
                     'first_party_name__name', 'second_party_name__name', ]
    list_filter = ['ref_type']
    list_select_related = (
        'first_party_name', 'second_party_name',
    )


@admin.register(models.SkillListCategory)
class SkillListCategoryAdmin(admin.ModelAdmin):
    search_fields = ['name']


@admin.register(models.SkillList)
class SkillListAdmin(admin.ModelAdmin):
    autocomplete_fields = ['categories']
    list_display = ['order_weight', 'name', '_categories', 'last_update']
    list_filter = ['categories']
    search_fields = ['name', 'categories__name', 'skill_list', ]

    @admin.display(description='Categories')
    def _categories(self, obj):
        return ", ".join(obj.get_category_names())

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related('categories')


@admin.register(models.MapJumpBridge)
class BridgeAdmin(admin.ModelAdmin):

    list_select_related = (
        'from_solar_system',
        'to_solar_system',
    )

    autocomplete_fields = ['from_solar_system', 'to_solar_system', 'owner']


@admin.register(models.CharacterTitle)
class TitleAdmin(admin.ModelAdmin):
    list_display = ['title', 'corporation_name']
    search_fields = ['title', 'corporation_name']
    list_filter = ['corporation_name']

    def get_model_perms(self, request):
        return {}


class AssetsFilterForm(forms.ModelForm):
    location_flags = forms.MultipleChoiceField(
        choices=[(flag, flag) for flag in LOCATION_FLAG_CHOICES],
        widget=forms.CheckboxSelectMultiple,
        required=False,
    )

    class Meta:
        model = models.AssetsFilter
        fields = "__all__"


class assetFilterAdmin(AutocompleteMediaMixin, admin.ModelAdmin):
    form = AssetsFilterForm
    list_display = ['__str__', '_types', '_groups', '_cats',
                    '_systems', '_constellations', '_regions', '_flags',
                    'exclude_main_character']

    def _list_2_html_w_tooltips(self, my_items: list, max_items: int) -> str:
        """converts list of strings into HTML with cutoff and tooltip"""
        items_truncated_str = ', '.join(my_items[:max_items])
        if not my_items:
            result = None
        elif len(my_items) <= max_items:
            result = items_truncated_str
        else:
            items_truncated_str += ', (...)'
            items_all_str = ', '.join(my_items)
            result = format_html(
                '<span data-tooltip="{}" class="tooltip">{}</span>',
                items_all_str,
                items_truncated_str
            )
        return result

    @admin.display(
        description='types'
    )
    def _types(self, obj):
        my_types = [x.name for x in obj.types.order_by('name')]

        return self._list_2_html_w_tooltips(
            my_types,
            10
        )

    @admin.display(
        description='groups'
    )
    def _groups(self, obj):
        my_groups = [x.name for x in obj.groups.order_by('name')]

        return self._list_2_html_w_tooltips(
            my_groups,
            10
        )

    @admin.display(
        description='categories'
    )
    def _cats(self, obj):
        my_cats = [x.name for x in obj.categories.order_by('name')]

        return self._list_2_html_w_tooltips(
            my_cats,
            10
        )

    @admin.display(
        description='systems'
    )
    def _systems(self, obj):
        my_systems = [x.name for x in obj.systems.order_by('name')]

        return self._list_2_html_w_tooltips(
            my_systems,
            10
        )

    @admin.display(
        description='constellations'
    )
    def _constellations(self, obj):
        my_constels = [x.name for x in obj.constellations.order_by('name')]

        return self._list_2_html_w_tooltips(
            my_constels,
            10
        )

    @admin.display(
        description='regions'
    )
    def _regions(self, obj):
        my_regions = [x.name for x in obj.regions.order_by('name')]

        return self._list_2_html_w_tooltips(
            my_regions,
            10
        )

    @admin.display(
        description='location flags'
    )
    def _flags(self, obj):
        return self._list_2_html_w_tooltips(
            sorted(obj.location_flags),
            10
        )

    autocomplete_fields = ["types", "groups",
                           "categories", "systems", "constellations", "regions"]


class CurrentShipFilterAdmin(AutocompleteMediaMixin, admin.ModelAdmin):
    list_display = ['__str__', '_types', '_groups',
                    '_systems', '_constellations', '_regions']
    autocomplete_fields = ["types", "groups",
                           "systems", "constellations", "regions"]

    def _list_2_html_w_tooltips(self, my_items: list, max_items: int) -> str:
        """converts list of strings into HTML with cutoff and tooltip"""
        items_truncated_str = ', '.join(my_items[:max_items])
        if not my_items:
            result = None
        elif len(my_items) <= max_items:
            result = items_truncated_str
        else:
            items_truncated_str += ', (...)'
            items_all_str = ', '.join(my_items)
            result = format_html(
                '<span data-tooltip="{}" class="tooltip">{}</span>',
                items_all_str,
                items_truncated_str
            )
        return result

    @admin.display(description='types')
    def _types(self, obj):
        my_types = [x.name for x in obj.types.order_by('name')]

        return self._list_2_html_w_tooltips(my_types, 10)

    @admin.display(description='groups')
    def _groups(self, obj):
        my_groups = [x.name for x in obj.groups.order_by('name')]

        return self._list_2_html_w_tooltips(my_groups, 10)

    @admin.display(description='systems')
    def _systems(self, obj):
        my_systems = [x.name for x in obj.systems.order_by('name')]

        return self._list_2_html_w_tooltips(my_systems, 10)

    @admin.display(description='constellations')
    def _constellations(self, obj):
        my_constellations = [
            x.name for x in obj.constellations.order_by('name')]

        return self._list_2_html_w_tooltips(my_constellations, 10)

    @admin.display(description='regions')
    def _regions(self, obj):
        my_regions = [x.name for x in obj.regions.order_by('name')]

        return self._list_2_html_w_tooltips(my_regions, 10)


class MiningFilterAdmin(AutocompleteMediaMixin, admin.ModelAdmin):
    list_display = ['__str__', 'look_back_days', 'min_volume', '_types', '_groups',
                    '_systems', '_constellations', '_regions', 'reversed_logic']
    autocomplete_fields = ["types", "groups",
                           "systems", "constellations", "regions"]

    def _list_2_html_w_tooltips(self, my_items: list, max_items: int) -> str:
        """converts list of strings into HTML with cutoff and tooltip"""
        items_truncated_str = ', '.join(my_items[:max_items])
        if not my_items:
            result = None
        elif len(my_items) <= max_items:
            result = items_truncated_str
        else:
            items_truncated_str += ', (...)'
            items_all_str = ', '.join(my_items)
            result = format_html(
                '<span data-tooltip="{}" class="tooltip">{}</span>',
                items_all_str,
                items_truncated_str
            )
        return result

    @admin.display(description='types')
    def _types(self, obj):
        my_types = [x.name for x in obj.types.order_by('name')]

        return self._list_2_html_w_tooltips(my_types, 10)

    @admin.display(description='groups')
    def _groups(self, obj):
        my_groups = [x.name for x in obj.groups.order_by('name')]

        return self._list_2_html_w_tooltips(my_groups, 10)

    @admin.display(description='systems')
    def _systems(self, obj):
        my_systems = [x.name for x in obj.systems.order_by('name')]

        return self._list_2_html_w_tooltips(my_systems, 10)

    @admin.display(description='constellations')
    def _constellations(self, obj):
        my_constellations = [
            x.name for x in obj.constellations.order_by('name')]

        return self._list_2_html_w_tooltips(my_constellations, 10)

    @admin.display(description='regions')
    def _regions(self, obj):
        my_regions = [x.name for x in obj.regions.order_by('name')]

        return self._list_2_html_w_tooltips(my_regions, 10)


class skillsFilterAdmin(admin.ModelAdmin):
    list_display = ['__str__', '_required_skill_lists',
                    '_single_req_skill_lists', 'exclude_main_character']
    filter_horizontal = ["required_skill_lists",
                         "single_req_skill_lists"]

    def _list_2_html_w_tooltips(self, my_items: list, max_items: int) -> str:
        """converts list of strings into HTML with cutoff and tooltip"""
        items_truncated_str = ', '.join(my_items[:max_items])
        if not my_items:
            result = None
        elif len(my_items) <= max_items:
            result = items_truncated_str
        else:
            items_truncated_str += ', (...)'
            items_all_str = ', '.join(my_items)
            result = format_html(
                '<span data-tooltip="{}" class="tooltip">{}</span>',
                items_all_str,
                items_truncated_str
            )
        return result

    @admin.display(
        description='Require One'
    )
    def _single_req_skill_lists(self, obj):
        my_single_req_skill_lists = [
            x.name for x in obj.single_req_skill_lists.order_by('name')]

        return self._list_2_html_w_tooltips(
            my_single_req_skill_lists,
            10
        )

    @admin.display(
        description='Required'
    )
    def _required_skill_lists(self, obj):
        my_required_skill_lists = [
            x.name for x in obj.required_skill_lists.order_by('name')]

        return self._list_2_html_w_tooltips(
            my_required_skill_lists,
            10
        )


class CorporationMembershipFilterAdmin(AutocompleteMediaMixin, admin.ModelAdmin):
    autocomplete_fields = ["corporations"]
    list_display = ["name", "description"]


class TimeInCorpFilterAdmin(AutocompleteMediaMixin, admin.ModelAdmin):
    autocomplete_fields = ["corp"]
    list_display = ['__str__', 'days_in_corp', 'corp', "reversed_logic"]


class PVEIskFilterAdmin(admin.ModelAdmin):
    list_display = ['__str__', 'stat',
                    'isk_threshold', 'look_back_days', 'reversed_logic']


class CharacterAgeFilterAdmin(admin.ModelAdmin):
    list_display = ['__str__', 'min_age', "reversed_logic"]


class rolesFilterAdmin(AutocompleteMediaMixin, admin.ModelAdmin):
    autocomplete_fields = ["corps_filter", "alliances_filter"]
    list_display = ['__str__', 'has_director', 'has_accountant',
                    'has_station_manager', 'has_personnel_manager']


class titleFilterAdmin(admin.ModelAdmin):
    list_display = ['__str__', 'titles']


class LoginAdmin(admin.ModelAdmin):
    list_display = ['__str__', 'days_since_login',
                    'no_data_pass', 'main_corp_only']


class HomeStationFilterAdmin(AutocompleteMediaMixin, admin.ModelAdmin):
    autocomplete_fields = ["evelocation"]


class JumpCloneFilterAdmin(AutocompleteMediaMixin, admin.ModelAdmin):
    autocomplete_fields = ["evelocation"]


class JumpCloneImplantRequirementForm(forms.ModelForm):
    class Meta:
        model = models.JumpCloneImplantRequirement
        fields = "__all__"

    def clean_implants(self):
        implants = self.cleaned_data.get("implants")
        slot = self.cleaned_data.get("slot")
        if slot and implants:
            models.validate_implants_match_slot(implants, slot)
        return implants


class JumpCloneImplantRequirementInline(AutocompleteMediaMixin, admin.TabularInline):
    model = models.JumpCloneImplantRequirement
    form = JumpCloneImplantRequirementForm
    autocomplete_fields = ["implants"]
    extra = 1


class JumpCloneImplantSetFilterAdmin(AutocompleteMediaMixin, admin.ModelAdmin):
    autocomplete_fields = ["evelocation"]
    inlines = [JumpCloneImplantRequirementInline]
    list_display = ['__str__', 'include_active_clone']
    actions = ["copy_implant_set_filters"]

    @admin.action(description=_("Copy selected jump clone implant set smart filters"))
    def copy_implant_set_filters(self, request, queryset):
        copied_count = 0

        with transaction.atomic():
            for implant_filter in queryset.prefetch_related(
                "evelocation",
                "requirements__implants",
            ):
                copied_filter = models.JumpCloneImplantSetFilter.objects.create(
                    name=f"{implant_filter.name[:493]} (Copy)",
                    description=implant_filter.description,
                    include_active_clone=implant_filter.include_active_clone,
                )
                copied_filter.evelocation.set(implant_filter.evelocation.all())

                for requirement in implant_filter.requirements.all():
                    copied_requirement = (
                        models.JumpCloneImplantRequirement.objects.create(
                            filter=copied_filter,
                            slot=requirement.slot,
                        )
                    )
                    copied_requirement.implants.set(requirement.implants.all())

                copied_count += 1

        self.message_user(
            request,
            ngettext(
                "%d jump clone implant set smart filter was copied.",
                "%d jump clone implant set smart filters were copied.",
                copied_count,
            ) % copied_count,
        )


class UpdateSectionFilterForm(forms.ModelForm):
    sections = forms.MultipleChoiceField(
        choices=[(key, label)
                 for label, key in app_settings.get_character_update_attributes()],
        widget=forms.CheckboxSelectMultiple,
        required=False,
    )

    class Meta:
        model = models.UpdateSectionFilter
        fields = "__all__"


class UpdateSectionFilterAdmin(admin.ModelAdmin):
    form = UpdateSectionFilterForm
    list_display = ['__str__', 'sections', 'reversed_logic']


class DoctrineFitFilterForm(forms.ModelForm):
    doctrine_id = forms.ModelChoiceField(
        queryset=None,
        label=_("Doctrine"),
        help_text=_("Accept any fitting in this doctrine."),
        required=False,
    )
    fitting_id = forms.ModelChoiceField(
        queryset=None,
        label=_("Fitting"),
        help_text=_("Check a specific fitting."),
        required=False,
    )

    class Meta:
        model = models.DoctrineFitFilter
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        doctrine = apps.get_model("fittings", "Doctrine")
        fitting = apps.get_model("fittings", "Fitting")
        self.fields["doctrine_id"].queryset = doctrine.objects.order_by("name", "pk")
        self.fields["fitting_id"].queryset = fitting.objects.select_related("ship_type").order_by(
            "ship_type__name", "name", "pk",
        )

    def clean_doctrine_id(self):
        doctrine = self.cleaned_data["doctrine_id"]
        return doctrine.pk if doctrine else None

    def clean_fitting_id(self):
        fitting = self.cleaned_data["fitting_id"]
        return fitting.pk if fitting else None


class DoctrineFitFilterAdmin(admin.ModelAdmin):
    form = DoctrineFitFilterForm
    list_display = ["name", "minimum_compliance", "check_cargo"]


class CombinedFilterWidget(forms.Textarea):
    template_name = "corptools/admin/combined_filter_widget.html"

    class Media:
        css = {"all": ("corptools/admin/combined_filter.css",)}
        js = ("corptools/admin/combined_filter.js",)

    def get_context(self, name, value, attrs):
        context = super().get_context(name, value, attrs)
        choices = [(binding_id, str(filter_object)) for binding_id, filter_object in get_bound_filters().items()]
        context["widget"]["choices"] = sorted(choices, key=lambda choice: choice[1].casefold())
        return context


class CombinedFilterForm(forms.ModelForm):
    class Meta:
        model = models.CombinedFilter
        fields = "__all__"
        widgets = {"expression": CombinedFilterWidget}
        help_texts = {
            "expression": _("Add filters or nested groups. AND requires all entries to pass. OR requires any entry to pass."),
        }


class CombinedFilterAdmin(admin.ModelAdmin):
    form = CombinedFilterForm
    list_display = ["name", "description"]


if apps.is_installed('securegroups'):
    admin.site.register(models.CombinedFilter, CombinedFilterAdmin)
    admin.site.register(models.CorporationMembershipFilter, CorporationMembershipFilterAdmin)
    admin.site.register(models.FullyLoadedFilter)
    admin.site.register(models.UpdateSectionFilter, UpdateSectionFilterAdmin)
    admin.site.register(models.TimeInCorpFilter, TimeInCorpFilterAdmin)
    admin.site.register(models.CharacterAgeFilter, CharacterAgeFilterAdmin)
    if app_settings.CT_CHAR_WALLET_MODULE:
        admin.site.register(models.PVEIskFilter, PVEIskFilterAdmin)
    if app_settings.CT_CHAR_ASSETS_MODULE:
        admin.site.register(models.AssetsFilter, assetFilterAdmin)
        if apps.is_installed('fittings'):
            admin.site.register(models.DoctrineFitFilter, DoctrineFitFilterAdmin)
    if app_settings.CT_CHAR_MINING_MODULE:
        admin.site.register(models.MiningFilter, MiningFilterAdmin)
    if app_settings.CT_CHAR_LOCATIONS_MODULE:
        admin.site.register(models.CurrentShipFilter, CurrentShipFilterAdmin)
    if app_settings.CT_CHAR_SKILLS_MODULE:
        admin.site.register(models.Skillfilter, skillsFilterAdmin)
    if app_settings.CT_CHAR_ROLES_MODULE:
        admin.site.register(models.Titlefilter, titleFilterAdmin)
        admin.site.register(models.Rolefilter, rolesFilterAdmin)
    if app_settings.CT_CHAR_CLONES_MODULE:
        admin.site.register(models.HomeStationFilter, HomeStationFilterAdmin)
        admin.site.register(models.JumpCloneFilter, JumpCloneFilterAdmin)
        admin.site.register(models.JumpCloneImplantSetFilter,
                            JumpCloneImplantSetFilterAdmin)
    admin.site.register(models.HighestSPFilter)
    admin.site.register(models.LastLoginfilter, LoginAdmin)
