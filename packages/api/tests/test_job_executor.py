"""Tests for JobExecutor timeout enforcement."""

import asyncio
import time
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from yubal import AudioCodec, PlaylistDownloadConfig
from yubal.models.enums import RecordingSelection
from yubal_api.api.routes.jobs import create_job
from yubal_api.domain.enums import JobSource, JobStatus
from yubal_api.domain.job import Job
from yubal_api.domain.types import Clock, IdGenerator
from yubal_api.schemas.jobs import CreateJobRequest
from yubal_api.services.job_event_bus import JobEventBus
from yubal_api.services.job_executor import JobExecutor
from yubal_api.services.job_store import JobStore
from yubal_api.services.sync_service import SyncResult, SyncService


class FakeJobStore:
    """Minimal fake implementing the JobExecutionStore protocol."""

    def __init__(self) -> None:
        self.transitions: list[tuple[str, JobStatus]] = []
        self.released: list[str] = []
        self._pending: list[Job] = []

    def create(
        self,
        url: str,
        audio_format: AudioCodec = AudioCodec.OPUS,
        max_items: int | None = None,
        source: JobSource = JobSource.MANUAL,
        subscription_id: UUID | None = None,
        *,
        recording_selection: RecordingSelection = RecordingSelection.CANONICAL,
        album_edition: str | None = None,
    ) -> tuple[Job, bool] | None:
        job = Job(
            id="test-job",
            url=url,
            audio_format=audio_format,
            recording_selection=recording_selection,
            album_edition=album_edition,
        )
        return job, True

    def transition(self, job_id: str, status: JobStatus, **kwargs: Any) -> Job:
        self.transitions.append((job_id, status))
        return Job(id=job_id, url="", audio_format=AudioCodec.OPUS, status=status)

    def pop_next_pending(self) -> Job | None:
        return self._pending.pop(0) if self._pending else None

    def release_active(self, job_id: str) -> bool:
        self.released.append(job_id)
        return True


@pytest.mark.enable_socket
class TestExecutorTimeout:
    """Tests for timeout enforcement in _run_job."""

    @pytest.fixture
    def store(self) -> FakeJobStore:
        return FakeJobStore()

    @pytest.fixture
    def executor(self, store: FakeJobStore, tmp_path: Any) -> JobExecutor:
        return JobExecutor(job_store=store, base_path=tmp_path, job_timeout=0.1)

    @pytest.mark.asyncio
    async def test_timeout_triggers_cancellation_and_fails_job(
        self,
        executor: JobExecutor,
        store: FakeJobStore,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Timeout should mark job FAILED and trigger cancel token."""

        def blocking_run(*_args: Any, **_kwargs: Any) -> SyncResult:
            time.sleep(0.5)
            return SyncResult(success=True)

        monkeypatch.setattr(
            "yubal_api.services.job_executor.SyncService.run",
            blocking_run,
        )

        await executor._run_job(Job(id="test-job", url="https://example.com"))

        # Should have transitioned to FETCHING_INFO then FAILED
        statuses = [s for _, s in store.transitions]
        assert JobStatus.FETCHING_INFO in statuses
        assert statuses[-1] == JobStatus.FAILED

        # Cancel token cleaned up in finally
        assert "test-job" not in executor._cancel_tokens

        # Active slot should have been released
        assert "test-job" in store.released

    @pytest.mark.asyncio
    async def test_normal_completion_within_timeout(
        self,
        executor: JobExecutor,
        store: FakeJobStore,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Job finishing before timeout should complete normally."""

        def fast_run(*_args: Any, **_kwargs: Any) -> SyncResult:
            return SyncResult(success=True)

        monkeypatch.setattr(
            "yubal_api.services.job_executor.SyncService.run",
            fast_run,
        )

        await executor._run_job(Job(id="test-job", url="https://example.com"))

        statuses = [s for _, s in store.transitions]
        assert JobStatus.COMPLETED in statuses
        assert JobStatus.FAILED not in statuses
        assert "test-job" in store.released


@pytest.mark.enable_socket
class TestExecutorAudioQuality:
    """Tests for audio_quality propagation through JobExecutor to SyncService."""

    @pytest.fixture
    def store(self) -> FakeJobStore:
        return FakeJobStore()

    @pytest.mark.asyncio
    async def test_audio_quality_passed_to_sync_service(
        self,
        store: FakeJobStore,
        tmp_path: Any,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """audio_quality should be forwarded to SyncService."""
        executor = JobExecutor(job_store=store, base_path=tmp_path, audio_quality=5)

        captured_quality: list[int] = []

        original_init = SyncService.__init__

        def spy_init(self: Any, *args: Any, **kwargs: Any) -> None:
            original_init(self, *args, **kwargs)
            captured_quality.append(self.audio_quality)

        monkeypatch.setattr(
            "yubal_api.services.job_executor.SyncService.__init__",
            spy_init,
        )
        monkeypatch.setattr(
            "yubal_api.services.job_executor.SyncService.run",
            lambda *a, **kw: SyncResult(success=True),
        )

        await executor._run_job(Job(id="test-job", url="https://example.com"))

        assert captured_quality == [5]

    @pytest.mark.asyncio
    async def test_audio_quality_defaults_to_zero(
        self,
        store: FakeJobStore,
        tmp_path: Any,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """audio_quality should default to 0 (best) when not specified."""
        executor = JobExecutor(job_store=store, base_path=tmp_path)

        captured_quality: list[int] = []

        original_init = SyncService.__init__

        def spy_init(self: Any, *args: Any, **kwargs: Any) -> None:
            original_init(self, *args, **kwargs)
            captured_quality.append(self.audio_quality)

        monkeypatch.setattr(
            "yubal_api.services.job_executor.SyncService.__init__",
            spy_init,
        )
        monkeypatch.setattr(
            "yubal_api.services.job_executor.SyncService.run",
            lambda *a, **kw: SyncResult(success=True),
        )

        await executor._run_job(Job(id="test-job", url="https://example.com"))

        assert captured_quality == [0]


@pytest.mark.enable_socket
@pytest.mark.asyncio
async def test_job_recording_options_reach_downloader_after_queue(
    clock: Clock,
    id_generator: IdGenerator,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = JobStore(clock, id_generator, JobEventBus())
    executor = JobExecutor(job_store=store, base_path=tmp_path)
    observed_configs: list[PlaylistDownloadConfig] = []
    second_started = asyncio.Event()
    loop = asyncio.get_running_loop()

    class FakeDownloader:
        def download_playlist(self, *_args: Any) -> tuple[()]:
            return ()

        def get_result(self) -> None:
            return None

    def create_downloader(
        config: PlaylistDownloadConfig, **_kwargs: Any
    ) -> FakeDownloader:
        observed_configs.append(config)
        if len(observed_configs) == 2:
            loop.call_soon_threadsafe(second_started.set)
        return FakeDownloader()

    monkeypatch.setattr(
        "yubal_api.services.sync_service.create_playlist_downloader", create_downloader
    )
    await create_job(
        CreateJobRequest(url="https://youtube.com/watch?v=abcdefghijk"), executor
    )
    queued = await create_job(
        CreateJobRequest(
            url="https://youtube.com/playlist?list=PLdemo",
            max_items=8,
            recording_selection=RecordingSelection.SOURCE,
            album_edition="  Clean  ",
        ),
        executor,
    )
    job = store.get(queued.id)
    assert job is not None
    assert job.status == JobStatus.PENDING
    assert job.recording_selection == RecordingSelection.SOURCE
    assert job.album_edition == "Clean"

    await asyncio.wait_for(second_started.wait(), timeout=2)
    await asyncio.gather(*executor._background_tasks)
    first, second = observed_configs
    assert first.download.recording_selection == RecordingSelection.CANONICAL
    assert first.download.album_edition is None
    assert second.download.recording_selection == RecordingSelection.SOURCE
    assert second.download.album_edition == "Clean"
    assert second.max_items == 8
