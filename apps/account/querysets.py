from dateutil.relativedelta import relativedelta
from django.apps import apps
from django.db import transaction
from django.db.models import Case, F, QuerySet, Value, When, fields
from django.utils import timezone


class UserQuerySet(QuerySet):
    def update(self, **kwargs: object) -> int:
        """Bulk writes skip save(), so the token rules of User.save() are repeated here.

        bulk_update() ends up here as well.
        """
        if not {"password", "mcp_enabled"} & set(kwargs):
            return super().update(**kwargs)

        token_model = apps.get_model("mcp", "McpToken")
        with transaction.atomic():
            user_ids = list(self.values_list("pk", flat=True))
            updated = super().update(**kwargs)
            tokens = token_model.objects.filter(user_id__in=user_ids)
            # Read back instead of trusting the argument: bulk_update() passes a CASE expression.
            tokens.filter(user__mcp_enabled=False).delete()
            if "password" in kwargs:
                tokens.filter(revoked_at__isnull=True).update(revoked_at=timezone.now())
        return updated

    def get_for_room_slug(self, room_slug: str) -> QuerySet:
        return self.filter(rooms__slug=room_slug)

    def annotate_user_has_seen_this_room(self, room_id: int) -> QuerySet:
        return self.filter(userconnectiontoroom__room_id=room_id).annotate(
            user_has_seen_this_room=F("userconnectiontoroom__user_has_seen_this_room")
        )

    def annotate_invitation_email_can_be_sent(self) -> QuerySet:
        return self.annotate(
            invitation_email_can_be_sent=Case(
                When(invitation_email_sent_at__lte=timezone.now() - relativedelta(minutes=5), then=Value(True)),
                When(invitation_email_sent_at__isnull=True, then=Value(True)),
                default=Value(False),
                output_field=fields.BooleanField(),
            ),
        )
