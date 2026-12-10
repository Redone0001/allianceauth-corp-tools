# Standard Library
from typing import List

# Third Party
from ninja import NinjaAPI

# Django
from django.shortcuts import get_object_or_404

# Alliance Auth
from allianceauth.services.hooks import get_extension_logger

# AA Example App
from corptools import models
from corptools.api import schema
from corptools.api.helpers import resolve_character
from corptools.task_helpers.char_tasks import update_character_mail_body

logger = get_extension_logger(__name__)


class InteractionApiEndpoints:

    tags = ["Account"]

    def __init__(self, api: NinjaAPI):
        @api.get(
            "account/{character_id}/contacts",
            response={200: List[schema.Contact], 403: str},
            tags=self.tags
        )
        def get_character_contacts(request, character_id: int):
            err, main, characters = resolve_character(request, character_id)
            if err:
                return err

            contacts = models.CharacterContact.objects\
                .filter(character__character__in=characters)\
                .select_related('character__character', 'contact_name') \
                .prefetch_related('labels')

            output = []

            for c in contacts:
                labels = []
                for _l in c.labels.all():
                    labels.append({
                        "value": _l.label_id,
                        "label": _l.label_name
                    })
                output.append({
                    "character": c.character.character,
                    "contact": {
                        "id": c.contact_id,
                        "name": c.contact_name.name,
                        "cat": c.contact_type
                    },
                    "standing": c.standing,
                    "labels": labels,
                    "blocked": c.blocked,
                    "watched": c.watched,

                })

            return output

        @api.get(
            "account/{character_id}/mail",
            response={200: List[schema.CharacterMail], 403: str},
            tags=self.tags,
            by_alias=True,
        )
        def get_character_mail(request, character_id: int):
            err, main, characters = resolve_character(request, character_id)
            if err:
                return err

            mail = models.MailMessage.objects.filter(
                character__character__in=characters
            ).select_related(
                'character__character', 'from_name'
            ).prefetch_related(
                "labels",
                "recipients",
                "recipients__recipient_name"
            ).order_by("-timestamp")

            output = []

            for m in mail:

                _r = []
                for r in m.recipients.all():
                    if r.recipient_name:
                        _r.append(f"{r.recipient_name.name}")
                    else:
                        _r.append(f"{r.recipient_id} ({r.recipient_type})")

                _l = []
                _from_ret = m.from_name.name if m.from_name else m.from_id
                for __l in m.labels.all():
                    _l.append(
                        __l.label_name if __l.label_name else __l.label_id)

                _m = {
                    "character": m.character.character.character_name,
                    "character_id": m.character.character.character_id,
                    "mail_id": m.mail_id,
                    "subject": m.subject,
                    "from": f"{_from_ret}",
                    "recipients": _r,
                    "labels": _l,
                    "timestamp": m.timestamp

                }

                output.append(_m)

            return output

        @api.get(
            "account/{character_id}/mail/{mail_id}",
            response={200: schema.MailBody, 403: str, 404: schema.ErrorDetail},
            tags=self.tags
        )
        def get_mail_message_request(request, character_id: int, mail_id: int):
            err, _, characters = resolve_character(request, character_id)
            if err:
                return err
            if character_id == 0:
                character_id = request.user.profile.main_character.character_id

            msg = get_object_or_404(
                models.MailMessage,
                character__character__in=characters,
                character__character__character_id=character_id,
                mail_id=mail_id,
            )

            # Loading an authorized message can fill its local cache on demand.
            if not msg.body:
                try:
                    updated_msg = update_character_mail_body(
                        character_id=character_id, mail_message=msg)
                    # The fetch can return False when no ESI token is available.
                    if updated_msg and updated_msg.body:
                        updated_msg.save(update_fields=["body"])
                        msg = updated_msg
                except Exception:
                    logger.error("failed to fetch mail")
            body = msg.body or ""
            return 200, {"body": body.replace("size=", "_size_=").replace("color=", "_color_=")}

        @api.get(
            "account/{character_id}/notifications",
            response={200: List[schema.CharacterNotification], 403: str},
            tags=self.tags
        )
        def get_character_notifications(request, character_id: int):
            err, main, characters = resolve_character(request, character_id)
            if err:
                return err

            notes = models.Notification.objects\
                .filter(character__character__in=characters)\
                .select_related('character__character', 'notification_text').order_by('-timestamp')[:5000]

            output = []

            for n in notes:
                output.append({
                    "character": n.character.character,
                    "notification_text": n.notification_text.notification_text,
                    "notification_type": n.notification_type,
                    "timestamp": n.timestamp,
                    "is_read": True if n.is_read else False,
                })

            return output
