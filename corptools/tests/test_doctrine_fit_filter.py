# Standard Library
from collections import Counter
from unittest import skipUnless
from unittest.mock import patch

# Django
from django.apps import apps

from corptools.admin import DoctrineFitFilterForm
from corptools.models import CharacterAsset, DoctrineFitFilter

from . import CorptoolsTestCase


class TestDoctrineFitFilter(CorptoolsTestCase):
    def setUp(self):
        super().setUp()
        self.filter = DoctrineFitFilter(
            name="Doctrine ships", doctrine_id=1, check_cargo=True,
        )
        self.requirements = {
            100: {1: Counter({("HiSlot", 200): 2, ("MedSlot", 201): 1, ("LoSlot", 202): 1,
                             ("Cargo", 300): 101, ("Cargo", 301): 10})},
        }

    def asset(self, item_id, type_id, flag, location_id, *, owner=None, quantity=1, singleton=True):
        return CharacterAsset.objects.create(
            character=owner or self.ca2, item_id=item_id, type_id=type_id,
            location_flag=flag, location_id=location_id, location_type="item",
            quantity=quantity, singleton=singleton,
        )

    def audit(self):
        is_installed = apps.is_installed
        with patch.object(
            apps, "is_installed", side_effect=lambda app: app == "fittings" or is_installed(app),
        ), patch.object(self.filter, "_fitting_requirements", return_value=self.requirements):
            result = self.filter.audit_filter(iter([self.user1, self.user2]))
            self.assertEqual(self.filter.process_filter(self.user1), result[self.user1.pk]["check"])
        return result

    def test_module_counts_and_minimum_cargo_per_type(self):
        self.asset(10, 100, "Hangar", 50)
        self.asset(11, 200, "HiSlot7", 10)
        self.asset(12, 201, "MedSlot6", 10)
        self.asset(13, 202, "Cargo", 10)
        self.asset(14, 200, "MedSlot0", 10)
        self.asset(15, 300, "Cargo", 10, quantity=30)
        self.asset(16, 300, "SpecializedAmmoHold", 10, quantity=20)
        self.asset(17, 301, "FleetHangar", 10, quantity=5)
        self.asset(19, 300, "HiSlot7", 10, quantity=5)
        self.assertEqual(self.audit()[self.user1.pk], {"message": "49%", "check": False})

        self.asset(18, 300, "FleetHangar", 10)
        self.assertEqual(self.audit()[self.user1.pk], {"message": "50%", "check": True})

        self.filter.minimum_compliance = 51
        self.assertEqual(self.audit()[self.user1.pk], {"message": "50%", "check": False})

    def test_assets_must_belong_to_one_assembled_ship_on_the_account(self):
        self.filter.minimum_compliance = 100
        self.requirements = {100: {1: Counter({("HiSlot", 200): 2})}}
        self.asset(10, 100, "Hangar", 50, owner=self.ca1)
        self.asset(11, 100, "Hangar", 50)
        self.asset(12, 100, "Hangar", 50, singleton=False)
        self.asset(13, 200, "HiSlot0", 10, owner=self.ca1)
        self.asset(14, 200, "HiSlot1", 11)
        self.asset(15, 200, "HiSlot0", 12)
        self.asset(16, 200, "HiSlot1", 12)
        self.asset(17, 200, "HiSlot1", 10, owner=self.ca3)
        self.asset(18, 100, "Hangar", 50, owner=self.ca3)
        self.asset(19, 200, "HiSlot0", 18, owner=self.ca3)
        self.asset(20, 200, "HiSlot2", 18, owner=self.ca3)
        result = self.audit()
        self.assertEqual(result[self.user1.pk], {"message": "50%", "check": False})
        self.assertEqual(result[self.user2.pk], {"message": "100%", "check": True})

    def test_fitted_rigs_and_subsystems_with_drone_quantities(self):
        self.filter.check_rig_slots = True
        self.filter.check_subsystems = True
        self.filter.check_drone_bay = True
        self.requirements = {
            100: {1: Counter({
                ("RigSlot", 400): 1, ("SubSystemSlot", 401): 1, ("DroneBay", 500): 5,
            })},
        }
        self.asset(10, 100, "Hangar", 50)
        self.asset(11, 400, "RigSlot2", 10)
        self.asset(12, 401, "SubSystemBay", 10)
        self.asset(13, 500, "Cargo", 10, quantity=5)
        self.asset(14, 500, "DroneBay", 10, quantity=2)
        self.assertEqual(self.audit()[self.user1.pk], {"message": "40%", "check": False})

        self.asset(15, 500, "DroneBay", 10)
        self.assertEqual(self.audit()[self.user1.pk], {"message": "50%", "check": True})

        self.asset(16, 401, "SubSystemSlot3", 10)
        self.assertEqual(self.audit()[self.user1.pk], {"message": "60%", "check": True})

        self.asset(17, 500, "DroneBay", 10, quantity=2)
        self.assertEqual(self.audit()[self.user1.pk], {"message": "100%", "check": True})

    @skipUnless(not apps.is_installed("fittings"), "requires Fittings to be absent")
    def test_missing_optional_app_fails_closed(self):
        self.assertFalse(self.filter.process_filter(self.user1))


@skipUnless(apps.is_installed("fittings"), "requires the optional Fittings app")
class TestFittingsIntegration(CorptoolsTestCase):
    def test_django_admin_filter_checks_the_current_doctrine_fittings(self):
        from eve_sde.models import ItemGroup, ItemType
        from fittings.models import Doctrine, Fitting, FittingItem

        group = ItemGroup.objects.create(
            id=1, name="Test group", published=True, anchorable=False,
            anchored=False, fittable_non_singleton=False, use_base_price=False,
        )
        hull = ItemType.objects.create(id=100, name="Hull", group=group, published=True)
        module = ItemType.objects.create(id=200, name="Module", group=group, published=True)
        doctrine = Doctrine.objects.create(name="Fleet")
        fit = Fitting.objects.create(name="Doctrine fit", ship_type=hull, ship_type_type_id=hull.pk)
        alternate = Fitting.objects.create(name="Alternate fit", ship_type=hull, ship_type_type_id=hull.pk)
        empty_fit = Fitting.objects.create(name="Empty fit", ship_type=hull, ship_type_type_id=hull.pk)
        doctrine.fittings.add(fit, alternate, empty_fit)
        FittingItem.objects.create(fit=fit, flag="HiSlot0", type_id=module.pk, type_fk=module)
        FittingItem.objects.create(fit=fit, flag="MedSlot0", type_id=module.pk, type_fk=module)
        FittingItem.objects.create(fit=alternate, flag="HiSlot0", type_id=module.pk, type_fk=module)
        FittingItem.objects.create(fit=alternate, flag="HiSlot1", type_id=module.pk, type_fk=module)
        CharacterAsset.objects.create(
            character=self.ca2, singleton=True, item_id=10, type_id=hull.pk,
            location_flag="Hangar", location_id=50, location_type="item", quantity=1,
        )
        CharacterAsset.objects.create(
            character=self.ca2, singleton=True, item_id=11, type_id=module.pk,
            location_flag="HiSlot7", location_id=10, location_type="item", quantity=1,
        )
        config = {
            "name": "Fleet ships", "description": "Check high slots", "check_high_slots": True,
            "doctrine_id": doctrine.pk, "minimum_compliance": 100,
        }
        form = DoctrineFitFilterForm(data=config)
        self.assertTrue(form.is_valid(), form.errors)
        doctrine_filter = form.save()
        self.assertEqual(DoctrineFitFilterForm(instance=doctrine_filter)["doctrine_id"].value(), doctrine.pk)
        self.assertFalse(DoctrineFitFilterForm(data={**config, "fitting_id": fit.pk}).is_valid())
        self.assertFalse(DoctrineFitFilterForm(data={**config, "check_high_slots": False}).is_valid())
        if apps.is_installed("securegroups"):
            from django.contrib import admin
            from securegroups.models import SmartFilter

            self.assertTrue(admin.site.is_registered(DoctrineFitFilter))
            self.assertEqual(SmartFilter.objects.get().filter_object, doctrine_filter)
        self.assertTrue(doctrine_filter.process_filter(self.user1))
        doctrine.fittings.remove(fit)
        self.assertEqual(doctrine_filter.audit_filter([self.user1])[self.user1.pk],
                         {"message": "50%", "check": False})
        doctrine.fittings.remove(alternate)
        self.assertFalse(doctrine_filter.process_filter(self.user1))

        form = DoctrineFitFilterForm(data={**config, "doctrine_id": "", "fitting_id": fit.pk})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertTrue(form.save().process_filter(self.user1))

        for item_id, fitting_flag, asset_flag, quantity in (
            (12, "RigSlot0", "RigSlot2", 1),
            (13, "SubSystemSlot0", "SubSystemSlot3", 1),
            (14, "DroneBay", "DroneBay", 5),
        ):
            FittingItem.objects.create(
                fit=fit, flag=fitting_flag, type_id=module.pk, type_fk=module, quantity=quantity,
            )
            CharacterAsset.objects.create(
                character=self.ca2, singleton=True, item_id=item_id, type_id=module.pk,
                location_flag=asset_flag, location_id=10, location_type="item", quantity=quantity,
            )
        form = DoctrineFitFilterForm(data={
            **config, "doctrine_id": "", "fitting_id": fit.pk, "check_high_slots": False,
            "check_rig_slots": True, "check_subsystems": True, "check_drone_bay": True,
        })
        self.assertTrue(form.is_valid(), form.errors)
        self.assertTrue(form.save().process_filter(self.user1))
