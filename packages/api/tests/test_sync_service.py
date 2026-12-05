"""Tests for SyncService audio quality propagation."""

from pathlib import Path
from unittest.mock import patch

import pytest
from yubal import (
    AudioCodec,
    CancelToken,
    DownloadConfig,
    DownloadResult,
    DownloadStatus,
    PlaylistDownloadResult,
    PlaylistInfo,
    SkipReason,
    TrackMetadata,
)
from yubal.models.enums import RecordingSelection
from yubal.models.track import UnavailableTrack
from yubal_api.services.sync_service import SyncService


class TestSyncServiceAudioQuality:
    """Tests for audio_quality flowing from SyncService to DownloadConfig."""

    def test_quality_passed_to_download_config(self, tmp_path: Path) -> None:
        """audio_quality should be forwarded to DownloadConfig.quality."""
        service = SyncService(
            base_path=tmp_path,
            audio_format="opus",
            audio_quality=7,
        )

        with patch(
            "yubal_api.services.sync_service.create_playlist_downloader"
        ) as mock_create:
            mock_create.return_value = None  # We only care about the config

            try:
                service.run(
                    "https://example.com", None, __import__("yubal").CancelToken()
                )
            except Exception:
                pass  # Expected to fail since downloader is None

            config = mock_create.call_args[0][0]
            assert isinstance(config.download, DownloadConfig)
            assert config.download.quality == 7

    def test_quality_defaults_to_zero(self, tmp_path: Path) -> None:
        """audio_quality should default to 0 (best) when not specified."""
        service = SyncService(base_path=tmp_path, audio_format="opus")
        assert service.audio_quality == 0

    def test_quality_with_different_codecs(self, tmp_path: Path) -> None:
        """audio_quality should propagate regardless of codec."""
        for codec in ["opus", "mp3", "m4a"]:
            service = SyncService(
                base_path=tmp_path,
                audio_format=codec,
                audio_quality=3,
            )

            with patch(
                "yubal_api.services.sync_service.create_playlist_downloader"
            ) as mock_create:
                mock_create.return_value = None

                try:
                    service.run(
                        "https://example.com",
                        None,
                        __import__("yubal").CancelToken(),
                    )
                except Exception:
                    pass

                config = mock_create.call_args[0][0]
                assert config.download.quality == 3
                assert config.download.codec == AudioCodec(codec)


@pytest.mark.parametrize(
    ("mode", "success"),
    [(RecordingSelection.CANONICAL, True), (RecordingSelection.SOURCE, False)],
)
def test_source_result_reports_unavailable_recordings_as_failure(
    tmp_path: Path, mode: RecordingSelection, success: bool
) -> None:
    track = TrackMetadata(
        source_video_id="abcdefghijk",
        title="Track",
        artists=["Artist"],
        album="Album",
        album_artists=["Artist"],
    )
    path = tmp_path / "Track.opus"
    playlist = PlaylistDownloadResult(
        playlist_info=PlaylistInfo(
            playlist_id="PLtest",
            unavailable_tracks=[UnavailableTrack(reason=SkipReason.REGION_UNAVAILABLE)],
        ),
        download_results=[
            DownloadResult(
                track=track, status=DownloadStatus.SUCCESS, output_path=path
            ),
            DownloadResult(track=track, status=DownloadStatus.FAILED, error="Missing"),
        ],
    )

    with patch("yubal_api.services.sync_service.create_playlist_downloader") as create:
        create.return_value.download_playlist.return_value = ()
        create.return_value.get_result.return_value = playlist
        result = SyncService(base_path=tmp_path, recording_selection=mode).run(
            "https://youtube.com/playlist?list=PLtest", None, CancelToken()
        )

    assert result.success == success
    assert result.download_stats is not None
    assert result.download_stats.success == 1
    assert result.download_stats.failed == 1
    assert result.destination == str(tmp_path)
    if mode == RecordingSelection.SOURCE:
        assert (
            result.error
            == "Exact-source sync failed (1 unavailable, 1 download failures)"
        )
