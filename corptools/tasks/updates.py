# Standard Library
import datetime
import json
import math
from decimal import Decimal, InvalidOperation
from random import random

# Third Party
import requests
from celery import shared_task
from eve_sde.models import ItemType

# Django
from django.db import transaction
from django.utils import timezone

# Alliance Auth
from allianceauth.eveonline.providers import open_api_provider as eve_names
from allianceauth.services.hooks import get_extension_logger
from allianceauth.services.tasks import QueueOnce
from esi.exceptions import ESIErrorLimitException

from .. import app_settings
from ..esi_errors import ERROR_FLAG_SECONDS, error_budget_low, set_error_flag
from ..models import EveName, TypePrice
from ..task_helpers.legacy_categories import import_category
from ..task_helpers.update_tasks import set_error_count_flag
from .utils import chunks, get_error_count_flag

logger = get_extension_logger(__name__)


@shared_task(name="corptools.tasks.update_all_eve_names")
def update_all_eve_names(chunk=False):
    needs_update = timezone.now() - datetime.timedelta(days=30)
    en = EveName.objects.filter(last_update__lte=needs_update)
    if chunk:
        en = en[:chunk]
    for e in en:
        update_eve_name.apply_async(
            args=[e.eve_id],
            priority=7,
            countdown=random() * app_settings.CT_TASK_SPREAD_DELAY
        )


def _update_affiliations(name, alliance_id, corporation_id=None):
    # Auth's OpenAPI detail responses carry IDs. Resolve both names in one request.
    ids = [eve_id for eve_id in (alliance_id, corporation_id) if eve_id]
    names = {row.id: row.name for row in eve_names.post_names(ids)} if ids else {}

    alliance = None
    if alliance_id:
        alliance, _ = EveName.objects.update_or_create(
            eve_id=alliance_id,
            defaults={"name": names[alliance_id], "category": EveName.ALLIANCE},
        )
    if corporation_id:
        name.corporation, _ = EveName.objects.update_or_create(
            eve_id=corporation_id,
            defaults={
                "name": names[corporation_id],
                "category": EveName.CORPORATION,
                "alliance": alliance,
            },
        )
    name.alliance = alliance


@shared_task(
    bind=True,
    base=QueueOnce,
    once={"graceful": True},
    max_retries=None,
    name="corptools.tasks.update_eve_name"
)
def update_eve_name(self, id):
    if get_error_count_flag():
        self.retry(countdown=60)

    name = EveName.objects.get(eve_id=id)
    if name.needs_update():
        try:
            if name.category == EveName.CHARACTER:
                update, _ = eve_names.get_character(id, use_etag=False)
                _update_affiliations(name, update.alliance_id, update.corporation_id)
                name.name = update.name
            elif name.category == EveName.CORPORATION:
                update, _ = eve_names.get_corporation(id, use_etag=False)
                _update_affiliations(name, update.alliance_id)
                name.name = update.name
            elif name.category == EveName.ALLIANCE:
                update, _ = eve_names.get_alliance(id, use_etag=False)
                name.name = update.name
            name.save()
        except ESIErrorLimitException as e:
            # ESI-wide 420: back everything off and try this name again later,
            # rather than cooling the name off as if it were a "no access".
            reset = math.ceil(e.reset) if e.reset else ERROR_FLAG_SECONDS
            set_error_flag(reset)
            self.retry(countdown=reset + 1)
        except Exception as e:  # no access
            if error_budget_low(getattr(getattr(e, "response", None), "headers", None)):
                set_error_count_flag()
            # cooloff for a while - last_update is auto_now, so saving bumps it
            name.save()


@shared_task(name="corptools.tasks.update_category")
def update_category(category_id):
    return import_category(category_id)


@shared_task(name="corptools.tasks.update_all_raw_minerals")
def update_all_raw_minerals():
    types = ItemType.objects.filter(group__category_id=4).order_by("pk")
    return update_prices_for_types(list(types.values_list("pk", flat=True)))


def _jita_buy_prices(type_ids):
    prices = {}
    ids_to_fetch = list(dict.fromkeys(map(int, type_ids)))
    for batch in chunks(ids_to_fetch, 100):
        ids = ",".join(map(str, batch))
        url = f"https://market.fuzzwork.co.uk/aggregates/?station=60003760&types={ids}"
        response = requests.get(url, timeout=30)
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError("Expected a mapping of type IDs to prices.")
        for type_id in batch:
            key = str(type_id)
            if key not in data:
                continue
            try:
                price = Decimal(str(data[key]["buy"]["weightedAverage"]))
            except (KeyError, TypeError, InvalidOperation) as exc:
                raise ValueError(f"Invalid buy price for type {key}.") from exc
            if not price.is_finite() or price < 0:
                raise ValueError(f"Invalid buy price for type {key}.")
            prices[type_id] = price
    return prices


@shared_task(name="corptools.tasks.update_prices_for_types")
def update_prices_for_types(type_ids: list):
    logger.info("Pulling values from Jita @`buy`-`weightedAverage`")
    prices = _jita_buy_prices(type_ids)
    if not prices:
        return json.dumps({})
    price_cache = {}
    # Finish all HTTP requests before locking the SDE rows. TypePrice.item
    # isn't unique, so serialize concurrent refreshes of the same type.
    with transaction.atomic():
        items = ItemType.objects.select_for_update().in_bulk(prices)
        for type_id, item in items.items():
            price = prices[type_id]
            TypePrice.objects.update_or_create(item=item, defaults={"price": price})
            price_cache[item.name] = float(price)
    return json.dumps(price_cache, indent=2)
