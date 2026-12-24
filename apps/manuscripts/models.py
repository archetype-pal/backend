from django.conf import settings
from django.core import checks
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.functions import Lower
import django_tagulous.models
from djiiif import IIIFField

from apps.common.permissions import can_read_drafts


class ItemFormat(models.Model):
    name = models.CharField(max_length=120)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


def _choices(labels: list[str]) -> list[tuple[str, str]]:
    """`(value, label)` pairs for a settings-driven vocabulary: the value is the lower-cased label."""
    return [(label.lower(), label) for label in labels]


def type_label(value: str) -> str:
    return value[:1].upper() + value[1:].lower()


def _type_choices(labels: list[str]) -> list[tuple[str, str]]:
    """`(value, label)` pairs for a type vocabulary: stored lower-cased, shown with its first letter capitalised."""
    return [(label.lower(), type_label(label)) for label in labels]


class Repository(models.Model):
    name = models.CharField(max_length=100)
    label = models.CharField(max_length=30)
    place = models.ForeignKey(
        "common.Place", on_delete=models.SET_NULL, null=True, blank=True, related_name="repositories"
    )
    url = models.URLField(null=True, blank=True)
    type = models.CharField(max_length=30, choices=_type_choices(settings.REPOSITORY_TYPES), null=True)

    # The copyright notice for this repository's images: `attribution` is the text shown with
    # them, `rights_statement` the licence or rights page (a URI, as IIIF Presentation 3.0 requires).
    rights_statement = models.URLField(blank=True, default="", db_default="")
    attribution = models.TextField(blank=True, default="", db_default="")
    # Staff-only: who was asked, when, and what they answered.
    rights_notes = models.TextField(blank=True, default="", db_default="")

    def __str__(self):
        return self.label

    class Meta:
        verbose_name_plural = "Repositories"
        ordering = ["name"]


class BibliographicSource(models.Model):
    """Used for citations of catalogues and manuscript descriptions"""

    name = models.CharField(max_length=200)
    label = models.CharField(max_length=100, help_text="A shorthand for the reference (e.g. BL)")

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class CurrentItem(models.Model):
    description = models.TextField(blank=True)
    repository = models.ForeignKey(Repository, on_delete=models.PROTECT)
    shelfmark = models.CharField("Shelfmark", max_length=60)

    class Meta:
        ordering = ["repository", "shelfmark"]

    def __str__(self):
        return f"{self.repository.label} {self.shelfmark}"


class HistoricalItem(models.Model):
    # No `choices`: which types a site offers is a setting, and a record keeps the one it has.
    type = models.CharField(max_length=20)
    format = models.ForeignKey(ItemFormat, null=True, blank=True, on_delete=models.SET_NULL)
    language = models.CharField(max_length=100, null=True, blank=True)

    hair_type = models.CharField(
        "Hair Type",
        max_length=20,
        choices=_choices(settings.HISTORICAL_ITEM_HAIR_TYPES),
        null=True,
        blank=True,
    )

    # SET_NULL, not CASCADE: `common.Date` is a shared lookup row referenced by
    # many HistoricalItems (and Hands). Deleting one Date must not delete the
    # manuscripts that point at it — just unset the link.
    date = models.ForeignKey("common.Date", on_delete=models.SET_NULL, null=True, blank=True)
    probable_text_date = models.CharField(max_length=100, blank=True, default="", db_default="")
    dating_notes = models.TextField(blank=True, default="", db_default="")
    probable_dates = models.ManyToManyField(
        "common.Date", through="HistoricalItemProbableDate", related_name="probable_for_historical_items", blank=True
    )

    class Meta:
        verbose_name = "Historical Item"
        ordering = ["id"]

    @classmethod
    def check(cls, **kwargs):
        limit = cls._meta.get_field("type").max_length
        too_long = [label for label in settings.HISTORICAL_ITEM_TYPES if len(label) > limit]
        message = f"HISTORICAL_ITEM_TYPES: at most {limit} characters each, which these exceed: {', '.join(too_long)}."
        return [*super().check(**kwargs), *([checks.Error(message, obj=cls)] if too_long else [])]

    @classmethod
    def type_choices(cls) -> dict[str, str]:
        """The types on offer, by stored value: the site's own list, then any other that a record has."""
        used = cls.objects.order_by("type").values_list("type", flat=True).distinct()
        return dict(_type_choices([*settings.HISTORICAL_ITEM_TYPES, *filter(None, used)]))

    def get_type_display(self) -> str:
        return type_label(self.type or "")

    def get_catalogue_numbers_display(self) -> str:
        # Prefix each number with its (abbreviated) source, e.g. "Ker 236" — a bare
        # "236" is meaningless on its own.
        return ", ".join(f"{cn.catalogue.label} {cn.number}" for cn in self.catalogue_numbers.all())

    def __str__(self):
        return f"{self.get_type_display()} {self.get_catalogue_numbers_display()}"


class HistoricalItemDateAssessment(models.Model):
    # Unused: the dating now lives on HistoricalItem. Kept one release so migration
    # 0037 can reverse into it; drop it in the next release.
    historical_item = models.ForeignKey(
        HistoricalItem,
        verbose_name=HistoricalItem._meta.verbose_name,
        related_name="date_assessments",
        on_delete=models.CASCADE,
    )
    date = models.ForeignKey(
        "common.Date",
        related_name="historical_item_assessments",
        on_delete=models.CASCADE,
    )
    probable_text_date = models.CharField(max_length=100, blank=True, default="")
    dating_notes = models.TextField(blank=True, default="")

    class Meta:
        verbose_name = "Date Assessment"
        ordering = ["historical_item", "date"]
        constraints = [
            models.UniqueConstraint(
                fields=["historical_item", "date"],
                name="historical_item_date_assessment_unique",
            ),
        ]

    def clean(self):
        super().clean()
        if self.historical_item_id and self.date_id and self.historical_item.date_id != self.date_id:
            raise ValidationError(
                {"date": ("Date assessment date must match the date assigned to the historical item.")}
            )

    def save(self, *args, **kwargs):
        self.clean()
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.historical_item} - {self.date}"


class HistoricalItemProbableDate(models.Model):
    historical_item = models.ForeignKey(HistoricalItem, related_name="probable_date_links", on_delete=models.CASCADE)
    date = models.ForeignKey("common.Date", related_name="+", on_delete=models.PROTECT)

    class Meta:
        verbose_name = "item probable date"
        constraints = [
            models.UniqueConstraint(fields=["historical_item", "date"], name="historical_item_probable_date_unique"),
        ]

    def __str__(self) -> str:
        return f"{self.historical_item} - {self.date}"


class HistoricalItemDescription(models.Model):
    historical_item = models.ForeignKey(
        HistoricalItem,
        verbose_name=HistoricalItem._meta.verbose_name,
        related_name="descriptions",
        on_delete=models.CASCADE,
    )
    source = models.ForeignKey("BibliographicSource", on_delete=models.CASCADE)
    # blank=True, matching MsDescArea.content and for the same reason: since the
    # TEI-description work (services/tei/description.py) a row can be converted to linked
    # prose and then cleared mid-edit. A bare TextField() renders as
    # required/allow_blank=False in DRF, so emptying one 400s on PATCH.
    content = models.TextField(blank=True, default="")

    class Meta:
        verbose_name = "Description"
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.source} - {self.historical_item}"


class ItemPartQuerySet(models.QuerySet):
    def visible_to(self, user) -> ItemPartQuerySet:
        """Leaves out the import's placeholder part (`ItemPart.FIRST_REAL_ID`), except for staff and superusers."""
        if can_read_drafts(user):
            return self
        return self.filter(pk__gte=ItemPart.FIRST_REAL_ID)  # type: ignore[no-any-return]


class ItemPart(models.Model):
    # The DigiPal import filed every image that had no part under one made-up
    # part, pk -1, "Created for all the nulls". Ids the database hands out start
    # here, so a lower one is that placeholder. The public API and the search
    # indexes leave out the part and its images; the backoffice still shows them.
    FIRST_REAL_ID = 1

    historical_item = models.ForeignKey(
        HistoricalItem, verbose_name=HistoricalItem._meta.verbose_name, on_delete=models.CASCADE
    )
    custom_label = models.CharField(
        max_length=80,
        default="",
        blank=True,
        help_text="A custom label for this part. If blank the shelfmark will be used as a label.",
    )
    current_item = models.ForeignKey(CurrentItem, null=True, blank=True, on_delete=models.PROTECT)
    current_item_locus = models.CharField(
        "Locus", max_length=30, blank=True, default="", help_text="the location of this part in the Current Item"
    )

    objects = ItemPartQuerySet.as_manager()

    class Meta:
        ordering = ["id"]

    def display_label(self) -> str:
        """The part's name on every surface, from columns rather than the admin `__str__`s; blanks are skipped."""
        if self.custom_label:
            return str(self.custom_label)
        if item := self.current_item:
            parts = [item.repository.label, item.shelfmark, self.current_item_locus]
        else:
            parts = [self.historical_item.get_type_display(), self.historical_item.get_catalogue_numbers_display()]
        return " ".join(filter(None, parts))

    def __str__(self) -> str:
        return self.display_label()


class Text(models.Model):
    name = models.CharField(max_length=200)
    date = models.ForeignKey("common.Date", on_delete=models.PROTECT, null=True, blank=True, related_name="text_dates")
    probable_dates = models.ManyToManyField(
        "common.Date", through="TextProbableDate", related_name="probable_for_texts", blank=True
    )
    dating_notes = models.TextField(blank=True, default="", db_default="")

    class Meta:
        ordering = ["name"]
        verbose_name = "text"
        constraints = [models.UniqueConstraint(Lower("name"), name="manuscripts_text_name_ci_unique")]

    def __str__(self) -> str:
        return str(self.name)


class TextProbableDate(models.Model):
    text = models.ForeignKey(Text, related_name="probable_date_links", on_delete=models.CASCADE)
    date = models.ForeignKey("common.Date", related_name="+", on_delete=models.PROTECT)

    class Meta:
        verbose_name = "text probable date"
        constraints = [models.UniqueConstraint(fields=["text", "date"], name="text_probable_date_unique")]

    def __str__(self) -> str:
        return f"{self.text} - {self.date}"


class TextItemPart(models.Model):
    text = models.ForeignKey(Text, on_delete=models.PROTECT, related_name="item_part_links")
    item_part = models.ForeignKey(ItemPart, on_delete=models.CASCADE, related_name="text_links")
    copy_date = models.ForeignKey(
        "common.Date", on_delete=models.PROTECT, null=True, blank=True, related_name="text_copy_dates"
    )
    locus = models.CharField(max_length=60, blank=True, default="", db_default="")

    class Meta:
        ordering = ["item_part", "id"]
        verbose_name = "text in an item part"
        verbose_name_plural = "texts in item parts"
        constraints = [models.UniqueConstraint(fields=["item_part", "text"], name="manuscripts_textitempart_unique")]

    def __str__(self) -> str:
        return f"{self.text} {self.locus}".strip()


class CatalogueNumber(models.Model):
    historical_item = models.ForeignKey(
        HistoricalItem,
        verbose_name=HistoricalItem._meta.verbose_name,
        related_name="catalogue_numbers",
        on_delete=models.CASCADE,
    )
    number = models.CharField(max_length=30)
    catalogue = models.ForeignKey("BibliographicSource", on_delete=models.CASCADE)
    url = models.URLField(null=True)

    class Meta:
        verbose_name = "Catalogue Number"
        ordering = ["number"]

    def __str__(self):
        return f"{self.catalogue.label} {self.number}"


class HistoricalItemOrigin(models.Model):
    historical_item = models.ForeignKey(HistoricalItem, related_name="origins", on_delete=models.CASCADE)
    place = models.ForeignKey("common.Place", related_name="historical_item_origins", on_delete=models.PROTECT)
    evidence = models.TextField(blank=True)
    dubitable = models.BooleanField(default=False)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["historical_item", "place"], name="historical_item_origin_place_unique"),
        ]

    def clean(self):
        super().clean()
        if self.pk and type(self).objects.filter(pk=self.pk).exclude(historical_item_id=self.historical_item_id):
            raise ValidationError({"historical_item": "An origin cannot be moved to another manuscript."})

    def save(self, *args, **kwargs):
        self.clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.place} (?)" if self.dubitable else str(self.place)


class ItemImageQuerySet(models.QuerySet):
    def visible_to(self, user) -> ItemImageQuerySet:
        """Leaves out the images filed under the import's placeholder part, like `ItemPartQuerySet.visible_to`."""
        if can_read_drafts(user):
            return self
        return self.filter(item_part_id__gte=ItemPart.FIRST_REAL_ID)  # type: ignore[no-any-return]

    def in_reading_order(self) -> ItemImageQuerySet:
        """Each part's images in the order its editors gave them; those without a number follow, by locus."""
        return self.order_by(  # type: ignore[no-any-return]
            "item_part", models.F("sequence").asc(nulls_last=True), "locus", "id"
        )


class ItemImage(models.Model):
    item_part = models.ForeignKey(ItemPart, related_name="images", on_delete=models.CASCADE)
    image = IIIFField(max_length=200, upload_to="historical_items")
    locus = models.CharField(max_length=72, blank=True, default="")
    # The place among the part's images, where an editor set one.
    sequence = models.PositiveIntegerField(null=True, blank=True)
    tags = django_tagulous.models.TagField(force_lowercase=True, blank=True)
    # Only for an image whose terms differ from its repository's; empty inherits them
    # (`services.rights.resolve`).
    rights_statement = models.URLField(blank=True, default="", db_default="")
    attribution = models.TextField(blank=True, default="", db_default="")

    objects = ItemImageQuerySet.as_manager()

    class Meta:
        ordering = ["item_part", "locus"]

    def __str__(self) -> str:
        return f"{self.item_part} (locus: {self.locus})"


class ImageTextQuerySet(models.QuerySet):
    def visible_to(self, user) -> ImageTextQuerySet:
        """Public-visibility rule in one place: a user who may read drafts (staff or superuser)
        sees every status; everyone else sees only Live/Reviewed rows."""
        if can_read_drafts(user):
            return self
        return self.filter(status__in=self.model.PUBLIC_STATUSES)  # type: ignore[no-any-return]


class ImageText(models.Model):
    class Type(models.TextChoices):
        TRANSCRIPTION = "Transcription"
        TRANSLATION = "Translation"

    class Status(models.TextChoices):
        DRAFT = "Draft"
        REVIEW = "Review"
        LIVE = "Live"
        REVIEWED = "Reviewed"

    # What a reader who may not read drafts sees; the search indexes hold only these rows.
    PUBLIC_STATUSES = (Status.LIVE, Status.REVIEWED)

    item_image = models.ForeignKey(ItemImage, related_name="texts", on_delete=models.CASCADE)
    # blank=True: a new text is created empty and written in the editor
    # afterwards (frontend#143), and `is_empty` already expects that.
    content = models.TextField(blank=True, default="")
    type = models.CharField(max_length=32, choices=Type.choices)
    # Changed only by `services.image_texts.transition_texts`, which records a
    # `StatusTransition` for every change; the generic API reads it only.
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT)
    language = models.CharField(max_length=100, blank=True, default="")
    # When an editor sends a draft to a reviewer, we record who
    # they nominated. Cleared when the row leaves Review (back to Draft
    # or onward to Live). Doesn't constrain who *can* approve — anyone
    # who can use the management API (`can_manage`) can — but it makes
    # the queue UI honest about who's expected to look at it.
    review_assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="image_texts_assigned_for_review",
    )
    created = models.DateTimeField(auto_now_add=True)
    modified = models.DateTimeField(auto_now=True)

    objects = ImageTextQuerySet.as_manager()

    class Meta:
        ordering = ["-created"]
        constraints = [
            models.UniqueConstraint(
                fields=["item_image", "type"],
                name="imagetext_one_per_kind_per_image",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.item_image} - {self.get_type_display()}"


class StatusTransition(models.Model):
    """The editorial history of an `ImageText`: one row per status change.

    Records the editorial-state transitions specifically (Draft → Review
    → Live → Reviewed) so the reviewer queue can show "who sent this for
    review when, with what note." This, not the generic `EditEvent` log, is
    what the review queue and a text's history read.
    """

    image_text = models.ForeignKey(ImageText, related_name="status_transitions", on_delete=models.CASCADE)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="status_transitions",
    )
    from_status = models.CharField(max_length=16, choices=ImageText.Status.choices)
    to_status = models.CharField(max_length=16, choices=ImageText.Status.choices)
    note = models.TextField(blank=True, default="")
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created"]
        indexes = [models.Index(fields=["image_text", "-created"])]

    def __str__(self) -> str:
        return f"#{self.pk} {self.image_text_id} {self.from_status}→{self.to_status} by user={self.actor_id}"


class MsDescArea(models.Model):
    """One TEI msDesc area fragment per ItemPart.

    ``content`` is a TEI *element fragment* rooted at the area element
    (``<physDesc>…</physDesc>``), not a full document. The ``(item_part,
    area)`` unique constraint mirrors ``ImageText``'s ``(item_image, type)``
    pattern — every save overwrites the single visible row. ``is_published``
    gates the public read path so partially-authored TEI never
    goes live; deliberately a single checkbox, NOT ImageText's four-state
    review workflow.
    """

    class Area(models.TextChoices):
        # Values are the canonical TEI element names (the fragment roots), so
        # labels are set explicitly rather than auto-derived ("Ms Identifier").
        MS_IDENTIFIER = "msIdentifier", "msIdentifier"
        MS_CONTENTS = "msContents", "msContents"
        PHYS_DESC = "physDesc", "physDesc"
        HISTORY = "history", "history"

    item_part = models.ForeignKey(ItemPart, related_name="msdesc_areas", on_delete=models.CASCADE)
    area = models.CharField(max_length=32, choices=Area.choices)
    # blank=True: the management serializer is the only write path, and an area
    # cleared back to empty must stay a valid save — the is_published gate
    # exists precisely because content can be partial.
    content = models.TextField(blank=True, default="")
    is_published = models.BooleanField(default=False)
    created = models.DateTimeField(auto_now_add=True)
    modified = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["item_part", "area"]
        constraints = [
            models.UniqueConstraint(
                fields=["item_part", "area"],
                name="msdescarea_one_per_area_per_part",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.item_part} - {self.area}"
