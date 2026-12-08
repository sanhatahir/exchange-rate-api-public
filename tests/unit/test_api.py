from contextlib import asynccontextmanager, contextmanager
from datetime import date
from decimal import Decimal

import pytest

psycopg = pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")
pytest.importorskip("psycopg_pool")

from fastapi.testclient import TestClient
from psycopg_pool import PoolTimeout, TooManyRequests

from exchange_rates.api.app import app


class Connection:
    countries = {"USA": ["USD"], "PER": ["PEN"], "AUS": ["AUD"], "ZZZ": ["AAA", "BBB"]}

    def execute(self, query, params=()):
        self.params = params
        if "mart.country_currencies" in query:
            self.rows = [(c,) for c in self.countries.get(params[0], [])]
        elif "mart.country_exchange_rates" in query:
            self.rows = [(date(2026, 1, 2), Decimal("0.4"))] if params[2:4] == ("PEN", "AUD") else []
        elif "mart.freshness" in query:
            self.rows = [(date(2026, 1, 2), None)]
        else:
            self.rows = []
        return self

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class Pool:
    failure = None

    @contextmanager
    def connection(self):
        if self.failure:
            raise self.failure
        yield Connection()


@pytest.fixture
def client(monkeypatch):
    @asynccontextmanager
    async def local_lifespan(app):
        app.state.pool = Pool()
        yield
    monkeypatch.setattr(app.router, "lifespan_context", local_lifespan)
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def test_response_and_request_id(client):
    result = client.get("/v1/exchange-rate", params={"source_country": "PER", "target_country": "AUS",
                                                   "requested_date": "2026-01-04"})
    assert result.status_code == 200
    assert result.json()["rate"] == "0.4"
    assert result.json()["requested_date"] == "2026-01-04"
    assert result.json()["effective_date"] == "2026-01-02"
    assert result.headers["x-request-id"]


def test_normalizes_country_and_currency_codes(client):
    response = client.get("/v1/exchange-rate", params={"source_country": "usa", "target_country": "UsA",
                                                    "source_currency": "usd", "target_currency": "uSd"})
    assert response.status_code == 200
    assert response.json()["source_country"] == response.json()["target_country"] == "USA"
    assert response.json()["source_currency"] == response.json()["target_currency"] == "USD"


@pytest.mark.parametrize("params,detail", [
    ({"source_country": "BAD", "target_country": "AUS"}, "unknown_country"),
    ({"source_country": "ZZZ", "target_country": "AUS", "source_currency": "AAA"}, "rate_unavailable"),
])
def test_not_found(client, params, detail):
    response = client.get("/v1/exchange-rate", params=params)
    assert response.status_code == 404
    assert response.json()["detail"] == detail


@pytest.mark.parametrize("params", [
    {"source_country": "US"}, {"source_country": "USA' OR 1=1"}, {"source_country": "uſa"},
    {"requested_date": "2999-01-01"}, {"requested_date": "not-a-date"},
    {"requested_date": "2026-01-02T00:00:00Z"}, {"requested_date": "1767312000"},
    {"source_country": "ZZZ"}, {"source_currency": "AUD"}, {"target_currency": "A"},
])
def test_validation(client, params):
    response = client.get("/v1/exchange-rate", params={"source_country": "USA", "target_country": "AUS", **params})
    assert response.status_code == 422


def test_identity_without_market_rate(client):
    response = client.get("/v1/exchange-rate", params={"source_country": "ZZZ", "target_country": "ZZZ",
                                                    "source_currency": "AAA", "target_currency": "AAA"})
    assert response.status_code == 200
    assert response.json()["rate"] == "1"
    assert response.json()["effective_date"] is None


@pytest.mark.parametrize("failure,status,error", [
    (psycopg.OperationalError("private database details"), 503, "database_unavailable"),
    (PoolTimeout("private details"), 503, "database_unavailable"),
    (TooManyRequests("private details"), 503, "database_unavailable"),
    (RuntimeError("private details"), 500, "internal_error"),
])
def test_safe_errors_with_request_id(client, failure, status, error):
    app.state.pool.failure = failure
    response = client.get("/v1/exchange-rate", params={"source_country": "USA", "target_country": "AUS"})
    assert response.status_code == status
    assert response.json()["error"] == error
    assert response.json()["request_id"] == response.headers["x-request-id"]
    assert "private" not in response.text


def test_health_endpoints(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert client.get("/healthz").status_code == 200
    paths = client.get("/openapi.json").json()["paths"]
    assert "/health" in paths
    assert "/healthz" not in paths
    assert client.get("/readyz").json()["latest_rate_date"] == "2026-01-02"
