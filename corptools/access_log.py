from functools import wraps

from django.http import HttpResponse
from django.urls import URLPattern

from allianceauth.services.hooks import get_extension_logger

logger = get_extension_logger(__name__)

AUDIT_API_PREFIXES = ("account/", "corp/", "corporation/", "dash/", "dashboard/", "extra/")
MENU_API_PATHS = {"account/menu", "corp/menu"}


def _log_access(request, event):
    logger.info(
        "event=%s user_id=%s username=%r path=%r",
        event, request.user.pk, request.user.get_username(), request.path,
    )


def log_audit_page(view):
    """Log page requests, including HEAD requests from in-app navigation."""
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        response = HttpResponse() if request.method == "HEAD" else view(request, *args, **kwargs)
        if request.method in ("GET", "HEAD") and response.status_code == 200 and request.user.is_authenticated:
            _log_access(request, "audit_page")
        return response

    return wrapped


def _log_api_read(view, method):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        response = view(request, *args, **kwargs)
        if request.method == method and 200 <= response.status_code < 300 and request.user.is_authenticated:
            _log_access(request, "audit_api")
        return response

    return wrapped


def audit_api_urls(urls):
    """Wrap audit data routes at the HTTP response boundary."""
    patterns, app_name, namespace = urls
    logged_patterns = []
    for pattern in patterns:
        route = str(pattern.pattern).strip("/")
        if isinstance(pattern, URLPattern) and (
            route.startswith(AUDIT_API_PREFIXES) and route not in MENU_API_PATHS
            or pattern.name == "get_fitting_skills"
        ):
            # The fitting check submits an input fit and reads the account's skills.
            method = "POST" if pattern.name == "get_fitting_skills" else "GET"
            pattern = URLPattern(
                pattern.pattern, _log_api_read(pattern.callback, method), pattern.default_args, pattern.name,
            )
        logged_patterns.append(pattern)
    return logged_patterns, app_name, namespace
