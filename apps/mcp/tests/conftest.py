import json
from collections.abc import Callable

import pytest
from django.core.cache import cache
from django.http import HttpResponse
from django.test.client import Client
from django.urls import reverse

from apps.account.models import User
from apps.account.tests.factories import UserFactory
from apps.mcp.models import McpToken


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
