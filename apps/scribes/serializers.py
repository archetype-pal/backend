from rest_framework import serializers

from apps.common.serializers import OrderedDatesField, ProbableDatesManagementSerializer
from apps.symbols_structure.models import Allograph

from .models import Hand, HandDescription, Scribe, Script
from .services import get_scribe_idiographs


class HandDescriptionSerializer(serializers.ModelSerializer):
    source_label = serializers.CharField(source="source.label", read_only=True, default=None)

    class Meta:
        model = HandDescription
        fields = ["id", "source_label", "content"]


class IdiographSerializer(serializers.ModelSerializer):
    character = serializers.StringRelatedField()

    class Meta:
        model = Allograph
        fields = ["id", "name", "character"]


class PublicDatingSerializer(serializers.ModelSerializer):
    probable_dates = OrderedDatesField(child_relation=serializers.StringRelatedField(), read_only=True)

    def get_fields(self):
        fields = super().get_fields()
        if not self.context.get("show_dating"):
            del fields["probable_dates"], fields["dating_notes"]
        return fields


class ScribeSerializer(PublicDatingSerializer):
    period = serializers.StringRelatedField()
    scriptorium = serializers.CharField(source="scriptorium.name", default="", read_only=True)
    idiographs = serializers.SerializerMethodField()

    class Meta:
        model = Scribe
        fields = ["id", "name", "period", "probable_dates", "dating_notes", "scriptorium", "idiographs"]

    def get_idiographs(self, instance):
        allographs = get_scribe_idiographs(instance)
        return IdiographSerializer(allographs, many=True).data


class HandSerializer(PublicDatingSerializer):
    # A hand under DigiPal's placeholder scribe (`Scribe.is_placeholder`) has no scribe.
    scribe = serializers.SerializerMethodField()
    scriptorium = serializers.SerializerMethodField()
    item_part_display_label = serializers.CharField(source="item_part.display_label", read_only=True)
    script = serializers.StringRelatedField()
    place = serializers.StringRelatedField()
    date = serializers.StringRelatedField()
    descriptions = HandDescriptionSerializer(many=True, read_only=True)

    class Meta:
        model = Hand
        fields = [
            "id",
            "name",
            "scribe",
            "item_part",
            "item_part_display_label",
            "script",
            "display_order",
            "date",
            "probable_dates",
            "dating_notes",
            "place",
            "descriptions",
            "scriptorium",
        ]

    def get_scribe(self, obj: Hand) -> int | None:
        return None if obj.scribe.is_placeholder else obj.scribe_id

    def get_scriptorium(self, obj: Hand) -> str:
        scriptorium = obj.scribe.scriptorium
        return "" if obj.scribe.is_placeholder or scriptorium is None else scriptorium.name


class ScriptManagementSerializer(serializers.ModelSerializer):
    class Meta:
        model = Script
        fields = ["id", "name"]


class ScribeManagementSerializer(ProbableDatesManagementSerializer):
    attributed_date_field = "period"
    period_display = serializers.StringRelatedField(source="period", read_only=True)
    scriptorium_display = serializers.StringRelatedField(source="scriptorium", read_only=True)
    hand_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Scribe
        fields = [
            "id",
            "name",
            "period",
            "period_display",
            "probable_dates",
            "dating_notes",
            "scriptorium",
            "scriptorium_display",
            "hand_count",
        ]


class HandDescriptionManagementSerializer(HandDescriptionSerializer):
    class Meta(HandDescriptionSerializer.Meta):
        fields = ["id", "hand", "source", "source_label", "content"]


class HandManagementSerializer(ProbableDatesManagementSerializer):
    scribe_name = serializers.CharField(source="scribe.name", read_only=True)
    item_part_display = serializers.StringRelatedField(source="item_part", read_only=True)
    script_name = serializers.CharField(source="script.name", read_only=True, default=None)
    date_display = serializers.StringRelatedField(source="date", read_only=True)
    place_display = serializers.StringRelatedField(source="place", read_only=True)
    descriptions = HandDescriptionManagementSerializer(many=True, read_only=True)

    class Meta:
        model = Hand
        fields = [
            "id",
            "name",
            "scribe",
            "scribe_name",
            "item_part",
            "item_part_display",
            "script",
            "script_name",
            "display_order",
            "date",
            "date_display",
            "probable_dates",
            "dating_notes",
            "internal_note",
            "place",
            "place_display",
            "descriptions",
            "item_part_images",
        ]
