# API contract

Use this page to ask for an exchange rate between two countries and understand
the answer. Anyone can try it without signing in.

All current API endpoints are intentionally public over HTTPS and require no
Google sign-in or identity token. This includes the exchange-rate lookup,
`/health` and its `/healthz` alias, `/readyz`, Swagger UI at `/docs`, ReDoc at
`/redoc`, and the OpenAPI schema at `/openapi.json`.

The API uses its own read-only PostgreSQL login for reporting. Database access,
secrets, ingestion, and deployment each require their own authorized identity.

`GET /v1/exchange-rate`

| Query parameter | Meaning |
| --- | --- |
| `source_country`, `target_country` | Required ISO alpha-3 country codes, e.g. `per`, `AUS`. The API normalizes them to uppercase. |
| `requested_date` | Optional `YYYY-MM-DD`, no future dates (UTC) |
| `source_currency`, `target_currency` | Optional ISO alpha-3 currency codes. The API normalizes them to uppercase. |

Countries with multiple currencies require an explicit selection, even if only
one of those currencies currently has published rates. A selected currency must
belong to its country. Unknown countries return 404; unavailable rates return
404; malformed inputs and ambiguous/invalid selections return 422.

The API queries the reporting view for the latest **common publication date** on
or before `requested_date` (today in UTC if omitted). It never combines rates from
different dates. A response looks like:

```json
{
  "source_country": "PER",
  "target_country": "AUS",
  "source_currency": "PEN",
  "target_currency": "AUD",
  "rate": "0.4",
  "requested_date": "2026-01-04",
  "effective_date": "2026-01-02"
}
```

Rates are decimal **strings**, preserving PostgreSQL numeric precision. The rate
means units of target currency per one source unit. Identity conversions return
`"1"`; if no published rate exists for that currency, `effective_date` is null.
Omitting the requested date returns `requested_date: null`.

All application responses include `X-Request-ID`. Database failures and pool
exhaustion return 503, unexpected failures return 500, with an error code and
request ID. Cloud Run's own rejected requests happen before FastAPI and won't
have an application request ID.

## Health and readiness

| Endpoint | What it checks | Response |
| --- | --- | --- |
| `GET /health` | The API process can respond to HTTP requests without querying PostgreSQL. | HTTP 200 with `{"status":"ok"}`. |
| `GET /readyz` | PostgreSQL is reachable and exchange rates have been loaded. | HTTP 200 with `status`, the newest loaded `latest_rate_date`, and the last successful `published_at` timestamp. HTTP 503 if rates are missing or the database check fails. |

Use the returned dates to judge data freshness. Readiness does not require a
publication for the current calendar day.
The API uses at most five pooled connections per instance, with a five-second SQL
timeout and a three-second pool wait.
