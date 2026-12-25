from typing import Any

from django.contrib.auth import get_user_model
from django.db import transaction
from rest_framework import serializers

from apps.common.models import AppSettings, Date, Place, SiteLabel
from apps.common.services.site_features import SITE_FEATURES_KEY_PREFIX, flatten_settings


def validated_data(serializer_class: type[serializers.Serializer], data: Any, **context: Any) -> Any:
    """Run `serializer_class` over `data`, raising DRF's 400 on invalid input; returns `validated_data`."""
    serializer = serializer_class(data=data, context=context)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


class UserSummarySerializer(serializers.ModelSerializer):
    """How a user is shown inside another resource (an author, an owner, a reviewer)."""

    class Meta:
        model = get_user_model()
        fields = ["id", "username", "first_name", "last_name"]


class DateManagementSerializer(serializers.ModelSerializer):
    class Meta:
        model = Date
        fields = ["id", "date", "min_weight", "max_weight"]

    def validate(self, attrs):
        attrs = super().validate(attrs)
        first, last = (attrs.get(name, getattr(self.instance, name, 0)) for name in ("min_weight", "max_weight"))
        # 0 stands for "no year", also while the two are entered one after the other.
        if attrs.keys() & {"min_weight", "max_weight"} and first and last and first > last:
            raise serializers.ValidationError(
                f"The first year ({first}) is after the last year ({last}). "
                "To move both later, change the last one first; to move both earlier, the first one."
            )
        return attrs


class OrderedDatesField(serializers.ManyRelatedField):
    """Dates by their years, earliest first, then by label."""

    def to_representation(self, iterable):
        dates = sorted(iterable, key=lambda date: (date.min_weight, date.max_weight, date.date, date.pk))
        return super().to_representation(dates)


class ProbableDatesManagementSerializer(serializers.ModelSerializer):
    """Reads and writes `probable_dates` on a record with one attributed date."""

    attributed_date_field = "date"
    probable_dates = OrderedDatesField(
        child_relation=serializers.PrimaryKeyRelatedField(queryset=Date.objects.all()), required=False
    )

    def validate_probable_dates(self, value: list[Date]) -> list[Date]:
        if len({date.pk for date in value}) != len(value):
            raise serializers.ValidationError("A probable date can be listed only once.")
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        record = self.instance
        name = self.attributed_date_field
        date = attrs[name] if name in attrs else getattr(record, name, None)
        probable_dates = attrs.get("probable_dates", record.probable_dates.all() if record else [])
        if date is not None and date in probable_dates:
            raise serializers.ValidationError({"probable_dates": "A probable date cannot be the attributed date."})
        return attrs

    def create(self, validated_data):
        probable_dates = validated_data.pop("probable_dates", None)
        with transaction.atomic():
            record = super().create(validated_data)
            if probable_dates is not None:
                record.probable_dates.set(probable_dates)
        return record

    def update(self, instance, validated_data):
        probable_dates = validated_data.pop("probable_dates", None)
        with transaction.atomic():
            record = super().update(instance, validated_data)
            if probable_dates is not None:
                record.probable_dates.set(probable_dates)
        return record


class PlaceManagementSerializer(serializers.ModelSerializer):
    class Meta:
        model = Place
        fields = ["id", "name"]

    def validate_name(self, value: str) -> str:
        # DRF doesn't enforce the Lower("name") constraint; without this it's a 500.
        name = value.strip()
        duplicates = Place.objects.filter(name__iexact=name)
        if self.instance is not None:
            duplicates = duplicates.exclude(pk=self.instance.pk)
        if duplicates.exists():
            raise serializers.ValidationError("A place with this name already exists.")
        return name


# --- site labels -------------------------------------------------------------

# Labels holding a link target rather than copy. The frontend renders them as
# `href`s, so only site-relative paths and http(s) URLs are accepted — never a
# `javascript:` or protocol-relative (`//host`) value. Empty means "no link".
SITE_LABEL_URL_KEYS = frozenset({SiteLabel.Key.HOME_ABOUT_URL, SiteLabel.Key.HOME_CONTEXT_URL})


def is_safe_link(value: str) -> bool:
    value = value.strip()
    if not value:
        return True
    if value.startswith("/"):
        # Browsers read a backslash as a slash here, so "/\\evil.example" is as
        # protocol-relative as "//evil.example".
        return value[1:2] not in {"/", "\\"}
    return value.lower().startswith(("http://", "https://"))


class StrictCharField(serializers.CharField):
    """A string and nothing else — `CharField` would silently accept and stringify a number."""

    def to_internal_value(self, data):
        if not isinstance(data, str):
            self.fail("invalid")
        return super().to_internal_value(data)


class SiteLabelsWriteSerializer(serializers.Serializer):
    """`{"labels": {key: {lang: text}}}` — only the keys present are upserted."""

    # An empty `labels` is a no-op save (the backoffice sends only the keys that
    # changed); a key with no languages is still rejected.
    labels = serializers.DictField(
        child=serializers.DictField(child=StrictCharField(allow_blank=True), allow_empty=False),
    )

    def validate_labels(self, labels: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
        unknown = set(labels) - set(SiteLabel.Key.values)
        if unknown:
            raise serializers.ValidationError(f"Unknown key(s): {sorted(unknown)}")
        unsafe = [
            key
            for key, value in labels.items()
            if key in SITE_LABEL_URL_KEYS and not all(map(is_safe_link, value.values()))
        ]
        if unsafe:
            raise serializers.ValidationError(f"Link(s) for key(s) {sorted(unsafe)} must be a /path or an http(s) URL.")
        return labels


# --- site features -----------------------------------------------------------


class StrictSerializer(serializers.Serializer):
    def to_internal_value(self, data: Any) -> Any:
        # PUT is a destructive full replace, so an unknown key would be dropped
        # by DRF and then have its stored rows deleted behind a 200.
        if isinstance(data, dict) and (unknown := set(data) - set(self.fields)):
            raise serializers.ValidationError(dict.fromkeys(unknown, "Unknown key."))
        return super().to_internal_value(data)


class SearchCategoryWriteSerializer(StrictSerializer):
    enabled = serializers.BooleanField()
    visibleColumns = serializers.ListField(child=serializers.CharField())
    visibleFacets = serializers.ListField(child=serializers.CharField())
    # Clauses only: which of a clause's texts the results show. Left out, both.
    textDisplay = serializers.ChoiceField(choices=["transcription", "translation", "both"], required=False)


HEX_COLOR_REGEX = r"^#[0-9a-fA-F]{6}$"


class ThemeWriteSerializer(StrictSerializer):
    """Every colour is optional: one left out keeps its stored value."""

    primaryColor = serializers.RegexField(HEX_COLOR_REGEX, required=False)
    primaryForegroundColor = serializers.RegexField(HEX_COLOR_REGEX, required=False)
    accentColor = serializers.RegexField(HEX_COLOR_REGEX, required=False)
    titleBarBackgroundColor = serializers.RegexField(HEX_COLOR_REGEX, required=False)
    titleBarTextColor = serializers.RegexField(HEX_COLOR_REGEX, required=False)
    navBarBackgroundColor = serializers.RegexField(HEX_COLOR_REGEX, required=False)
    navBarTextColor = serializers.RegexField(HEX_COLOR_REGEX, required=False)


class BrandingWriteSerializer(StrictSerializer):
    # Either a manually-typed external URL or the path `BrandingLogoUploadView`
    # handed back (`default_storage.url(...)`, e.g. "/media/branding/x.png") —
    # `branding.logoUrl` is a plain string leaf either way. Blank means no logo;
    # left out, the stored logo stays.
    logoUrl = serializers.CharField(allow_blank=True, required=False)


MAX_LOGO_UPLOAD_SIZE = 10 * 1024 * 1024  # 10MB, matches the frontend's ImageUploadZone limit


def validate_logo_upload_size(file) -> None:
    if file.size > MAX_LOGO_UPLOAD_SIZE:
        raise serializers.ValidationError(f"Image must be {MAX_LOGO_UPLOAD_SIZE // (1024 * 1024)}MB or smaller.")


class BrandingLogoUploadSerializer(serializers.Serializer):
    logo = serializers.ImageField(validators=[validate_logo_upload_size])


class SiteFeaturesWriteSerializer(StrictSerializer):
    """A site-features write. `sections` and `searchCategories` are required and replace what is
    stored; `sectionOrder` replaces it when sent. `features`, `theme` and `branding` are merged key
    by key over the stored values, so a client that predates a key neither fails nor resets it."""

    sections = serializers.DictField(child=serializers.BooleanField(), allow_empty=False)
    sectionOrder = serializers.ListField(child=serializers.CharField(), required=False)
    features = serializers.DictField(child=serializers.BooleanField(), required=False)
    theme = ThemeWriteSerializer(required=False)
    branding = BrandingWriteSerializer(required=False)
    searchCategories = serializers.DictField(child=SearchCategoryWriteSerializer(), allow_empty=False)

    def validate_searchCategories(self, categories: dict[str, Any]) -> dict[str, Any]:  # noqa: N802
        if not any(category["enabled"] for category in categories.values()):
            raise serializers.ValidationError("At least one search category must remain enabled.")
        return categories

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        limit = AppSettings._meta.get_field("key").max_length - len(SITE_FEATURES_KEY_PREFIX)
        if any(len(dotted_key) > limit for dotted_key in flatten_settings(attrs)):
            raise serializers.ValidationError(f"Setting keys must be at most {limit} characters.")
        return attrs
