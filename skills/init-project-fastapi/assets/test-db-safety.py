"""The guard that keeps a dev or test process off the production database.

`assert_database_safety()` is the one thing between a mistyped DATABASE_URL and
production, so each way it can pass or refuse is pinned here. No database.
"""

import pytest

from src.core import db_safety
from src.core.db_safety import ProductionDatabaseRefused, assert_database_safety


@pytest.fixture(autouse=True)
def _no_opt_in(monkeypatch):
    monkeypatch.delenv(db_safety._ALLOW_ENV, raising=False)


def _database(monkeypatch, tail: str) -> None:
    url = f"postgresql+asyncpg://app:hunter2@db.example/{tail}"
    monkeypatch.setattr(db_safety, "get_database_url", lambda: url)


@pytest.mark.parametrize(
    "tail",
    [
        "app",
        "app_test_old",
        "test",
        "",
        # The name is what counts, never a parameter after it.
        "app?application_name=app_test",
        "app?sslrootcert=/etc/ssl/ca_test",
    ],
)
def test_a_name_that_may_be_production_is_refused(monkeypatch, tail):
    _database(monkeypatch, tail)
    with pytest.raises(ProductionDatabaseRefused) as refused:
        assert_database_safety()
    assert db_safety._ALLOW_ENV in str(refused.value)
    assert "hunter2" not in str(refused.value)


@pytest.mark.parametrize("tail", ["app_dev", "app_test", "app_dev?host=/run/pg"])
def test_a_dev_or_test_name_passes(monkeypatch, tail):
    _database(monkeypatch, tail)
    assert_database_safety()


@pytest.mark.parametrize(("value", "refused"), [("1", False), ("0", True), ("", True)])
def test_production_takes_the_exact_opt_in(monkeypatch, value, refused):
    _database(monkeypatch, "app")
    monkeypatch.setenv(db_safety._ALLOW_ENV, value)
    if refused:
        with pytest.raises(ProductionDatabaseRefused):
            assert_database_safety()
    else:
        assert_database_safety()


def test_no_database_url_is_nothing_to_guard(monkeypatch):
    def unset() -> str:
        raise RuntimeError("DATABASE_URL is not set")

    monkeypatch.setattr(db_safety, "get_database_url", unset)
    assert_database_safety()
