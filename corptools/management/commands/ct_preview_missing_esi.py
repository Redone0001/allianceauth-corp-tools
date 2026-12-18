from itertools import groupby

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from corptools.api.helpers import unlinked_character_records


class Command(BaseCommand):
    help = "Report accounts with previously linked characters missing ESI ownership."

    def handle(self, *args, **options):
        user_ids = get_user_model().objects.order_by().values("pk")
        records = unlinked_character_records(user_ids).select_related(
            "user__profile__main_character",
        ).order_by("user__username", "user_id", "character__character_name")

        account_count = 0
        character_count = 0
        for _, account_records in groupby(records.iterator(), key=lambda record: record.user_id):
            missing = list(account_records)
            user = missing[0].user
            profile = getattr(user, "profile", None)
            main = getattr(profile, "main_character", None)
            account_state = "active" if user.is_active else "inactive"
            main_name = main.character_name if main else "No main character"
            self.stdout.write(f"{user.username} ({account_state}) | {main_name}")
            for record in missing:
                character = record.character
                self.stdout.write(f"  {character.character_name} ({character.character_id})")
            account_count += 1
            character_count += len(missing)

        self.stdout.write(f"Total: {account_count} account(s), {character_count} character(s) with missing ESI.")
