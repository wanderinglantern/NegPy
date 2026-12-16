from dataclasses import replace

from negpy.desktop.settings_catalog import catalog_sections
from negpy.domain.models import WorkspaceConfig


def test_changed_settings_shows_the_date_as_text():
    base = WorkspaceConfig()
    edited = replace(base, metadata=replace(base.metadata, capture_date="1998-22"))
    values = {row.label: value for _title, rows in catalog_sections(edited) for row, value, _edited in rows}
    assert values["Capture Date"] == "Summer 1998"
