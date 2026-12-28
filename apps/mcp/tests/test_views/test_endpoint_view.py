import json
import logging
from collections.abc import Callable
from datetime import timedelta
from http import HTTPStatus

import pytest
from django.http import HttpResponse
from django.test.client import Client
from django.urls import reverse
from django.utils import timezone

from apps.account.models import User
from apps.account.tests.factories import GuestUserFactory, SuperuserFactory, UserFactory
from apps.mcp import constants
from apps.mcp.models import McpToken
from apps.mcp.services.room_data_service import McpRoomDataService
from apps.room.models import Room
from apps.room.tests.factories import RoomFactory


def _modern_params(**params: object) -> dict:
    meta = {
        "io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientCapabilities": {},
    }
    return {**params, "_meta": meta}


def _modern_headers(method: str, **headers: str) -> dict:
    return {"mcp-protocol-version": "2026-07-28", "mcp-method": method, **headers}


@pytest.mark.django_db
class TestMcpEndpointView:
    @pytest.mark.parametrize("authorization", ["", "Bearer ", "Bearer yamsa_mcp_nope", "Basic abc"])
    def test_unusable_authorization_is_401(self, post_mcp: Callable[..., HttpResponse], authorization: str) -> None:
        response = post_mcp("tools/list", authorization=authorization)

        assert response.status_code == HTTPStatus.UNAUTHORIZED
        assert response["WWW-Authenticate"].startswith("Bearer")

    @pytest.mark.parametrize("field", ["expires_at", "revoked_at"])
    def test_expired_or_revoked_token_is_401(self, post_mcp: Callable[..., HttpResponse], field: str) -> None:
        post_mcp("tools/list")
        McpToken.objects.update(**{field: timezone.now() - timedelta(seconds=1)})

        assert post_mcp("tools/list").status_code == HTTPStatus.UNAUTHORIZED

    @pytest.mark.parametrize("change", [{"mcp_enabled": False}, {"is_guest": True}])
    def test_flag_off_or_guest_account_is_401(
        self, post_mcp: Callable[..., HttpResponse], mcp_user: User, change: dict
    ) -> None:
        assert post_mcp("tools/list").status_code == HTTPStatus.OK
        User.objects.filter(pk=mcp_user.pk).update(**change)

        assert post_mcp("tools/list").status_code == HTTPStatus.UNAUTHORIZED

    def test_guest_with_a_token_of_its_own_is_401(self, post_mcp: Callable[..., HttpResponse]) -> None:
        guest = GuestUserFactory()
        User.objects.filter(pk=guest.pk).update(mcp_enabled=True)
        _token, raw_token = McpToken.issue(user=guest, name="guest", lifetime_days=30)

        assert post_mcp("tools/list", token=raw_token).status_code == HTTPStatus.UNAUTHORIZED

    def test_session_login_alone_is_not_enough(self, client: Client, mcp_user: User) -> None:
        client.force_login(mcp_user)

        response = client.post(reverse("mcp:endpoint"), "{}", content_type="application/json")

        assert response.status_code == HTTPStatus.UNAUTHORIZED

    def test_csrf_token_is_not_required(self, raw_token: str) -> None:
        client = Client(enforce_csrf_checks=True)

        response = client.post(
            reverse("mcp:endpoint"),
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}),
            content_type="application/json",
            headers={"authorization": f"Bearer {raw_token}"},
        )

        assert response.status_code == HTTPStatus.OK

    def test_foreign_origin_is_403(self, post_mcp: Callable[..., HttpResponse]) -> None:
        response = post_mcp("tools/list", origin="https://evil.example.com")

        assert response.status_code == HTTPStatus.FORBIDDEN

    @pytest.mark.parametrize("origin", ["https://claude.ai", "http://localhost:8002"])
    def test_allowed_origin_passes(self, post_mcp: Callable[..., HttpResponse], origin: str) -> None:
        assert post_mcp("tools/list", origin=origin).status_code == HTTPStatus.OK

    def test_get_is_not_allowed(self, client: Client) -> None:
        assert client.get(reverse("mcp:endpoint")).status_code == HTTPStatus.METHOD_NOT_ALLOWED

    def test_maintenance_answers_503(self, post_mcp: Callable[..., HttpResponse], settings: object) -> None:
        settings.MAINTENANCE = True

        assert post_mcp("tools/list").status_code == HTTPStatus.SERVICE_UNAVAILABLE

    def test_rate_limit_per_token(self, post_mcp: Callable[..., HttpResponse], mcp_user: User) -> None:
        for _ in range(constants.RATE_LIMIT_REQUESTS):
            assert post_mcp("ping").status_code == HTTPStatus.OK

        assert post_mcp("ping").status_code == HTTPStatus.TOO_MANY_REQUESTS
        _token, other = McpToken.issue(user=mcp_user, name="other", lifetime_days=30)
        assert post_mcp("ping", token=other).status_code == HTTPStatus.OK

    def test_legacy_handshake(self, post_mcp: Callable[..., HttpResponse]) -> None:
        response = post_mcp("initialize", {"protocolVersion": "2025-06-18"})

        assert response.json()["result"]["protocolVersion"] == "2025-06-18"
        assert "tools" in response.json()["result"]["capabilities"]
        assert "Mcp-Session-Id" not in response

    def test_notification_is_accepted_without_body(self, client: Client, raw_token: str) -> None:
        response = client.post(
            reverse("mcp:endpoint"),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            content_type="application/json",
            headers={"authorization": f"Bearer {raw_token}"},
        )

        assert response.status_code == HTTPStatus.ACCEPTED
        assert response.content == b""

    def test_tools_list_names_the_three_tools(self, post_mcp: Callable[..., HttpResponse]) -> None:
        tools = post_mcp("tools/list").json()["result"]["tools"]

        assert [tool["name"] for tool in tools] == ["list_rooms", "get_room", "list_expenses"]

    def test_modern_discover(self, post_mcp: Callable[..., HttpResponse]) -> None:
        response = post_mcp("server/discover", _modern_params(), **_modern_headers("server/discover"))

        result = response.json()["result"]
        assert result["resultType"] == "complete"
        assert "2026-07-28" in result["supportedVersions"]

    def test_modern_tool_call_needs_matching_headers(self, post_mcp: Callable[..., HttpResponse]) -> None:
        params = _modern_params(name="list_rooms", arguments={})

        refused = post_mcp("tools/call", params, **_modern_headers("tools/call"))
        accepted = post_mcp("tools/call", params, **_modern_headers("tools/call", **{"mcp-name": "list_rooms"}))

        assert refused.status_code == HTTPStatus.BAD_REQUEST
        assert refused.json()["error"]["code"] == -32020
        assert accepted.json()["result"]["resultType"] == "complete"

    def test_unsupported_protocol_version(self, post_mcp: Callable[..., HttpResponse]) -> None:
        response = post_mcp("tools/list", **{"mcp-protocol-version": "1900-01-01"})

        assert response.status_code == HTTPStatus.BAD_REQUEST
        assert response.json()["error"]["code"] == -32022

    def test_unknown_method(self, post_mcp: Callable[..., HttpResponse]) -> None:
        assert post_mcp("resources/list").json()["error"]["code"] == -32601
        modern = post_mcp("resources/list", _modern_params(), **_modern_headers("resources/list"))
        assert modern.status_code == HTTPStatus.NOT_FOUND

    @pytest.mark.parametrize(
        "body",
        ["not json", "[]", '{"id": 1}', "[" * 100_000, '{"jsonrpc": "2.0", "id": NaN, "method": "ping"}'],
        ids=["text", "list", "no-method", "deeply-nested", "nan-id"],
    )
    def test_malformed_body_is_400(self, client: Client, raw_token: str, body: str) -> None:
        response = client.post(
            reverse("mcp:endpoint"),
            body,
            content_type="application/json",
            headers={"authorization": f"Bearer {raw_token}"},
        )

        assert response.status_code == HTTPStatus.BAD_REQUEST

    @pytest.mark.parametrize("make_user", [UserFactory, SuperuserFactory])
    def test_foreign_room_stays_hidden(
        self, call_tool: Callable[..., dict], post_mcp: Callable[..., HttpResponse], make_user: type
    ) -> None:
        user = make_user(mcp_enabled=True)
        _token, raw_token = McpToken.issue(user=user, name="t", lifetime_days=30)
        owner = UserFactory()
        foreign = RoomFactory(created_by=owner)
        foreign.users.add(owner)

        listed = call_tool("list_rooms", token=raw_token)
        room = call_tool("get_room", {"room_id": str(foreign.slug)}, token=raw_token)
        expenses = call_tool("list_expenses", {"room_id": str(foreign.slug)}, token=raw_token)

        assert listed["result"]["structuredContent"] == {"rooms": []}
        for answer in (room, expenses):
            assert answer["result"]["isError"] is True
            assert answer["result"]["content"][0]["text"] == "Room not found."

    @pytest.mark.parametrize(
        ("name", "arguments"),
        [
            ("get_room", {}),
            ("get_room", {"room_id": 5}),
            ("list_expenses", {"room_id": "x", "limit": "10"}),
            ("list_rooms", {"user_id": 1}),
            ("list_expenses", {"room_id": "x", "search": "\ud800"}),
            ("list_expenses", {"room_id": "x", "currency": "\x00"}),
        ],
    )
    def test_bad_arguments_are_tool_errors(self, call_tool: Callable[..., dict], name: str, arguments: dict) -> None:
        assert call_tool(name, arguments)["result"]["isError"] is True

    def test_failure_is_logged_without_data(
        self,
        call_tool: Callable[..., dict],
        raw_token: str,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        def _fail(_self: McpRoomDataService) -> dict:
            secret = "Secret room name"
            raise RuntimeError(secret)

        monkeypatch.setattr(McpRoomDataService, "list_rooms", _fail)

        with caplog.at_level(logging.DEBUG):
            answer = call_tool("list_rooms")

        assert answer["error"]["code"] == -32603
        assert "RuntimeError" in caplog.text
        assert raw_token not in caplog.text
        # The traceback quotes source lines, so only the raised value itself must be absent.
        assert "RuntimeError: Secret" not in caplog.text

    def test_room_is_listed_for_member(self, call_tool: Callable[..., dict], mcp_user: User) -> None:
        room = RoomFactory(created_by=mcp_user, status=Room.StatusChoices.CLOSED)
        room.users.add(mcp_user)

        rooms = call_tool("list_rooms")["result"]["structuredContent"]["rooms"]

        assert [(entry["room_id"], entry["status"]) for entry in rooms] == [(str(room.slug), "closed")]
