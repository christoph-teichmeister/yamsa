from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db.models import Prefetch, QuerySet

from apps.account.models import User
from apps.currency.models import Currency
from apps.debt.models import Debt
from apps.mcp.services.tool_error import ToolError
from apps.room.models import Room
from apps.transaction.models import ChildTransaction
from apps.transaction.services.transaction_feed_service import TransactionFeedService


class McpRoomDataService:
    """Everything the MCP tools read.

    Serialisers name every field explicitly: e-mail addresses, PayPal names, receipts and share
    links must never reach a response.
    """

    DEFAULT_PAGE_SIZE = 25
    MAX_PAGE_SIZE = 50

    def __init__(self, *, user: User) -> None:
        self.user = user

    def _rooms(self) -> QuerySet:
        """The only door to rooms: membership, for superusers too (`visible_for` gives them all)."""
        return Room.objects.filter(users=self.user)

    def _get_room(self, room_id: object) -> Room:
        try:
            room = self._rooms().select_related("preferred_currency").filter(slug=room_id).first()
        except (ValidationError, ValueError, TypeError):
            room = None
        if room is None:
            # Same answer for a foreign and a missing room, so ids cannot be probed.
            msg = "Room not found."
            raise ToolError(msg)
        return room

    @staticmethod
    def _money(value: Decimal) -> str:
        # Two places on every database: SQLite sums drop the trailing zeros.
        return f"{value:.2f}"

    @staticmethod
    def _room_summary(room: Room) -> dict:
        return {
            "room_id": str(room.slug),
            "name": room.name,
            "description": room.description,
            "status": "closed" if room.is_closed else "open",
            "preferred_currency": room.preferred_currency.code,
        }

    def list_rooms(self) -> dict:
        rooms = list(self._rooms().select_related("preferred_currency").order_by("name", "pk"))
        rows = list(
            Debt.objects.filter_open()
            .filter(room__in=rooms)
            .filter_involving_user(user_id=self.user.id)
            .aggregate_balance_per_room_and_currency(user_id=self.user.id)
        )
        codes = dict(Currency.objects.filter(id__in={row["currency_id"] for row in rows}).values_list("id", "code"))

        return {
            "rooms": [
                {
                    **self._room_summary(room),
                    "my_balances": [
                        {
                            "currency": codes[row["currency_id"]],
                            "i_owe": self._money(row["owed_by_user"]),
                            "owed_to_me": self._money(row["owed_to_user"]),
                        }
                        for row in rows
                        if row["room_id"] == room.id
                    ],
                }
                for room in rooms
            ]
        }

    def get_room(self, *, room_id: object) -> dict:
        room = self._get_room(room_id)
        debts = (
            Debt.objects.filter_open()
            .filter(room=room)
            .select_related("debitor", "creditor", "currency")
            .order_by("currency__code", "pk")
        )
        return {
            **self._room_summary(room),
            "members": [member.name for member in room.users.order_by("name", "pk")],
            "open_debts": [
                {
                    "debtor": debt.debitor.name,
                    "creditor": debt.creditor.name,
                    "amount": self._money(debt.value),
                    "currency": debt.currency.code,
                    "awaiting_confirmation": debt.awaiting_confirmation,
                }
                for debt in debts
            ],
        }

    def list_expenses(
        self,
        *,
        room_id: object,
        search: str = "",
        category: str = "",
        currency: str = "",
        cursor: str = "",
        limit: int = DEFAULT_PAGE_SIZE,
    ) -> dict:
        room = self._get_room(room_id)
        limit = max(1, min(limit, self.MAX_PAGE_SIZE))
        queryset = TransactionFeedService.base_queryset(room).prefetch_related(None)
        queryset = queryset.prefetch_related(
            Prefetch("child_transactions", queryset=ChildTransaction.objects.select_related("paid_for"))
        )
        queryset = TransactionFeedService.filter_queryset(
            queryset, search=search.strip(), category_slug=category.strip(), currency_code=currency.strip()
        )
        cursor_paid_at, _, cursor_pk = cursor.partition("|")
        queryset = TransactionFeedService.apply_cursor(queryset, paid_at=cursor_paid_at, pk=cursor_pk)

        # One more than asked for tells whether there is a next page.
        expenses = list(queryset[: limit + 1])
        next_cursor = None
        if len(expenses) > limit:
            expenses = expenses[:limit]
            next_cursor = f"{expenses[-1].paid_at.isoformat()}|{expenses[-1].pk}"

        return {
            "expenses": [
                {
                    "description": expense.description,
                    "paid_by": expense.paid_by.name,
                    "paid_at": expense.paid_at.isoformat(),
                    "amount": self._money(expense.total_child_value or 0),
                    "currency": expense.currency.code,
                    "category": {"slug": expense.category.slug, "name": expense.category.name},
                    "shares": [
                        {"name": share.paid_for.name, "amount": self._money(share.value)}
                        for share in expense.child_transactions.all()
                    ],
                }
                for expense in expenses
            ],
            "next_cursor": next_cursor,
        }
