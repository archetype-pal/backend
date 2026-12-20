"""A type is stored lower-cased and shown with its first letter capitalised; it saves back unchanged (#331)."""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
import pytest

from apps.manuscripts.tests.factories import HistoricalItemFactory, ItemPartFactory, RepositoryFactory

pytestmark = pytest.mark.django_db

ITEMS_URL = "/api/v1/manuscripts/management/historical-items/"
REPOSITORIES_URL = "/api/v1/manuscripts/management/repositories/"


def test_an_item_saves_its_own_type_back(management_client):
    item = HistoricalItemFactory(type="papal letter")
    detail = management_client.get(f"{ITEMS_URL}{item.pk}/").data

    response = management_client.patch(
        f"{ITEMS_URL}{item.pk}/", {"type": detail["type"], "hair_type": "fhfh"}, format="json"
    )

    assert response.status_code == 200, response.data
    assert response.data["type"] == "papal letter"


def test_a_repository_saves_its_own_type_back(management_client):
    repository = RepositoryFactory(type="online resource")

    response = management_client.patch(
        f"{REPOSITORIES_URL}{repository.pk}/", {"type": "online resource"}, format="json"
    )

    assert response.status_code == 200, response.data


def test_the_choices_offer_lower_cased_values_with_a_capitalised_label(management_client):
    choices = management_client.options(ITEMS_URL).data["actions"]["POST"]["type"]["choices"]

    assert {"value": "brieve-charter", "display_name": "Brieve-charter"} in choices


def test_readers_see_the_label(management_client, api_client):
    part = ItemPartFactory(historical_item=HistoricalItemFactory(type="papal letter"))

    listed = management_client.get(ITEMS_URL).data["results"][0]
    public = api_client.get(f"/api/v1/manuscripts/item-parts/{part.pk}/").data

    assert listed["type_display"] == "Papal letter"
    assert public["historical_item"]["type"] == "Papal letter"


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
def test_the_migration_lower_cases_every_stored_type():
    apps = _migrate("0037_copy_date_assessments_to_historicalitem")
    HistoricalItem = apps.get_model("manuscripts", "HistoricalItem")
    Repository = apps.get_model("manuscripts", "Repository")
    listed = HistoricalItem.objects.create(type="Papal letter")
    unlisted = HistoricalItem.objects.create(type="Codex")
    repository = Repository.objects.create(name="NRS", label="NRS", type="Unknown")

    _migrate("0038_lower_case_types")

    assert HistoricalItem.objects.get(pk=listed.pk).type == "papal letter"
    assert HistoricalItem.objects.get(pk=unlisted.pk).type == "codex"
    assert Repository.objects.get(pk=repository.pk).type == "unknown"
