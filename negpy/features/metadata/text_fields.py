import csv
import io
import re
from collections.abc import Iterable

PHOTO_TITLE_MAX = 500
PHOTO_CAPTION_MAX = 10000
PHOTO_TAG_MAX = 100
PHOTO_TAGS_MAX = 75

PHOTO_TEXT_FIELDS: tuple[str, ...] = ("photo_title", "photo_caption", "photo_tags")

_LINE_BREAKS = re.compile(r"[\r\n]+")
_XML_FORBIDDEN = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _clean(text: object) -> str:
    return _XML_FORBIDDEN.sub("", str(text))


def normalize_title(text: object) -> str:
    """One line: each run of line breaks becomes one space."""
    if text is None:
        return ""
    return _LINE_BREAKS.sub(" ", _clean(text)).strip()[:PHOTO_TITLE_MAX].strip()


def normalize_caption(text: object) -> str:
    """Line ends become "\\n"; inner lines stay."""
    if text is None:
        return ""
    return _clean(text).replace("\r\n", "\n").replace("\r", "\n").strip()[:PHOTO_CAPTION_MAX].strip()


def _tag_values(tags: object) -> list[object]:
    if tags is None:
        return []
    if isinstance(tags, str):
        return [tags]
    if isinstance(tags, Iterable):
        return list(tags)
    return [tags]


def _append_new(out: list[str], tags: object) -> None:
    for raw in _tag_values(tags):
        if len(out) >= PHOTO_TAGS_MAX:
            return
        tag = _LINE_BREAKS.sub(" ", _clean(raw)).strip()[:PHOTO_TAG_MAX].strip()
        if tag and tag not in out:
            out.append(tag)


def normalize_tags(tags: object) -> tuple[str, ...]:
    out: list[str] = []
    _append_new(out, tags)
    return tuple(out)


def add_tags(current: object, added: object) -> tuple[str, ...]:
    out = list(normalize_tags(current))
    _append_new(out, added)
    return tuple(out)


def parse_tags(text: str) -> tuple[str, ...]:
    """Split a line of comma-separated tags; a tag with a comma is quoted."""
    flat = text.replace("\r", ",").replace("\n", ",")
    row = next(csv.reader([flat], delimiter=",", skipinitialspace=True), [])
    return normalize_tags(row)


def format_tags(tags: object) -> str:
    fields = []
    for tag in normalize_tags(tags):
        buf = io.StringIO()
        csv.writer(buf, lineterminator="").writerow([tag])
        fields.append(buf.getvalue())
    return ", ".join(fields)
