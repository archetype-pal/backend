"""Who a limit counts, and as whom."""

import ipaddress

from rest_framework.settings import api_settings
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle


def network_of(address: str) -> str:
    """The address a limit keys on: an IPv4 address itself, an IPv6 address's /64.

    One IPv6 customer normally holds a whole /64, so keyed on the full address,
    every address in it would be a fresh visitor with a fresh quota.
    """
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return address
    if parsed.version == 4:
        return address
    return str(ipaddress.ip_network(f"{address}/64", strict=False))


class ByNetwork:
    """Mix into a DRF throttle, before it, to count a /64 as one visitor."""

    def get_ident(self, request) -> str:
        return network_of(super().get_ident(request))  # type: ignore[misc]


class VisitorRateThrottle(AnonRateThrottle):
    """The anonymous limit, for visitors only.

    The frontend's server calls the API over the internal network to render pages.
    Those calls all come from one address, so they would share one allowance and a
    busy hour would fail pages for everyone. A proxy always names the visitor, so
    when `NUM_PROXIES` says there is one, a request that names none is internal.
    """

    def get_cache_key(self, request, view):
        if api_settings.NUM_PROXIES and "HTTP_X_FORWARDED_FOR" not in request.META:
            return None
        return super().get_cache_key(request, view)


class AccountRateThrottle(UserRateThrottle):
    """The signed-in limit. DRF's own also counts anonymous requests by address,
    which would put the frontend's server back on one allowance."""

    def get_cache_key(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return None
        return super().get_cache_key(request, view)
