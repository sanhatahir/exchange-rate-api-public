"""Real PostgreSQL tests. Set POSTGRES_TEST_DSN to a disposable *_test database."""
import os
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest

psycopg = pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")
pytest.importorskip("psycopg_pool")
pytest.importorskip("google.cloud.storage")
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict
from psycopg_pool import ConnectionPool

from exchange_rates.api.app import app
from exchange_rates.ingestion.load import publish
from exchange_rates.database.migrate import migrate
from exchange_rates.database import migrate as migrations
from exchange_rates.ingestion.transform import prepare

DSN = os.getenv("POSTGRES_TEST_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="POSTGRES_TEST_DSN is not configured")


@pytest.fixture(scope="module")
def database():
    settings = conninfo_to_dict(DSN)
    if not settings.get("dbname", "").endswith("_test"):
        pytest.fail("Database integration tests require a disposable database ending in _test")
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute("""DO $$ BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='exchange_api') THEN
              CREATE USER exchange_api PASSWORD 'test-api';
            END IF;
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='exchange_ingestion') THEN
              CREATE USER exchange_ingestion PASSWORD 'test-ingestion';
            END IF;
            END $$""")
        migrate(conn)
        conn.execute((Path(__file__).resolve().parents[2] / "database/permissions.sql").read_text())
        yield conn


@pytest.fixture
def loaded(database, snapshot):
    database.execute("TRUNCATE core.country_currencies, core.currencies, core.countries, core.exchange_rates, core.publication")
    publish(database, prepare(snapshot))
    return database


def test_migration_is_idempotent(database):
    migrate(database)
    migrate(database)
    assert database.execute("SELECT count(*) FROM operations.migrations").fetchone()[0] == 1


def test_upsert_correction_and_snapshot_replacement(loaded, snapshot):
    count = loaded.execute("SELECT count(*) FROM core.exchange_rates").fetchone()[0]
    snapshot["rates"][0]["rate"] = "3.7"
    snapshot["countries"] = snapshot["countries"][:3]
    publish(loaded, prepare(snapshot))
    publish(loaded, prepare(snapshot))
    assert loaded.execute("SELECT count(*) FROM core.exchange_rates").fetchone()[0] == count
    assert loaded.execute("SELECT rate FROM core.exchange_rates WHERE quote_currency='PEN' AND rate_date='2026-01-02'").fetchone()[0] == Decimal("3.7")
    assert loaded.execute("SELECT count(*) FROM core.country_currencies WHERE country_code='ZZZ'").fetchone()[0] == 0


def test_failed_publish_rolls_back_reference_and_rates(loaded, snapshot):
    prepared = prepare(snapshot)
    prepared.countries[0] = (prepared.countries[0][0], "changed", None, None)
    # Force a database constraint failure after reference-table writes have happened.
    prepared.rates.append((date(2026, 1, 2), "USD", "BAD", Decimal(-1)))
    with pytest.raises(psycopg.errors.CheckViolation):
        publish(loaded, prepared)
    assert loaded.execute("SELECT count(*) FROM core.countries WHERE country_name='changed'").fetchone()[0] == 0
    assert loaded.execute("SELECT count(*) FROM core.exchange_rates WHERE quote_currency='BAD'").fetchone()[0] == 0


def test_stale_replay_cannot_overwrite_newer_data(loaded, snapshot):
    prepared = prepare(snapshot)
    with pytest.raises(ValueError, match="predates"):
        publish(loaded, replace(prepared, captured_at=datetime(2026, 1, 1, tzinfo=timezone.utc)))


def test_reader_writer_privileges(loaded):
    with psycopg.connect(DSN, user="exchange_api", password="test-api", autocommit=True) as conn:
        assert conn.execute("SELECT count(*) FROM mart.country_currencies").fetchone()[0] > 0
        for query in ("SELECT * FROM core.countries", "DELETE FROM core.countries"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(query)
        assert not conn.execute("SELECT has_table_privilege(current_user, 'mart.country_currencies', 'DELETE')").fetchone()[0]
        assert conn.execute("SELECT rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname=current_user").fetchone() == (False, False)
    with psycopg.connect(DSN, user="exchange_ingestion", password="test-ingestion", autocommit=True) as conn:
        assert conn.execute("SELECT count(*) FROM core.countries").fetchone()[0] > 0
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("CREATE TABLE core.forbidden (id integer)")


def test_publish_as_ingestion_user(loaded, snapshot):
    snapshot["rates"][0]["rate"] = "3.8"
    with psycopg.connect(DSN, user="exchange_ingestion", password="test-ingestion") as writer:
        publish(writer, prepare(snapshot))
    assert loaded.execute("SELECT rate FROM core.exchange_rates WHERE quote_currency='PEN' AND rate_date='2026-01-02'").fetchone()[0] == Decimal("3.8")


def test_api_real_sql_common_date_and_usd(loaded, monkeypatch):
    @asynccontextmanager
    async def postgres_lifespan(app):
        with ConnectionPool(DSN, kwargs={"user": "exchange_api", "password": "test-api"},
                            min_size=1, max_size=2, open=True) as pool:
            pool.wait(timeout=10)
            app.state.pool = pool
            yield
    monkeypatch.setattr(app.router, "lifespan_context", postgres_lifespan)
    with TestClient(app) as client:
        response = client.get("/v1/exchange-rate", params={"source_country": "PER", "target_country": "AUS",
                                                        "requested_date": "2026-01-05"})
        assert response.status_code == 200
        assert response.json()["effective_date"] == "2026-01-02"
        assert Decimal(response.json()["rate"]) == Decimal("0.4")
        usd = client.get("/v1/exchange-rate", params={"source_country": "USA", "target_country": "PER"})
        assert usd.status_code == 200
        assert Decimal(usd.json()["rate"]) == Decimal("3.6")
        assert client.get("/readyz").status_code == 200


def test_read_snapshot_stays_consistent_during_publication(loaded, snapshot):
    with psycopg.connect(DSN) as reader:
        reader.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        before = reader.execute("SELECT country_name FROM core.countries WHERE country_code='USA'").fetchone()
        snapshot["countries"][0]["name"] = "Updated name"
        publish(loaded, prepare(snapshot))
        assert reader.execute("SELECT country_name FROM core.countries WHERE country_code='USA'").fetchone() == before
    assert loaded.execute("SELECT country_name FROM core.countries WHERE country_code='USA'").fetchone()[0] == "Updated name"


def test_future_migration_and_checksum_guard(database, tmp_path, monkeypatch):
    sql_root = tmp_path / "database"
    folder = sql_root / "migrations"
    folder.mkdir(parents=True)
    initial = (migrations.ROOT / "migrations/001_initial.sql").read_text(encoding="utf-8")
    (folder / "001_initial.sql").write_text(initial, encoding="utf-8")
    (folder / "002_probe.sql").write_text("CREATE TABLE core.migration_probe (id integer)", encoding="utf-8")
    monkeypatch.setattr(migrations, "ROOT", sql_root)
    with database.transaction(force_rollback=True):
        migrate(database)
        assert database.execute("SELECT count(*) FROM operations.migrations").fetchone()[0] == 2
        migrate(database)
        (folder / "001_initial.sql").write_text(initial + "\n-- modified", encoding="utf-8")
        with pytest.raises(ValueError, match="Applied migration changed"):
            migrate(database)
