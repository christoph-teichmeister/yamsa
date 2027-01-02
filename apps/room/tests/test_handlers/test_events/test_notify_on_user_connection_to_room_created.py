import pytest
from django_pony_express.services.tests import EmailTestService

from apps.account.models import User
from apps.account.tests.factories import UserFactory
from apps.room.models import Room, UserConnectionToRoom
from apps.room.tests.factories import RoomFactory


@pytest.mark.django_db
class TestNotifyOnUserConnectionToRoomCreated:
    @pytest.fixture(autouse=True)
    def clear_services(self, outbox: list) -> None:
        self.email_test_service = EmailTestService()
        self.email_test_service.empty()

        self.outbox = outbox

    def test_creator_of_room_does_not_receive_an_email_when_creating_room(self, user: User) -> None:
        UserConnectionToRoom.objects.create(user=user, room=RoomFactory(created_by=user), created_by=user)

        assert self.email_test_service.all().count() == 0
        assert len(self.outbox) == 0

    def test_registered_user_invited_to_room_receives_an_email(self, room: Room, user: User) -> None:
        another_user = UserFactory()
        UserConnectionToRoom.objects.create(user=another_user, room=room, created_by=user)

        assert len(self.outbox) == 1
        assert self.outbox[0].recipient == another_user

        assert self.email_test_service.all().count() == 1
        assert self.email_test_service.filter(to=another_user.email).count() == 1

    def test_no_email_is_sent_when_a_guest_is_invited_to_room(self, guest_user: User, user: User) -> None:
        UserConnectionToRoom.objects.create(user=guest_user, room=RoomFactory(created_by=user), created_by=user)

        assert self.email_test_service.all().count() == 0
        assert len(self.outbox) == 0

    def test_notification_body_is_localized_to_the_invited_users_language(self, room: Room, user: User) -> None:
        another_user = UserFactory(language="de")
        UserConnectionToRoom.objects.create(user=another_user, room=room, created_by=user)

        notifications = [notification for notification in self.outbox if notification.recipient == another_user]
        assert len(notifications) == 1
        assert notifications[0].head == "Neuer Raum"
        assert notifications[0].body == f"Du wurdest zu {room.name} hinzugefügt!"
