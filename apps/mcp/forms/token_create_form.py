from django import forms
from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext

from apps.mcp import constants


class McpTokenCreateForm(forms.Form):
    name = forms.CharField(label=_("Name"), max_length=50)
    lifetime_days = forms.TypedChoiceField(
        label=_("Valid for"),
        coerce=int,
        initial=constants.DEFAULT_TOKEN_LIFETIME_DAYS,
    )

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        # Per request, not on the class: a plural formatted at import time keeps that language.
        self.fields["lifetime_days"].choices = [
            (days, ngettext("%(count)d day", "%(count)d days", days) % {"count": days})
            for days in constants.TOKEN_LIFETIME_DAYS
        ]
