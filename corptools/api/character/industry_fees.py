"""Optional, read-only AA Industry Planner pricing for scoped CorpTools jobs."""

import logging
from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal

from eve_sde.models import BlueprintActivityMaterial, BlueprintActivityProduct

from django.apps import apps
from django.db.models import prefetch_related_objects
from django.utils.translation import gettext as _

logger = logging.getLogger(__name__)


def planner_for(user):
    if not apps.is_installed("aa_industry_planner") or not user.has_perm(
        "aa_industry_planner.access_planner"
    ):
        return None

    # Keep Planner optional. Older versions without the fee split must not
    # break the job dashboard or be replaced with a guessed tax rate.
    try:
        from aa_industry_planner import engine, models
        from aa_industry_planner.industry import FitError
        from aa_industry_planner.services.costs import installation_fee_recipients
    except ImportError:
        logger.warning("Industry Planner fee calculation is unavailable", exc_info=True)
        return None
    return PlannerFees(user, models, engine, FitError, installation_fee_recipients)


def _recipes(keys, batches):
    """Resolve the installed blueprint, activity AND output, never a user's default."""
    outputs = {}
    materials = defaultdict(dict)
    for batch in batches({key[2] for key in keys}):
        rows = BlueprintActivityProduct.objects.filter(
            blueprint_activity__blueprint_item_type_id__in=batch,
            blueprint_activity__activity__in=("manufacturing", "reaction"),
        ).values_list(
            "blueprint_activity__activity", "blueprint_activity__blueprint_item_type_id",
            "item_type_id", "blueprint_activity_id", "quantity", "blueprint_activity__time",
            "item_type__group_id", "item_type__group__category_id",
        )
        for activity, blueprint, product, pk, quantity, seconds, group, category in rows:
            outputs[activity, blueprint, product] = (pk, quantity, seconds, group, category)
    for batch in batches({row[0] for row in outputs.values()}):
        rows = BlueprintActivityMaterial.objects.filter(blueprint_activity_id__in=batch)
        for pk, item, quantity in rows.values_list("blueprint_activity_id", "item_type_id", "quantity"):
            materials[pk][item] = quantity
    return outputs, materials


def _amounts(ccp, owner):
    # Decimal strings preserve whole ISK and large subtotals through JSON.
    return {
        "installation": format(ccp + owner, "f"),
        "owner_tax": format(owner, "f"),
        "ccp_fees": format(ccp, "f"),
    }


class PlannerFees:
    """One quote per distinct job configuration, rounded before multiplying by job count."""

    def __init__(self, user, models, engine, fit_error, recipients):
        self.models = models
        self.engine = engine
        self.fit_error = fit_error
        self.recipients = recipients
        self.alpha = models.UserPreferences.objects.filter(user=user).values_list(
            "alpha_clone_tax", flat=True,
        ).first() or Decimal(0)
        services = models.FacilityService.objects.filter(
            online=True, facility__in=models.Facility.visible_to(user),
        ).select_related("facility__solar_system").order_by("pk")
        self.services = {(s.facility.structure_id, s.activity): s for s in services}
        # Re-evaluate facility access even on a summary cache hit. Do not retain
        # access after a group change, facility reassignment or service shutdown.
        self.scope = (self.alpha, [
            (key, s.pk, s.facility_id, s.facility.solar_system_id, s.facility.structure_type_id,
             s.cost_multiplier, s.facility_tax, s.scc_surcharge)
            for key, s in self.services.items()
        ])
        self.counts = Counter()
        self.missing = Counter()

    def key(self, job):
        activity = self.models.JOB_ACTIVITIES.get(job["activity_id"])
        if not activity:
            return _("Unsupported activity")
        facility = job["facility_id"]
        if not facility or (facility, activity) not in self.services:
            return _("Facility or service unavailable")
        if not job["product_type_id"] or not job["blueprint_type_id"] or job["runs"] <= 0:
            return _("Missing product, blueprint or runs")
        return facility, activity, job["blueprint_type_id"], job["product_type_id"], job["runs"]

    def add(self, job):
        key = self.key(job)
        if isinstance(key, str):
            self.missing[key] += 1
        else:
            self.counts[key] += 1

    def _quotes(self, now, batches):
        outputs, materials = _recipes(self.counts, batches)
        prices = {}
        for batch in batches({item for inputs in materials.values() for item in inputs if item}):
            prices.update(self.models.AdjustedPrice.objects.filter(
                type_id__in=batch, updated_at__range=(now - timedelta(days=2), now),
                adjusted_price__isnull=False,
            ).values_list("type_id", "adjusted_price"))

        used = [self.services[pair].facility for pair in {key[:2] for key in self.counts}]
        prefetch_related_objects(
            [f for f in used if f.structure_type_id], "fitted_modules", "fitted_rigs",
        )
        indices = {}
        for batch in batches({f.solar_system_id for f in used}):
            samples = self.models.SystemCostIndex.objects.filter(
                solar_system_id__in=batch, recorded_at__range=(now - timedelta(hours=6), now),
                activity__in=("manufacturing", "reaction"),
            ).order_by("-recorded_at")
            for system, activity, index in samples.values_list("solar_system_id", "activity", "cost_index"):
                indices.setdefault((system, activity), index)

        for key in self.counts:
            location, activity, blueprint, product, runs = key
            service = self.services[location, activity]
            facility = service.facility
            index = indices.get((facility.solar_system_id, activity))
            if index is None:
                yield key, _("Missing or stale system index")
                continue
            output = outputs.get((activity, blueprint, product))
            inputs = materials.get(output[0]) if output else None
            if not inputs or any(not item or not qty for item, qty in inputs.items()):
                yield key, _("No matching blueprint recipe")
                continue
            if not inputs.keys() <= prices.keys():
                yield key, _("Missing or stale adjusted prices")
                continue
            quantity, seconds, group, category = output[1:]
            multiplier = service.cost_multiplier
            if facility.structure_type_id:
                try:
                    multiplier = facility.industry_fit().multipliers(activity, group, category).cost
                except self.fit_error:
                    yield key, _("Incompatible facility fit")
                    continue
            recipe = self.engine.Recipe(product, blueprint, activity, quantity, seconds, inputs)
            context = self.engine.ProductionContext(
                structure_id=location, index=index, cost_multiplier=multiplier,
                facility_tax=service.facility_tax, scc_surcharge=service.scc_surcharge,
                alpha_tax=self.alpha,
            )
            details = self.engine.installation_cost(recipe, [runs], context, prices)
            yield key, self.recipients({
                "estimated_job_cost": details["total"], "cost_details": details,
                "context": {"structure_id": location, "facility_tax": service.facility_tax},
            })

    def summarize(self, now, batches, facilities):
        ccp = owner = Decimal(0)
        priced = 0
        quotes = {}
        for key, quote in self._quotes(now, batches):
            count = self.counts[key]
            quotes[key] = quote
            if isinstance(quote, str):
                self.missing[quote] += count
                continue
            npc, tax = quote
            priced += count
            ccp += npc * count
            owner += tax * count
            row = facilities[key[0]]
            row["estimated_jobs"] = row.get("estimated_jobs", 0) + count
            row["owner_tax"] = row.get("owner_tax", Decimal(0)) + tax * count
        for row in facilities.values():
            if "owner_tax" in row:
                row["owner_tax"] = format(row["owner_tax"], "f")
        return {
            "estimated_jobs": priced,
            "estimate": _amounts(ccp, owner) if priced else None,
            "alpha_tax_rate": self.alpha,
            "unavailable": dict(self.missing.most_common()),
        }, quotes

    def detail(self, job, quotes):
        key = self.key(job)
        quote = key if isinstance(key, str) else quotes.get(key, _("Job changed since summary"))
        if isinstance(quote, str):
            job["estimate_unavailable"] = quote
        else:
            job["estimate"] = _amounts(*quote)
