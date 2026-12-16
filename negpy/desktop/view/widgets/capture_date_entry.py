"""The capture date field that the Metadata panel and Roll Settings share."""

from typing import Callable

from PyQt6.QtWidgets import QLabel, QLineEdit

from negpy.desktop.view.styles.templates import hint_label
from negpy.desktop.view.styles.theme import THEME
from negpy.features.metadata.capture import CAPTURE_DATE_HINT, capture_date_text, capture_entry_problem
from negpy.kernel.system.i18n import tr


def _show_problem(entry: QLineEdit, error: QLabel, problem: str) -> None:
    entry.setStyleSheet(f"border: 1px solid {THEME.error};" if problem else "")
    error.setText(tr(problem) if problem else "")
    error.setVisible(bool(problem))


def capture_date_entry(stored: Callable[[], str]) -> tuple[QLineEdit, QLabel]:
    """The entry and its error line, which the caller puts directly under it. `stored` gives the saved value."""
    entry = QLineEdit()
    entry.setPlaceholderText(tr(CAPTURE_DATE_HINT))
    error = hint_label("", "error")
    error.setVisible(False)
    entry.textChanged.connect(lambda text: _show_problem(entry, error, capture_entry_problem(text, stored())))
    return entry, error


def show_capture_date(entry: QLineEdit, error: QLabel, stored: str) -> None:
    entry.setText(capture_date_text(stored))
    _show_problem(entry, error, "")
