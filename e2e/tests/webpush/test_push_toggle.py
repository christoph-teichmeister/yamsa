import pytest
from django.db import connection
from playwright.sync_api import Page, expect
from pwa_courier.models import PushSubscription

from apps.account.models import User
from apps.account.tests.constants import DEFAULT_PASSWORD
from e2e.conftest import _login
from e2e.pages.account_detail_page import AccountDetailPage

# Headless Chromium has no push service. Permission is offered in the callback form only, as old iOS Safari
# does, and records the event being handled: none once anything was awaited before asking.
FAKE_PUSH = """
window.__push = {promptedDuring: null, subscription: null, unsubscribed: false};
window.Notification = {
  permission: 'default',
  requestPermission(callback) {
    window.__push.promptedDuring = window.event ? window.event.type : 'no gesture';
    this.permission = 'granted';
    callback('granted');
  },
};
PushManager.prototype.getSubscription = async () => window.__push.subscription;
PushManager.prototype.subscribe = async () => window.__push.subscription = {
  toJSON: () => ({endpoint: 'https://push.example/e2e', keys: {auth: 'a', p256dh: 'p'}}),
  unsubscribe: async () => {
    window.__push.subscription = null;
    window.__push.unsubscribed = true;
  },
};
"""


@pytest.mark.e2e
class TestPushToggle:
    def test_enabling_asks_on_the_next_tap_and_disabling_unsubscribes(
        self, page: Page, base_url: str, profile_user: User, profile_detail_path: str
    ) -> None:
        profile_user.wants_to_receive_webpush_notifications = False
        profile_user.save()
        page.add_init_script(FAKE_PUSH)
        _login(page, base_url, profile_user.email, DEFAULT_PASSWORD)
        detail_page = AccountDetailPage(page, base_url, profile_detail_path)
        detail_page.navigate()
        page.wait_for_function("() => navigator.serviceWorker.controller !== null")

        detail_page.choose_wants_notifications(wants_notifications=True)
        detail_page.save()
        detail_page.expect_actions_disabled()
        assert page.evaluate("window.__push.promptedDuring") is None

        with page.expect_response(lambda response: "/push/subscribe/" in response.url) as subscribed:
            page.locator("#profile-name").click()

        assert subscribed.value.status == 201
        assert page.evaluate("window.__push.promptedDuring") == "click"
        # The package's own notificationsEnabled event, which has no value, must not undo it
        page.wait_for_timeout(500)
        assert not page.evaluate("window.__push.unsubscribed")
        connection.close()
        assert list(PushSubscription.objects.values_list("user_id", flat=True)) == [profile_user.pk]

        detail_page.choose_wants_notifications(wants_notifications=False)
        detail_page.save()

        expect(page.locator("#save-profile-button")).to_be_disabled()
        page.wait_for_function("() => window.__push.unsubscribed")
        connection.close()
        assert not PushSubscription.objects.exists()
