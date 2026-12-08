import logging

from django.apps import apps
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import prefetch_related_objects
from django.utils.html import format_html, format_html_join
from django.utils.translation import gettext_lazy as _

from .filters import FilterBase

logger = logging.getLogger(__name__)


def get_bound_filters(binding_ids=None):
    """Load live filter objects using their Secure Groups catalog IDs."""
    catalog = apps.get_model("securegroups", "SmartFilter").objects.select_related("content_type")
    if binding_ids is not None:
        catalog = catalog.filter(pk__in=binding_ids)
    bindings = [binding for binding in catalog if binding.content_type.model_class() is not None]
    prefetch_related_objects(bindings, "filter_object")
    return {
        binding.pk: binding.filter_object
        for binding in bindings
        if callable(getattr(binding.filter_object, "process_filter", None))
    }


def _input_ids(group):
    if (
        not isinstance(group, dict)
        or group.keys() != {"operator", "children"}
        or group["operator"] not in ("and", "or")
        or not isinstance(group["children"], list)
        or not group["children"]
    ):
        raise ValidationError(_("Choose AND or OR and add at least one filter to every group."))

    ids = set()
    for child in group["children"]:
        if isinstance(child, dict) and child.keys() == {"filter"}:
            filter_id = child["filter"]
            if type(filter_id) is not int or not 0 < filter_id < 2**63:
                raise ValidationError(_("Select a smart filter for every filter row."))
            ids.add(filter_id)
        else:
            ids.update(_input_ids(child))
    return ids


def _evaluate(node, checks):
    if "filter" in node:
        return checks[node["filter"]]
    combine = all if node["operator"] == "and" else any
    return combine(_evaluate(child, checks) for child in node["children"])


def _render(node, labels):
    if "filter" in node:
        return labels[node["filter"]]
    terms = format_html_join(
        f" {node['operator'].upper()} ", "{}", ((_render(child, labels),) for child in node["children"]),
    )
    return format_html("({})", terms)


def _check_input(filter_object, user):
    try:
        return bool(filter_object.process_filter(user))
    except Exception:
        logger.exception("Could not run smart filter %s for user %s", filter_object, user.pk)
        return False


def _audit_input(filter_object, queryset, users):
    try:
        audit = filter_object.audit_filter(queryset)
    except (AttributeError, NotImplementedError):
        audit = {}
    except Exception:
        logger.exception("Could not bulk audit smart filter %s", filter_object)
        audit = {}

    checks = {}
    for user in users:
        try:
            checks[user.pk] = bool(audit[user.pk]["check"])
        except (KeyError, TypeError):
            checks[user.pk] = _check_input(filter_object, user)
    return checks


class CombinedFilter(FilterBase):
    expression = models.JSONField()

    class Meta:
        verbose_name = "Smart Filter: Combined Filters"
        verbose_name_plural = verbose_name

    def _resolve_inputs(self):
        if not apps.is_installed("securegroups"):
            raise ValidationError(_("Secure Groups must be enabled."))

        inputs = {}
        visiting = set()
        visited = set()

        def visit(filter_object, input_ids):
            key = (filter_object._meta.label_lower, filter_object.pk)
            if key in visiting:
                raise ValidationError(_("A smart filter cannot depend on itself, directly or through other filters."))
            if key in visited:
                return

            visiting.add(key)
            inputs.update(get_bound_filters(input_ids - inputs.keys()))
            if input_ids - inputs.keys():
                raise ValidationError(_("One or more selected smart filters are unavailable."))
            for binding_id in input_ids:
                child = inputs[binding_id]
                if isinstance(child, CombinedFilter):
                    visit(child, _input_ids(child.expression))
                elif child._meta.label_lower == "securegroups.filterexpression":
                    visit(child, {child.first_term_id, child.second_term_id})
            visiting.remove(key)
            visited.add(key)

        direct_ids = _input_ids(self.expression)
        visit(self, direct_ids)
        return {binding_id: inputs[binding_id] for binding_id in direct_ids}

    def clean(self):
        super().clean()
        try:
            self._resolve_inputs()
        except ValidationError as error:
            raise ValidationError({"expression": error}) from error

    def process_filter(self, user: User):
        try:
            inputs = self._resolve_inputs()
        except ValidationError:
            return False
        checks = {binding_id: _check_input(filter_object, user) for binding_id, filter_object in inputs.items()}
        return _evaluate(self.expression, checks)

    def audit_filter(self, users):
        members = list(users)
        if not members:
            return {}
        try:
            inputs = self._resolve_inputs()
        except ValidationError as error:
            message = format_html("{}", error.messages[0])
            return {user.pk: {"check": False, "message": message} for user in members}

        queryset = users if isinstance(users, models.QuerySet) else User.objects.filter(
            pk__in=[user.pk for user in members],
        )
        input_checks = {
            binding_id: _audit_input(filter_object, queryset, members)
            for binding_id, filter_object in inputs.items()
        }
        results = {}
        for user in members:
            checks = {binding_id: checks[user.pk] for binding_id, checks in input_checks.items()}
            labels = {
                binding_id: format_html("{} ({})", filter_object.name, _("pass") if checks[binding_id] else _("fail"))
                for binding_id, filter_object in inputs.items()
            }
            results[user.pk] = {
                "check": _evaluate(self.expression, checks),
                "message": _render(self.expression, labels),
            }
        return results

    def explain(self):
        try:
            inputs = self._resolve_inputs()
        except ValidationError as error:
            return format_html("{}", error.messages[0])
        return _render(self.expression, {binding_id: item.name for binding_id, item in inputs.items()})
