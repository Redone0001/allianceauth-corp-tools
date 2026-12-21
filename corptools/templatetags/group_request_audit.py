from itertools import chain

from django import template
from django.conf import settings

from corptools.api.helpers import audit_account_mains

register = template.Library()


@register.inclusion_tag("corptools/group_audit_links.html", takes_context=True)
def group_request_audit_links(context):
    requests = chain(context["acceptrequests"], context["leaverequests"])
    return _audit_links(context, ((item.pk, item.main_char) for item in requests))


@register.inclusion_tag("corptools/group_audit_links.html", takes_context=True)
def group_member_audit_links(context):
    members = ((member["user"].pk, member["main_char"]) for member in context["members"])
    return _audit_links(context, members, group=context["group"])


def _audit_links(context, rows, group=None):
    if not getattr(settings, "CT_GROUP_MANAGEMENT_AUDIT_LINKS", True):
        return {}

    user = context["request"].user
    if not user.has_perm("corptools.view_characteraudit"):
        return {}

    characters = {key: main for key, main in rows if main is not None}
    if not characters:
        return {}

    main_ids = {character.pk for character in characters.values()}
    visible_ids = set(audit_account_mains(user).filter(pk__in=main_ids).values_list("pk", flat=True))
    return {
        "group": group,
        "table_type": "member" if group else "request",
        "audit_links": {
            key: character.character_id
            for key, character in characters.items()
            if character.pk in visible_ids
        },
    }
