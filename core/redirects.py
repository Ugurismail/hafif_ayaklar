"""Return paths must remain on the current site and preserve HTTPS."""
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme


def local_return_url(request, value):
    if value and url_has_allowed_host_and_scheme(
        value, allowed_hosts={request.get_host()}, require_https=request.is_secure(),
    ):
        return value
    return reverse('user_homepage')
