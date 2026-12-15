from dataclasses import asdict
from typing import cast

from rest_framework import serializers

from apps.common.models import Date
from apps.manuscripts.models import (
    BibliographicSource,
    CatalogueNumber,
    CurrentItem,
    HistoricalItem,
    HistoricalItemDescription,
    HistoricalItemOrigin,
    ImageText,
    ItemImage,
    ItemPart,
    MsDescArea,
    Repository,
    Text,
    TextItemPart,
)
from apps.manuscripts.services.rights import resolve


def date_order(date: Date) -> tuple[int, int, str, int]:
    return (date.min_weight, date.max_weight, date.date, date.pk)


class OrderedDatesField(serializers.ManyRelatedField):
    def to_representation(self, iterable):
        return super().to_representation(sorted(iterable, key=date_order))


class RepositorySerializer(serializers.ModelSerializer):
    place = serializers.CharField(source="place.name", default="", read_only=True)

    class Meta:
        model = Repository
        fields = ["name", "label", "place", "url"]


class CurrentItemSerializer(serializers.ModelSerializer):
    repository = RepositorySerializer()

    class Meta:
        model = CurrentItem
        fields = ["repository", "shelfmark"]


class BibliographicSourceSerializer(serializers.ModelSerializer):
    class Meta:
        model = BibliographicSource
        fields = ["name", "label"]


class CatalogueNumberSerializer(serializers.ModelSerializer):
    catalogue = BibliographicSourceSerializer()

    class Meta:
        model = CatalogueNumber
        fields = ["number", "url", "catalogue"]


class HistoricalItemDescriptionSerializer(serializers.ModelSerializer):
    source = BibliographicSourceSerializer()

    class Meta:
        model = HistoricalItemDescription
        fields = ["source", "content"]


class HistoricalItemOriginSerializer(serializers.ModelSerializer):
    place = serializers.CharField(source="place.name", read_only=True)

    class Meta:
        model = HistoricalItemOrigin
        fields = ["place", "dubitable"]


class HistoricalItemSerializer(serializers.ModelSerializer):
    catalogue_numbers = CatalogueNumberSerializer(many=True)
    descriptions = HistoricalItemDescriptionSerializer(many=True)
    origins = HistoricalItemOriginSerializer(many=True, read_only=True)
    type = serializers.CharField(source="get_type_display", read_only=True)
    date_display = serializers.CharField(source="date.date", read_only=True)
    probable_dates = OrderedDatesField(child_relation=serializers.StringRelatedField(), read_only=True)

    class Meta:
        model = HistoricalItem
        fields = [
            "id",
            "type",
            "format",
            "date",
            "date_display",
            "probable_dates",
            "probable_text_date",
            "dating_notes",
            "catalogue_numbers",
            "descriptions",
            "origins",
        ]


class MsDescAreaSerializer(serializers.ModelSerializer):
    class Meta:
        model = MsDescArea
        fields = ["area", "content"]


class TextSerializer(serializers.ModelSerializer):
    date = serializers.StringRelatedField()
    probable_dates = OrderedDatesField(child_relation=serializers.StringRelatedField(), read_only=True)

    class Meta:
        model = Text
        fields = ["id", "name", "date", "probable_dates", "dating_notes"]


class TextItemPartSerializer(serializers.ModelSerializer):
    copy_date = serializers.StringRelatedField()
    text = TextSerializer()

    class Meta:
        model = TextItemPart
        fields = ["id", "locus", "copy_date", "text"]


class ItemPartDetailSerializer(serializers.ModelSerializer):
    current_item = CurrentItemSerializer()
    historical_item = HistoricalItemSerializer()
    msdesc_areas = serializers.SerializerMethodField()
    texts = TextItemPartSerializer(source="text_links", many=True, read_only=True)

    class Meta:
        model = ItemPart
        fields = ["id", "current_item", "historical_item", "display_label", "msdesc_areas", "texts"]

    def get_msdesc_areas(self, obj) -> list[dict]:
        # Publication gate: the public API never
        # serves unpublished areas. Filtered in Python over `.all()` so the
        # viewset's `msdesc_areas` prefetch cache is reused, not re-queried.
        published = [area for area in obj.msdesc_areas.all() if area.is_published]
        return cast(list[dict], MsDescAreaSerializer(published, many=True).data)


class ItemPartListSerializer(serializers.ModelSerializer):
    type = serializers.CharField(source="historical_item.get_type_display")
    format = serializers.CharField(source="historical_item.format")
    language = serializers.CharField(source="historical_item.language")
    hair_type = serializers.CharField(source="historical_item.hair_type")
    date = serializers.CharField(source="historical_item.date")
    # Fields from CurrentItem, which is optional on a part.
    repository_id = serializers.IntegerField(source="current_item.repository_id", read_only=True, allow_null=True)
    shelfmark = serializers.CharField(source="current_item.shelfmark", read_only=True, allow_null=True)

    class Meta:
        model = ItemPart
        fields = [
            "id",
            "type",
            "format",
            "language",
            "hair_type",
            "date",
            "repository_id",
            "shelfmark",
            "display_label",
        ]


class ImageTextSerializer(serializers.ModelSerializer):
    class Meta:
        model = ImageText
        fields = ["type", "content", "language"]


class ImageTextDetailSerializer(ImageTextSerializer):
    class Meta(ImageTextSerializer.Meta):
        fields = ["id", "item_image", *ImageTextSerializer.Meta.fields, "status", "created", "modified"]


class ImageSerializer(serializers.ModelSerializer):
    texts = ImageTextSerializer(many=True)
    iiif_image = serializers.URLField(source="image.iiif.identifier")
    # Live image graphs, annotated by `ImageViewSet` so a list costs no per-row COUNT.
    number_of_annotations = serializers.IntegerField(source="annotation_count", read_only=True)
    rights = serializers.SerializerMethodField()

    class Meta:
        model = ItemImage
        fields = [
            "id",
            "iiif_image",
            "locus",
            "number_of_annotations",
            "texts",
            "item_part",
            "rights",
        ]

    def get_rights(self, obj: ItemImage) -> dict[str, str]:
        return asdict(resolve(obj))
