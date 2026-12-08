import argparse
from unittest.mock import Mock

import pytest
import requests

pytest.importorskip("psycopg")
pytest.importorskip("google.cloud.storage")

from exchange_rates.ingestion import cli as ingest, sources
from exchange_rates.ingestion.snapshots import save_snapshot


def test_replay_does_not_fetch_sources(snapshot, tmp_path, monkeypatch):
    uri = str(tmp_path / "snapshot.json")
    save_snapshot(snapshot, uri)
    fetch = Mock(side_effect=AssertionError("Replay must not use upstream APIs"))
    monkeypatch.setattr(ingest, "fetch_sources", fetch)
    monkeypatch.setattr(ingest, "connection_kwargs", lambda: {})
    connect = Mock()
    monkeypatch.setattr(ingest.psycopg, "connect", connect)
    connect.return_value.__enter__ = Mock(return_value="connection")
    connect.return_value.__exit__ = Mock(return_value=False)
    publish = Mock()
    monkeypatch.setattr(ingest, "publish", publish)
    ingest.run(argparse.Namespace(command="replay", snapshot=uri))
    fetch.assert_not_called()
    assert publish.call_args.args[0] == "connection"


def test_snapshot_failure_prevents_database_write(snapshot, monkeypatch):
    monkeypatch.setenv("RAW_BUCKET", "test-bucket")
    monkeypatch.setattr(ingest, "fetch_sources", lambda *_: (snapshot["countries"], snapshot["rates"]))
    monkeypatch.setattr(ingest, "save_snapshot", Mock(side_effect=OSError("storage unavailable")))
    connect = Mock(side_effect=AssertionError("Must not connect before snapshot saved"))
    monkeypatch.setattr(ingest.psycopg, "connect", connect)
    with pytest.raises(OSError):
        ingest.run(argparse.Namespace(command="daily", snapshot=None, start=None, end=None))
    connect.assert_not_called()


def test_retry_after_and_jitter(monkeypatch):
    response = Mock(status_code=429, headers={"Retry-After": "5"})
    success = Mock(status_code=200)
    success.json.return_value = ["ok"]
    get = Mock(side_effect=[response, success])
    monkeypatch.setattr(sources.requests, "get", get)
    monkeypatch.setattr(sources.random, "uniform", lambda *_: 0.5)
    sleep = Mock()
    monkeypatch.setattr(sources.time, "sleep", sleep)
    assert sources.fetch("https://example.test", {}) == ["ok"]
    sleep.assert_called_once_with(5)
    response.close.assert_called_once()


def test_connection_retries_exhausted(monkeypatch):
    get = Mock(side_effect=requests.Timeout())
    monkeypatch.setattr(sources.requests, "get", get)
    monkeypatch.setattr(sources.time, "sleep", Mock())
    with pytest.raises(requests.Timeout):
        sources.fetch("https://example.test", {})
    assert get.call_count == 4


def test_long_retry_after_fails_without_retrying_early(monkeypatch):
    response = Mock(status_code=429, headers={"Retry-After": "3600"})
    get = Mock(return_value=response)
    monkeypatch.setattr(sources.requests, "get", get)
    with pytest.raises(RuntimeError, match="retry budget"):
        sources.fetch("https://example.test", {})
    assert get.call_count == 1
