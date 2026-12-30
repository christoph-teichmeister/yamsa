"""Factories for test currencies."""

import factory
from factory import Sequence

from apps.currency.models import Currency


class CurrencyFactory(factory.django.DjangoModelFactory):
    """Generate currencies with sequential names and codes and a shared sign."""

    class Meta:
        model = Currency

    name = Sequence(lambda sequence: f"Currency {sequence}")
    sign = "₿"
    code = Sequence(lambda sequence: f"C{sequence:04d}")
