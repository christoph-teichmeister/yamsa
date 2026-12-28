from django.utils import timezone

from apps.account.models import User
from apps.mcp.models import McpToken


class McpTokenService:
    @staticmethod
    def may_use_mcp(user: User) -> bool:
        return user.mcp_enabled and not user.is_guest and user.is_active

    @classmethod
    def authenticate(cls, authorization_header: str) -> McpToken | None:
        """Resolve an `Authorization: Bearer` header to a usable token, or None."""
        scheme, _, raw_token = authorization_header.partition(" ")
        if scheme.lower() != "bearer" or not raw_token.strip():
            return None

        token = (
            McpToken.objects.filter(
                token_hash=McpToken.hash_token(raw_token.strip()),
                revoked_at__isnull=True,
                expires_at__gt=timezone.now(),
            )
            .select_related("user")
            .first()
        )
        if token is None or not cls.may_use_mcp(token.user):
            return None

        # update(), not save(): no full_clean and no lastmodified bump for merely being used.
        McpToken.objects.filter(pk=token.pk).update(last_used_at=timezone.now())
        return token
