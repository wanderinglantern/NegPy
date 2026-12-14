import json
import sqlite3
from dataclasses import fields, replace

import pytest

from negpy.domain.models import WorkspaceConfig
from negpy.features.metadata.models import MetadataConfig
from negpy.features.metadata.text_fields import (
    PHOTO_TEXT_FIELDS,
    add_tags,
    format_tags,
    normalize_caption,
    normalize_tags,
    normalize_title,
    parse_tags,
)
from negpy.infrastructure.storage.repository import StorageRepository


def _config() -> WorkspaceConfig:
    base = WorkspaceConfig()
    return replace(
        base,
        metadata=replace(base.metadata, photo_title="Harbor", photo_caption="Dawn\nlight", photo_tags=("Nikon FM2", "a, b")),
    )


def test_title_is_one_line_and_trimmed():
    assert normalize_title("  A\r\nB\n\nC ") == "A B C"
    assert normalize_title(None) == ""


def test_caption_normalizes_line_ends_and_keeps_inner_lines():
    assert normalize_caption("a\r\nb\rc\n\n d \n") == "a\nb\nc\n\n d"


def test_tags_are_trimmed_deduplicated_and_ordered():
    assert normalize_tags([" b ", "a", "b", "", "A"]) == ("b", "a", "A")
    assert normalize_tags("x") == ("x",)
    assert normalize_tags(None) == ()


@pytest.mark.parametrize(
    "tags",
    [("a", "b"), ("Nikon FM2", "harbor"), ("one, two", "three"), ('say "hi"',), ()],
)
def test_tags_text_round_trips(tags):
    assert parse_tags(format_tags(tags)) == tags
    if tags == ("a", "b"):
        assert parse_tags(" a ,, b , a,") == ("a", "b")
        assert parse_tags("a\nb\r\nc") == ("a", "b", "c")


def test_add_tags_keeps_existing_and_skips_repeats():
    assert add_tags(("x", "y"), ("y", "z")) == ("x", "y", "z")


def test_limits_cut_overlong_text():
    assert len(normalize_title("t" * 600)) == 500
    assert len(normalize_caption("c" * 10500)) == 10000
    assert len(normalize_tags(["g" * 150])[0]) == 100
    assert len(normalize_tags([f"tag{i}" for i in range(80)])) == 75


def test_config_normalizes_on_construction():
    cfg = MetadataConfig(photo_title="a\nb", photo_caption="x\r\ny", photo_tags=["t", "t", " u "])
    assert (cfg.photo_title, cfg.photo_caption, cfg.photo_tags) == ("a b", "x\ny", ("t", "u"))
    cfg = MetadataConfig(photo_title="a\nb", photo_caption="x\r\ny", photo_tags=["t", "t", " u "], description_fields=("film",))
    assert (cfg.photo_title, cfg.photo_caption, cfg.photo_tags) == ("a b", "x\ny", ("t", "u"))


def test_text_round_trips_through_the_flat_dict():
    cfg = _config()
    loaded = WorkspaceConfig.from_flat_dict(json.loads(json.dumps(cfg.to_dict(), default=str)))
    assert loaded.metadata == cfg.metadata


def test_an_unknown_key_is_dropped_on_load():
    """A build drops a key it does not know, so a build without the text fields saves a frame without them (design 6.4)."""
    cfg = _config()
    loaded = WorkspaceConfig.from_flat_dict({**cfg.to_dict(), "photo_future": "x"})
    assert loaded == WorkspaceConfig.from_flat_dict(cfg.to_dict())
    assert "photo_future" not in loaded.to_dict()


def test_stored_row_without_the_keys_loads_with_empty_text(tmp_path):
    edits = tmp_path / "edits.db"
    repo = StorageRepository(str(edits), str(tmp_path / "settings.db"))
    repo.initialize()
    default = WorkspaceConfig()
    repo.save_file_settings("h1", default, "/x.tif")
    with sqlite3.connect(edits) as conn:
        (raw,) = conn.execute("SELECT settings_json FROM file_settings WHERE file_hash = 'h1'").fetchone()
        data = {k: v for k, v in json.loads(raw).items() if k not in PHOTO_TEXT_FIELDS}
        conn.execute("UPDATE file_settings SET settings_json = ? WHERE file_hash = 'h1'", (json.dumps(data),))
    loaded = repo.load_file_settings("h1")
    assert loaded == default
    assert (loaded.metadata.photo_title, loaded.metadata.photo_caption, loaded.metadata.photo_tags) == ("", "", ())


def test_field_names_are_unique_in_the_flat_namespace():
    ws = WorkspaceConfig()
    sections = [getattr(ws, f.name) for f in fields(ws)]
    for name in PHOTO_TEXT_FIELDS:
        owners = [type(s).__name__ for s in sections if hasattr(s, "__dataclass_fields__") and name in {f.name for f in fields(s)}]
        assert owners == ["MetadataConfig"]
