import logging

from django.contrib.auth import login
from django.http import HttpResponse, HttpResponseRedirect
from django.urls import reverse
from django.views import generic
from django_context_decorator import context

from apps.account.forms import RegisterForm
from apps.account.messages.commands.send_post_register_email import SendPostRegisterEmail
from apps.account.models import User
from apps.account.utils.guest_registration_token import decode_guest_registration_token
from apps.account.views.mixins.full_reload_redirect import FullReloadRedirectMixin
from apps.core.event_loop.runner import handle_message
from apps.room.constants import SHARED_ROOM_SLUG_SESSION_KEY
from apps.room.models import Room, UserConnectionToRoom

logger = logging.getLogger(__name__)


class RegisterUserView(FullReloadRedirectMixin, generic.CreateView):
    template_name = "account/register.html"
    form_class = RegisterForm

    @context
    @property
    def email_from_invitation_email(self) -> str | None:
        return self.request.GET.get("with_email")

    @context
    @property
    def shared_room_slug(self) -> str | None:
        return self._room_slug_from_request() or self.request.session.get(SHARED_ROOM_SLUG_SESSION_KEY)

    @context
    @property
    def guest_token(self) -> str | None:
        return self.request.POST.get("guest_token") or self.request.GET.get("guest_token")

    def get_success_url(self) -> str:
        return reverse(viewname="core:welcome")

    def get_initial(self) -> dict:
        return {
            **super().get_initial(),
            "email": self.request.GET.get("with_email"),
        }

    def get_form_kwargs(self) -> dict:
        return {**super().get_form_kwargs(), "instance": self._guest_to_claim()}

    def _guest_to_claim(self) -> User | None:
        """The guest account this registration turns into a real one: a signed invitation token or the guest session."""
        user = self.request.user
        if user.is_authenticated:
            return user if user.is_guest else None
        guest_id = decode_guest_registration_token(self.guest_token)
        return User.objects.filter(pk=guest_id, is_guest=True).first() if guest_id else None

    def form_valid(self, form: RegisterForm) -> HttpResponse:
        response = super().form_valid(form)

        # Immediately log the created user in
        self.request.user = self.object
        login(request=self.request, user=self.object, backend="django.contrib.auth.backends.ModelBackend")

        joined_room = self._join_shared_room_if_needed()

        # The account exists and is logged in by now; a mail outage must not turn that into a 500.
        try:
            handle_message(SendPostRegisterEmail(context_data={"user": self.request.user}))
        except Exception:
            logger.exception("Post-register mail failed for user %s", self.object.pk)

        if joined_room:
            return HttpResponseRedirect(reverse("room:detail", kwargs={"room_slug": joined_room.slug}))
        return response

    def _join_shared_room_if_needed(self) -> Room | None:
        request_room_slug = self._room_slug_from_request()
        session_room_slug = self.request.session.pop(SHARED_ROOM_SLUG_SESSION_KEY, None)
        room_slug = request_room_slug or session_room_slug

        if not room_slug:
            return None

        room = Room.objects.filter(slug=room_slug).first()
        if not room:
            return None

        UserConnectionToRoom.objects.get_or_create(
            user=self.object,
            room=room,
            defaults={"user_has_seen_this_room": True},
        )
        return room

    def _room_slug_from_request(self) -> str | None:
        return self.request.POST.get("room_slug") or self.request.GET.get("room_slug")
