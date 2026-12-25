from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
import pytest

from apps.manuscripts.tests.factories import ItemImageFactory

pytestmark = pytest.mark.django_db


def _file(settings, path):
    target = Path(settings.MEDIA_ROOT) / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"x")


def _run(*args):
    out = StringIO()
    call_command("check_image_files", *args, stdout=out)
    return out.getvalue()


def test_all_files_present(settings):
    _file(settings, "a/1.jp2")
    ItemImageFactory(image="a/1.jp2")

    assert "All 1 images have their file." in _run()


def test_missing_files_are_listed_and_fail(settings):
    _file(settings, "a/1.jp2")
    ItemImageFactory(image="a/1.jp2")
    lost = ItemImageFactory(image="a/lost.jp2")
    pathless = ItemImageFactory(image="")
    out = StringIO()

    with pytest.raises(CommandError, match="2 of 3 images have no file"):
        call_command("check_image_files", stdout=out)

    lines = out.getvalue().splitlines()
    assert [line.split("\t")[0] for line in lines] == [f"image {pathless.id}", f"image {lost.id}"]
    assert lines[1].endswith("a/lost.jp2")


def test_unused_lists_image_files_no_image_uses(settings):
    for path in ("a/1.jp2", "a/old.TIF", "a/notes.txt", "carousel/home.jpg"):
        _file(settings, path)
    ItemImageFactory(image="a/1.jp2")

    out = _run("--unused")

    assert out.splitlines()[0] == "a/old.TIF"
    assert "1 image files are not used by any image." in out
