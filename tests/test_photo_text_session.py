"""A frame's title, caption and tags survive resets, presets and work prints."""

from dataclasses import replace

from negpy.desktop.photo_text import with_added_tags
from negpy.desktop.session import DesktopSessionManager
from negpy.desktop.settings_catalog import all_rows
from negpy.domain.models import WorkspaceConfig
from negpy.features.metadata.text_fields import PHOTO_TAGS_MAX, add_tags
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
    tmp_path.mkdir(exist_ok=True)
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


def _bulk(session, tags, scope) -> None:
    session.apply_preset_fields(WorkspaceConfig(), [], scope, finish=lambda c: with_added_tags(c, tags))


def _all_tags(session, repo) -> list:
    return [_text(session, repo, key)[2] for key in ("h1", "h2", "h3")]


def test_bulk_add_tags_equals_one_frame_at_a_time(tmp_path):
    bulk, bulk_repo = _with_text(tmp_path / "a")
    single, single_repo = _with_text(tmp_path / "b")
    _bulk(bulk, ("harbor", "boats"), "selection")
    for idx in (0, 1, 2):
        single.select_file(idx)
        _bulk(single, ("harbor", "boats"), "current")
    assert _all_tags(bulk, bulk_repo) == _all_tags(single, single_repo)
    assert _text(bulk, bulk_repo, "h2")[2] == ("tag-h2", "shared", "harbor", "boats")


def test_adding_the_same_tags_twice_changes_nothing(tmp_path):
    session, repo = _with_text(tmp_path)
    _bulk(session, ("harbor", "boats"), "selection")
    first = _all_tags(session, repo)
    steps = {key: repo.get_max_history_index(key) for key in ("h2", "h3")}
    _bulk(session, ("harbor", "boats"), "selection")
    assert _all_tags(session, repo) == first
    assert {key: repo.get_max_history_index(key) for key in ("h2", "h3")} == steps
    session.undo_last_batch()
    assert [_text(session, repo, k)[2] for k in ("h2", "h3")] == [("tag-h2", "shared"), ("tag-h3", "shared")]


def test_a_frame_already_at_the_tag_limit_gets_no_history_step(tmp_path):
    session, repo = _with_text(tmp_path)
    full = tuple(f"t{i}" for i in range(PHOTO_TAGS_MAX))
    _set_text(session, repo, "h2", "T", "C", full)
    steps = repo.get_max_history_index("h2")
    _bulk(session, ("extra",), "selection")
    assert _text(session, repo, "h2")[2] == full
    assert repo.get_max_history_index("h2") == steps


def test_bulk_add_tags_keeps_each_frames_own_tags_and_order(tmp_path):
    session, repo = _with_text(tmp_path)
    _set_text(session, repo, "h2", "T2", "C2", ("x", "harbor"))
    _bulk(session, ("harbor", "boats"), "selection")
    assert _text(session, repo, "h2") == ("T2", "C2", ("x", "harbor", "boats"))


def test_undo_last_batch_takes_back_added_tags_then_reapply(tmp_path):
    session, repo = _with_text(tmp_path)
    before = _all_tags(session, repo)
    _bulk(session, ("harbor", "boats"), "selection")
    after = _all_tags(session, repo)
    assert after != before
    session.undo_last_batch()
    assert _all_tags(session, repo) == before
    _bulk(session, ("harbor", "boats"), "selection")
    assert _all_tags(session, repo) == after


def test_panel_edit_and_bulk_add_in_both_orders_agree(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    first, first_repo = _session(tmp_path / "a")
    _set_text(first, first_repo, "h1", "", "", ("a",))
    _bulk(first, ("b",), "selection")
    second, second_repo = _session(tmp_path / "b")
    _bulk(second, ("b",), "selection")
    _set_text(second, second_repo, "h1", "", "", add_tags(second.state.config.metadata.photo_tags, "a"))
    assert set(first.state.config.metadata.photo_tags) == set(second.state.config.metadata.photo_tags) == {"a", "b"}
