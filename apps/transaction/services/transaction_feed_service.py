from datetime import UTC, datetime

from django.db.models import Q, QuerySet, Sum
from django.utils import timezone

from apps.room.models import Room
from apps.transaction.models import ParentTransaction


class TransactionFeedService:
    """The expense feed's query: newest first, filtered, paged by a (paid_at, id) cursor."""

    @staticmethod
    def base_queryset(room: Room) -> QuerySet:
        return (
            ParentTransaction.objects.filter(room=room)
            .select_related("paid_by", "currency", "category")
            .prefetch_related("child_transactions")
            .annotate(total_child_value=Sum("child_transactions__value"))
            .order_by("-paid_at", "-id")
        )

    @staticmethod
    def filter_queryset(queryset: QuerySet, *, search: str, category_slug: str, currency_code: str) -> QuerySet:
        if search:
            queryset = queryset.filter(Q(description__icontains=search) | Q(paid_by__name__icontains=search))

        # Filtering on the raw slug/code keeps an unknown value honest: it yields an empty feed
        # instead of silently falling back to the unfiltered list. Slugs are already normalised by
        # slugify(), currency codes travel in links in whatever case the source used - hence iexact.
        if category_slug:
            queryset = queryset.filter(category__slug=category_slug)
        if currency_code:
            queryset = queryset.filter(currency__code__iexact=currency_code)

        return queryset

    @staticmethod
    def apply_cursor(queryset: QuerySet, *, paid_at: str | None, pk: str | None) -> QuerySet:
        """Restrict to entries after the cursor. An unreadable cursor is ignored."""
        if not paid_at or not pk:
            return queryset

        try:
            cursor_dt = datetime.fromisoformat(paid_at)
            cursor_pk = int(pk)
            if timezone.is_naive(cursor_dt):
                cursor_dt = timezone.make_aware(cursor_dt, timezone.get_current_timezone())
            # A date at the edge of the calendar only overflows once the database converts it.
            cursor_dt.astimezone(UTC)
        except (TypeError, ValueError, OverflowError):
            return queryset

        return queryset.filter(Q(paid_at__lt=cursor_dt) | (Q(paid_at=cursor_dt) & Q(id__lt=cursor_pk)))
