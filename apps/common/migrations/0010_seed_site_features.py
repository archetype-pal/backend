# Adds `AppSettings.is_public` (the enforced public/private visibility
# boundary described in apps.common.models.AppSettings — a public-facing
# view must filter on `is_public=True` rather than relying on a key-prefix
# convention) and seeds one `AppSettings` row per leaf site-features setting
# (key="site_features.<dotted.path>", e.g. "site_features.sections.search",
# is_public=True), replacing the frontend's config/site-features.json — the
# file this endpoint (apps.common.views.SiteFeaturesView) takes over from.
#
# Mirrors the frontend's `SiteFeaturesConfig` type, not the current content of
# its config/site-features.json (which predates the `features` flag map).
# Kept in sync manually with that type and with `DEFAULT_SITE_FEATURES` in
# apps/common/services/site_features.py, following the same pattern as `DEFAULT_LABELS` in
# 0008_sitelabel_per_key.py. `flatten_settings`/`unflatten_settings` are
# duplicated from `apps.common.views` rather than imported, per Django's
# "migrations should be self-contained" convention.
#
# Amended in place to also seed `theme` (`0015_seed_theme_colors.py` backfills
# the leaf rows for a database that already applied this migration and will
# never re-run it — see that migration's comment), the same way `features`
# was added before it (see `0011_seed_features_flag.py`). Amended again to add
# the four `titleBar`/`navBar` theme colours and the `branding.logoUrl` leaf
# (`0016_seed_branding_and_header_colors.py` backfills those for a database
# that already applied this migration). Amended again to add the texts
# facets for approved charter roles (`0023_append_charter_role_facets.py`
# appends them for a database that already applied this migration).
import json

from django.db import migrations, models

SITE_FEATURES_KEY = "site_features"
SITE_FEATURES_KEY_PREFIX = f"{SITE_FEATURES_KEY}."

DEFAULT_SITE_FEATURES = {
    "sections": {
        "search": True,
        "collection": True,
        "lightbox": True,
        "news": True,
        "blogs": True,
        "featureArticles": True,
        "events": True,
        "about": True,
    },
    "sectionOrder": [
        "search",
        "lightbox",
        "collection",
        "blogs",
        "featureArticles",
        "about",
        "news",
        "events",
    ],
    "features": {"manuscriptDescriptions": True},
    "theme": {
        "primaryColor": "#075783",
        "primaryForegroundColor": "#faf8f5",
        "accentColor": "#f59f0a",
        "titleBarBackgroundColor": "#075783",
        "titleBarTextColor": "#faf8f5",
        "navBarBackgroundColor": "#075783",
        "navBarTextColor": "#faf8f5",
    },
    "branding": {"logoUrl": ""},
    "searchCategories": {
        "manuscripts": {
            "enabled": True,
            "visibleColumns": [
                "Repository City",
                "Repository",
                "Shelfmark",
                "Locus",
                "Catalogue Num.",
                "Text Date",
                "Doc. Type",
                "Images",
            ],
            "visibleFacets": [
                "image_availability",
                "text_date",
                "format",
                "type",
                "repository_city",
                "repository_name",
                "script",
                "material",
                "deco_type",
                "seal_type",
                "seal_material",
                "origin_place",
            ],
        },
        "images": {
            "enabled": True,
            "visibleColumns": [
                "Repository City",
                "Repository",
                "Shelfmark",
                "Doc. Type",
                "Thumbnail",
                "Annotations",
            ],
            "visibleFacets": [
                "text_date",
                "locus",
                "type",
                "repository_city",
                "repository_name",
                "features",
                "components",
                "component_features",
                "tags",
            ],
        },
        "scribes": {
            "enabled": True,
            "visibleColumns": ["Scribe Name", "Date", "Scriptorium"],
            "visibleFacets": ["text_date", "scriptorium"],
        },
        "hands": {
            "enabled": True,
            "visibleColumns": [
                "Hand Title",
                "Repository City",
                "Repository",
                "Shelfmark",
                "Place",
                "Date",
                "Catalogue Num.",
            ],
            "visibleFacets": ["text_date", "repository_name", "repository_city", "place"],
        },
        "graphs": {
            "enabled": True,
            "visibleColumns": [
                "Repository City",
                "Repository",
                "Shelfmark",
                "Document Date",
                "Allograph",
                "Character",
                "Hand Name",
                "Thumbnail",
            ],
            "visibleFacets": [
                "character",
                "character_type",
                "allograph",
                "place",
                "repository_name",
                "repository_city",
                "features",
                "components",
                "component_features",
                "positions",
            ],
        },
        "texts": {
            "enabled": True,
            "visibleColumns": ["Repository City", "Repository", "Shelfmark", "Text Type", "MS Date"],
            "visibleFacets": [
                "text_date",
                "text_type",
                "type",
                "repository_city",
                "repository_name",
                "status",
                "language",
                "places",
                "people",
                "granters",
                "beneficiaries",
                "witnesses",
            ],
        },
        "clauses": {
            "enabled": True,
            "visibleColumns": [
                "Cat. Num.",
                "Document Type",
                "Repository City",
                "Repository",
                "Shelfmark",
                "Text Date",
                "Text Type",
                "Clause Type",
            ],
            "visibleFacets": [
                "type",
                "repository_city",
                "repository_name",
                "text_date",
                "text_type",
                "clause_type",
                "status",
            ],
        },
        "people": {
            "enabled": True,
            "visibleColumns": [
                "Cat. Num.",
                "Document Type",
                "Repository City",
                "Repository",
                "Shelfmark",
                "Text Date",
                "Text Type",
                "Category",
            ],
            "visibleFacets": [
                "type",
                "repository_city",
                "repository_name",
                "text_date",
                "text_type",
                "person_type",
                "status",
            ],
        },
        "places": {
            "enabled": True,
            "visibleColumns": [
                "Cat. Num.",
                "Document Type",
                "Repository City",
                "Repository",
                "Shelfmark",
                "Text Date",
                "Text Type",
                "Place Type",
            ],
            "visibleFacets": [
                "type",
                "repository_city",
                "repository_name",
                "text_date",
                "text_type",
                "place_type",
                "status",
            ],
        },
    },
}


def flatten_settings(obj, prefix=""):
    flat = {}
    for sub_key, sub_value in obj.items():
        dotted_key = f"{prefix}.{sub_key}" if prefix else sub_key
        if isinstance(sub_value, dict):
            flat.update(flatten_settings(sub_value, dotted_key))
        else:
            flat[dotted_key] = sub_value
    return flat


def seed_site_features(apps, schema_editor):
    AppSettings = apps.get_model("common", "AppSettings")

    for dotted_key, value in flatten_settings(DEFAULT_SITE_FEATURES).items():
        AppSettings.objects.get_or_create(
            key=f"{SITE_FEATURES_KEY_PREFIX}{dotted_key}",
            defaults={
                "value": json.dumps(value),
                "description": f"Site feature setting '{dotted_key}' (public site-features config).",
                "is_public": True,
            },
        )


def unseed_site_features(apps, schema_editor):
    AppSettings = apps.get_model("common", "AppSettings")
    AppSettings.objects.filter(key__startswith=SITE_FEATURES_KEY_PREFIX).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("common", "0009_appsettings"),
    ]

    operations = [
        migrations.AddField(
            model_name="appsettings",
            name="is_public",
            field=models.BooleanField(
                default=False, help_text="Whether this key may be served by an unauthenticated/public endpoint."
            ),
        ),
        migrations.RunPython(seed_site_features, unseed_site_features),
    ]
