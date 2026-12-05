"""URL parsing utilities."""

import re
from urllib.parse import parse_qs, urlparse

from yubal.exceptions import PlaylistParseError

_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]+")
_MUSIC_BROWSE_PATTERN = re.compile(r"/browse/(VL[A-Za-z0-9_-]+|MPRE[A-Za-z0-9_-]+)/?")

# Path-based video ID patterns (youtu.be, shorts, live, embed)
_PATH_VIDEO_ID_PATTERN = re.compile(r"^/(?:shorts|live|embed|e|v|vi)/([A-Za-z0-9_-]+)")

# Recognized YouTube hostnames for path-based video ID extraction
_YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtube-nocookie.com",
    "www.youtube-nocookie.com",
}

# Maximum URL length to prevent potential abuse (standard browser limit)
MAX_URL_LENGTH = 2048


def _parse_video_id_from_path(url: str) -> str | None:
    """Extract video ID from path-based YouTube URLs.

    Handles youtu.be short URLs and path-based formats like /shorts/, /live/,
    /embed/, /e/, /v/, /vi/ on YouTube domains.

    Args:
        url: Full URL to parse.

    Returns:
        Video ID string, or None if not a recognized path-based URL.
    """
    parsed = urlparse(url)
    host = parsed.hostname or ""
    path = parsed.path or ""

    # youtu.be/VIDEO_ID
    if host == "youtu.be" and len(path) > 1:
        # Path is /VIDEO_ID — strip leading slash
        video_id = path.split("/")[1]
        if _ID_PATTERN.fullmatch(video_id):
            return video_id
        return None

    # /shorts/ID, /live/ID, /embed/ID, /e/ID, /v/ID, /vi/ID on YouTube hosts
    if host in _YOUTUBE_HOSTS:
        if match := _PATH_VIDEO_ID_PATTERN.match(path):
            return match.group(1)

    return None


def parse_playlist_id(url: str) -> str:
    """Extract playlist ID from YouTube Music URL.

    Args:
        url: Full YouTube Music playlist URL.

    Returns:
        The playlist ID string.

    Raises:
        PlaylistParseError: If playlist ID cannot be extracted or URL is too long.
    """
    if not url or len(url) > MAX_URL_LENGTH:
        raise PlaylistParseError(f"Could not extract playlist ID from: {url}")
    parsed = urlparse(url)
    if parsed.hostname in _YOUTUBE_HOSTS:
        playlist_id = parse_qs(parsed.query).get("list", [""])[0]
        if _ID_PATTERN.fullmatch(playlist_id):
            return playlist_id
    if parsed.hostname == "music.youtube.com":
        if match := _MUSIC_BROWSE_PATTERN.fullmatch(parsed.path):
            return match.group(1).removeprefix("VL")
    raise PlaylistParseError(f"Could not extract playlist ID from: {url}")


def parse_video_id(url: str) -> str | None:
    """Extract video ID from a YouTube URL.

    Supports standard watch URLs (v= parameter), youtu.be short URLs,
    and path-based formats (/shorts/, /live/, /embed/, /e/, /v/, /vi/).

    Args:
        url: YouTube, YouTube Music, or youtu.be URL.

    Returns:
        The video ID string, or None if not found or URL is too long.
    """
    # Validate URL length
    if not url or len(url) > MAX_URL_LENGTH:
        return None

    if video_id := _parse_video_id_from_path(url):
        return video_id
    parsed = urlparse(url)
    if parsed.hostname in _YOUTUBE_HOSTS and parsed.path.rstrip("/") == "/watch":
        video_id = parse_qs(parsed.query).get("v", [""])[0]
        if _ID_PATTERN.fullmatch(video_id):
            return video_id
    return None


def is_single_track_url(url: str) -> bool:
    """Check if URL is a single track (not a playlist).

    Args:
        url: YouTube or YouTube Music URL.

    Returns:
        True if the URL is a single track URL, False otherwise.
    """
    return parse_video_id(url) is not None


def is_supported_url(url: str) -> bool:
    """Check if URL is supported by yubal (playlist, album, or single track).

    Args:
        url: YouTube or YouTube Music URL.

    Returns:
        True if the URL can be processed by yubal, False otherwise.
    """
    if not url or len(url) > MAX_URL_LENGTH:
        return False

    url = url.strip()

    try:
        if parse_video_id(url):
            return True
        parse_playlist_id(url)
        return True
    except (PlaylistParseError, ValueError):
        return False
