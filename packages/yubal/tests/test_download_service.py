"""Tests for download service."""

import logging
from base64 import b64decode
from collections.abc import Iterator
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from mediafile import MediaFile
from pydantic import ValidationError
from yubal.config import AudioCodec, DownloadConfig, PlaylistDownloadConfig
from yubal.exceptions import CancellationError, DownloadError
from yubal.models.cancel import CancelToken
from yubal.models.enums import ContentKind, MatchResult, RecordingSelection, VideoType
from yubal.models.track import TrackMetadata
from yubal.models.ytmusic import Playlist, PlaylistTrack
from yubal.services.cache import ExtractionCache
from yubal.services.download_service import (
    DownloadResult,
    DownloadService,
    DownloadStatus,
    YTDLPDownloader,
)
from yubal.services.playlist_download_service import PlaylistDownloadService
from yubal.services.tagging_service import _RecordingFile

# 20 ms of silent Opus generated with FFmpeg's anullsrc.
SILENT_OPUS = b64decode(
    "T2dnUwACAAAAAAAAAACSIXhcAAAAAHx4b6QBE09wdXNIZWFkAQE4AYC7AAAAAABPZ2dT"
    "AAAAAAAAAAAAAJIheFwBAAAATY0ULwE+T3B1c1RhZ3MNAAAATGF2ZjYzLjE2LjEwMAEA"
    "AAAdAAAAZW5jb2Rlcj1MYXZjNjMuMjQuMTAwIGxpYm9wdXNPZ2dTAAT4BAAAAAAAAJIh"
    "eFwCAAAA2ltDOwIDA/j//vj//g=="
)


@pytest.fixture(autouse=True)
def _mock_network_calls() -> Iterator[None]:
    """Mock network calls to avoid slow HTTP requests in tests."""
    with (
        patch("yubal.services.download_service.fetch_cover", return_value=None),
        patch(
            "yubal.services.lyrics.httpx.get", return_value=MagicMock(status_code=404)
        ),
    ):
        yield


@pytest.fixture
def sample_track() -> TrackMetadata:
    """Create a sample track for testing."""
    return TrackMetadata(
        source_video_id="source123",
        omv_video_id="omv123",
        atv_video_id="atv456",
        title="Test Song",
        artists=["Test Artist"],
        album="Test Album",
        album_artists=["Test Artist"],
        track_number=5,
        year="2024",
        cover_url="https://example.com/cover.jpg",
        video_type=VideoType.ATV,
    )


@pytest.fixture
def sample_track_no_atv() -> TrackMetadata:
    """Create a sample track without ATV video ID."""
    return TrackMetadata(
        omv_video_id="omv789",
        atv_video_id=None,
        title="Another Song",
        artists=["Another Artist"],
        album="Another Album",
        album_artists=["Another Artist"],
        track_number=1,
        year="2023",
        cover_url=None,
        video_type=VideoType.OMV,
    )


@pytest.fixture
def download_config(tmp_path: Path) -> DownloadConfig:
    """Create a download config with a temporary directory."""
    return DownloadConfig(
        base_path=tmp_path,
        codec=AudioCodec.OPUS,
        quality=0,
        quiet=True,
    )


class MockDownloader:
    """Mock downloader for testing."""

    def __init__(self, should_fail: bool = False) -> None:
        self.downloads: list[tuple[str, Path]] = []
        self.should_fail = should_fail

    def download(
        self,
        video_id: str,
        output_path: Path,
        cancel_token: CancelToken | None = None,
    ) -> Path:
        """Mock download that records calls and returns actual path."""
        self.downloads.append((video_id, output_path))
        if self.should_fail:
            raise DownloadError(f"Mock download failed for {video_id}")
        if cancel_token and cancel_token.is_cancelled:
            raise CancellationError("Download cancelled")
        # Use playable audio so real provenance and tags can be validated.
        output_path.parent.mkdir(parents=True, exist_ok=True)
        actual_path = output_path.with_suffix(".opus")
        actual_path.write_bytes(SILENT_OPUS)
        return actual_path


class TestDownloadService:
    """Tests for DownloadService."""

    def test_download_track_success(
        self,
        sample_track: TrackMetadata,
        download_config: DownloadConfig,
    ) -> None:
        """Should successfully download a track."""
        mock_downloader = MockDownloader()
        service = DownloadService(download_config, mock_downloader)

        result = service.download_track(sample_track)

        assert result.status == DownloadStatus.SUCCESS
        assert result.output_path is not None
        assert result.error is None
        assert result.video_id_used == "atv456"  # Should prefer ATV
        assert len(mock_downloader.downloads) == 1

    def test_download_track_prefers_atv(
        self,
        sample_track: TrackMetadata,
        download_config: DownloadConfig,
    ) -> None:
        """Should prefer ATV video ID when configured."""
        mock_downloader = MockDownloader()
        service = DownloadService(download_config, mock_downloader)

        service.download_track(sample_track)

        video_id, _ = mock_downloader.downloads[0]
        assert video_id == "atv456"

    def test_download_track_falls_back_to_omv(
        self,
        sample_track_no_atv: TrackMetadata,
        download_config: DownloadConfig,
    ) -> None:
        """Should fall back to OMV when ATV is not available."""
        mock_downloader = MockDownloader()
        service = DownloadService(download_config, mock_downloader)

        result = service.download_track(sample_track_no_atv)

        video_id, _ = mock_downloader.downloads[0]
        assert video_id == "omv789"
        assert result.video_id_used == "omv789"

    def test_download_track_failure(
        self,
        sample_track: TrackMetadata,
        download_config: DownloadConfig,
    ) -> None:
        """Should handle download failure gracefully."""
        mock_downloader = MockDownloader(should_fail=True)
        service = DownloadService(download_config, mock_downloader)

        result = service.download_track(sample_track)

        assert result.status == DownloadStatus.FAILED
        assert result.error is not None
        assert "Mock download failed" in result.error
        assert result.output_path is None

    def test_download_track_skips_existing(
        self,
        sample_track: TrackMetadata,
        download_config: DownloadConfig,
    ) -> None:
        """Should skip download when file already exists."""
        mock_downloader = MockDownloader()
        service = DownloadService(download_config, mock_downloader)

        # First download
        result1 = service.download_track(sample_track)
        assert result1.status == DownloadStatus.SUCCESS

        # Second download should be skipped
        result2 = service.download_track(sample_track)
        assert result2.status == DownloadStatus.SKIPPED
        assert result2.output_path is not None
        assert len(mock_downloader.downloads) == 1  # Only one actual download

    def test_download_track_builds_correct_path(
        self,
        sample_track: TrackMetadata,
        download_config: DownloadConfig,
    ) -> None:
        """Should build the correct output path structure."""
        mock_downloader = MockDownloader()
        service = DownloadService(download_config, mock_downloader)

        result = service.download_track(sample_track)
        output_path = result.output_path
        # Check path structure: base/Artist/YEAR - Album/NN - Title
        assert "Test Artist" in str(output_path)
        assert "2024 - Test Album" in str(output_path)
        assert "05 - Test Song" in str(output_path)

    def test_download_tracks_multiple(
        self,
        sample_track: TrackMetadata,
        sample_track_no_atv: TrackMetadata,
        download_config: DownloadConfig,
    ) -> None:
        """Should download multiple tracks."""
        mock_downloader = MockDownloader()
        service = DownloadService(download_config, mock_downloader)

        progress_list = list(
            service.download_tracks([sample_track, sample_track_no_atv])
        )

        assert len(progress_list) == 2
        assert all(
            p.result is not None and p.result.status == DownloadStatus.SUCCESS
            for p in progress_list
        )
        assert len(mock_downloader.downloads) == 2

    def test_download_tracks_yields_progress(
        self,
        sample_track: TrackMetadata,
        sample_track_no_atv: TrackMetadata,
        download_config: DownloadConfig,
    ) -> None:
        """Should yield progress updates for each track."""
        mock_downloader = MockDownloader()
        service = DownloadService(download_config, mock_downloader)

        progress_list = list(
            service.download_tracks([sample_track, sample_track_no_atv])
        )

        assert len(progress_list) == 2
        assert progress_list[0].current == 1
        assert progress_list[0].total == 2
        assert progress_list[1].current == 2
        assert progress_list[1].total == 2
        assert progress_list[0].result is not None
        assert progress_list[1].result is not None

    def test_download_progress_model_is_frozen(
        self,
        sample_track: TrackMetadata,
        download_config: DownloadConfig,
    ) -> None:
        """DownloadProgress should be immutable."""
        mock_downloader = MockDownloader()
        service = DownloadService(download_config, mock_downloader)

        progress_list = list(service.download_tracks([sample_track]))

        with pytest.raises(ValidationError):
            progress_list[0].current = 999  # ty: ignore[invalid-assignment]

    def test_download_tracks_continues_on_failure(
        self,
        sample_track: TrackMetadata,
        sample_track_no_atv: TrackMetadata,
        download_config: DownloadConfig,
    ) -> None:
        """Should continue downloading after a failure."""

        class SelectiveFailDownloader:
            """Downloader that fails on specific video IDs."""

            def __init__(self) -> None:
                self.downloads: list[str] = []

            def download(
                self,
                video_id: str,
                output_path: Path,
                cancel_token: CancelToken | None = None,
            ) -> Path:
                self.downloads.append(video_id)
                if video_id == "atv456":
                    raise DownloadError(f"Failed: {video_id}")
                output_path.parent.mkdir(parents=True, exist_ok=True)
                actual_path = output_path.with_suffix(".opus")
                actual_path.write_bytes(SILENT_OPUS)
                return actual_path

        downloader = SelectiveFailDownloader()
        service = DownloadService(download_config, downloader)

        progress_list = list(
            service.download_tracks([sample_track, sample_track_no_atv])
        )

        assert len(progress_list) == 2
        assert progress_list[0].result is not None
        assert progress_list[0].result.status == DownloadStatus.FAILED
        assert progress_list[1].result is not None
        assert progress_list[1].result.status == DownloadStatus.SUCCESS
        assert len(downloader.downloads) == 2  # Both were attempted

    def test_tagging_error_does_not_fail_download(
        self,
        sample_track: TrackMetadata,
        download_config: DownloadConfig,
    ) -> None:
        """Tagging errors should not cause download to fail."""
        mock_downloader = MockDownloader()
        service = DownloadService(download_config, mock_downloader)

        with patch.object(
            service._tagger,
            "apply_metadata_tags",
            side_effect=Exception("Tagging failed"),
        ):
            result = service.download_track(sample_track)

        # Download should still succeed despite tagging error
        assert result.status == DownloadStatus.SUCCESS
        assert result.output_path is not None

    def test_skipped_files_not_tagged(
        self,
        sample_track: TrackMetadata,
        download_config: DownloadConfig,
    ) -> None:
        """Skipped files should not be tagged."""
        mock_downloader = MockDownloader()
        service = DownloadService(download_config, mock_downloader)

        # First download
        service.download_track(sample_track)

        with patch.object(service._tagger, "apply_metadata_tags") as mock_tag:
            # Second call should skip - no tagging
            result = service.download_track(sample_track)

        assert result.status == DownloadStatus.SKIPPED
        mock_tag.assert_not_called()

    def test_download_unmatched_track_routes_to_unmatched_folder(
        self,
        download_config: DownloadConfig,
        tmp_path: Path,
    ) -> None:
        """Should route unmatched tracks to _Unmatched/ folder."""
        track = TrackMetadata(
            source_video_id="omv123",
            omv_video_id="omv123",
            atv_video_id=None,
            title="Mercury Retrograde",
            artists=["Wiz Khalifa"],
            album="Mercury Retrograde",
            album_artists=["Wiz Khalifa"],
            match_result=MatchResult.UNMATCHED,
        )
        mock_downloader = MockDownloader()
        service = DownloadService(download_config, mock_downloader)

        result = service.download_track(track)

        assert result.status == DownloadStatus.SUCCESS
        output_path = result.output_path
        assert "_Unmatched" in str(output_path)
        assert "Wiz Khalifa - Mercury Retrograde [omv123]" in str(output_path)

    def test_download_unofficial_track_routes_to_unofficial_folder(
        self,
        download_config: DownloadConfig,
        tmp_path: Path,
    ) -> None:
        """Should route unofficial (UGC) tracks to _Unofficial/ folder."""
        track = TrackMetadata(
            source_video_id="ugc123",
            omv_video_id=None,
            atv_video_id=None,
            title="User Upload",
            artists=["Some User"],
            album="User Upload",
            album_artists=["Some User"],
            video_type=VideoType.UGC,
            match_result=MatchResult.UNOFFICIAL,
        )
        mock_downloader = MockDownloader()
        service = DownloadService(download_config, mock_downloader)

        result = service.download_track(track)

        assert result.status == DownloadStatus.SUCCESS
        output_path = result.output_path
        assert "_Unofficial" in str(output_path)
        assert "Some User - User Upload [ugc123]" in str(output_path)

    def test_track_metadata_match_result_defaults_to_matched(
        self,
        sample_track: TrackMetadata,
    ) -> None:
        """TrackMetadata.match_result should default to MATCHED."""
        assert sample_track.match_result == MatchResult.MATCHED

    def test_tagging_called_on_success(
        self,
        sample_track: TrackMetadata,
        download_config: DownloadConfig,
    ) -> None:
        """Tagging should be called after successful download."""
        mock_downloader = MockDownloader()
        service = DownloadService(download_config, mock_downloader)

        with (
            patch.object(service._tagger, "apply_metadata_tags") as mock_tag,
            patch(
                "yubal.services.download_service.fetch_cover",
                return_value=b"cover data",
            ),
        ):
            result = service.download_track(sample_track)

        assert result.status == DownloadStatus.SUCCESS
        mock_tag.assert_called_once()
        # Verify cover was passed to apply_metadata_tags
        call_args = mock_tag.call_args[0]
        assert call_args[1] == sample_track  # track metadata
        assert call_args[2] == b"cover data"  # cover bytes


class TestRecordingSelection:
    def test_backend_rejects_a_different_video_id(
        self, download_config: DownloadConfig, tmp_path: Path
    ) -> None:
        downloader = YTDLPDownloader(
            replace(download_config, recording_selection=RecordingSelection.SOURCE)
        )
        with patch("yt_dlp.YoutubeDL") as construct:
            instance = construct.return_value.__enter__.return_value

            def yt_download(urls: list[str]) -> None:
                assert urls == ["https://www.youtube.com/watch?v=original"]
                match_filter = construct.call_args.args[0]["match_filter"]
                match_filter({"id": "substituted"})

            instance.download = yt_download
            with pytest.raises(
                DownloadError, match=r"Requested video original.*substituted"
            ):
                downloader.download("original", tmp_path / "track")

    def test_exact_recording_and_editions_coexist(
        self, sample_track: TrackMetadata, download_config: DownloadConfig
    ) -> None:
        downloader = MockDownloader()
        lyrics_service = MagicMock()
        canonical = DownloadService(download_config, downloader).download_track(
            sample_track
        )
        settings = replace(
            download_config,
            recording_selection=RecordingSelection.SOURCE,
            album_edition=" Clean ",
        )
        source = DownloadService(settings, downloader, lyrics_service=lyrics_service)
        clean = source.download_track(
            sample_track.model_copy(update={"duration_seconds": 200})
        )
        assert canonical.output_path and clean.output_path
        assert canonical.output_path.parent.name == "2024 - Test Album"
        assert canonical.video_id_used == "atv456"
        assert clean.output_path.parent.name == "2024 - Test Album (Clean)"
        assert clean.video_id_used == "source123"
        assert MediaFile(clean.output_path).album == "Test Album (Clean)"
        assert _RecordingFile(clean.output_path).source_video_id == "source123"
        assert _RecordingFile(canonical.output_path).downloaded_video_id == "atv456"
        assert sample_track.album == "Test Album"
        assert source.download_track(sample_track).video_id_used == "source123"
        assert len(downloader.downloads) == 2
        lyrics_service.fetch_lyrics.assert_not_called()

    def test_missing_source_id_fails_without_falling_back(
        self, sample_track: TrackMetadata, download_config: DownloadConfig
    ) -> None:
        downloader = MockDownloader()
        service = DownloadService(
            replace(download_config, recording_selection=RecordingSelection.SOURCE),
            downloader,
        )
        missing = sample_track.model_copy(update={"source_video_id": ""})
        result = service.download_track(missing)
        assert result.status == DownloadStatus.FAILED
        assert result.error and "No source video ID" in result.error
        assert not downloader.downloads

    def test_different_recording_uses_deterministic_path(
        self, sample_track: TrackMetadata, download_config: DownloadConfig
    ) -> None:
        downloader = MockDownloader()
        source = DownloadService(
            replace(download_config, recording_selection=RecordingSelection.SOURCE),
            downloader,
        )
        original = source.download_track(sample_track)
        alternative = sample_track.model_copy(update={"source_video_id": "alt123"})
        first = source.download_track(alternative)
        repeated = source.download_track(alternative)
        assert original.output_path and first.output_path
        assert original.output_path.is_relative_to(
            download_config.base_path / "_Source"
        )
        assert first.output_path == original.output_path.with_name(
            "05 - Test Song [alt123].opus"
        )
        assert repeated.output_path == first.output_path
        assert repeated.status == DownloadStatus.SKIPPED
        assert len(downloader.downloads) == 2
        assert _RecordingFile(original.output_path).downloaded_video_id == "source123"

    def test_legacy_recording_is_unverified_and_preserved(
        self, sample_track: TrackMetadata, download_config: DownloadConfig
    ) -> None:
        downloader = MockDownloader()
        canonical = DownloadService(download_config, downloader)
        legacy = (
            download_config.base_path
            / "Test Artist/2024 - Test Album/05 - Test Song.opus"
        )
        legacy.parent.mkdir(parents=True)
        legacy.write_bytes(SILENT_OPUS)
        skipped = canonical.download_track(sample_track)
        assert skipped.status == DownloadStatus.SKIPPED
        assert skipped.video_id_used is None
        assert legacy.read_bytes() == SILENT_OPUS

        source = DownloadService(
            replace(download_config, recording_selection=RecordingSelection.SOURCE),
            downloader,
        )
        legacy = (
            download_config.base_path
            / "_Source/Test Artist/2024 - Test Album (Source)"
            / legacy.name
        )
        legacy.parent.mkdir(parents=True)
        legacy.write_bytes(SILENT_OPUS)
        first = source.download_track(sample_track)
        assert (
            first.output_path
            and first.output_path.name == "05 - Test Song [source123].opus"
        )
        assert legacy.read_bytes() == SILENT_OPUS
        assert source.download_track(sample_track).status == DownloadStatus.SKIPPED

    @pytest.mark.parametrize("edition_first", [False, True])
    def test_literal_canonical_album_and_explicit_edition_cannot_share_a_folder(
        self,
        sample_track: TrackMetadata,
        download_config: DownloadConfig,
        edition_first: bool,
    ) -> None:
        downloader = MockDownloader()
        canonical = DownloadService(download_config, downloader)
        edition = DownloadService(
            replace(
                download_config,
                recording_selection=RecordingSelection.SOURCE,
                album_edition="Clean",
            ),
            downloader,
        )
        literal = sample_track.model_copy(
            update={"album": "Test Album (Clean)", "track_number": 6}
        )
        if edition_first:
            assert edition.download_track(sample_track).status == DownloadStatus.SUCCESS
            result = canonical.download_track(literal)
            assert len(downloader.downloads) == 1
        else:
            legacy = (
                download_config.base_path
                / "Test Artist/2024 - Test Album (Clean)/06 - Test Song.opus"
            )
            legacy.parent.mkdir(parents=True)
            legacy.write_bytes(SILENT_OPUS)
            result = edition.download_track(sample_track)
            assert not downloader.downloads
            assert legacy.read_bytes() == SILENT_OPUS
        assert result.status == DownloadStatus.FAILED
        assert result.error and "Album edition collision" in result.error

    def test_tagging_failure_does_not_publish_unverified_audio(
        self, sample_track: TrackMetadata, download_config: DownloadConfig
    ) -> None:
        service = DownloadService(download_config, MockDownloader())
        with patch(
            "yubal.services.download_service.write_recording_ids",
            side_effect=ValueError("Could not save tag"),
        ):
            result = service.download_track(sample_track)
        assert result.status == DownloadStatus.FAILED
        assert not list(download_config.base_path.rglob("*.opus"))
        assert not list(download_config.base_path.rglob(".yubal-*"))

    def test_existing_audio_wins_a_publication_race(
        self, sample_track: TrackMetadata, download_config: DownloadConfig
    ) -> None:
        primary = (
            download_config.base_path
            / "_Source/Test Artist/2024 - Test Album (Source)/05 - Test Song.opus"
        )

        class DuringDownload(MockDownloader):
            def download(
                self,
                video_id: str,
                output_path: Path,
                cancel_token: CancelToken | None = None,
            ) -> Path:
                primary.write_bytes(b"audio written by another job")
                return super().download(video_id, output_path, cancel_token)

        service = DownloadService(
            replace(download_config, recording_selection=RecordingSelection.SOURCE),
            DuringDownload(),
        )
        result = service.download_track(sample_track)
        assert result.status == DownloadStatus.SUCCESS
        assert result.output_path == primary.with_name(
            "05 - Test Song [source123].opus"
        )
        assert primary.read_bytes() == b"audio written by another job"

    @pytest.mark.parametrize("edition", ["../", " " * 2 + "a" * 81])
    def test_rejects_unusable_labels(
        self, download_config: DownloadConfig, edition: str
    ) -> None:
        with pytest.raises(ValueError, match="Album edition"):
            replace(download_config, album_edition=edition)

    def test_keeps_edition_suffix_when_album_name_is_long(
        self, sample_track: TrackMetadata, download_config: DownloadConfig
    ) -> None:
        album = "海" * 120
        track = sample_track.model_copy(update={"album": album})
        service = DownloadService(
            replace(download_config, album_edition="../../Clean / Live"),
            MockDownloader(),
        )
        result = service.download_track(track)
        assert result.output_path and result.output_path.is_relative_to(
            download_config.base_path
        )
        assert result.output_path.parent.name.endswith("(Clean  Live)")
        assert len(result.output_path.parent.name.encode()) <= 240
        assert MediaFile(result.output_path).album == f"{album} (Clean  Live)"

    def test_cached_metadata_and_playlists_remain_independent(
        self,
        sample_track: TrackMetadata,
        download_config: DownloadConfig,
        tmp_path: Path,
    ) -> None:
        client = MagicMock()
        client.get_playlist.return_value = Playlist(
            title="Recording choices",
            tracks=[
                PlaylistTrack(
                    videoId=sample_track.source_video_id,
                    title=sample_track.title,
                    duration_seconds=200,
                )
            ],
        )
        cache_path = tmp_path / "cache"
        with ExtractionCache(cache_path) as cache:
            cache.add(sample_track)
        downloader = MockDownloader()
        results = []
        for mode, edition in (
            (RecordingSelection.CANONICAL, None),
            (RecordingSelection.SOURCE, "Clean"),
        ):
            settings = replace(
                download_config, recording_selection=mode, album_edition=edition
            )
            pipeline = PlaylistDownloadService(
                PlaylistDownloadConfig(
                    download=settings,
                    cache_path=cache_path,
                    save_cover=False,
                    apply_replaygain=False,
                ),
                client=client,
                downloader=DownloadService(settings, downloader),
            )
            result = pipeline.download_playlist_all(
                "https://music.youtube.com/playlist?list=PLsample"
            )
            assert result and result.playlist_info.kind == ContentKind.PLAYLIST
            results.append(result)
        canonical, clean = results
        assert (
            canonical.m3u_path
            and clean.m3u_path
            and canonical.m3u_path != clean.m3u_path
        )
        assert (
            "../Test Artist/2024 - Test Album/05 - Test Song.opus"
            in canonical.m3u_path.read_text()
        )
        assert (
            "../Test Artist/2024 - Test Album (Clean)/05 - Test Song.opus"
            in clean.m3u_path.read_text()
        )
        assert [video_id for video_id, _ in downloader.downloads] == [
            "atv456",
            "source123",
        ]
        with ExtractionCache(cache_path) as cache:
            assert cache.get("source123") == sample_track


class TestLyricsFallback:
    """Tests for the lrclib + YouTube Music lyrics fallback chain."""

    def test_ytmusic_fallback_writes_lrc_when_lrclib_misses(
        self,
        sample_track: TrackMetadata,
        download_config: DownloadConfig,
    ) -> None:
        track = sample_track.model_copy(update={"duration_seconds": 200})
        ytmusic_client = MagicMock()
        ytmusic_client.get_lyrics_browse_id.return_value = "MPLYt_abc"
        ytmusic_client.get_lyrics.return_value = {
            "lyrics": "verse one\nverse two",
            "hasTimestamps": False,
            "source": "Source: LyricFind",
        }

        mock_downloader = MockDownloader()
        service = DownloadService(
            download_config,
            mock_downloader,
            ytmusic_client=ytmusic_client,
        )

        result = service.download_track(track)

        assert result.status == DownloadStatus.SUCCESS
        assert result.output_path is not None
        lrc_path = result.output_path.with_suffix(".lrc")
        assert lrc_path.exists()
        assert lrc_path.read_text() == "verse one\nverse two"
        ytmusic_client.get_lyrics_browse_id.assert_called_once_with(track.video_id)

    def test_ytmusic_not_called_when_fallback_disabled(
        self,
        sample_track: TrackMetadata,
        tmp_path: Path,
    ) -> None:
        track = sample_track.model_copy(update={"duration_seconds": 200})
        config = DownloadConfig(
            base_path=tmp_path,
            codec=AudioCodec.OPUS,
            quality=0,
            quiet=True,
            ytmusic_lyrics_fallback=False,
        )
        ytmusic_client = MagicMock()
        mock_downloader = MockDownloader()
        service = DownloadService(
            config, mock_downloader, ytmusic_client=ytmusic_client
        )

        service.download_track(track)

        ytmusic_client.get_lyrics_browse_id.assert_not_called()


class TestDownloadResult:
    """Tests for DownloadResult model."""

    def test_download_result_frozen(
        self,
        sample_track: TrackMetadata,
    ) -> None:
        """DownloadResult should be immutable."""
        result = DownloadResult(
            track=sample_track,
            status=DownloadStatus.SUCCESS,
            output_path=Path("/some/path.opus"),
        )

        with pytest.raises(ValidationError):
            result.status = DownloadStatus.FAILED  # ty: ignore[invalid-assignment]


class TestDownloadConfig:
    """Tests for DownloadConfig dataclass."""

    def test_download_config_defaults(self, tmp_path: Path) -> None:
        """Should have sensible defaults."""
        config = DownloadConfig(base_path=tmp_path)

        assert config.codec == AudioCodec.OPUS
        assert config.quality == 0
        assert config.quiet is True

    def test_download_config_frozen(self, tmp_path: Path) -> None:
        """DownloadConfig should be immutable."""
        config = DownloadConfig(base_path=tmp_path)

        with pytest.raises(FrozenInstanceError):
            config.codec = AudioCodec.MP3  # type: ignore


class TestYTDLPDownloaderRetry:
    """Tests for YTDLPDownloader retry behavior."""

    def test_retry_on_403_with_eventual_success(
        self, download_config: DownloadConfig, tmp_path: Path
    ) -> None:
        """Should retry on 403 errors and succeed after transient failure."""
        downloader = YTDLPDownloader(download_config)
        output_path = tmp_path / "test_track"
        call_count = 0

        def mock_download(urls: list[str]) -> None:
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                raise Exception("HTTP Error 403: Forbidden")
            # Success on third attempt - create the file
            output_path.parent.mkdir(parents=True, exist_ok=True)
            Path(f"{output_path}.opus").touch()

        with patch("yt_dlp.YoutubeDL") as mock_ydl:
            mock_instance = mock_ydl.return_value.__enter__.return_value
            mock_instance.download = mock_download

            with patch("time.sleep"):  # Don't actually sleep in tests
                result = downloader.download("test_video_id", output_path)

        assert call_count == 3
        assert result.exists()

    def test_failure_after_max_retries(
        self, download_config: DownloadConfig, tmp_path: Path
    ) -> None:
        """Should fail after exhausting all retry attempts."""
        downloader = YTDLPDownloader(download_config)
        output_path = tmp_path / "test_track"
        call_count = 0

        def mock_download(urls: list[str]) -> None:
            nonlocal call_count
            call_count += 1
            raise Exception("HTTP Error 403: Forbidden")

        with patch("yt_dlp.YoutubeDL") as mock_ydl:
            mock_instance = mock_ydl.return_value.__enter__.return_value
            mock_instance.download = mock_download

            with patch("time.sleep"):
                with pytest.raises(DownloadError) as exc_info:
                    downloader.download("test_video_id", output_path)

        assert call_count == 4  # Initial + 3 retries
        assert "after 4 attempts" in str(exc_info.value)

    def test_no_retry_for_video_unavailable(
        self, download_config: DownloadConfig, tmp_path: Path
    ) -> None:
        """Should not retry for non-retryable errors like 'Video unavailable'."""
        downloader = YTDLPDownloader(download_config)
        output_path = tmp_path / "test_track"
        call_count = 0

        def mock_download(urls: list[str]) -> None:
            nonlocal call_count
            call_count += 1
            raise Exception("Video unavailable")

        with patch("yt_dlp.YoutubeDL") as mock_ydl:
            mock_instance = mock_ydl.return_value.__enter__.return_value
            mock_instance.download = mock_download

            with pytest.raises(DownloadError) as exc_info:
                downloader.download("test_video_id", output_path)

        assert call_count == 1  # No retries
        assert "unavailable" in str(exc_info.value)

    def test_warning_logs_on_retry(
        self,
        download_config: DownloadConfig,
        tmp_path: Path,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Should log warnings on each retry attempt."""
        downloader = YTDLPDownloader(download_config)
        output_path = tmp_path / "test_track"
        call_count = 0

        def mock_download(urls: list[str]) -> None:
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                raise Exception("HTTP Error 403: Forbidden")
            output_path.parent.mkdir(parents=True, exist_ok=True)
            Path(f"{output_path}.opus").touch()

        with patch("yt_dlp.YoutubeDL") as mock_ydl:
            mock_instance = mock_ydl.return_value.__enter__.return_value
            mock_instance.download = mock_download

            with patch("time.sleep"):
                with caplog.at_level(logging.WARNING):
                    downloader.download("test_video_id", output_path)

        # Check that retry warnings were logged
        warning_messages = [
            r.message for r in caplog.records if r.levelno == logging.WARNING
        ]
        assert len(warning_messages) == 2  # Two retries before success
        assert all("Transient error" in msg for msg in warning_messages)
        assert "attempt 1/4" in warning_messages[0]
        assert "attempt 2/4" in warning_messages[1]

    def test_retry_on_429_rate_limit(
        self, download_config: DownloadConfig, tmp_path: Path
    ) -> None:
        """Should retry on 429 rate limit errors."""
        downloader = YTDLPDownloader(download_config)
        output_path = tmp_path / "test_track"
        call_count = 0

        def mock_download(urls: list[str]) -> None:
            nonlocal call_count
            call_count += 1
            if call_count < 2:
                raise Exception("HTTP Error 429: Too Many Requests")
            output_path.parent.mkdir(parents=True, exist_ok=True)
            Path(f"{output_path}.opus").touch()

        with patch("yt_dlp.YoutubeDL") as mock_ydl:
            mock_instance = mock_ydl.return_value.__enter__.return_value
            mock_instance.download = mock_download

            with patch("time.sleep"):
                result = downloader.download("test_video_id", output_path)

        assert call_count == 2
        assert result.exists()

    def test_retry_on_5xx_server_error(
        self, download_config: DownloadConfig, tmp_path: Path
    ) -> None:
        """Should retry on 5xx server errors."""
        downloader = YTDLPDownloader(download_config)
        output_path = tmp_path / "test_track"
        call_count = 0

        def mock_download(urls: list[str]) -> None:
            nonlocal call_count
            call_count += 1
            if call_count < 2:
                raise Exception("HTTP Error 503: Service Unavailable")
            output_path.parent.mkdir(parents=True, exist_ok=True)
            Path(f"{output_path}.opus").touch()

        with patch("yt_dlp.YoutubeDL") as mock_ydl:
            mock_instance = mock_ydl.return_value.__enter__.return_value
            mock_instance.download = mock_download

            with patch("time.sleep"):
                result = downloader.download("test_video_id", output_path)

        assert call_count == 2
        assert result.exists()


class TestCancellation:
    """Tests for cancellation during downloads."""

    def test_download_tracks_cancels_between_tracks(
        self,
        sample_track: TrackMetadata,
        sample_track_no_atv: TrackMetadata,
        download_config: DownloadConfig,
    ) -> None:
        """Should raise CancellationError when token is cancelled between tracks."""
        mock_downloader = MockDownloader()
        service = DownloadService(download_config, mock_downloader)
        token = CancelToken()

        # Cancel after first track downloads
        results = []
        with pytest.raises(CancellationError):
            for progress in service.download_tracks(
                [sample_track, sample_track_no_atv], cancel_token=token
            ):
                results.append(progress)
                token.cancel()  # Cancel after first track

        # First track downloaded, second was cancelled before starting
        assert len(results) == 1
        assert results[0].result.status == DownloadStatus.SUCCESS

    def test_download_track_cancels_mid_download(
        self,
        sample_track: TrackMetadata,
        download_config: DownloadConfig,
    ) -> None:
        """CancellationError when cancelled mid-download via hook."""

        class CancellingDownloader:
            """Downloader that simulates cancellation during download."""

            def download(
                self,
                video_id: str,
                output_path: Path,
                cancel_token: CancelToken | None = None,
            ) -> Path:
                if cancel_token and cancel_token.is_cancelled:
                    raise CancellationError("Download cancelled")
                output_path.parent.mkdir(parents=True, exist_ok=True)
                return output_path.with_suffix(".opus")

        service = DownloadService(download_config, CancellingDownloader())
        token = CancelToken()
        token.cancel()

        with pytest.raises(CancellationError):
            service.download_track(sample_track, cancel_token=token)

    def test_ytdlp_downloader_raises_cancellation_error(
        self, download_config: DownloadConfig, tmp_path: Path
    ) -> None:
        """YTDLPDownloader should raise CancellationError when token is cancelled."""
        from yt_dlp.utils import DownloadCancelled

        downloader = YTDLPDownloader(download_config)
        output_path = tmp_path / "test_track"
        token = CancelToken()
        token.cancel()

        def mock_download(urls: list[str]) -> None:
            # Simulate yt-dlp calling the progress hook which checks the token
            raise DownloadCancelled("Download cancelled")

        with patch("yt_dlp.YoutubeDL") as mock_ydl:
            mock_instance = mock_ydl.return_value.__enter__.return_value
            mock_instance.download = mock_download

            with pytest.raises(CancellationError, match="Download cancelled"):
                downloader.download("test_video_id", output_path, cancel_token=token)

    def test_ytdlp_downloader_cancel_hook_triggers_during_download(
        self, download_config: DownloadConfig, tmp_path: Path
    ) -> None:
        """Progress hook should raise DownloadCancelled when token is cancelled."""
        downloader = YTDLPDownloader(download_config)
        output_path = tmp_path / "test_track"
        token = CancelToken()

        captured_hooks: list[list] = []

        def mock_download(urls: list[str]) -> None:
            # yt-dlp would call progress hooks during download; simulate that
            for hook in captured_hooks[0]:
                token.cancel()  # Cancel mid-download
                hook({"status": "downloading"})

        with patch("yt_dlp.YoutubeDL") as mock_ydl:
            # Capture the opts passed to YoutubeDL to get the registered hooks
            def capture_opts(opts: dict) -> MagicMock:
                captured_hooks.append(opts.get("progress_hooks", []))
                mock_instance = MagicMock()
                mock_instance.__enter__ = MagicMock(return_value=mock_instance)
                mock_instance.__exit__ = MagicMock(return_value=False)
                mock_instance.download = mock_download
                return mock_instance

            mock_ydl.side_effect = capture_opts

            with pytest.raises(CancellationError, match="Download cancelled"):
                downloader.download("test_video_id", output_path, cancel_token=token)
