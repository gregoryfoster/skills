"""The app on its own connection pool: what the `client` fixture replaces.

`client` overrides `get_db_session` with a savepoint session, so no other test
runs the real dependency, `/ready`, or the lifespan's production guard.
"""

import logging
from contextlib import asynccontextmanager

import pytest
from sqlalchemy import text

from src.api.deps import get_db_session
from src.api.main import app
from src.core import database, db_safety


@pytest.fixture
async def own_pool():
    """The app's engine, built for this test and closed after it."""
    database.reset_engine()
    yield
    await database.get_engine().dispose()
    database.reset_engine()


@pytest.fixture
def _root_logging():
    """The lifespan calls configure_logging(), which rebinds the root logger."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


def _database(monkeypatch, url: str) -> None:
    for module in (database, db_safety):
        monkeypatch.setattr(module, "get_database_url", lambda: url)


async def test_the_session_dependency_reaches_the_database(own_pool):
    async with asynccontextmanager(get_db_session)() as session:
        assert await session.scalar(text("SELECT 1")) == 1


async def test_ready_when_the_database_answers(client, own_pool):
    response = await client.get("/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "db": True}


async def test_not_ready_when_the_database_refuses(client, own_pool, monkeypatch):
    """Port 1: nothing listens, and the driver raises OSError, not SQLAlchemyError."""
    _database(monkeypatch, "postgresql+asyncpg://app@127.0.0.1:1/app_test")
    response = await client.get("/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready", "db": False}


async def test_the_app_starts_on_a_test_database(monkeypatch, _root_logging):
    _database(monkeypatch, "postgresql+asyncpg://app@127.0.0.1:1/app_test")
    async with app.router.lifespan_context(app):
        pass


async def test_the_app_refuses_a_production_database(monkeypatch, _root_logging):
    monkeypatch.delenv(db_safety._ALLOW_ENV, raising=False)
    _database(monkeypatch, "postgresql+asyncpg://app@127.0.0.1:1/app")
    with pytest.raises(db_safety.ProductionDatabaseRefused):
        async with app.router.lifespan_context(app):
            pass
