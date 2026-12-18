import json

from django.db import migrations

KEY = "site_features.searchCategories.scribes.visibleFacets"
NEW_FACET = "text_date"
ANCHOR = "scriptorium"


def _stored_facets(row) -> list | None:
    try:
        facets = json.loads(row.value)
    except (TypeError, ValueError):
        return None
    return facets if isinstance(facets, list) else None


def append_scribes_date_facet(apps, schema_editor):
    row = apps.get_model("common", "AppSettings").objects.filter(key=KEY).first()
    facets = _stored_facets(row) if row else None
    if facets is None or NEW_FACET in facets:
        return

    at = facets.index(ANCHOR) if ANCHOR in facets else 0
    row.value = json.dumps(facets[:at] + [NEW_FACET] + facets[at:])
    row.save(update_fields=["value"])


def remove_scribes_date_facet(apps, schema_editor):
    row = apps.get_model("common", "AppSettings").objects.filter(key=KEY).first()
    facets = _stored_facets(row) if row else None
    if facets is None or NEW_FACET not in facets:
        return

    row.value = json.dumps([facet for facet in facets if facet != NEW_FACET])
    row.save(update_fields=["value"])


class Migration(migrations.Migration):
    dependencies = [
        ("common", "0022_sitelabel_field_item_date"),
    ]

    operations = [
        migrations.RunPython(append_scribes_date_facet, remove_scribes_date_facet),
    ]
