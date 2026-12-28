from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.http import HttpResponse
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views import generic
from django.views.decorators.cache import never_cache

from apps.mcp.forms import McpTokenCreateForm
from apps.mcp.models import McpToken
from apps.mcp.services.token_service import McpTokenService


@method_decorator(never_cache, name="dispatch")
class McpTokenView(LoginRequiredMixin, UserPassesTestMixin, generic.FormView):
    """The viewer's own MCP tokens. A new one is rendered into the answer to its POST, once."""

    template_name = "mcp/tokens.html"
    form_class = McpTokenCreateForm

    def test_func(self) -> bool:
        return McpTokenService.may_use_mcp(self.request.user)

    def form_valid(self, form: McpTokenCreateForm) -> HttpResponse:
        _token, raw_token = McpToken.issue(user=self.request.user, **form.cleaned_data)
        # Rendered, not redirected: the raw value must not pass through the session or the URL.
        return self.render_to_response(self.get_context_data(form=self.form_class(), new_token=raw_token))

    def get_context_data(self, **kwargs: object) -> dict:
        kwargs.setdefault("new_token", "")
        context = super().get_context_data(**kwargs)
        context["tokens"] = McpToken.objects.filter(user=self.request.user, revoked_at__isnull=True)
        context["endpoint_url"] = self.request.build_absolute_uri(reverse("mcp:endpoint"))
        return context
