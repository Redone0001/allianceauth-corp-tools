"""Populate the legacy CorpTools item tables from the installed EVE SDE."""

from itertools import islice

from eve_sde.models import ItemCategory, ItemGroup, ItemType, TypeDogma

from django.db import connection, transaction
from django.utils.translation import override

from corptools import app_settings
from corptools.models import (
    EveItemCategory, EveItemDogmaAttribute, EveItemGroup, EveItemType,
)


def _batches(rows):
    size = app_settings.CT_DB_BULK_CREATE_BATCH_SIZE
    iterator = rows.iterator(chunk_size=size)
    while batch := list(islice(iterator, size)):
        yield batch


def _copy_items(source, target, fields):
    # SQLite and PostgreSQL need a conflict target. MariaDB/MySQL infer it.
    unique_fields = ["pk"] if connection.features.supports_update_conflicts_with_target else None
    count = 0
    for rows in _batches(source.values("pk", *fields)):
        target.objects.bulk_create(
            [target(**row) for row in rows],
            update_conflicts=True, unique_fields=unique_fields, update_fields=fields,
        )
        count += len(rows)
    return count


@transaction.atomic
def import_category(category_id):
    # Legacy names and descriptions are single-language fields.
    with override("en"):
        category = ItemCategory.objects.get(pk=category_id)
        EveItemCategory.objects.update_or_create(
            pk=category.pk, defaults={"name": category.name},
        )
        groups = ItemGroup.objects.filter(category_id=category.pk)
        group_count = _copy_items(groups, EveItemGroup, ["name", "category_id"])
        types = ItemType.objects.filter(group__category_id=category.pk)
        type_count = _copy_items(types, EveItemType, [
            "name", "group_id", "description", "mass", "packaged_volume",
            "portion_size", "volume", "published", "radius",
        ])

    # There is no unique key for legacy dogma. Replace only the imported types.
    EveItemDogmaAttribute.objects.filter(eve_type_id__in=types.values("pk")).delete()
    attributes = TypeDogma.objects.filter(
        item_type__group__category_id=category.pk, dogma_attribute_id__isnull=False,
    ).values_list("item_type_id", "dogma_attribute_id", "value")
    attribute_count = 0
    for rows in _batches(attributes):
        EveItemDogmaAttribute.objects.bulk_create([
            EveItemDogmaAttribute(eve_type_id=type_id, attribute_id=attr_id, value=value)
            for type_id, attr_id, value in rows
        ])
        attribute_count += len(rows)

    return (f"Imported category {category.pk} ({category.name}), {group_count} groups, "
            f"{type_count} types and {attribute_count} dogma attributes.")
