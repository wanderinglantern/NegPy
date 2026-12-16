"""The capture date field of the Metadata panel and Roll Settings: typed text, the error line, the shown date."""

from __future__ import annotations

import io
from dataclasses import replace

import piexif
import pytest
from PIL import Image
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest

from negpy.desktop import month_names
from negpy.desktop.month_names import qt_month_name
from negpy.desktop.view.styles.theme import THEME
from negpy.desktop.view.widgets.roll_settings_dialog import RollSettingsDialog
from negpy.domain.models import WorkspaceConfig
from negpy.features.metadata.capture import (
    CAPTURE_DATE_ERROR,
    CAPTURE_SPAN_ERROR,
    capture_date_text,
    set_month_names,
)
from negpy.features.metadata.gear_models import GearLibrary
from negpy.features.metadata.writer import embed_metadata
from negpy.kernel.system import i18n
from negpy.kernel.system.i18n import tr
from conftest import FakeController
from negpy.desktop.view.sidebar import metadata as metadata_module
from negpy.desktop.view.sidebar.metadata import MetadataSidebar
from test_metadata_sidebar import _set_metadata

_RED = f"border: 1px solid {THEME.error};"


@pytest.fixture
def sidebar(monkeypatch):
    monkeypatch.setattr(metadata_module.GearProfiles, "load_library", staticmethod(GearLibrary))
    controller = FakeController()
    controller.session.update_config = lambda config, **_kwargs: setattr(controller.state, "config", config)
    panel = MetadataSidebar(controller)
    yield panel
    panel.close()


@pytest.fixture
def italian():
    i18n.configure("it")
    month_names.install()
    yield
    i18n.configure("en")
    set_month_names(None)


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), (10, 20, 30)).save(buf, "JPEG")
    return buf.getvalue()


def _persist(panel) -> None:
    panel._persist_all_metadata_settings()


def test_type_save_reload_export_reread(sidebar) -> None:
    sidebar.capture_date_edit.setText("Jun – Aug 1998")
    _persist(sidebar)
    config = sidebar.state.config
    assert config.metadata.capture_date == "1998-06/1998-08"
    assert WorkspaceConfig.from_flat_dict(config.to_dict()).metadata.capture_date == "1998-06/1998-08"

    sidebar.sync_ui()
    assert sidebar.capture_date_edit.text() == "Jun – Aug 1998"
    assert sidebar.capture_date_edit.styleSheet() == ""

    empty_source = {"0th": {}, "Exif": {}, "GPS": {}, "Interop": {}, "1st": {}}
    out = embed_metadata(_jpeg(), config.metadata, empty_source, gear=GearLibrary())
    assert piexif.load(out)["Exif"][piexif.ExifIFD.DateTimeOriginal] == b"1998:06:01 00:00:00"
    assert b"<negpy:CaptureDate>1998-06/1998-08</negpy:CaptureDate>" in out


_STORED = [
    "1998", "1998-07", "1998-07-04", "1998-07-14 16:30", "1998-07-14 16:30:05", "1998-07-14 16:30+02:00",
    "1998~", "1998-22", "1998-12/1999-02", "199X", "1998-06-14/1998-06-20",
    "1998~/1999", "190X", "1998-7-4",
]  # fmt: skip


@pytest.mark.parametrize("language", ["en", "it"])
@pytest.mark.parametrize("stored", _STORED)
def test_an_untouched_field_resaves_byte_for_byte(sidebar, request, stored: str, language: str) -> None:
    if language == "it":
        request.getfixturevalue("italian")
    _set_metadata(sidebar, capture_date=stored)
    sidebar.sync_ui()
    sidebar.capture_roll_edit.setText("Roll001")
    _persist(sidebar)
    assert sidebar.state.config.metadata.capture_roll == "Roll001"
    assert sidebar.state.config.metadata.capture_date == stored


def test_qt_month_names(italian, monkeypatch) -> None:
    assert tr("Apply") != "Apply"
    assert qt_month_name(6) == "giu"
    assert capture_date_text("1998-06") == "giu 1998"
    monkeypatch.setattr(i18n, "_language", "en")
    assert qt_month_name(6) == "Jun"


@pytest.mark.parametrize(
    "typed, stored, shown",
    [
        ("circa 1998", "1998~", "circa 1998"),
        ("summer 1998", "1998-22", "Summer 1998"),
        ("Winter 1998 - Spring 1999", "1998-24/1999-21", "Winter 1998 – Spring 1999"),
        ("1990s", "199X", "1990s"),
        ("Dec - Feb 1999", "1998-12/1999-02", "Dec 1998 – Feb 1999"),
        ("1998/7/4 16:30", "1998-07-04 16:30", "Jul 4, 1998 16:30"),
    ],
)
def test_each_typed_form_saves_and_shows(sidebar, typed: str, stored: str, shown: str) -> None:
    sidebar.capture_date_edit.setText(typed)
    _persist(sidebar)
    assert sidebar.state.config.metadata.capture_date == stored
    sidebar.sync_ui()
    assert sidebar.capture_date_edit.text() == shown


def test_typo_shows_the_error_and_saves_nothing(sidebar) -> None:
    _set_metadata(sidebar, capture_date="1998-07")
    sidebar.sync_ui()
    sidebar.capture_date_edit.setText("Sumer 1998")
    assert sidebar.capture_date_edit.styleSheet() == _RED
    assert sidebar.capture_date_error.isVisibleTo(sidebar)
    assert sidebar.capture_date_error.text() == tr(CAPTURE_DATE_ERROR)
    _persist(sidebar)
    assert sidebar.state.config.metadata.capture_date == "1998-07"


def test_reversed_span_shows_the_span_message_and_saves_nothing(sidebar) -> None:
    _set_metadata(sidebar, capture_date="1998-07")
    sidebar.sync_ui()
    sidebar.capture_date_edit.setText("1999 - 1998")
    assert sidebar.capture_date_error.isVisibleTo(sidebar)
    assert sidebar.capture_date_error.text() == tr(CAPTURE_SPAN_ERROR)
    _persist(sidebar)
    assert sidebar.state.config.metadata.capture_date == "1998-07"


def test_clearing_the_field_hides_the_error_and_clears_the_date(sidebar) -> None:
    _set_metadata(sidebar, capture_date="1998")
    sidebar.sync_ui()
    sidebar.capture_date_edit.setText("Sumer 1998")
    assert sidebar.capture_date_error.isVisibleTo(sidebar)
    sidebar.capture_date_edit.setText("")
    assert not sidebar.capture_date_error.isVisibleTo(sidebar)
    assert sidebar.capture_date_edit.styleSheet() == ""
    _persist(sidebar)
    assert sidebar.state.config.metadata.capture_date == ""


def test_loading_a_frame_hides_the_error(sidebar) -> None:
    _set_metadata(sidebar, capture_date="1998-22")
    sidebar._on_file_selected("frame.dng")
    sidebar.capture_date_edit.setText("Sumer 1998")
    _persist(sidebar)
    sidebar._on_file_selected("frame.dng")
    assert sidebar.capture_date_edit.text() == "Summer 1998"
    assert sidebar.capture_date_edit.styleSheet() == ""
    assert not sidebar.capture_date_error.isVisibleTo(sidebar)


def _roll_dialog(capture_date: str) -> RollSettingsDialog:
    base = WorkspaceConfig()
    config = replace(base, metadata=replace(base.metadata, capture_date=capture_date))
    return RollSettingsDialog(None, config, GearLibrary(), sel_count=2, roll_count=5)


@pytest.mark.parametrize("language", ["en", "it"])
@pytest.mark.parametrize("stored", _STORED)
def test_roll_settings_returns_a_stored_date_unchanged(request, stored: str, language: str) -> None:
    if language == "it":
        request.getfixturevalue("italian")
    assert _roll_dialog(stored).selected_config().metadata.capture_date == stored


def test_roll_settings_apply_waits_while_the_date_error_shows() -> None:
    dlg = _roll_dialog("1998-22")
    assert dlg.apply_btn.isEnabled()
    dlg.capture_date_edit.setText("Sumer 1998")
    assert not dlg.apply_btn.isEnabled()
    dlg.capture_date_edit.setText("Summer 1998")
    assert dlg.apply_btn.isEnabled()
    dlg.capture_date_edit.setText("Sumer 1998")
    dlg.capture_date_edit.setText("")
    assert dlg.apply_btn.isEnabled()


def test_roll_settings_reads_and_shows_an_approximate_date() -> None:
    dlg = _roll_dialog("1998-22")
    assert dlg.capture_date_edit.text() == "Summer 1998"
    assert dlg.selected_config().metadata.capture_date == "1998-22"

    dlg.capture_date_edit.setText("Fall 1998")
    assert dlg.selected_config().metadata.capture_date == "1998-23"

    dlg.capture_date_edit.setText("Sumer 1998")
    assert dlg.capture_date_error.isVisibleTo(dlg)
    assert dlg.capture_date_error.text() == tr(CAPTURE_DATE_ERROR)
    assert dlg.capture_date_edit.styleSheet() == _RED
    assert dlg.selected_config().metadata.capture_date == "1998-22"

    dlg = _roll_dialog("1998-06-14/1998-06-20")
    assert dlg.capture_date_edit.text() == "Jun 14, 1998 – Jun 20, 1998"
    assert dlg.selected_config().metadata.capture_date == "1998-06-14/1998-06-20"

    dlg = _roll_dialog("1998~/1999")
    assert dlg.capture_date_edit.text() == "circa 1998 – 1999"
    assert dlg.selected_config().metadata.capture_date == "1998~/1999"


def test_the_preview_follows_the_typed_date(sidebar) -> None:
    sidebar.capture_date_edit.setText("Summer 1998")
    assert sidebar._preview_metadata_config().capture_date == "1998-22"

    _set_metadata(sidebar, capture_date="1998-07")
    sidebar.capture_date_edit.setText("Sumer 1998")
    assert sidebar._preview_metadata_config().capture_date == "1998-07"


def _focus(panel: MetadataSidebar) -> None:
    panel.show()
    QTest.qWaitForWindowActive(panel.window())
    panel.capture_date_edit.setFocus()
    assert panel.capture_date_edit.hasFocus()


def _type(panel: MetadataSidebar, text: str) -> None:
    QTest.keyClicks(panel.capture_date_edit, text)


def test_a_reload_keeps_the_typed_date_while_the_field_has_focus(sidebar) -> None:
    _focus(sidebar)
    _type(sidebar, "1998-07-14")
    _persist(sidebar)
    cursor = sidebar.capture_date_edit.cursorPosition()
    sidebar.sync_ui()
    assert sidebar.capture_date_edit.text() == "1998-07-14"
    assert sidebar.capture_date_edit.cursorPosition() == cursor


def test_a_reload_keeps_partial_text_and_its_error_while_the_field_has_focus(sidebar) -> None:
    _focus(sidebar)
    _type(sidebar, "Summer 199")
    _persist(sidebar)
    sidebar.sync_ui()
    assert sidebar.capture_date_edit.text() == "Summer 199"
    assert sidebar.capture_date_error.isVisibleTo(sidebar)


def test_a_reload_between_edits_never_saves_the_wrong_day(sidebar) -> None:
    _set_metadata(sidebar, capture_date="1998-07-14")
    sidebar.sync_ui()
    _focus(sidebar)
    edit = sidebar.capture_date_edit
    assert edit.text() == "Jul 14, 1998"
    edit.setCursorPosition(len("Jul 14"))
    QTest.keyClick(edit, Qt.Key.Key_Backspace)
    _persist(sidebar)
    sidebar.sync_ui()
    assert edit.text() == "Jul 1, 1998"
    QTest.keyClicks(edit, "5")
    _persist(sidebar)
    sidebar.sync_ui()
    assert sidebar.state.config.metadata.capture_date == "1998-07-15"
    assert edit.text() == "Jul 15, 1998"


def test_a_new_stored_value_replaces_the_text_even_with_focus(sidebar) -> None:
    _focus(sidebar)
    _type(sidebar, "1998-07-14")
    _persist(sidebar)
    sidebar._apply_metadata_config(replace(sidebar.state.config.metadata, capture_date="1999"))
    assert sidebar.capture_date_edit.text() == "1999"

    _type(sidebar, "5")
    _persist(sidebar)
    sidebar.sync_ui()
    sidebar.state.config = replace(sidebar.state.config, metadata=replace(sidebar.state.config.metadata, capture_date="2001"))
    sidebar._on_file_selected("frame.dng")
    assert sidebar.capture_date_edit.text() == "2001"


def test_leaving_the_field_shows_the_text_form(sidebar) -> None:
    _focus(sidebar)
    _type(sidebar, "1998-07-14")
    _persist(sidebar)
    sidebar.capture_date_edit.editingFinished.emit()
    assert sidebar.capture_date_edit.text() == "Jul 14, 1998"
    assert not sidebar._dirty


def test_applying_or_switching_to_the_same_stored_value_still_shows_the_text_form(sidebar) -> None:
    _focus(sidebar)
    _type(sidebar, "1998-07-14")
    _persist(sidebar)
    sidebar._apply_metadata_config(sidebar.state.config.metadata)
    assert sidebar.capture_date_edit.text() == "Jul 14, 1998"

    sidebar.capture_date_edit.setText("1998-07-14")
    _persist(sidebar)
    sidebar._on_file_selected("frame.dng")
    assert sidebar.capture_date_edit.text() == "Jul 14, 1998"


def test_leaving_the_field_keeps_unreadable_text_and_its_error(sidebar) -> None:
    _set_metadata(sidebar, capture_date="1998-07")
    sidebar.sync_ui()
    _focus(sidebar)
    sidebar.capture_date_edit.setText("Sumer 1998")
    _persist(sidebar)
    sidebar.capture_date_edit.editingFinished.emit()
    assert sidebar.capture_date_edit.text() == "Sumer 1998"
    assert sidebar.capture_date_error.isVisibleTo(sidebar)
    assert sidebar.state.config.metadata.capture_date == "1998-07"


def test_a_typo_left_on_screen_survives_reloads_until_another_frame_replaces_it(sidebar) -> None:
    _set_metadata(sidebar, capture_date="1998-07")
    sidebar.sync_ui()
    _focus(sidebar)
    sidebar.capture_date_edit.setText("Sumer 1998")
    _persist(sidebar)
    sidebar.capture_date_edit.clearFocus()
    sidebar.capture_date_edit.editingFinished.emit()
    sidebar.sync_ui()
    assert sidebar.capture_date_edit.text() == "Sumer 1998"
    assert sidebar.capture_date_error.isVisibleTo(sidebar)

    sidebar._on_file_selected("frame.dng")
    assert sidebar.capture_date_edit.text() == "Jul 1998"
    assert not sidebar.capture_date_error.isVisibleTo(sidebar)


def test_leaving_the_field_at_once_saves_then_shows_the_text_form(sidebar) -> None:
    _focus(sidebar)
    _type(sidebar, "1998-07-14")
    sidebar.capture_date_edit.editingFinished.emit()
    assert sidebar.state.config.metadata.capture_date == "1998-07-14"
    assert sidebar.capture_date_edit.text() == "Jul 14, 1998"


def test_no_metadata_window_stays_visible() -> None:
    from PyQt6.QtWidgets import QApplication

    assert not [w for w in QApplication.topLevelWidgets() if isinstance(w, MetadataSidebar) and w.isVisible()]
