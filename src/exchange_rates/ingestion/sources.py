"""Upstream fetching with bounded retries, jitter, timeouts, and Retry-After."""
import logging
import random
import time

import requests

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

COUNTRIES_URL = "https://countries.dev/countries"
COUNTRIES_FIELDS = ["name", "alpha2Code", "alpha3Code", "capital", "population", "currencies"]
exchange_rate_url = "https://api.frankfurter.dev/v2/rates"
RETRYABLE_STATUSES = {408, 429, 500, 502, 503, 504}


def _retry_after_seconds(value):
    """Parse Retry-After delta-seconds or an HTTP date; ignore malformed values."""
    if value is None:
        return None
    value = value.strip()
    if value.isascii() and value.isdigit():
        return int(value)
    try:
        retry_at = parsedate_to_datetime(value)
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=timezone.utc)
        return max(0, (retry_at - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return None




logger = logging.getLogger(__name__)


def fetch(url, params):
    for attempt in range(4):
        retry_after = None
        try:
            response = requests.get(url, params=params, timeout=(10, 60))
        except (requests.ConnectionError, requests.Timeout):
            if attempt == 3:
                raise
        else:
            try:
                if response.status_code not in RETRYABLE_STATUSES or attempt == 3:
                    response.raise_for_status()
                    return response.json()
                retry_after = _retry_after_seconds(response.headers.get("Retry-After"))
                if retry_after and retry_after > 60:
                    # Don't retry earlier than requested, or block a job indefinitely.
                    raise RuntimeError("Upstream requested a retry beyond this job's retry budget")
            finally:
                response.close()
        # Retry jitter only, never credentials or security tokens.
        delay = max(2**attempt + random.uniform(0, 1), retry_after or 0)  # nosec B311
        logger.warning("source_retry attempt=%s delay_seconds=%.2f", attempt + 1, delay)
        time.sleep(delay)


def fetch_sources(start, end):
    countries = fetch(COUNTRIES_URL, {"fields": ",".join(COUNTRIES_FIELDS)})
    rates = fetch(exchange_rate_url, {"base": "USD", "from": start.isoformat(), "to": end.isoformat()})
    return countries, rates
