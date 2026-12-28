from collections.abc import Callable
from http import HTTPStatus

from django.conf import settings
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.urls import reverse

from apps.mcp.constants import MCP_PATH


class MaintenanceMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        # One-time configuration and initialization.
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if settings.MAINTENANCE and request.path not in self._exempt_paths():
            # An API client cannot follow a redirect to a maintenance page.
            if request.path == MCP_PATH:
                return HttpResponse(status=HTTPStatus.SERVICE_UNAVAILABLE)
            return HttpResponseRedirect(redirect_to=reverse(viewname="core:maintenance"))

        return self.get_response(request)

    @staticmethod
    def _exempt_paths() -> set[str]:
        return {reverse("core:maintenance"), reverse("core:healthcheck")}
