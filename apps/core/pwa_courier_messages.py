"""django-pwa-courier ships no translations. Listing its messages here keeps makemessages from dropping yamsa's."""

from django.utils.translation import gettext_noop

gettext_noop("We could not save your notification settings for this browser. Please try again.")
gettext_noop('To get notifications from %(name)s, tap Share and then "Add to Home Screen".')
gettext_noop("Close")
gettext_noop("The push endpoint must be a public https URL.")
