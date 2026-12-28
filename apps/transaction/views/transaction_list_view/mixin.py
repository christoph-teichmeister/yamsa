from urllib.parse import urlencode

from django.db.models import QuerySet

from apps.currency.models import Currency
from apps.transaction.constants import TRANSACTION_FEED_PAGE_SIZE
from apps.transaction.models import Category
from apps.transaction.services.transaction_feed_service import TransactionFeedService
from apps.transaction.views.mixins.transaction_base_context import TransactionBaseContext


class TransactionFeedMixin(TransactionBaseContext):
    paginate_by = TRANSACTION_FEED_PAGE_SIZE

    def get_search_query(self) -> str:
        if not hasattr(self, "_search_query"):
            self._search_query = self.request.GET.get("q", "").strip()
        return self._search_query

    def get_category_slug(self) -> str:
        # Truncated to the model's own limit: the raw value is echoed back into the filter chip and
        # into every batch URL, so a multi-KB query parameter would render verbatim in the UI.
        if not hasattr(self, "_category_slug"):
            self._category_slug = self.request.GET.get("category", "").strip()[
                : Category._meta.get_field("slug").max_length
            ]
        return self._category_slug

    def get_currency_code(self) -> str:
        if not hasattr(self, "_currency_code"):
            self._currency_code = self.request.GET.get("currency", "").strip()[
                : Currency._meta.get_field("code").max_length
            ]
        return self._currency_code

    def get_feed_params(self) -> dict[str, str]:
        """Return the active feed filters, ready to be re-sent with the next batch request."""
        params = {}
        if search_query := self.get_search_query():
            params["q"] = search_query
        if category_slug := self.get_category_slug():
            params["category"] = category_slug
        if currency_code := self.get_currency_code():
            params["currency"] = currency_code
        return params

    def get_base_queryset(self) -> QuerySet:
        return TransactionFeedService.base_queryset(self.request.room)

    def filter_queryset(self, queryset: QuerySet) -> QuerySet:
        return TransactionFeedService.filter_queryset(
            queryset,
            search=self.get_search_query(),
            category_slug=self.get_category_slug(),
            currency_code=self.get_currency_code(),
        )

    def apply_cursor(self, queryset: QuerySet) -> QuerySet:
        return TransactionFeedService.apply_cursor(
            queryset, paid_at=self.request.GET.get("cursor_paid_at"), pk=self.request.GET.get("cursor_id")
        )

    def get_feed_batch(self, queryset: QuerySet | None = None) -> tuple[list, dict | None]:
        queryset = queryset or self.get_base_queryset()
        queryset = self.filter_queryset(queryset)
        queryset = self.apply_cursor(queryset)
        transactions = list(queryset[: self.paginate_by])
        next_cursor = None

        if len(transactions) == self.paginate_by:
            last_transaction = transactions[-1]
            next_cursor = {"id": last_transaction.id, "paid_at": last_transaction.paid_at}

        return transactions, next_cursor

    def build_feed_context(self, *, queryset: QuerySet | None = None) -> dict:
        transactions, next_cursor = self.get_feed_batch(queryset=queryset)
        feed_params = self.get_feed_params()
        return {
            "parent_transactions": transactions,
            "transaction_next_cursor": next_cursor,
            "transaction_search_query": self.get_search_query(),
            "transaction_category_filter": self.get_category_slug(),
            "transaction_currency_filter": self.get_currency_code(),
            "transaction_feed_query_string": urlencode(feed_params),
        }
