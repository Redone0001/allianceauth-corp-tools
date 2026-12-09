from itertools import chain

from django import template
from django.conf import settings
from django.db.models import F

from corptools.api.helpers import pending_group_join_requests
from corptools.models import CharacterAudit

register = template.Library()


@register.inclusion_tag("corptools/group_request_audit_links.html", takes_context=True)
def group_request_audit_links(context):
    if not getattr(settings, "CT_GROUP_MANAGEMENT_AUDIT_LINKS", True):
        return {}

    user = context["request"].user
    if not user.has_perm("corptools.view_characteraudit"):
        return {}

    characters = {}
    for group_request in chain(context["acceptrequests"], context["leaverequests"]):
        main_character = group_request.main_char
        if main_character is not None:
            characters[group_request.pk] = main_character

    if not characters:
        return {}

    main_ids = {character.pk for character in characters.values()}
    visible_ids = set(CharacterAudit.objects.visible_eve_characters(user).filter(
        pk__in=main_ids,
    ).values_list("pk", flat=True))
    visible_ids.update(pending_group_join_requests(user).filter(
        user__profile__main_character_id__in=main_ids - visible_ids,
        user__character_ownerships__character_id=F("user__profile__main_character_id"),
    ).values_list("user__profile__main_character_id", flat=True))

    return {"audit_links": {
        request_id: character.character_id
        for request_id, character in characters.items()
        if character.pk in visible_ids
    }}
