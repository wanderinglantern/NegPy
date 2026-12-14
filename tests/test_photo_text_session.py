"""A frame's title, caption and tags survive resets, presets and work prints."""

from dataclasses import replace

from negpy.desktop.session import DesktopSessionManager
from negpy.desktop.settings_catalog import all_rows
from negpy.infrastructure.storage.repository import StorageRepository
from negpy.kernel.system.config import DEFAULT_WORKSPACE_CONFIG
from tests.test_batch_undo import _session


def _text(session: DesktopSessionManager, repo: StorageRepository, key: str) -> tuple:
    config = session.state.config if key == session.state.current_file_hash else repo.load_file_settings(key)
    meta = config.metadata
    return (meta.photo_title, meta.photo_caption, meta.photo_tags)


def _set_text(session, repo, key, title, caption, tags) -> None:
    if key == session.state.current_file_hash:
        meta = replace(session.state.config.metadata, photo_title=title, photo_caption=caption, photo_tags=tags)
        session.update_config(replace(session.state.config, metadata=meta), persist=True, render=False)
        return
    config = repo.load_file_settings(key)
    meta = replace(config.metadata, photo_title=title, photo_caption=caption, photo_tags=tags)
    repo.save_file_settings(key, replace(config, metadata=meta), file_path=f"/r/{key}.tif")


def _with_text(tmp_path):
    session, repo = _session(tmp_path)
    for key in ("h1", "h2", "h3"):
        _set_text(session, repo, key, f"Title {key}", f"Caption {key}", (f"tag-{key}", "shared"))
    return session, repo


def test_reset_keeps_the_text(tmp_path):
    session, repo = _with_text(tmp_path)
    session.reset_settings()
    assert _text(session, repo, "h1") == ("Title h1", "Caption h1", ("tag-h1", "shared"))
    assert session.state.config.exposure.density == DEFAULT_WORKSPACE_CONFIG.exposure.density


def test_reset_of_several_frames_keeps_each_frames_text(tmp_path):
    session, repo = _with_text(tmp_path)
    session.reset_roll_settings(scope="selection")
    for key in ("h1", "h2", "h3"):
        assert _text(session, repo, key) == (f"Title {key}", f"Caption {key}", (f"tag-{key}", "shared"))


def test_reset_roll_keeps_each_frames_text(tmp_path):
    session, repo = _with_text(tmp_path)
    session.reset_roll(session.state.uploaded_files)
    for key in ("h1", "h2", "h3"):
        assert _text(session, repo, key) == (f"Title {key}", f"Caption {key}", (f"tag-{key}", "shared"))


def test_reset_of_several_frames_keeps_the_open_frames_unsaved_text(tmp_path):
    session, repo = _with_text(tmp_path)
    meta = replace(session.state.config.metadata, photo_title="Typed, not saved")
    session.update_config(replace(session.state.config, metadata=meta), persist=False, render=False)
    session.reset_roll_settings(scope="selection")
    assert session.state.config.metadata.photo_title == "Typed, not saved"


def test_text_is_not_sticky(tmp_path):
    session, repo = _with_text(tmp_path)
    config = session.config_for_asset({"name": "n.tif", "path": "/r/n.tif", "hash": "new"})
    assert (config.metadata.photo_title, config.metadata.photo_caption, config.metadata.photo_tags) == ("", "", ())


def test_apply_settings_to_frames_does_not_copy_text(tmp_path):
    session, repo = _with_text(tmp_path)
    session.sync_selected_settings(all_rows(), scope="selection")
    for key in ("h2", "h3"):
        assert _text(session, repo, key) == (f"Title {key}", f"Caption {key}", (f"tag-{key}", "shared"))


def test_work_print_load_keeps_live_text(tmp_path):
    session, repo = _with_text(tmp_path)
    session.save_work_print("A")
    meta = replace(session.state.config.metadata, photo_title="Changed")
    session.update_config(replace(session.state.config, metadata=meta), persist=True, render=False)
    session.load_work_print("A")
    assert session.state.config.metadata.photo_title == "Changed"


def test_undo_then_redo_restores_the_title(tmp_path):
    session, repo = _session(tmp_path)
    _set_text(session, repo, "h1", "A", "", ())
    _set_text(session, repo, "h1", "B", "", ())
    session.undo()
    assert session.state.config.metadata.photo_title == "A"
    session.redo()
    assert session.state.config.metadata.photo_title == "B"


def test_same_title_twice_is_one_history_step(tmp_path):
    session, repo = _session(tmp_path)
    _set_text(session, repo, "h1", "Same", "", ())
    index = session.state.undo_index
    _set_text(session, repo, "h1", "Same", "", ())
    assert session.state.undo_index == index
