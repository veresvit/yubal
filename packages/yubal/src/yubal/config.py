"""Configuration for yubal."""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from yubal.models.enums import RecordingSelection
from yubal.utils.filename import clean_album_edition, clean_filename

MAX_ALBUM_EDITION_LENGTH = 80


def normalize_album_edition(edition: str | None) -> str | None:
    """Validate a user-supplied album edition and normalize blank input."""
    if edition is None or not (edition := edition.strip()):
        return None
    if len(edition) > MAX_ALBUM_EDITION_LENGTH:
        raise ValueError(
            f"Album edition must be at most {MAX_ALBUM_EDITION_LENGTH} characters"
        )
    if not clean_filename(edition).strip(" ."):
        raise ValueError("Album edition must contain a usable name")
    return edition


class AudioCodec(StrEnum):
    """Supported audio output codecs."""

    OPUS = "opus"
    MP3 = "mp3"
    M4A = "m4a"


@dataclass(frozen=True)
class APIConfig:
    """YouTube Music API configuration.

    Attributes:
        search_limit: Maximum number of search results to return.
        ignore_spelling: Whether to ignore spelling in search queries.
    """

    search_limit: int = 1
    ignore_spelling: bool = True


@dataclass(frozen=True)
class DownloadConfig:
    """Download service configuration.

    Attributes:
        base_path: Base directory for downloaded files.
        codec: Audio codec for output files.
        quality: Audio quality (0 = best, 10 = worst). Only applies to lossy codecs.
        quiet: Suppress yt-dlp output.
        fetch_lyrics: Whether to fetch lyrics from lrclib.net.
        ytmusic_lyrics_fallback: When fetch_lyrics is enabled, fall back to
            YouTube Music's lyrics if lrclib.net has no match.
        ascii_filenames: Transliterate unicode to ASCII in filenames.
        recording_selection: Whether to use enriched IDs or the exact source ID.
        album_edition: Optional edition for album folders and tags.
    """

    base_path: Path
    codec: AudioCodec = AudioCodec.OPUS
    quality: int = 0
    quiet: bool = True
    fetch_lyrics: bool = True
    ytmusic_lyrics_fallback: bool = True
    ascii_filenames: bool = False
    download_ugc: bool = False
    recording_selection: RecordingSelection = RecordingSelection.CANONICAL
    album_edition: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "album_edition", normalize_album_edition(self.album_edition)
        )

    @property
    def effective_album_edition(self) -> str | None:
        """Return the sanitized edition to use for this download."""
        if self.album_edition:
            return clean_album_edition(self.album_edition)
        if self.recording_selection == RecordingSelection.SOURCE:
            return "Source"
        return None


@dataclass(frozen=True)
class PlaylistDownloadConfig:
    """Playlist download service configuration.

    Combines download settings with playlist-specific options.

    Attributes:
        download: Download configuration for tracks.
        generate_m3u: Whether to generate M3U playlist file.
        save_cover: Whether to save playlist cover image.
        skip_album_m3u: Skip M3U generation for album playlists.
        max_items: Maximum number of tracks to download.
        apply_replaygain: Whether to apply ReplayGain tags using rsgain.
        cache_path: Directory for extraction cache. None disables caching.
    """

    download: DownloadConfig
    generate_m3u: bool = True
    save_cover: bool = True
    skip_album_m3u: bool = True
    max_items: int | None = None
    apply_replaygain: bool = True
    cache_path: Path | None = None
