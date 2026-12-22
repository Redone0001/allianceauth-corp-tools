# Django
from django import template

# AA Example App
from corptools.models.dashboard_access import has_corp_audit_access

register = template.Library()
register.filter("has_corp_audit_access", has_corp_audit_access)
