"""Regression tests for the legacy item and price management commands."""

import json
from decimal import Decimal
from io import StringIO
from unittest.mock import Mock, call, patch

import requests
from eve_sde import models as sde

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from corptools import models
from corptools.tasks import update_category, update_prices_for_types


class LegacyImportsTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.category = sde.ItemCategory.objects.create(pk=4, name="Material")
        cls.group = sde.ItemGroup.objects.create(pk=18, category=cls.category, name="Mineral")
        cls.item = sde.ItemType.objects.create(
            pk=34, name="Tritanium", group=cls.group, published=True, portion_size=1,
            volume=0.01, packaged_volume=0.01, mass=2, radius=1, description="A mineral.",
        )
        ships = sde.ItemCategory.objects.create(pk=6, name="Ship")
        frigates = sde.ItemGroup.objects.create(pk=25, name="Frigate", category=ships)
        sde.ItemType.objects.create(pk=587, name="Rifter", group=frigates)


class CategoryImportTests(LegacyImportsTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        attribute = sde.DogmaAttribute.objects.create(pk=38, name="capacity")
        cls.dogma = sde.TypeDogma.objects.create(
            item_type=cls.item, dogma_attribute=attribute, value=20,
        )

    def test_inline_import_refreshes_only_requested_items_and_dogma(self):
        other = models.EveItemType.objects.create(pk=587, name="Rifter", published=True)
        other_attr = models.EveItemDogmaAttribute.objects.create(
            eve_type=other, attribute_id=38, value=100,
        )
        call_command("ct_import_cat", 4, "--inline", stdout=StringIO())
        item = models.EveItemType.objects.select_related("group__category").get(pk=34)
        self.assertEqual(item.group.category.name, "Material")
        self.assertEqual(item.group_id, 18)
        self.assertEqual(item.group.name, "Mineral")
        for field in ("name", "published", "portion_size", "volume", "packaged_volume",
                      "mass", "radius", "description"):
            self.assertEqual(getattr(item, field), getattr(self.item, field))
        dogma = models.EveItemDogmaAttribute.objects.get(eve_type=item)
        self.assertEqual((dogma.attribute_id, dogma.value), (38, 20))

        models.EveItemType.objects.filter(pk=34).update(name="Outdated")
        self.dogma.delete()
        call_command("ct_import_cat", 4, "--inline", stdout=StringIO())
        item.refresh_from_db()
        self.assertEqual(item.name, "Tritanium")
        self.assertEqual(models.EveItemDogmaAttribute.objects.get().pk, other_attr.pk)
        self.assertEqual(models.EveItemCategory.objects.count(), 1)
        self.assertEqual(models.EveItemType.objects.count(), 2)

    @patch.object(update_category, "delay")
    def test_queues_each_requested_category_once(self, delay):
        call_command("ct_import_cat", 6, 4, 6, stdout=StringIO())
        self.assertEqual(delay.call_args_list, [call(6), call(4)])
        self.assertFalse(models.EveItemCategory.objects.exists())

    @patch.object(update_category, "delay")
    def test_missing_category_fails_before_queueing(self, delay):
        with self.assertRaisesRegex(CommandError, "999.*esde_load_sde"):
            call_command("ct_import_cat", 4, 999, stdout=StringIO())
        delay.assert_not_called()

    def test_failed_refresh_rolls_back_item_and_dogma_changes(self):
        update_category(4)
        models.EveItemType.objects.filter(pk=34).update(name="Outdated")
        with patch.object(models.EveItemDogmaAttribute.objects, "bulk_create",
                          side_effect=RuntimeError("write failed")):
            with self.assertRaisesRegex(RuntimeError, "write failed"):
                update_category(4)
        self.assertEqual(models.EveItemType.objects.get().name, "Outdated")
        self.assertEqual(models.EveItemDogmaAttribute.objects.get().value, 20)


@patch("corptools.tasks.updates.requests.get")
class PriceImportTests(LegacyImportsTestCase):
    def test_import_uses_sde_category_and_updates_existing_price(self, get):
        get.return_value.json.return_value = {
            "34": {"buy": {"weightedAverage": "4.15"}, "sell": {"weightedAverage": "5.00"}},
            "587": {"buy": {"weightedAverage": "1000"}},
        }
        output = call_command("ct_import_update_prices", stdout=StringIO())
        get.assert_called_once_with(
            "https://market.fuzzwork.co.uk/aggregates/?station=60003760&types=34", timeout=30,
        )
        self.assertEqual(json.loads(output), {"Tritanium": 4.15})
        price = models.TypePrice.objects.get()
        self.assertEqual(price.item, self.item)
        self.assertEqual(price.price, Decimal("4.15"))
        get.return_value.json.return_value = {"34": {"buy": {"weightedAverage": 4.23}}}
        call_command("ct_import_update_prices", stdout=StringIO())
        self.assertEqual(models.TypePrice.objects.get().price, Decimal("4.23"))
        self.assertFalse(models.EveItemType.objects.exists())

    def test_empty_category_makes_no_request(self, get):
        self.item.delete()
        self.assertEqual(call_command("ct_import_update_prices", stdout=StringIO()), "{}")
        get.assert_not_called()

    def test_http_failure_is_reported_by_the_command(self, get):
        get.return_value.raise_for_status.side_effect = requests.HTTPError("503")
        with self.assertRaisesRegex(CommandError, "Jita prices.*503"):
            call_command("ct_import_update_prices", stdout=StringIO())
        get.return_value.json.assert_not_called()
        self.assertFalse(models.TypePrice.objects.exists())

    def test_invalid_quote_preserves_existing_price(self, get):
        models.TypePrice.objects.create(item=self.item, price=4)
        get.return_value.json.return_value = {"34": {"buy": {"weightedAverage": "NaN"}}}
        with self.assertRaisesRegex(CommandError, "Invalid buy price for type 34"):
            call_command("ct_import_update_prices", stdout=StringIO())
        self.assertEqual(models.TypePrice.objects.get().price, Decimal("4.00"))

    def test_missing_quotes_and_unknown_types_are_ignored(self, get):
        get.return_value.json.return_value = {"10000001": {"buy": {"weightedAverage": "1.25"}}}
        self.assertEqual(update_prices_for_types([34, 10000001]), "{}")
        self.assertFalse(models.TypePrice.objects.exists())

    def test_failed_second_request_does_not_save_partial_prices(self, get):
        first = Mock()
        first.json.return_value = {"34": {"buy": {"weightedAverage": "4.15"}}}
        get.side_effect = [first, requests.Timeout("timeout")]
        with self.assertRaises(requests.Timeout):
            update_prices_for_types(list(range(34, 135)))
        self.assertEqual(get.call_count, 2)
        self.assertFalse(models.TypePrice.objects.exists())
