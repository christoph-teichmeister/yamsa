"""A web push endpoint is a secret: whoever knows it can address the subscription."""

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
import requests

from apps.mcp.tests.conftest import CapturingTransport
from apps.mcp.tests.test_sentry_privacy import _private, logger, sentry, wsgi  # noqa: F401


class _PushService(BaseHTTPRequestHandler):
    headers_seen: list[str] = []

    def do_POST(self) -> None:
        self.headers_seen.extend(name.lower() for name in self.headers)
        self.send_response(201)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def push_service() -> Iterator[str]:
    server = HTTPServer(("127.0.0.1", 0), _PushService)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


@pytest.mark.django_db
def test_outgoing_request_urls_keep_only_the_host(
    sentry: CapturingTransport,  # noqa: F811
    wsgi: object,  # noqa: F811
    push_service: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = _private("endpoint")

    def _push(*args: object) -> None:
        requests.post(f"{push_service}/wpush/v2/{secret}?sig={secret}#{secret}", timeout=5)
        logger.error("after the push")

    monkeypatch.setattr("django.middleware.csrf.CsrfViewMiddleware.process_view", _push)

    wsgi("GET", "/account/login/")

    assert f"POST {push_service}/[Filtered]" in sentry.of_type("span")
    assert f"{push_service}/[Filtered]" in sentry.of_type("event")
    assert secret not in sentry.sent()
    assert not {"sentry-trace", "baggage"} & set(_PushService.headers_seen)


@pytest.mark.django_db
def test_error_events_carry_no_frame_locals(
    sentry: CapturingTransport,  # noqa: F811
    wsgi: object,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _crash(*args: object) -> None:
        # What the subscription views and the send service hold while they work.
        post_data = {"subscription": {"endpoint": _private("endpoint"), "keys": {"auth": _private("key")}}}
        raise RuntimeError(len(post_data))

    monkeypatch.setattr("django.middleware.csrf.CsrfViewMiddleware.process_view", _crash)

    wsgi("GET", "/account/login/")

    assert "RuntimeError" in sentry.of_type("event")
    for name in ("endpoint", "key"):
        assert _private(name) not in sentry.sent()
