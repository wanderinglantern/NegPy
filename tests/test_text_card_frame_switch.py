"""Text typed on the Metadata tab stays on its frame when the frame changes or the window closes."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import sys

from dataclasses import replace
from unittest.mock import MagicMock

import pytest
from PyQt6.QtGui import QCloseEvent
from PyQt6.QtWidgets import QApplication, QMainWindow

from conftest import FakeController
from negpy.desktop.session import DesktopSessionManager
from negpy.desktop.view.main_window import MainWindow
from negpy.desktop.view.sidebar import metadata as metadata_module
from negpy.desktop.view.sidebar.metadata import MetadataSidebar
from negpy.features.metadata.gear_models import GearLibrary
from negpy.infrastructure.storage.repository import StorageRepository
from negpy.kernel.system.config import DEFAULT_WORKSPACE_CONFIG

if not QApplication.instance():
    _app = QApplication(sys.argv)


@pytest.fixture
def rig(tmp_path, monkeypatch):
    """A real session and repository on tmp_path, frames h1 (open), h2, h3, and a sidebar driving them."""
    monkeypatch.setattr(metadata_module.GearProfiles, "load_library", staticmethod(GearLibrary))
    repo = StorageRepository(str(tmp_path / "edits.db"), str(tmp_path / "settings.db"))
    repo.initialize()
    session = DesktopSessionManager(repo)
    state = session.state
    state.uploaded_files = [{"name": f"{h}.tif", "path": f"/r/{h}.tif", "hash": h} for h in ("h1", "h2", "h3")]
    for h in ("h1", "h2", "h3"):
        repo.save_file_settings(h, DEFAULT_WORKSPACE_CONFIG, file_path=f"/r/{h}.tif")
    state.selected_file_idx = 0
    state.selected_indices = [0]
    state.current_file_hash = "h1"
    state.current_file_path = "/r/h1.tif"
    state.config = DEFAULT_WORKSPACE_CONFIG
    session.asset_model = MagicMock()
    controller = FakeController(repo)
    controller.session = session
    controller.state = state
    return session, repo, MetadataSidebar(controller)


def _type_text(sidebar: MetadataSidebar) -> None:
    sidebar.title_edit.setText("Harbor at dawn")
    sidebar.tags_edit.setText("harbor, boats")


def test_commit_pending_saves_typed_text_at_once(rig):
    session, _repo, sidebar = rig
    _type_text(sidebar)
    assert sidebar.update_timer.isActive()

    sidebar.commit_pending()

    assert session.state.config.metadata.photo_title == "Harbor at dawn"
    assert session.state.config.metadata.photo_tags == ("harbor", "boats")
    assert not sidebar.update_timer.isActive()


def test_commit_pending_without_typed_text_writes_nothing(rig):
    session, _repo, sidebar = rig
    session.update_config = MagicMock()

    sidebar.commit_pending()

    session.update_config.assert_not_called()


def test_text_typed_just_before_a_frame_switch_stays_on_its_frame(rig):
    session, repo, sidebar = rig
    _type_text(sidebar)

    session.select_file(1)
    sidebar.update_timer.timeout.emit()

    saved = repo.load_file_settings("h1").metadata
    assert (saved.photo_title, saved.photo_tags) == ("Harbor at dawn", ("harbor", "boats"))
    for meta in (repo.load_file_settings("h2").metadata, session.state.config.metadata):
        assert (meta.photo_title, meta.photo_tags) == ("", ())
    sidebar.sync_ui()
    assert (sidebar.title_edit.text(), sidebar.tags_edit.text()) == ("", "")


def test_typed_frame_number_does_not_move_to_the_next_frame(rig):
    session, repo, sidebar = rig
    sidebar.capture_frame_edit.setText("7")

    session.select_file(1)
    sidebar.update_timer.timeout.emit()

    assert repo.load_file_settings("h1").metadata.capture_frame == 7
    assert repo.load_file_settings("h2").metadata.capture_frame == DEFAULT_WORKSPACE_CONFIG.metadata.capture_frame
    assert session.state.config.metadata.capture_frame == DEFAULT_WORKSPACE_CONFIG.metadata.capture_frame


def test_closing_the_window_saves_typed_text():
    class Window(MainWindow):
        def __init__(self):
            QMainWindow.__init__(self)
            self.right_panel = MagicMock()
            self.controller = MagicMock()

    window = Window()
    window.closeEvent(QCloseEvent())

    window.right_panel.metadata_sidebar.commit_pending.assert_called_once_with()


def test_typed_text_survives_undo_then_redo_after_reentry(rig):
    session, repo, sidebar = rig
    _type_text(sidebar)

    session.select_file(1)
    session.select_file(0)
    assert session.state.config.metadata.photo_title == "Harbor at dawn"

    session.undo()
    assert session.state.config.metadata.photo_title == ""
    session.redo()

    assert session.state.config.metadata.photo_title == "Harbor at dawn"
    assert repo.load_file_settings("h1").metadata.photo_title == "Harbor at dawn"


def test_text_typed_just_before_an_export_is_in_the_config_it_reads(rig):
    from negpy.desktop.controller import AppController

    session, _repo, sidebar = rig
    controller = sidebar.controller
    controller.flush_export_settings = None
    _type_text(sidebar)

    AppController._flush_export_ui(controller)

    assert session.state.config.metadata.photo_title == "Harbor at dawn"
    assert not sidebar.update_timer.isActive()


def test_a_card_reset_just_after_typing_is_not_undone_by_the_timer(rig):
    session, _repo, sidebar = rig
    session.update_config(replace(session.state.config, metadata=replace(session.state.config.metadata, photo_title="Old")), persist=True)
    sidebar.sync_ui()
    _type_text(sidebar)

    sidebar.text_section.reset_requested.emit()
    sidebar.update_timer.timeout.emit()

    assert session.state.config.metadata.photo_title == ""
    assert sidebar.title_edit.text() == ""


def test_roll_settings_added_tags_reach_the_open_frames_text_card(rig):
    from types import SimpleNamespace

    from PyQt6.QtCore import QObject, pyqtSignal
    from PyQt6.QtWidgets import QDialog

    from negpy.desktop.view.sidebar.files import FileBrowser

    class _Emitter(QObject):
        config_updated = pyqtSignal()

    session, _repo, sidebar = rig
    emitter = _Emitter()
    emitter.config_updated.connect(sidebar.sync_ui)
    owner = SimpleNamespace(controller=SimpleNamespace(session=session, config_updated=emitter.config_updated, request_render=MagicMock()))
    dlg = MagicMock()
    dlg.exec.return_value = QDialog.DialogCode.Accepted
    dlg.selected_rows.return_value = []
    dlg.added_tags.return_value = ("harbor",)
    dlg.selected_config.return_value = DEFAULT_WORKSPACE_CONFIG
    dlg.scope.return_value = "current"

    FileBrowser._exec_roll_settings_dialog(owner, dlg)

    assert sidebar.tags_edit.text() == "harbor"
    sidebar.commit_pending()
    assert session.state.config.metadata.photo_tags == ("harbor",)
