"""What the Sentry SDK is allowed to collect.

Since sentry-sdk 3 every data category is on unless it is switched off here, and the SDK no longer
ships an event scrubber. A new SDK option or integration has to be checked against this module.
"""

import logging
import re
from functools import partial

import sentry_sdk
from sentry_sdk.integrations.django import DjangoIntegration
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.integrations.unraisablehook import UnraisablehookIntegration
from sentry_sdk.utils import AnnotatedValue

from apps.mcp.sentry_scrubbing import is_mcp_path, scrub_mcp_event

# Matched as substrings of the key names in `extra` and breadcrumb data only; headers and query
# parameters go through the SDK's own list.
SENSITIVE_TERMS = (
    "password",
    "passwd",
    "secret",
    "api_key",
    "apikey",
    "auth",
    "credentials",
    "mysql_pwd",
    "privatekey",
    "private_key",
    "token",
    "session",
    "cookie",
    "csrf",
    "xsrf",
    "forwarded_for",
    "connect.sid",
    "phpsessid",
    "symfony",
    "share_hash",
    "endpoint",
    "p256dh",
)

# Whatever grants access by being known. URLs turn up in many places (request, Referer, breadcrumbs,
# log messages, exception values, span attributes), also percent-encoded inside `?next=`.
SECRETS_IN_TEXT = re.compile(
    r"(?P<prefix>(?:reset-password|room(?:/|%2F)share)(?:/|%2F)|token(?:=|%3D)|(?:auth|p256dh)['\"]: ['\"])[^?&#\s'\"]+"
    # Room slugs: enough to join a room or to log in as one of its guests.
    r"|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    re.IGNORECASE,
)
# The path of a web push endpoint is the subscription's secret, and its host is whatever the browser
# picked. So every outgoing request, and every full URL in a log or exception message, loses everything
# after its host, whoever it goes to.
OUTGOING_PATH = re.compile(r"(https?://)(?:[^/?#\s@]*@)?([^/?#\s]+)[/?#]\S*", re.IGNORECASE)
# urllib3 quotes the path it failed on in the exception message, without the host.
URL_IN_ERROR = re.compile(r"(with url: )\S+")
# URL kwargs and push subscription fields, wherever they turn up as dict keys.
SECRET_URL_KWARGS = ("token", "guest_token", "share_hash", "endpoint", "auth", "p256dh")

DATA_COLLECTION = {
    "user_info": True,
    # Any cookie but the few the SDK knows by name would be sent in plain text.
    "cookies": {"mode": "off"},
    # POST forms carry passwords under names no key list reliably matches, so no body is sent at all.
    "http_bodies": [],
    "database_query_data": False,
    "queues": False,
    "graphql": {"document": False, "variables": False},
    "gen_ai": {"inputs": False, "outputs": False},
    "mcp": {"inputs": False, "outputs": False},
    # Locals hold parsed request bodies and push subscriptions in nested dicts no key list reaches.
    "stack_frame_variables": False,
}


def _filter_keys(data: object) -> None:
    if not isinstance(data, dict):
        return
    for key in data:
        if any(term in str(key).lower() for term in SENSITIVE_TERMS):
            data[key] = "[Filtered]"


def _scrub_secrets(data: object, *, strip_urls: bool = False) -> object:
    if isinstance(data, str):
        if strip_urls:
            data = OUTGOING_PATH.sub(r"\1\2/[Filtered]", data)
        data = URL_IN_ERROR.sub(r"\1[Filtered]", data)
        return SECRETS_IN_TEXT.sub(lambda match: f"{match['prefix'] or ''}[Filtered]", data)
    if isinstance(data, dict):
        return {
            key: "[Filtered]" if key in SECRET_URL_KWARGS else _scrub_secrets(value, strip_urls=strip_urls)
            for key, value in data.items()
        }
    if isinstance(data, (list, tuple)):
        return [_scrub_secrets(value, strip_urls=strip_urls) for value in data]
    if isinstance(data, AnnotatedValue):
        return AnnotatedValue(_scrub_secrets(data.value, strip_urls=strip_urls), data.metadata)
    return data


def _strip_outgoing_url(data: dict) -> None:
    if "url.full" in data:
        data["url.full"] = OUTGOING_PATH.sub(r"\1\2/[Filtered]", str(data["url.full"]))
    data.pop("url.query", None)
    data.pop("url.fragment", None)


def _before_send_span(span: dict, hint: dict) -> dict:
    attributes = span.get("attributes") or {}
    if attributes.get("sentry.op") == "http.client":
        span["name"] = OUTGOING_PATH.sub(r"\1\2/[Filtered]", span["name"])
        _strip_outgoing_url(attributes)
    return _scrub_secrets(span)


def _before_send(event: dict, hint: dict) -> dict:
    # `extra` and breadcrumb data come from `logging`'s `extra=`, which `data_collection` ignores.
    _filter_keys(event.get("extra"))
    # A truncated breadcrumb list arrives wrapped in an AnnotatedValue.
    breadcrumbs = event.get("breadcrumbs") or {}
    breadcrumbs = getattr(breadcrumbs, "value", breadcrumbs)
    for breadcrumb in breadcrumbs.get("values", []):
        _filter_keys(breadcrumb.get("data"))
        if breadcrumb.get("type") == "http":
            _strip_outgoing_url(breadcrumb.get("data") or {})
    event = _scrub_secrets(scrub_mcp_event(event, hint))
    # What code logs or raises; the URL of the request being handled stays readable.
    for key in ("exception", "logentry", "message", "breadcrumbs", "extra"):
        if key in event:
            event[key] = _scrub_secrets(event[key], strip_urls=True)
    return event


def _traces_sampler(sampling_context: dict, *, sample_rate: float) -> float:
    # Only web requests are traced: a query outside of one would otherwise start a trace of its own.
    # MCP requests are not traced at all, as streamed spans cannot be dropped once they exist.
    environ = sampling_context.get("wsgi_environ")
    if environ is None or is_mcp_path(environ.get("PATH_INFO", "")):
        return 0.0
    parent_sampled = sampling_context.get("parent_sampled")
    return sample_rate if parent_sampled is None else float(parent_sampled)


class PushTracebackFilter(logging.Filter):
    """Keeps push secrets out of Sentry.

    The package logs a failed push with its traceback, whose locals are the subscription secrets and the text of
    the notification. Only the exception type may leave, as a warning (breadcrumb, no event).
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if record.exc_info:
            record.msg = f"{record.msg}: {record.exc_info[0].__name__}"
            record.levelno, record.levelname = logging.WARNING, logging.getLevelName(logging.WARNING)
            record.exc_info = record.exc_text = None
        return True


_push_traceback_filter = PushTracebackFilter()


def init_sentry(*, traces_sample_rate: float, **options: object) -> None:
    logging.getLogger("pwa_courier.notifications").addFilter(_push_traceback_filter)
    sentry_sdk.init(
        integrations=(
            LoggingIntegration(
                level=None,  # no Sentry Logs
                breadcrumb_level=logging.INFO,
                event_level=logging.ERROR,
            ),
            # Cache keys can name users, so the cache is not traced.
            DjangoIntegration(cache_spans=False, middleware_spans=True),
        ),
        disabled_integrations=(UnraisablehookIntegration(),),
        max_breadcrumbs=50,
        debug=False,
        data_collection=DATA_COLLECTION,
        # No trace headers on outgoing requests: a push endpoint's host is chosen by the subscriber.
        trace_propagation_targets=[],
        # On by default: it would attach a stack with its locals to every message event.
        attach_stacktrace=False,
        before_send=_before_send,
        before_send_span=_before_send_span,
        traces_sampler=partial(_traces_sampler, sample_rate=traces_sample_rate),
        **options,
    )
