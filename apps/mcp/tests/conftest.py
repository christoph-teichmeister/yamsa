import json
from collections.abc import Callable, Iterator

import pytest
import sentry_sdk
from django.core.cache import cache
from django.core.handlers.wsgi import WSGIHandler
from django.core.signals import request_finished, request_started
from django.db import close_old_connections
from django.http import HttpResponse
from django.test import RequestFactory
from django.test.client import Client
from django.urls import reverse
from sentry_sdk.envelope import Envelope
from sentry_sdk.transport import Transport

from apps.account.models import User
from apps.account.tests.factories import UserFactory
from apps.config.sentry import init_sentry
from apps.mcp.models import McpToken


class CapturingTransport(Transport):
    def __init__(self) -> None:
        super().__init__()
        self.items: list[tuple[str, str]] = []

    def capture_envelope(self, envelope: Envelope) -> None:
        self.items.append(("envelope_header", json.dumps(envelope.headers, default=str)))
        for item in envelope.items:
            self.items.append((item.type, item.payload.get_bytes().decode()))

    def of_type(self, *types: str) -> str:
        sentry_sdk.flush()
        return "\n".join(payload for item_type, payload in self.items if item_type in types)

    def sent(self) -> str:
        sentry_sdk.flush()
        return "\n".join(payload for _, payload in self.items)


@pytest.fixture(autouse=True)
def _clear_rate_limit() -> None:
    cache.clear()


@pytest.fixture
def mcp_user(db: None) -> User:
    return UserFactory(mcp_enabled=True)


@pytest.fixture
def raw_token(mcp_user: User) -> str:
    return McpToken.issue(user=mcp_user, name="test", lifetime_days=30)[1]


@pytest.fixture
def post_mcp(client: Client, raw_token: str) -> Callable[..., HttpResponse]:
    def _post(method: str, params: dict | None = None, *, token: str | None = None, **headers: str) -> HttpResponse:
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
        headers.setdefault("authorization", f"Bearer {raw_token if token is None else token}")
        return client.post(reverse("mcp:endpoint"), json.dumps(body), content_type="application/json", headers=headers)

    return _post


@pytest.fixture
def call_tool(post_mcp: Callable[..., HttpResponse]) -> Callable[..., dict]:
    def _call(name: str, arguments: dict | None = None, **kwargs: str) -> dict:
        response = post_mcp("tools/call", {"name": name, "arguments": arguments or {}}, **kwargs)
        assert response.status_code == 200
        return response.json()

    return _call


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
