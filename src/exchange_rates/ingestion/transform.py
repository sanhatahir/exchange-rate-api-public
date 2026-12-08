"""Validate complete snapshots before publishing any changes to PostgreSQL."""
import re
import logging
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation

CODE = re.compile(r"[A-Z]{3}\Z")
logger = logging.getLogger(__name__)


def code(value):
    if not isinstance(value, str) or not CODE.fullmatch(value.strip().upper()):
        raise ValueError("Expected a three-letter ISO code")
    return value.strip().upper()


def text(value):
    return (value.strip() or None) if isinstance(value, str) else None


def reference_currency_code(value):
    # countries.dev includes source footnotes such as IMP[G], JEP[G], TVD[G].
    # Remove the annotation, not the currency itself; don't alias it to GBP/AUD.
    if isinstance(value, str):
        match = re.fullmatch(r"([A-Za-z]{3})\[[A-Z]\]", value.strip())
        if match:
            value = match[1]
    return code(value)


@dataclass
class Prepared:
    countries: list
    currencies: list
    mappings: list
    rates: list
    captured_at: datetime


def prepare(snapshot):
    if not isinstance(snapshot, dict) or snapshot.get("version") != 1:
        raise ValueError("Unsupported snapshot format")
    captured_at = datetime.fromisoformat(snapshot["captured_at"])
    if captured_at.tzinfo is None:
        raise ValueError("Snapshot timestamp must include a timezone")
    today = datetime.now(timezone.utc).date()
    if captured_at.date() > today:
        raise ValueError("Snapshot timestamp cannot be in the future")
    raw_countries, raw_rates = snapshot["countries"], snapshot["rates"]
    if not isinstance(raw_countries, list) or not raw_countries:
        raise ValueError("Expected nonempty countries")
    if not isinstance(raw_rates, list) or not raw_rates:
        raise ValueError("Expected nonempty rates; publication was not changed")
    countries, currencies, mappings, rates = {}, {}, set(), {}
    for record in raw_countries:
        country = code(record["alpha3Code"])
        name = text(record["name"])
        if not name:
            raise ValueError("Country name is required")
        population = record.get("population")
        if population is not None and (type(population) is not int or not 0 <= population <= 2**63 - 1):
            raise ValueError("Population must be a nonnegative BIGINT or null")
        capital = record.get("capital")
        if isinstance(capital, list):
            capital = "; ".join(part for value in capital if (part := text(value)))
        attributes = (country, name, text(capital), population)
        if country in countries and countries[country] != attributes:
            raise ValueError("Conflicting duplicate country")
        countries[country] = attributes
        for currency in record.get("currencies", []):
            # Some source countries have no official currency. Ignore empty entries.
            if currency.get("code") in (None, ""):
                continue
            currency_code = reference_currency_code(currency["code"])
            mappings.add((country, currency_code))
            names, symbols = currencies.setdefault(currency_code, (set(), set()))
            if value := text(currency.get("name")):
                names.add(value)
            if value := text(currency.get("symbol")):
                symbols.add(value)
    excluded = 0
    for record in raw_rates:
        day = date.fromisoformat(record["date"])
        if record["date"] != day.isoformat() or day > today:
            raise ValueError("Expected a publication date on or before today")
        base = code(record["base"])
        raw_quote = record["quote"]
        # Frankfurter also publishes longer asset symbols, outside this API's
        # three-letter contract. Keep them in raw snapshots, not the core model.
        if isinstance(raw_quote, str) and re.fullmatch(r"[A-Z]{4,10}", raw_quote.strip().upper()):
            excluded += 1
            continue
        quote = code(raw_quote)
        try:
            rate = Decimal(str(record["rate"]))
        except InvalidOperation as exc:
            raise ValueError("Invalid exchange rate") from exc
        if base != "USD" or not rate.is_finite() or rate <= 0:
            raise ValueError("Expected finite positive USD-based rates")
        if quote == "USD" and rate != 1:
            raise ValueError("USD identity rate must equal one")
        key = (day, base, quote)
        if key in rates and rates[key] != rate:
            raise ValueError("Conflicting duplicate rate")
        rates[key] = rate
    if not rates:
        raise ValueError("No supported three-letter exchange rates")
    if excluded:
        logger.warning("excluded_non_three_letter_quotes count=%s", excluded)
    # Frankfurter doesn't necessarily return its own base currency.
    for day in {key[0] for key in rates}:
        rates[(day, "USD", "USD")] = Decimal(1)
    return Prepared(
        sorted(countries.values()),
        [(key, min(names, default=None), min(symbols, default=None))
         for key, (names, symbols) in sorted(currencies.items())],
        sorted(mappings), [(*key, value) for key, value in sorted(rates.items())], captured_at,
    )
