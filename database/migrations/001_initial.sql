CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS mart;
CREATE TABLE IF NOT EXISTS core.countries (
 country_code text PRIMARY KEY CHECK (country_code ~ '^[A-Z]{3}$'),
 country_name text NOT NULL, capital text, population bigint CHECK (population >= 0)
);
CREATE TABLE IF NOT EXISTS core.currencies (
 currency_code text PRIMARY KEY CHECK (currency_code ~ '^[A-Z]{3}$'),
 currency_name text, currency_symbol text
);
CREATE TABLE IF NOT EXISTS core.country_currencies (
 country_code text NOT NULL, currency_code text NOT NULL,
 PRIMARY KEY (country_code, currency_code)
);
CREATE TABLE IF NOT EXISTS core.exchange_rates (
 rate_date date NOT NULL, base_currency text NOT NULL CHECK (base_currency = 'USD'),
 quote_currency text NOT NULL, rate numeric NOT NULL CHECK (rate > 0 AND rate < 'Infinity'::numeric),
 PRIMARY KEY (rate_date, base_currency, quote_currency)
);
CREATE TABLE IF NOT EXISTS core.publication (
 singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
 captured_at timestamptz NOT NULL, published_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS rates_pair_date ON core.exchange_rates
 (quote_currency, base_currency, rate_date DESC);
CREATE OR REPLACE VIEW mart.country_currencies AS
 SELECT c.country_code, m.currency_code FROM core.countries c
 LEFT JOIN core.country_currencies m USING (country_code);
CREATE OR REPLACE VIEW mart.freshness AS
 SELECT max(rate_date) AS latest_rate_date,
 (SELECT published_at FROM core.publication WHERE singleton) AS published_at
 FROM core.exchange_rates;
CREATE OR REPLACE VIEW mart.country_exchange_rates AS
 SELECT s.rate_date, sc.country_code AS source_country_code,
 dc.country_code AS destination_country_code,
 s.quote_currency AS source_currency, d.quote_currency AS destination_currency,
 d.rate / s.rate AS exchange_rate
 FROM core.exchange_rates s JOIN core.exchange_rates d
 ON s.rate_date = d.rate_date AND s.base_currency = d.base_currency
 JOIN core.country_currencies sc ON sc.currency_code = s.quote_currency
 JOIN core.country_currencies dc ON dc.currency_code = d.quote_currency
 JOIN core.countries a ON a.country_code = sc.country_code
 JOIN core.countries b ON b.country_code = dc.country_code;
