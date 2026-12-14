from dataclasses import replace

from negpy.domain.models import WorkspaceConfig
from negpy.features.metadata.text_fields import PHOTO_TEXT_FIELDS, add_tags


def with_photo_text_of(config: WorkspaceConfig, source: WorkspaceConfig) -> WorkspaceConfig:
    """*config* with the title, caption and tags of *source*; *config* itself when they already match."""
    text = {name: getattr(source.metadata, name) for name in PHOTO_TEXT_FIELDS}
    if all(getattr(config.metadata, name) == value for name, value in text.items()):
        return config
    return replace(config, metadata=replace(config.metadata, **text))


def with_added_tags(config: WorkspaceConfig, tags: object) -> WorkspaceConfig:
    """*config* with *tags* added after the tags it has; *config* itself when nothing is new."""
    merged = add_tags(config.metadata.photo_tags, tags)
    if merged == config.metadata.photo_tags:
        return config
    return replace(config, metadata=replace(config.metadata, photo_tags=merged))
