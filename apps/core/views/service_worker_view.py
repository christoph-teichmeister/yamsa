import json

from django.conf import settings
from django.contrib.staticfiles.storage import staticfiles_storage
from django.urls import reverse
from pwa_courier.views import ServiceWorkerView as PwaCourierServiceWorkerView
from webpack_loader.utils import get_files

from apps.core.pwa_constants import CACHED_AT_HEADER_NAME, PREFETCH_HEADER_NAME, SCOPE_HEADER_NAME
from apps.core.services.pwa_cache_version_service import resolve_cache_version


class ServiceWorkerView(PwaCourierServiceWorkerView):
    """The package worker's context plus what yamsa's extension (PWA_SERVICE_WORKER_TEMPLATE) reads."""

    def get_context_data(self, **kwargs: object) -> dict:
        context = super().get_context_data(**kwargs)
        cache_settings = settings.PWA_SERVICE_WORKER
        precache_urls = self._build_precache_urls(cache_settings)
        cache_prefix = cache_settings.get("cache_prefix", "yamsa")
        cache_version = resolve_cache_version()

        context.update(
            # The worker is public, the admin path is a secret: never print it
            PWA_ADMIN_URL="",
            # Per release, unlike the package's static setting; the package names its asset cache from it
            PWA_CACHE_VERSION=cache_version,
            # Trailing separator included: the worker cannot know the current visitor while it is
            # offline, so it recognises its page cache by this prefix rather than by a full name.
            pages_cache_prefix=f"{cache_prefix}-pages-{cache_version}-",
            cache_prefix=cache_prefix,
            precache_urls=json.dumps(precache_urls),
            max_cached_pages=cache_settings.get("max_cached_pages", 40),
            scope_header=SCOPE_HEADER_NAME,
            cached_at_header=CACHED_AT_HEADER_NAME,
            prefetch_header=PREFETCH_HEADER_NAME,
            session_url=reverse("core:pwa-session"),
            login_path=reverse("account:login"),
        )
        return context

    def _build_precache_urls(self, cache_settings: dict) -> list[str]:
        # The offline page and the manifest icons are precached by the package worker itself
        urls = set()

        # Both lookups go through what the templates use, because only those answer with the URL
        # the browser will actually ask for: the storage hashes a static file's name, the webpack
        # loader reads the bundle's URL out of the stats file.
        for name in cache_settings.get("precache_static", []):
            if name:
                urls.add(staticfiles_storage.url(name))

        for bundle_name, extension in cache_settings.get("precache_bundles", {}).items():
            if not bundle_name:
                continue
            urls.update(chunk["url"] for chunk in get_files(bundle_name, extension))

        for splash in settings.PWA_MANIFEST.get("splash_screens", []):
            src = splash.get("src")
            if src:
                urls.add(src)

        return sorted(urls)
