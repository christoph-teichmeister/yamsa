import json
from decimal import Decimal

import pytest

from apps.account.models import User
from apps.account.tests.factories import UserFactory
from apps.debt.models import Debt
from apps.mcp.services.room_data_service import McpRoomDataService
from apps.room.models import Room
from apps.room.tests.factories import RoomFactory
from apps.transaction.tests.factories import ChildTransactionFactory, ParentTransactionFactory


@pytest.mark.django_db
class TestMcpRoomDataService:
    @pytest.fixture
    def other(self) -> User:
        return UserFactory(name="Robin", email="robin@private.example", paypal_me_username="robinpays")

    @pytest.fixture
    def shared_room(self, mcp_user: User, other: User) -> Room:
        room = RoomFactory(created_by=mcp_user)
        room.users.add(mcp_user, other)
        return room

    @pytest.fixture
    def expenses(self, shared_room: Room, mcp_user: User, other: User) -> list:
        parents = [
            ParentTransactionFactory(
                room=shared_room, paid_by=other, currency=shared_room.preferred_currency, description=name
            )
            for name in ("Pizza", "Train", "Beer")
        ]
        for parent in parents:
            ChildTransactionFactory(parent_transaction=parent, paid_for=mcp_user, value=Decimal("5.00"))
        return parents

    def test_balances_and_debts(self, shared_room: Room, mcp_user: User, other: User) -> None:
        Debt.objects.create(
            room=shared_room,
            debitor=mcp_user,
            creditor=other,
            value=Decimal("12.50"),
            currency=shared_room.preferred_currency,
        )
        service = McpRoomDataService(user=mcp_user)

        balance = service.list_rooms()["rooms"][0]["my_balances"][0]
        room = service.get_room(room_id=str(shared_room.slug))

        assert (balance["i_owe"], balance["owed_to_me"]) == ("12.50", "0.00")
        assert sorted(room["members"]) == sorted([mcp_user.name, "Robin"])
        assert room["open_debts"][0]["creditor"] == "Robin"
        assert room["open_debts"][0]["amount"] == "12.50"

    @pytest.mark.usefixtures("expenses")
    def test_expenses_page_through_the_cursor(self, shared_room: Room, mcp_user: User) -> None:
        service = McpRoomDataService(user=mcp_user)

        first = service.list_expenses(room_id=str(shared_room.slug), limit=2)
        second = service.list_expenses(room_id=str(shared_room.slug), limit=2, cursor=first["next_cursor"])

        seen = [entry["description"] for entry in first["expenses"] + second["expenses"]]
        assert sorted(seen) == ["Beer", "Pizza", "Train"]
        assert second["next_cursor"] is None
        assert first["expenses"][0]["amount"] == "5.00"
        assert first["expenses"][0]["shares"] == [{"name": mcp_user.name, "amount": "5.00"}]

    @pytest.mark.usefixtures("expenses")
    @pytest.mark.parametrize("cursor", ["0001-01-01T00:00:00+14:00|1", "9999-12-31T23:59:59-14:00|1", "junk"])
    def test_unreadable_cursor_is_ignored(self, shared_room: Room, mcp_user: User, cursor: str) -> None:
        page = McpRoomDataService(user=mcp_user).list_expenses(room_id=str(shared_room.slug), cursor=cursor)

        assert len(page["expenses"]) == 3

    @pytest.mark.usefixtures("expenses")
    def test_expense_filters(self, shared_room: Room, mcp_user: User) -> None:
        service = McpRoomDataService(user=mcp_user)
        room_id = str(shared_room.slug)

        assert [e["description"] for e in service.list_expenses(room_id=room_id, search="piz")["expenses"]] == ["Pizza"]
        assert service.list_expenses(room_id=room_id, currency="XXX")["expenses"] == []
        assert service.list_expenses(room_id=room_id, category="nope")["expenses"] == []

    @pytest.mark.usefixtures("expenses")
    def test_no_private_fields_leak(self, shared_room: Room, mcp_user: User, other: User) -> None:
        service = McpRoomDataService(user=mcp_user)
        room_id = str(shared_room.slug)

        dump = json.dumps(
            [service.list_rooms(), service.get_room(room_id=room_id), service.list_expenses(room_id=room_id)]
        )

        for private in (other.email, mcp_user.email, "robinpays", shared_room.share_hash):
            assert private not in dump
