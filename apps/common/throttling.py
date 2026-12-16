from rest_framework.settings import api_settings
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle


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
