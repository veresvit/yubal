"""Tests for API schemas."""

import pytest
from pydantic import ValidationError
from yubal.models.enums import RecordingSelection
from yubal_api.schemas.jobs import CreateJobRequest, validate_youtube_music_url
from yubal_api.schemas.subscriptions import SubscriptionCreate, SubscriptionUpdate


@pytest.mark.parametrize("model", [CreateJobRequest, SubscriptionCreate])
def test_recording_options_default_for_existing_requests(
    model: type[CreateJobRequest] | type[SubscriptionCreate],
) -> None:
    request = model(url="https://youtube.com/watch?v=abcdefghijk")

    assert request.recording_selection == RecordingSelection.CANONICAL
    assert request.album_edition is None


def test_rejects_invalid_recording_options() -> None:
    url = "https://youtube.com/watch?v=abcdefghijk"
    with pytest.raises(ValidationError, match="recording_selection"):
        CreateJobRequest.model_validate({"url": url, "recording_selection": "auto"})
    with pytest.raises(ValidationError, match="album_edition"):
        CreateJobRequest(url=url, album_edition="x" * 81)
    with pytest.raises(ValidationError, match="recording_selection"):
        SubscriptionUpdate.model_validate({"recording_selection": None})


def test_subscription_update_distinguishes_omission_from_null_edition() -> None:
    assert SubscriptionUpdate().model_dump(exclude_unset=True) == {}
    assert SubscriptionUpdate(album_edition=None).model_dump(exclude_unset=True) == {
        "album_edition": None
    }


class TestValidateYouTubeMusicUrl:
    """Tests for YouTube Music URL validation."""

    @pytest.mark.parametrize(
        "url",
        [
            # Playlist URLs
            "https://music.youtube.com/playlist?list=OLAK5uy_test123",
            "https://www.youtube.com/playlist?list=PLtest123",
            "https://m.youtube.com/playlist?list=PLtest123",
            "https://music.youtube.com/browse/MPREb_test123",
            # Single track URLs
            "https://music.youtube.com/watch?v=Vgpv5PtWsn4",
            "https://www.youtube.com/watch?v=GkTWxDB21cA",
            "https://youtube.com/watch?v=GkTWxDB21cA",
            "https://m.youtube.com/watch?v=GkTWxDB21cA",
            # URLs with extra params
            "https://music.youtube.com/watch?v=abc123&si=xyz789",
            "https://music.youtube.com/watch?v=abc123&list=PLtest123",
            # youtu.be short URLs
            "https://youtu.be/dQw4w9WgXcQ",
            "https://youtu.be/dQw4w9WgXcQ?si=abc",
            # Path-based URLs (shorts, live, embed)
            "https://youtube.com/shorts/dQw4w9WgXcQ",
            "https://m.youtube.com/shorts/dQw4w9WgXcQ",
            "https://youtube.com/live/dQw4w9WgXcQ",
            "https://youtube.com/embed/dQw4w9WgXcQ",
            "https://youtube-nocookie.com/embed/dQw4w9WgXcQ",
        ],
        ids=[
            "music_youtube_playlist",
            "youtube_playlist",
            "mobile_youtube_playlist",
            "music_youtube_browse",
            "music_youtube_watch",
            "youtube_watch",
            "youtube_watch_no_www",
            "mobile_youtube_watch",
            "watch_extra_params",
            "watch_with_list",
            "youtu_be_short",
            "youtu_be_with_si",
            "youtube_shorts",
            "mobile_youtube_shorts",
            "youtube_live",
            "youtube_embed",
            "youtube_nocookie_embed",
        ],
    )
    def test_accepts_valid_urls(self, url: str) -> None:
        """Should accept valid YouTube Music URLs."""
        assert validate_youtube_music_url(url) == url

    @pytest.mark.parametrize(
        "url",
        [
            "https://example.com/test",
            "",
            "https://music.youtube.com/",
            "https://music.youtube.com/watch",
        ],
        ids=["random_url", "empty_url", "youtube_homepage", "watch_no_video_id"],
    )
    def test_rejects_invalid_urls(self, url: str) -> None:
        """Should reject invalid URLs."""
        with pytest.raises(ValueError, match="Invalid URL"):
            validate_youtube_music_url(url)

    def test_strips_whitespace(self) -> None:
        """Should strip whitespace from URL."""
        url = "  https://music.youtube.com/watch?v=abc123  "
        assert validate_youtube_music_url(url) == url.strip()
