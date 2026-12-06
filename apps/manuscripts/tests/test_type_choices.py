"""A record's stored type is one of its choices, so saving it back unchanged succeeds (#331)."""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
import pytest

from apps.manuscripts.tests.factories import HistoricalItemFactory, RepositoryFactory

pytestmark = pytest.mark.django_db

ITEMS_URL = "/api/v1/manuscripts/management/historical-items/"
REPOSITORIES_URL = "/api/v1/manuscripts/management/repositories/"


def test_an_item_saves_its_own_type_back(management_client):
    item = HistoricalItemFactory(type="Charter")
    detail = management_client.get(f"{ITEMS_URL}{item.pk}/").data

    response = management_client.patch(
        f"{ITEMS_URL}{item.pk}/", {"type": detail["type"], "hair_type": "fhfh"}, format="json"
    )

    assert response.status_code == 200, response.data
    assert response.data["type"] == "Charter"


def test_a_repository_saves_its_own_type_back(management_client):
    repository = RepositoryFactory(type="Library")

    response = management_client.patch(f"{REPOSITORIES_URL}{repository.pk}/", {"type": "Library"}, format="json")

    assert response.status_code == 200, response.data


def _migrate(target):
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate([("manuscripts", target)])
    return executor.loader.project_state([("manuscripts", target)]).apps


@pytest.fixture
def back_to_latest():
    yield
    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes())


@pytest.mark.django_db(transaction=True)
@pytest.mark.usefixtures("back_to_latest")
def test_the_migration_restores_the_label_case():
    HistoricalItem = _migrate("0037_copy_date_assessments_to_historicalitem").get_model("manuscripts", "HistoricalItem")
    lowered = HistoricalItem.objects.create(type="charter")
    unlisted = HistoricalItem.objects.create(type="Codex")

    _migrate("0038_type_choices_store_labels")

    assert HistoricalItem.objects.get(pk=lowered.pk).type == "Charter"
    assert HistoricalItem.objects.get(pk=unlisted.pk).type == "Codex"
