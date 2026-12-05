"""Shared schema types."""

from datetime import UTC, datetime
from typing import Annotated

from pydantic import AfterValidator, BeforeValidator, Field
from yubal.config import MAX_ALBUM_EDITION_LENGTH, normalize_album_edition


def _ensure_utc(v: datetime | None) -> datetime | None:
    """Ensure datetime has UTC timezone for proper serialization."""
    if v and v.tzinfo is None:
        return v.replace(tzinfo=UTC)
    return v


UTCDateTime = Annotated[datetime, BeforeValidator(_ensure_utc)]

AlbumEdition = Annotated[
    str | None,
    Field(max_length=MAX_ALBUM_EDITION_LENGTH),
    AfterValidator(normalize_album_edition),
]
