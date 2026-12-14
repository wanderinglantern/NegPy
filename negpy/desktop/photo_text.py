from dataclasses import replace

from negpy.domain.models import WorkspaceConfig
from negpy.features.metadata.text_fields import PHOTO_TEXT_FIELDS


def with_photo_text_of(config: WorkspaceConfig, source: WorkspaceConfig) -> WorkspaceConfig:
    """*config* with the title, caption and tags of *source*; *config* itself when they already match."""
    text = {name: getattr(source.metadata, name) for name in PHOTO_TEXT_FIELDS}
    if all(getattr(config.metadata, name) == value for name, value in text.items()):
        return config
    return replace(config, metadata=replace(config.metadata, **text))
