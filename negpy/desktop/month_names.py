"""Short month names in the UI language, from Qt's locale data, for every shown capture date."""

from PyQt6.QtCore import QLocale

from negpy.features.metadata import capture
from negpy.kernel.system import i18n


def qt_month_name(month: int) -> str:
    return QLocale(i18n.language()).standaloneMonthName(month, QLocale.FormatType.ShortFormat)


def install() -> None:
    """Typed month words stay English: the provider changes only the shown names."""
    capture.set_month_names(qt_month_name)
