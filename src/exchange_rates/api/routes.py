"""Input validation and reporting endpoints."""
import re
from datetime import date, datetime, timezone
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BeforeValidator

router = APIRouter()

def uppercase_code(value: str) -> str:
    return value.upper() if value.isascii() else value


Code = Annotated[str, Query(pattern=r"^[A-Za-z]{3}$"), BeforeValidator(uppercase_code)]


def iso_date(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("Expected YYYY-MM-DD")
    return date.fromisoformat(value)


RequestedDate = Annotated[date, BeforeValidator(iso_date)]


@router.get("/health")
@router.get("/healthz", include_in_schema=False)
def health():
    """Check whether the API process can respond to HTTP requests.

    Returns HTTP 200 without querying PostgreSQL.
    """
    return {"status": "ok"}


@router.get("/readyz")
def ready(request: Request):
    """Check whether PostgreSQL is reachable and exchange rates have been loaded.

    HTTP 200 includes the latest loaded rate date and the last successful
    publication timestamp. HTTP 503 means rates are missing or the database
    check failed. Check the returned dates to judge data freshness.
    """
    with request.app.state.pool.connection() as conn:
        latest, published = conn.execute("SELECT latest_rate_date, published_at FROM mart.freshness").fetchone()
    if latest is None:
        raise HTTPException(503, detail="data_not_loaded")
    return {"status": "ok", "latest_rate_date": latest, "published_at": published}


def resolve_currency(conn, country, selected):
    rows = conn.execute("SELECT currency_code FROM mart.country_currencies WHERE country_code = %s",
                        (country,)).fetchall()
    if not rows:
        raise HTTPException(404, detail="unknown_country")
    currencies = sorted(row[0] for row in rows if row[0])
    if selected is not None:
        if selected not in currencies:
            raise HTTPException(422, detail="currency_not_associated_with_country")
        return selected
    if len(currencies) > 1:
        raise HTTPException(422, detail={"error": "currency_selection_required", "currencies": currencies})
    if not currencies:
        raise HTTPException(404, detail="rate_unavailable")
    return currencies[0]


@router.get("/v1/exchange-rate")
def exchange_rate(request: Request, source_country: Code, target_country: Code,
                  requested_date: RequestedDate | None = None,
                  source_currency: Code | None = None, target_currency: Code | None = None):
    today = datetime.now(timezone.utc).date()
    if requested_date and requested_date > today:
        raise HTTPException(422, detail="future_date")
    with request.app.state.pool.connection() as conn:
        # Keep currency resolution and rate lookup on the same published snapshot.
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        source = resolve_currency(conn, source_country, source_currency)
        target = resolve_currency(conn, target_country, target_currency)
        row = conn.execute("""
            SELECT rate_date, exchange_rate FROM mart.country_exchange_rates
            WHERE source_country_code = %s AND destination_country_code = %s
              AND source_currency = %s AND destination_currency = %s AND rate_date <= %s
            ORDER BY rate_date DESC LIMIT 1
        """, (source_country, target_country, source, target, requested_date or today)).fetchone()
        # An identity conversion needs no published market rate.
        if source == target:
            rate, effective = "1", row[0] if row else None
        elif row:
            effective, rate = row[0], str(row[1])
        else:
            raise HTTPException(404, detail="rate_unavailable")
    return dict(source_country=source_country, target_country=target_country,
                source_currency=source, target_currency=target, rate=rate,
                requested_date=requested_date, effective_date=effective)
