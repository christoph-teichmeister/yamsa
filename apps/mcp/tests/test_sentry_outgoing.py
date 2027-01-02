"""A web push endpoint is a secret: whoever knows it can address the subscription."""

import logging
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
import requests

from apps.mcp.tests.conftest import CapturingTransport

logger = logging.getLogger("apps.tests.sentry")


def _private(name: str) -> str:
    # Put together at runtime: a literal would be sent along as the source line of a stack frame.
    return f"private-{name}"


class _PushService(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        self.server.headers_seen.update(name.lower() for name in self.headers)
        self.send_response(201)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def push_service() -> Iterator[HTTPServer]:
    server = HTTPServer(("127.0.0.1", 0), _PushService)
    server.headers_seen = set()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.mark.django_db
def test_outgoing_requests_keep_only_the_host_and_send_no_trace_headers(
    sentry: CapturingTransport,
    wsgi: Callable[..., int],
    push_service: HTTPServer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = _private("endpoint")
    url = f"http://127.0.0.1:{push_service.server_port}"

    def _push(*args: object) -> None:
        requests.post(f"{url}/wpush/v2/{secret}?sig={secret}#{secret}", timeout=5)
        logger.error("after the push")

    monkeypatch.setattr("django.middleware.csrf.CsrfViewMiddleware.process_view", _push)

    wsgi("GET", "/account/login/")

    assert f"POST {url}/[Filtered]" in sentry.of_type("span")
    assert f"{url}/[Filtered]" in sentry.of_type("event")
    assert secret not in sentry.sent()
    assert "content-length" in push_service.headers_seen
    assert not {"sentry-trace", "baggage"} & push_service.headers_seen


@pytest.mark.django_db
def test_error_events_carry_no_frame_locals_cookies_or_failed_urls(
    sentry: CapturingTransport, wsgi: Callable[..., int], monkeypatch: pytest.MonkeyPatch
) -> None:
    def _crash(*args: object) -> None:
        # What the subscription views and the send service hold while they work.
        post_data = {"subscription": {"endpoint": _private("endpoint"), "keys": {"auth": _private("key")}}}
        # Nothing listens on port 1: urllib3 quotes the path it could not reach.
        requests.post(f"http://127.0.0.1:1/wpush/{_private('path')}?sig={len(post_data)}", timeout=5)

    monkeypatch.setattr("django.middleware.csrf.CsrfViewMiddleware.process_view", _crash)

    wsgi("GET", "/account/login/", HTTP_COOKIE=f"other={_private('cookie')}")

    assert "ConnectionError" in sentry.of_type("event")
    for name in ("endpoint", "key", "path", "cookie"):
        assert _private(name) not in sentry.sent()


@pytest.mark.django_db
def test_logged_urls_and_endpoints_are_filtered(
    sentry: CapturingTransport, wsgi: Callable[..., int], monkeypatch: pytest.MonkeyPatch
) -> None:
    def _log(*args: object) -> None:
        url = f"HTTPS://user:{_private('password')}@push.example.com:99999/wpush/{_private('path')}"
        subscription = {"keys": {"auth": _private("auth"), "p256dh": _private("p256dh")}}
        logger.info("subscription %s", subscription, extra={"subscription": subscription})
        logger.info("breadcrumb %s", url)
        logger.error("push to %s failed", url, extra={"endpoint": _private("extra"), "p256dh": _private("key")})
        message = f"Failed to parse: {url}"
        raise ValueError(message)

    monkeypatch.setattr("django.middleware.csrf.CsrfViewMiddleware.process_view", _log)

    wsgi("GET", "/account/login/")

    events = sentry.of_type("event")
    assert "ValueError" in events
    assert "HTTPS://push.example.com:99999/[Filtered]" in events
    for name in ("path", "password", "auth", "p256dh", "extra", "key"):
        assert _private(name) not in sentry.sent()
