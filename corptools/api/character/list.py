# Standard Library
from typing import List

# Third Party
from ninja import NinjaAPI

# Django
from django.db.models import Exists, F, OuterRef, Q

# Alliance Auth
from allianceauth.eveonline.models import EveCharacter

# AA Example App
from corptools import models
from corptools.api import schema
from corptools.api.helpers import add_unavailable_character_status, pending_group_join_requests
from corptools.managers import unlinked_character_records


class ListApiEndpoints:

    tags = ["Account"]

    def __init__(self, api: NinjaAPI):

        @api.get(
            "account/list",
            response={200: List[schema.AccountStatus], 403: str},
            tags=self.tags
        )
        def get_account_list(request, orphans=False):
            visible = models.CharacterAudit.objects.visible_eve_characters(request.user)
            pending_requests = pending_group_join_requests(request.user).filter(
                user_id=OuterRef("character_ownership__user_id"),
            )
            characters = EveCharacter.objects.annotate(
                pending_group_applicant=Exists(pending_requests),
            ).filter(
                Q(pk__in=visible.order_by().values("pk")) | Q(pending_group_applicant=True),
                character_id=F(
                    "character_ownership__user__profile__main_character__character_id")
            ).select_related(
                'character_ownership',
                'character_ownership__user__profile',
                'character_ownership__user__profile__main_character',
                'characteraudit'
            ).prefetch_related(
                'character_ownership__user__character_ownerships',
                'character_ownership__user__character_ownerships__character',
                'character_ownership__user__character_ownerships__character__characteraudit'
            )

            character_ids = []
            output = {}
            account_mains = {}
            for char in characters:
                main = char.character_ownership.user.profile.main_character
                account_mains[char.character_ownership.user_id] = main.character_id
                for c in char.character_ownership.user.character_ownerships.all():
                    if char.character_id not in output:
                        output[main.character_id] = {
                            "main": main,
                            "pending_group_applicant": char.pending_group_applicant,
                            "characters": [],
                            "biomassed_characters": [],
                        }
                    character_ids.append(c.character.character_id)
                    if c.character.is_biomassed:
                        add_unavailable_character_status(output[main.character_id], c.character)
                        continue
                    active = False
                    try:
                        # active = c.character.characteraudit.is_active()
                        active = c.character.characteraudit.active
                    except models.CharacterAudit.DoesNotExist:
                        pass
                    output[main.character_id]["characters"].append(
                        {
                            "character": c.character,
                            "active": active
                        }
                    )

            for record in unlinked_character_records(
                account_mains.keys(), include_biomassed=True,
            ).order_by("character__character_name"):
                add_unavailable_character_status(output[account_mains[record.user_id]], record.character)
                if record.character.is_biomassed:
                    character_ids.append(record.character.character_id)

            if orphans:
                orphans = models.CharacterAudit.objects.visible_to(
                    request.user).exclude(character__character_id__in=character_ids)\
                    .select_related('character__character_ownership',
                                    'character__character_ownership__user__profile',
                                    'character__character_ownership__user__profile__main_character',
                                    'character__characteraudit')\
                    .prefetch_related('character__character_ownership__user__character_ownerships')\
                    .prefetch_related('character__character_ownership__user__character_ownerships__character')\
                    .prefetch_related('character__character_ownership__user__character_ownerships__character__characteraudit')\

                for char in orphans:
                    if char.character.is_biomassed:
                        account = {"main": char.character, "orphan": True, "characters": []}
                        add_unavailable_character_status(account, char.character)
                        output[char.character.character_id] = account
                        continue
                    try:
                        main = char.character.character_ownership.user.profile.main_character
                        if main.character_id not in output:
                            output[main.character_id] = {
                                "main": main,
                                "characters": [{
                                    "character": main,
                                    "active": False
                                }]
                            }
                        active = False
                        try:
                            # active = char.character.characteraudit.is_active()
                            active = char.character.characteraudit.active
                        except models.CharacterAudit.DoesNotExist:
                            pass
                        output[main.character_id]["characters"].append(
                            {
                                "character": char.character,
                                "active": active
                            }
                        )
                    except Exception:
                        main = char.character
                        active = False
                        try:
                            active = char.character.characteraudit.is_active()
                        except models.CharacterAudit.DoesNotExist:
                            pass
                        output[main.character_id] = {
                            "main": main,
                            "orphan": True,
                            "characters": [{
                                "character": char.character,
                                "active": active
                            }]
                        }

            return list(output.values())
