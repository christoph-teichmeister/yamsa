import pytest
from django.urls import reverse

from apps.account.models import User
from apps.account.tests.factories import UserFactory
from apps.debt.models import Debt
from apps.room.models import Room
from apps.transaction.tests.conftest import create_parent_transaction_with_optimisation


@pytest.fixture
def debitor(room: Room) -> User:
    member = UserFactory()
    room.users.add(member)
    return member


@pytest.fixture
def debt(room: Room, user: User, debitor: User) -> Debt:
    create_parent_transaction_with_optimisation(room=room, paid_by=user, paid_for_tuple=(debitor,))
    return Debt.objects.get(room=room, settled=False)


PUSH = "pwa_courier.notifications.Notification.send_to"


def remind_url(debt: Debt) -> str:
    return reverse("debt:remind", kwargs={"room_slug": debt.room.slug, "pk": debt.pk})


def list_url(room: Room) -> str:
    return reverse("debt:list", kwargs={"room_slug": room.slug})


@pytest.fixture
def pending_debt(debt: Debt) -> Debt:
    Debt.objects.filter(pk=debt.pk).update(awaiting_confirmation=True)
    debt.refresh_from_db()
    return debt
