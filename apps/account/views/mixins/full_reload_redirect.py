import http

from django.http import HttpRequest, HttpResponse


class FullReloadRedirectMixin:
    """Turns an htmx redirect into a full page load, for views that call login().

    login() rotates the CSRF token, and htmx swaps only the body, which leaves the push script in the head posting
    the old one.
    """

    def dispatch(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        response = super().dispatch(request, *args, **kwargs)
        if (
            request.method == "POST"
            and request.headers.get("HX-Request")
            and response.status_code == http.HTTPStatus.FOUND
        ):
            # The session and CSRF cookies travel with the returned response, not with this object
            return HttpResponse(status=http.HTTPStatus.NO_CONTENT, headers={"HX-Redirect": response["Location"]})
        return response
