"""Run the production Sentry setup against real WSGI requests and inspect everything it would send."""

import json
import logging
import uuid
from collections.abc import Callable, Iterator

import pytest
import sentry_sdk
from django.core.handlers.wsgi import WSGIHandler
from django.core.signals import request_finished, request_started
from django.db import close_old_connections
from django.http import HttpRequest
from django.test import RequestFactory

from apps.account.models import User
from apps.config.sentry import init_sentry
from apps.mcp.services.tool_registry import McpToolRegistry
from apps.mcp.tests.conftest import CapturingTransport

logger = logging.getLogger("apps.tests.sentry")


def _private(name: str) -> str:
    # Put together at runtime: a literal would be sent along as the source line of a stack frame.
    return f"private-{name}"


@pytest.fixture
def sentry() -> Iterator[CapturingTransport]:
    transport = CapturingTransport()
    # What Django's own test client does, or the connection with the test's transaction is closed.
    request_started.disconnect(close_old_connections)
    request_finished.disconnect(close_old_connections)
    init_sentry(dsn="https://public@sentry.invalid/1", transport=transport, traces_sample_rate=1.0)
    yield transport
    sentry_sdk.get_client().close()
    sentry_sdk.get_global_scope().set_client(None)
    request_started.connect(close_old_connections)
    request_finished.connect(close_old_connections)


@pytest.fixture
def wsgi(settings: object) -> Callable[..., int]:
    settings.ALLOWED_HOSTS = ["testserver"]

    def _request(method: str, path: str, body: str = "", content_type: str = "application/json", **meta: str) -> int:
        environ = RequestFactory().generic(method, path, body, content_type, **meta).environ
        status: list[str] = []
        response = WSGIHandler()(environ, lambda line, headers, exc_info=None: status.append(line))
        b"".join(response)
        response.close()
        return int(status[0].split()[0])

    return _request


def _call_tool(wsgi: Callable[..., int], token: str) -> int:
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "list_rooms", "arguments": {"note": _private("argument")}},
    }
    return wsgi("POST", f"/mcp?q={_private('query')}", json.dumps(body), HTTP_AUTHORIZATION=f"Bearer {token}")


@pytest.mark.django_db
class TestSentryPrivacy:
    def test_successful_call_sends_no_trace(
        self, sentry: CapturingTransport, wsgi: Callable[..., int], raw_token: str
    ) -> None:
        assert _call_tool(wsgi, raw_token) == 200

        assert sentry.of_type("span", "transaction", "log") == ""
        assert raw_token not in sentry.sent()

    def test_failing_call_sends_a_scrubbed_error(
        self,
        sentry: CapturingTransport,
        wsgi: Callable[..., int],
        raw_token: str,
        mcp_user: User,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        def _fail(**kwargs: object) -> dict:
            private_local = _private("local")
            logger.info("before the failure %s", _private("breadcrumb"))
            raise RuntimeError(private_local + _private("message"))

        monkeypatch.setattr(McpToolRegistry, "call", _fail)

        assert _call_tool(wsgi, raw_token) == 200

        event = sentry.of_type("event")
        assert "MCP tool %s failed" in event
        assert raw_token not in sentry.sent()
        for name in ("argument", "query", "local", "message", "breadcrumb"):
            assert _private(name) not in sentry.sent()
        assert sentry.of_type("span", "transaction", "log") == ""

    def test_crash_outside_the_tool_sends_a_scrubbed_error(
        self,
        sentry: CapturingTransport,
        wsgi: Callable[..., int],
        raw_token: str,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        def _crash(header: str) -> None:
            raise RuntimeError(header)

        monkeypatch.setattr("apps.mcp.services.token_service.McpTokenService.authenticate", _crash)

        assert _call_tool(wsgi, raw_token) == 500

        assert "RuntimeError" in sentry.of_type("event")
        assert raw_token not in sentry.sent()
        assert _private("argument") not in sentry.sent()
        assert sentry.of_type("span", "transaction", "log") == ""

    @pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS"])
    def test_other_methods_on_mcp_paths_send_no_trace(
        self, sentry: CapturingTransport, wsgi: Callable[..., int], raw_token: str, method: str
    ) -> None:
        wsgi(method, "/mcp/tokens/", HTTP_AUTHORIZATION=f"Bearer {raw_token}")

        assert sentry.of_type("span", "transaction") == ""
        assert raw_token not in sentry.sent()

    def test_traces_carry_no_credentials_or_body(self, sentry: CapturingTransport, wsgi: Callable[..., int]) -> None:
        wsgi(
            "GET",
            f"/account/login/?token={_private('query')}",
            HTTP_AUTHORIZATION=f"Bearer {_private('header')}",
            HTTP_COOKIE=f"sessionid={_private('cookie')}",
        )

        spans = sentry.of_type("span")
        assert "/account/login/" in spans
        for name in ("query", "header", "cookie"):
            assert _private(name) not in sentry.sent()

    def test_error_events_carry_no_credentials_body_or_secret_keys(
        self, sentry: CapturingTransport, wsgi: Callable[..., int], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _crash(*args: object, **kwargs: object) -> None:
            api_token = _private("local")
            logger.info("breadcrumb", extra={"token": _private("breadcrumb")})
            logger.error("logged", extra={"password": _private("extra")})
            raise RuntimeError(len(api_token))

        monkeypatch.setattr("apps.account.views.LogInUserView.post", _crash)
        monkeypatch.setattr("django.middleware.csrf.CsrfViewMiddleware.process_view", lambda *args: None)

        status = wsgi(
            "POST",
            "/account/login/",
            f"password={_private('body')}",
            "application/x-www-form-urlencoded",
            HTTP_AUTHORIZATION=f"Bearer {_private('header')}",
        )

        assert status == 500
        events = sentry.of_type("event")
        assert "RuntimeError" in events
        assert "logged" in events
        for name in ("local", "breadcrumb", "extra", "body", "header"):
            assert _private(name) not in sentry.sent()
        assert sentry.of_type("log") == ""

    @pytest.mark.parametrize(
        "path",
        [
            "/account/reset-password/MQ/{secret}/",
            "/account/reset-password/MQ/{secret}",
            "/room/share/{secret}/",
            "/account/login/?next=/account/reset-password/MQ/{secret}/",
            "/account/login/?next=%2Froom%2Fshare%2F{secret}%2F",
            "/account/register/?guest_token={secret}",
            "/account/notifications/payment-reminder/unsubscribe/?token={secret}",
            "/room/{room}/dashboard",
            "/account/register/?room_slug={room}",
        ],
    )
    def test_secrets_in_urls_reach_neither_errors_nor_traces(
        self, sentry: CapturingTransport, wsgi: Callable[..., int], monkeypatch: pytest.MonkeyPatch, path: str
    ) -> None:
        secret = _private("url")
        room = str(uuid.uuid4())
        url = path.format(secret=secret, room=room)

        def _crash(middleware: object, request: HttpRequest, *args: object) -> None:
            logger.info("visiting %s", request.get_full_path(), extra={"url": request.build_absolute_uri()})
            logger.error("failed on %s", request.path)
            share_hash = _private("url")
            message = f"{request.get_full_path()} {len(share_hash)}"
            raise RuntimeError(message)

        monkeypatch.setattr("django.middleware.csrf.CsrfViewMiddleware.process_view", _crash)

        wsgi("GET", url, HTTP_REFERER=f"http://testserver{url}")

        assert sentry.of_type("span")
        assert sentry.of_type("event")
        assert secret not in sentry.sent()
        assert room not in sentry.sent()
