import hashlib
import secrets
from datetime import timedelta

from ambient_toolbox.models import CommonInfo
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _lazy

from apps.core.models.mixins import FullCleanOnSaveMixin
from apps.mcp.constants import TOKEN_PREFIX


class McpToken(FullCleanOnSaveMixin, CommonInfo):
    """A personal access token for the MCP endpoint. Only its hash is stored."""

    user = models.ForeignKey("account.User", related_name="mcp_tokens", on_delete=models.CASCADE)
    name = models.CharField(_lazy("Name"), max_length=50)
    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at", "-id")
        verbose_name = _lazy("MCP token")
        verbose_name_plural = _lazy("MCP tokens")

    def __str__(self) -> str:
        return self.name

    @staticmethod
    def hash_token(raw_token: str) -> str:
        # A fast hash is enough: the token carries 256 random bits, so there is nothing to guess.
        return hashlib.sha256(raw_token.encode()).hexdigest()

    @classmethod
    def issue(cls, *, user: models.Model, name: str, lifetime_days: int) -> tuple["McpToken", str]:
        """Create a token and return it with the raw value, which cannot be recovered later."""
        raw_token = f"{TOKEN_PREFIX}{secrets.token_urlsafe(32)}"
        token = cls.objects.create(
            user=user,
            name=name,
            token_hash=cls.hash_token(raw_token),
            expires_at=timezone.now() + timedelta(days=lifetime_days),
        )
        return token, raw_token

    @property
    def is_expired(self) -> bool:
        return self.expires_at <= timezone.now()
