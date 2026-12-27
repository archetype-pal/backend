import pytest

from apps.common.models import Date
from apps.common.tests.factories import DateFactory

pytestmark = pytest.mark.django_db

URL = "/api/v1/management/common/dates/"


@pytest.mark.parametrize(
    ("first", "last", "status"), [(1150, 1175, 201), (1150, 1150, 201), (0, 0, 201), (1175, 1150, 400)]
)
def test_a_new_date_has_its_years_in_order(management_client, first, last, status):
    response = management_client.post(URL, {"date": "s. xii", "min_weight": first, "max_weight": last}, format="json")

    assert response.status_code == status, response.data


def test_the_years_can_be_entered_one_after_the_other(management_client):
    date = DateFactory(min_weight=0, max_weight=0)

    for change in ({"min_weight": 1198}, {"max_weight": 1199}):
        assert management_client.patch(f"{URL}{date.pk}/", change, format="json").status_code == 200

    date.refresh_from_db()
    assert (date.min_weight, date.max_weight) == (1198, 1199)


def test_changing_one_year_cannot_reverse_the_pair(management_client):
    date = DateFactory(min_weight=1100, max_weight=1110)

    response = management_client.patch(f"{URL}{date.pk}/", {"min_weight": 1200}, format="json")

    assert response.status_code == 400
    assert Date.objects.get(pk=date.pk).min_weight == 1100


@pytest.mark.parametrize("value", ["", "abc", None])
def test_a_year_that_is_no_number_is_refused(management_client, value):
    date = DateFactory(min_weight=1100, max_weight=1110)

    response = management_client.patch(f"{URL}{date.pk}/", {"max_weight": value}, format="json")

    assert response.status_code == 400


def test_the_label_of_a_reversed_date_can_still_be_corrected(management_client):
    date = DateFactory(min_weight=1175, max_weight=1150)

    assert management_client.patch(f"{URL}{date.pk}/", {"date": "s. xii"}, format="json").status_code == 200
