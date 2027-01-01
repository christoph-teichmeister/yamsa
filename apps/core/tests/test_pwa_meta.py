from django.conf import settings
from django.template import Context, Template
from django.urls import reverse


class TestPwaMeta:
    def test_manifest_is_standalone_and_maskable_is_a_separate_icon(self) -> None:
        assert settings.PWA_MANIFEST["display"] == "standalone"
        assert "fullscreen" not in settings.PWA_MANIFEST["display_override"]
        purposes = [icon.get("purpose", "any") for icon in settings.PWA_MANIFEST["icons"]]
        assert set(purposes) <= {"any", "maskable"}  # never a combined "any maskable"
        assert "any" in purposes

    def test_only_one_apple_touch_icon_is_emitted(self) -> None:
        html = Template("{% load pwa_tags %}{% pwa_meta %}").render(Context())

        assert html.count('rel="apple-touch-icon"') == 1
        assert 'sizes="180x180"' in html
        assert html.count('name="theme-color"') == 2
        assert f'href="{reverse("pwa_courier:manifest")}"' in html
