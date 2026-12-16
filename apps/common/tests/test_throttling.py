from django.conf import settings
from django.contrib.auth.models import AnonymousUser, User
from django.core.cache import cache
from django.test import override_settings
import pytest
from rest_framework.test import APIRequestFactory

from apps.common.throttling import AccountRateThrottle, VisitorRateThrottle


class OneVisitPerHour(VisitorRateThrottle):
    rate = "1/hour"


class OneAccountCallPerHour(AccountRateThrottle):
    rate = "1/hour"


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()


def _allowed(throttle=OneVisitPerHour, user=None, **extra):
    request = APIRequestFactory().get("/", **extra)
    request.user = user or AnonymousUser()
    return throttle().allow_request(request, None)


@override_settings(REST_FRAMEWORK={**settings.REST_FRAMEWORK, "NUM_PROXIES": 1})
def test_only_requests_that_came_through_the_proxy_are_counted():
    assert [_allowed() for _ in range(3)] == [True, True, True]
    assert [_allowed(HTTP_X_FORWARDED_FOR="9.9.9.9") for _ in range(2)] == [True, False]
    assert _allowed(HTTP_X_FORWARDED_FOR="8.8.8.8")


def test_every_request_is_counted_when_no_proxy_is_configured():
    assert [_allowed() for _ in range(2)] == [True, False]


def test_the_account_limit_counts_signed_in_users_only():
    assert [_allowed(OneAccountCallPerHour) for _ in range(2)] == [True, True]
    assert [_allowed(OneAccountCallPerHour, user=User(pk=1)) for _ in range(2)] == [True, False]
