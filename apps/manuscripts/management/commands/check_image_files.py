"""List the images whose file is missing, so a lost folder is noticed before a reader finds it.

Only reads. Run on the API container, e.g.:

    docker compose exec api python manage.py check_image_files
    docker compose exec api python manage.py check_image_files --unused
"""

import os
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.manuscripts.models import ItemImage
from apps.manuscripts.services.image_picker import IMAGE_EXTENSIONS

# Files of the site's pages, not manuscript images.
SITE_FOLDERS = frozenset({"branding", "carousel", "partners"})


class Command(BaseCommand):
    help = "List the images whose file is not in the media folder. Fails when there are any."

    def add_arguments(self, parser):
        parser.add_argument(
            "--unused",
            action="store_true",
            help="List the image files that no manuscript image uses instead (never fails). "
            "A carousel item, partner or page may still use one: check before deleting.",
        )

    def handle(self, *args, **options):
        root = Path(settings.MEDIA_ROOT)
        if options["unused"]:
            self.list_unused(root)
        else:
            self.list_missing(root)

    def list_missing(self, root: Path) -> None:
        images = ItemImage.objects.order_by("image", "id").values_list("id", "item_part_id", "image")
        missing = [row for row in images if not row[2] or not (root / row[2]).is_file()]
        for image_id, item_part_id, path in missing:
            self.stdout.write(f"image {image_id}\titem part {item_part_id}\t{path or '(no path)'}")
        if missing:
            raise CommandError(f"{len(missing)} of {len(images)} images have no file under {root}.")
        self.stdout.write(self.style.SUCCESS(f"All {len(images)} images have their file."))

    def list_unused(self, root: Path) -> None:
        used = set(ItemImage.objects.values_list("image", flat=True))
        count = 0
        for folder, subfolders, names in os.walk(root):
            if Path(folder) == root:
                subfolders[:] = [name for name in subfolders if name not in SITE_FOLDERS]
            subfolders.sort()
            for name in sorted(names):
                path = (Path(folder) / name).relative_to(root).as_posix()
                if name.lower().endswith(IMAGE_EXTENSIONS) and path not in used:
                    self.stdout.write(path)
                    count += 1
        self.stdout.write(self.style.SUCCESS(f"{count} image files are not used by any image."))
