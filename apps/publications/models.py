from django.contrib.auth import get_user_model
from django.core.validators import RegexValidator
from django.db import models
import django_tagulous.models
from tinymce.models import HTMLField

# A carousel item or partner links to a full URL or a site-relative path.
LINK_VALIDATOR = RegexValidator(r"^(https?://.+|/.*)$", "Enter a full URL or a relative path starting with /.")

User = get_user_model()


class CarouselItem(models.Model):
    ordering = models.PositiveIntegerField(default=0, db_index=True, verbose_name="ordering")
    image = models.ImageField(upload_to="carousel", help_text="The image for this item")
    title = models.CharField(
        max_length=150, help_text="The caption under the image of this item. This can contain some inline HTML."
    )
    url = models.CharField(
        max_length=200,
        blank=True,
        validators=[LINK_VALIDATOR],
        help_text="Full URL or relative path (e.g. /about).",
    )

    def __str__(self):
        return self.title

    class Meta:
        ordering = ["ordering"]


class Partner(models.Model):
    ordering = models.PositiveIntegerField(default=0, db_index=True, verbose_name="ordering")
    logo = models.ImageField(upload_to="partners", help_text="The logo for this partner")
    name = models.CharField(max_length=150, help_text="The partner's name")
    url = models.CharField(
        max_length=200,
        blank=True,
        validators=[LINK_VALIDATOR],
        help_text="Full URL or relative path (e.g. /about).",
    )

    def __str__(self):
        return self.name

    class Meta:
        ordering = ["ordering"]


class Event(models.Model):
    title = models.CharField(max_length=150)
    slug = models.SlugField(max_length=150, unique=True)
    content = HTMLField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.title

    class Meta:
        ordering = ["-created_at"]


class Publication(models.Model):
    class Status(models.TextChoices):
        DRAFT = "Draft"
        PUBLISHED = "Published"

    title = models.CharField(max_length=350)
    slug = models.SlugField(max_length=150, unique=True)
    content = HTMLField(blank=True)
    preview = HTMLField(blank=True)

    author = models.ForeignKey(User, on_delete=models.CASCADE)

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.DRAFT,
        help_text="With Draft chosen, will only be shown for admin users on the site.",
    )
    keywords = django_tagulous.models.TagField(force_lowercase=True, max_count=10, space_delimiter=False, blank=True)
    is_blog_post = models.BooleanField(default=False)
    is_news = models.BooleanField(default=False)
    is_featured = models.BooleanField(default=False)
    allow_comments = models.BooleanField(default=True)
    similar_posts = models.ManyToManyField("self", blank=True)
    published_at = models.DateTimeField(blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.title

    class Meta:
        ordering = ["-created_at"]


class Comment(models.Model):
    post = models.ForeignKey(Publication, on_delete=models.CASCADE, related_name="comments")
    parent = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="replies")
    content = models.TextField()

    author_name = models.CharField(max_length=150)
    author_email = models.EmailField(blank=True)
    author_website = models.URLField(blank=True, null=True)

    is_approved = models.BooleanField(default=False, help_text="Show on website?")
    is_deleted = models.BooleanField(default=False)
    disqus_id = models.CharField(max_length=32, unique=True, null=True, blank=True, editable=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.author_name} -> {self.post.title}"

    class Meta:
        ordering = ["-created_at"]


class CommentEmailOptOut(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="comment_email_opt_out")
