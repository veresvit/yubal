"""Verify recording options on a real, previously migrated database."""

from importlib.resources import files
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from yubal.models.enums import RecordingSelection
from yubal_api.api.routes.subscriptions import (
    create_subscription,
    list_subscriptions,
    update_subscription,
)
from yubal_api.db.engine import create_db_engine
from yubal_api.db.subscription_repository import SubscriptionRepository
from yubal_api.schemas.subscriptions import SubscriptionCreate, SubscriptionUpdate
from yubal_api.services.playlist_info_service import (
    PlaylistInfoService,
    PlaylistMetadata,
)
from yubal_api.services.subscription_service import SubscriptionService
from yubal_api.settings import Settings


def test_existing_subscriptions_migrate_and_persist_new_options(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    settings = Settings(root=tmp_path)
    monkeypatch.setattr("yubal_api.settings.get_settings", lambda: settings)
    config = Config(str(files("yubal_api").joinpath("alembic.ini")))
    previous_revision = "03132d5514f9"
    command.upgrade(config, previous_revision)

    legacy_id = uuid4()
    engine = create_db_engine(settings.db_path)
    request.addfinalizer(engine.dispose)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO subscriptions "
                "(id, type, url, name, enabled, max_items, created_at) "
                "VALUES (:id, 'PLAYLIST', :url, 'Legacy playlist', 0, 5, :created_at)"
            ),
            {
                "id": legacy_id.hex,
                "url": "https://youtube.com/playlist?list=PLold",
                "created_at": "2026-01-30 12:00:00",
            },
        )

    command.upgrade(config, "head")
    repository = SubscriptionRepository(engine)
    legacy = repository.get(legacy_id)
    assert legacy is not None
    assert legacy.name == "Legacy playlist"
    assert legacy.enabled is False
    assert legacy.max_items == 5
    assert legacy.recording_selection == RecordingSelection.CANONICAL
    assert legacy.album_edition is None

    playlist_info = Mock(spec=PlaylistInfoService)
    playlist_info.get_playlist_metadata.return_value = PlaylistMetadata(
        title="New playlist", thumbnail_url=None
    )
    service = SubscriptionService(repository, playlist_info)
    created = create_subscription(
        SubscriptionCreate(
            url="https://youtube.com/playlist?list=PLnew",
            recording_selection=RecordingSelection.SOURCE,
            album_edition="  Clean  ",
        ),
        service,
    )
    assert created.recording_selection == RecordingSelection.SOURCE
    assert created.album_edition == "Clean"

    update_subscription(created.id, SubscriptionUpdate(enabled=False), service)
    items = {item.id: item for item in list_subscriptions(service).items}
    assert items[created.id].recording_selection == RecordingSelection.SOURCE
    assert items[created.id].album_edition == "Clean"
    assert items[created.id].enabled is False

    updated = update_subscription(
        created.id,
        SubscriptionUpdate(
            recording_selection=RecordingSelection.CANONICAL, album_edition=None
        ),
        service,
    )
    assert updated.recording_selection == RecordingSelection.CANONICAL
    assert updated.album_edition is None

    command.downgrade(config, previous_revision)
    with engine.connect() as connection:
        count = connection.scalar(text("SELECT COUNT(*) FROM subscriptions"))
        assert count == 2
