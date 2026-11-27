from django.db import connection
from django.db.migrations.executor import MigrationExecutor
import pytest

BEFORE = [("manuscripts", "0039_historicalitemprobabledate")]
AFTER = [("manuscripts", "0040_link_probable_text_dates")]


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


@pytest.mark.django_db(transaction=True)
@pytest.mark.usefixtures("back_to_latest")
def test_a_probable_text_date_is_linked_to_the_date_with_the_same_label():
    old = _migrate(BEFORE)
    Date = old.get_model("common", "Date")
    HistoricalItem = old.get_model("manuscripts", "HistoricalItem")
    first = Date.objects.create(date="s. xii med.", min_weight=1140, max_weight=1160)
    Date.objects.create(date="S. XII  med.", min_weight=1140, max_weight=1160)
    attributed = Date.objects.create(date="1170x1180", min_weight=1170, max_weight=1180)
    texts = {
        "matched": " S. xii   MED. ",
        "attributed": "1170X1180",
        "unknown": "probably 1140s",
        "blank": "",
        "spaces": "   ",
    }
    items = {
        name: HistoricalItem.objects.create(
            type="charter", date=attributed if name == "attributed" else None, probable_text_date=text
        ).pk
        for name, text in texts.items()
    }

    new = _migrate(AFTER)

    links = new.get_model("manuscripts", "HistoricalItemProbableDate").objects.values_list("historical_item", "date")
    assert list(links) == [(items["matched"], first.pk)]
    kept = dict(new.get_model("manuscripts", "HistoricalItem").objects.values_list("pk", "probable_text_date"))
    assert kept == {items[name]: text for name, text in texts.items()}


@pytest.mark.django_db(transaction=True)
@pytest.mark.usefixtures("back_to_latest")
def test_a_probable_text_date_with_the_label_of_the_attributed_date_is_not_linked():
    old = _migrate(BEFORE)
    Date = old.get_model("common", "Date")
    HistoricalItem = old.get_model("manuscripts", "HistoricalItem")
    first = Date.objects.create(date="Saec. ix1/4", min_weight=800, max_weight=825)
    second = Date.objects.create(date="Saec. ix1/4", min_weight=800, max_weight=825)
    HistoricalItem.objects.create(type="charter", date=second, probable_text_date="saec. ix1/4")
    undated = HistoricalItem.objects.create(type="charter", probable_text_date="saec. ix1/4")

    new = _migrate(AFTER)

    links = new.get_model("manuscripts", "HistoricalItemProbableDate").objects.values_list("historical_item", "date")
    assert list(links) == [(undated.pk, first.pk)]


@pytest.mark.django_db(transaction=True)
@pytest.mark.usefixtures("back_to_latest")
def test_linking_again_after_a_reverse_keeps_one_link():
    old = _migrate(BEFORE)
    date = old.get_model("common", "Date").objects.create(date="s. xii med.", min_weight=1140, max_weight=1160)
    item = old.get_model("manuscripts", "HistoricalItem").objects.create(
        type="charter", probable_text_date="s. xii med."
    )
    _migrate(AFTER)
    _migrate(BEFORE)

    new = _migrate(AFTER)

    links = new.get_model("manuscripts", "HistoricalItemProbableDate").objects.values_list("historical_item", "date")
    assert list(links) == [(item.pk, date.pk)]
