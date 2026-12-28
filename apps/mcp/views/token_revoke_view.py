from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views import View

from apps.mcp.models import McpToken


class McpTokenRevokeView(LoginRequiredMixin, View):
    # No feature flag check: revoking your own token is harmless in any state.
    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        token = get_object_or_404(McpToken, pk=pk, user=request.user, revoked_at__isnull=True)
        token.revoked_at = timezone.now()
        token.save()
        request.toast_queue.success(_("Token revoked."))
        return redirect("mcp:tokens")
