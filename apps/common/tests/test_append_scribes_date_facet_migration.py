import json

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
import pytest

KEY = "site_features.searchCategories.scribes.visibleFacets"
BEFORE = [("common", "0022_sitelabel_field_item_date")]
AFTER = [("common", "0023_append_scribes_date_facet")]


def _migrate(targets):
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(targets)
    return executor.loader.project_state(targets).apps


@pytest.fixture
def back_to_latest():
    yield
    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes())


def _store_raw(apps, value):
    apps.get_model("common", "AppSettings").objects.update_or_create(
        key=KEY, defaults={"value": value, "is_public": True}
    )


def _stored_raw(apps):
    return apps.get_model("common", "AppSettings").objects.get(key=KEY).value


def _store(apps, facets):
    _store_raw(apps, json.dumps(facets))


def _stored(apps):
    return json.loads(_stored_raw(apps))


@pytest.mark.django_db(transaction=True)
@pytest.mark.usefixtures("back_to_latest")
def test_the_date_facet_is_added_before_scriptorium_on_a_site_configured_without_it():
    _store(_migrate(BEFORE), ["scriptorium"])

    assert _stored(_migrate(AFTER)) == ["text_date", "scriptorium"]


@pytest.mark.django_db(transaction=True)
@pytest.mark.usefixtures("back_to_latest")
def test_the_date_facet_goes_first_when_scriptorium_is_hidden():
    _store(_migrate(BEFORE), [])

    assert _stored(_migrate(AFTER)) == ["text_date"]


@pytest.mark.django_db(transaction=True)
@pytest.mark.usefixtures("back_to_latest")
def test_a_list_that_already_has_the_date_facet_is_left_alone():
    _store(_migrate(BEFORE), ["scriptorium", "text_date"])

    assert _stored(_migrate(AFTER)) == ["scriptorium", "text_date"]


@pytest.mark.django_db(transaction=True)
@pytest.mark.usefixtures("back_to_latest")
def test_a_site_with_no_stored_list_gets_no_row():
    _migrate(BEFORE).get_model("common", "AppSettings").objects.filter(key=KEY).delete()

    apps = _migrate(AFTER)

    assert not apps.get_model("common", "AppSettings").objects.filter(key=KEY).exists()


@pytest.mark.django_db(transaction=True)
@pytest.mark.usefixtures("back_to_latest")
@pytest.mark.parametrize("value", ["not json", '{"a": 1}'])
def test_a_value_that_is_not_a_list_is_left_alone_both_ways(value):
    _store_raw(_migrate(BEFORE), value)

    assert _stored_raw(_migrate(AFTER)) == value
    assert _stored_raw(_migrate(BEFORE)) == value


@pytest.mark.django_db(transaction=True)
@pytest.mark.usefixtures("back_to_latest")
def test_reversing_removes_the_date_facet():
    _store(_migrate(AFTER), ["text_date", "scriptorium"])

    assert _stored(_migrate(BEFORE)) == ["scriptorium"]
