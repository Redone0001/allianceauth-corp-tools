from eve_sde.models import ItemCategory

from django.core.management.base import BaseCommand, CommandError

from corptools.tasks import update_category


class Command(BaseCommand):
    help = "Refresh legacy CorpTools item categories from the local EVE SDE."

    def add_arguments(self, parser):
        parser.add_argument("category_ids", nargs="+", type=int)
        parser.add_argument("--inline", action="store_true",
                            help="Run in this console instead of queuing Celery tasks.")

    def handle(self, *args, **options):
        category_ids = list(dict.fromkeys(options["category_ids"]))
        available = ItemCategory.objects.filter(pk__in=category_ids).values_list("pk", flat=True)
        missing = set(category_ids).difference(available)
        if missing:
            raise CommandError(
                f"Categories missing from the local SDE: {', '.join(map(str, sorted(missing)))}. "
                "Check the IDs and run esde_load_sde if needed."
            )

        for category_id in category_ids:
            if options["inline"]:
                self.stdout.write(update_category(category_id))
            else:
                update_category.delay(category_id)
                self.stdout.write(f"Queued category {category_id}.")
