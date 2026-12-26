from requests.exceptions import RequestException

from django.core.management.base import BaseCommand, CommandError

from corptools.tasks import update_all_raw_minerals


class Command(BaseCommand):
    help = "Update Jita weighted average buy prices for SDE category 4."

    def handle(self, *args, **options):
        try:
            return update_all_raw_minerals()
        except (RequestException, ValueError) as exc:
            raise CommandError(f"Could not import Jita prices: {exc}") from exc
