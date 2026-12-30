from django.conf import settings
from django.contrib.auth.models import AnonymousUser, User
from django.core.cache import cache
from django.test import override_settings
import pytest
from rest_framework.test import APIRequestFactory
from rest_framework.throttling import BaseThrottle

from apps.common.throttling import AccountRateThrottle, ByNetwork, VisitorRateThrottle, network_of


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


def test_an_ipv4_address_is_itself():
    assert network_of("203.0.113.7") == "203.0.113.7"


def test_an_ipv6_address_is_its_network():
    assert network_of("2001:db8:1:2:aaaa::1") == network_of("2001:db8:1:2:bbbb::2") == "2001:db8:1:2::/64"


def test_something_that_is_no_address_is_left_alone():
    assert network_of("") == ""


def test_a_throttle_counts_the_network():
    class Throttle(ByNetwork, BaseThrottle):
        pass

    request = APIRequestFactory().get("/", REMOTE_ADDR="2001:db8:1:2::1")

    assert Throttle().get_ident(request) == "2001:db8:1:2::/64"
