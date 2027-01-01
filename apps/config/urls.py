from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.templatetags.static import static as staticfiles_url
from django.urls import include, path
from django.views.generic import RedirectView

from apps.account import views as account_views
from apps.core.views import server_error_view

handler500 = server_error_view


class FaviconRedirectView(RedirectView):
    permanent = True

    def get_redirect_url(self, *args: object, **kwargs: object) -> str:  # pragma: no cover - trivial wiring
        return staticfiles_url("images/favicon.ico")


urlpatterns = [
    path("favicon.ico", FaviconRedirectView.as_view()),
    path("set-language/", account_views.SetLanguageView.as_view(), name="set_language"),
    path("", include("apps.core.urls")),
    # After apps.core, whose service worker and offline views take precedence at the same URLs
    path("", include("pwa_courier.urls")),
    # Django Admin, use {% url 'admin:index' %}
    path(f"{settings.ADMIN_URL}/", admin.site.urls),
    path("account/passkeys/", include("passkeys.urls")),
    path("account/", include("apps.account.urls")),
    path("debt/", include("apps.debt.urls")),
    path("import/", include("apps.importer.urls")),
    path("", include("apps.mcp.urls")),
    path("news/", include("apps.news.urls")),
    path("room/", include("apps.room.urls")),
    path("transaction/", include("apps.transaction.urls")),
    *static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT),
]

if "django_browser_reload" in settings.INSTALLED_APPS:
    urlpatterns.append(
        path("__reload__/", include("django_browser_reload.urls")),
    )
