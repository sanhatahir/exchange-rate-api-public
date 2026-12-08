# Country Exchange Rates

**Author**: Sanha Tahir

A PostgreSQL ingestion pipeline and FastAPI service for looking up exchange rates between countries.

## TL;DR Quick Start: 

1. From the repository root, start the API and PostgreSQL with Docker Compose.

   ```powershell
   docker compose up --build -d
   ```

2. Load exchange-rate data using the snapshot and replay steps in the
   [local development guide](docs/local-development.md).
3. Open [Swagger Docs](http://127.0.0.1:8080/docs), expand
   `GET /v1/exchange-rate`, and select **Try it out**. Enter `PER` for
   `source_country` and `AUS` for `target_country`, then select **Execute**.

The response includes the currency pair, the rate in target currency per unit of
source currency, and the effective publication date. Leave `requested_date` blank
to use the latest available common publication date. See the
[API contract](docs/api.md) for currency selection, response fields, and errors.


## List of contents: 

- [TL;DR Quick Start](#tldr-quick-start)
- [1. Overall architecture](#1-overall-architecture)
  - [1.1: Ingestion pipeline](#11-ingestion-pipeline)
  - [Pipeline at a glance](#pipeline-at-a-glance)
    - [1.1.a: Sources](#11a-sources)
    - [1.1.b: Ingestion strategy](#11b-ingestion-strategy)
    - [1.1.c: Transformation](#11c-transformation)
  - [Data Modeling: Entity relationship diagram (ERD)](#data-modeling-entity-relationship-diagram-erd)
  - [1.2: API Service](#12-api-service)
    - [1.2.1. Health and readiness](#121-health-and-readiness)
  - [1.3: Infra and delivery](#13-infra-and-delivery)
- [2. Repo structure](#2-repo-structure)
  - [Python requirements](#python-requirements)
- [3. Design decisions and trade-offs](#3-design-decisions-and-trade-offs)
  - [3.1: Ingestion and data modeling](#31-ingestion-and-data-modeling)
  - [3.2: Infra](#32-infra)
  - [3.3 API Set up](#33-api-set-up)
- [4. Cost Analysis](#4-cost-analysis)
  - [4.1 Cost by service](#41-cost-by-service)
- [5. Examples for you to try](#5-examples-for-you-to-try)
  - [5.1 Basic examples](#51-basic-examples)
  - [5.2 Countries with more than one currency](#52-countries-with-more-than-one-currency)
  - [5.3 Timezone differences](#53-timezone-differences)

## 1. Overall architecture 

The project runs a Python 3.13 ingestion pipeline and a FastAPI service, on Google Cloud. Both use the same Docker image; ingestion runs as Cloud Run job and the API as a Cloud Run service. Both connect to CloudSQL for PostgreSQL though separate service accounts and DB users.

The project is divided into two sections in a sense:
   1. Ingestion pipeline, from source to marts (Cloud Scheduler, Cloud Run, Cloud Build, Cloud SQL)
   2. FastAPI service (Cloud SQL) 

### 1.1: Ingestion pipeline: 


### Pipeline at a glance

```mermaid
flowchart LR
    A[Countries API] --> C[Raw JSON]
    B[Frankfurter API] --> C
    C --> D[Python transformations]
    D --> E[(Core tables)]
    E --> F[Country exchange-rate view]
```

#### 1.1.a: Sources:


| Source | Implemented endpoint | Requested/consumed fields |
| --- | --- | --- |
| countries.dev | `https://countries.dev/countries` | Requests `name,alpha2Code,alpha3Code,capital,population,currencies`; models Alpha-3 code, name, capital, population, and `currencies[].code/name/symbol`; Alpha-2 remains in raw JSON |
| Frankfurter | `https://api.frankfurter.dev/v2/rates` | Requests `base=USD` with `date` or `from`/`to`; consumes `date`, `base`, `quote`, `rate` |


#### 1.1.b: Ingestion strategy:
**Cloud Scheduler** triggers the ingestion job twice a day, fetching country-to-currency mappings and the exchange rates, storing it in Google Cloud Storage as JSON. The ingestion job validates both datasets and publishes them to PostgreSQL in a single transaction.

Additional notes: 
1. Both ingestions have their own scripts that utilize a set of shared utilities. 
2. Both ingestions are atomic in order to preserve previous data in case of a failed run. 
3. [Shared utilities](scripts/ingestion/utils.py) use `requests.get`, raise unsuccessful HTTP responses, and parse the JSON response. 
4. Countries use a 30-second timeout and rates use 60 seconds. Network, HTTP, parsing, and write errors propagate to the caller.
5. Additionally, country ingestion checks for a nonempty list of objects; rate ingestion checks for a list and validates publication dates before saving.


#### 1.1.c: Transformation:


**Countries:** [transform_countries.py](scripts/transformations/transform_countries.py)
1. Trims names, uppercases trimmed codes, and flattens the nested currency list into distinct pairs.
2. A single run replaces countries, currencies, and the bridge table so re-running with the same import produces the same stored data.
3. A dictionary keeps the last usable attributes for a repeated country code; a set accumulates its currency
relationships across those records.
4. Shared
currency conflicts are resolved independently for each attribute by selecting the smallest nonempty string.



**Rates:** [transform_exchange_rates.py](scripts/transformations/transform_exchange_rates.py)
1. Reads all `rates_*.json` files in sorted filename order
2. Parses record dates and numeric
rates, normalizes codes, and deduplicates at the rate key. The last usable record wins within the ordered input.
3. Upserts records based on composite primary key (rate_date, base_currency, quote_currency) so same input doesn't produce duplicates and corrected rates are updated in their records.


**Reporting layer:**

[mart.country_exchange_rates](scripts/reporting/country_exchange_rates.sql) is defined
by `CREATE OR REPLACE VIEW` after ensuring the `mart` schema exists. It joins countries
to currency mappings, then USD-based observations. The source and destination sets
are joined on the same `rate_date`.

* Matching publication dates prevents mixing observations from different days.
* Inner
joins exclude combinations without both observations for that date.
* Multiple and
shared currencies are retained; same-country and same-currency combinations are also
included.
* The view reflects committed core-table updates automatically and stores no duplicated
country-pair rate rows. Its definition uses `NOT MATERIALIZED` for the shared query
following a locally observed materialized self-join stall in DuckDB 2.0.


### Data Modeling: Entity relationship diagram (ERD)

```mermaid
erDiagram
    COUNTRIES["core.countries — table"] {
        VARCHAR country_code PK
        VARCHAR country_name
        VARCHAR capital
        BIGINT population
    }
    CURRENCIES["core.currencies — table"] {
        VARCHAR currency_code PK
        VARCHAR currency_name
        VARCHAR currency_symbol
    }
    COUNTRY_CURRENCIES["core.country_currencies — table"] {
        VARCHAR country_code PK
        VARCHAR currency_code PK
    }
    EXCHANGE_RATES["core.exchange_rates — table"] {
        DATE rate_date PK
        VARCHAR base_currency PK
        VARCHAR quote_currency PK
        DOUBLE rate
    }
    COUNTRY_EXCHANGE_RATES["mart.country_exchange_rates — view"] {
        DATE rate_date
        VARCHAR source_country_code
        VARCHAR source_country_name
        VARCHAR source_currency
        VARCHAR destination_country_code
        VARCHAR destination_country_name
        VARCHAR destination_currency
        DOUBLE exchange_rate
    }
    COUNTRIES ||..o{ COUNTRY_CURRENCIES : "logical country_code join"
    CURRENCIES ||..o{ COUNTRY_CURRENCIES : "logical currency_code join"
    CURRENCIES |o..o{ EXCHANGE_RATES : "logical currency_code = quote_currency"
    EXCHANGE_RATES ||..o{ COUNTRY_EXCHANGE_RATES : "derived source rate"
    EXCHANGE_RATES ||..o{ COUNTRY_EXCHANGE_RATES : "derived destination rate"
```

**How to read the diagram?**
1. Solid entities labeled `core` are stored tables; `mart.country_exchange_rates` is a calculated SQL view, not a fifth physical table.
2. Dashed relationships represent **logical joins**, not database-enforced foreign keys.
3. The reporting view uses exchange rates twice—once for the source currency and once for the destination currency—on the same publication date.


### 1.2: API Service: 
FastAPI, served by Uvicorn, provides the exchange-rate endpoint and interactive Swagger docs, using a psycopg connection pool to query a PostgreSQL reporting view that combines the tables from the ingestion as needed. 

The API requires the following parameters: 
1. Source Country
2. Target Country 

Additional parameters include:
1. Source/target currency: If a country has more than one currency, one can specify the one they're looking to fetch data on.
2. Date: A particular date for which they're looking for information. If no data is available for the date, the API returns most recent available data before the given date (and providing both dates in the response.)

All these inputs are validated, before the call is made thus ensuring the country code and dates are formatted correctly! 


OVerall, the architecture looks like this: 

```mermaid
flowchart TD
    Scheduler["Cloud Scheduler · twice daily"]
    Job["Cloud Run Job · Python ingestion"]
    Sources["Countries and Frankfurter APIs"]
    GCS["GCS · raw JSON snapshots"]
    Transform["Transform saved JSON"]
    Tables["Cloud SQL PostgreSQL · core tables"]
    View["Nonmaterialized reporting view · cross-rate calculation"]
    API["Cloud Run · FastAPI"]
    Customer["Customer"]
    Monitor["Cloud Logging and Monitoring"]

    Scheduler -->|Trigger| Job
    Job -->|Fetch with timeouts and retries| Sources
    Sources -->|JSON responses| Job
    Job -->|Save| GCS
    GCS -->|Read or replay| Transform
    Transform -->|Upsert in one transaction| Tables

    Customer -->|Public HTTPS request| API
    API -->|Parameterized query · connection pool| View
    Tables -->|Underlying data| View
    View -->|Rate and effective date| API
    API -->|JSON response| Customer

    Job -.->|Run status and counts| Monitor
    API -.->|Latency and errors| Monitor
    Tables -.->|Data freshness| Monitor
```

##### 1.2.1. Health and readiness

- `GET /health` checks
  whether the API process can respond. It returns HTTP 200 with
  `{"status":"ok"}` without querying PostgreSQL.
- `GET /readyz` checks
  whether PostgreSQL is reachable and exchange rates have been loaded. HTTP 200
  includes `latest_rate_date` (the newest rate date in the database) and
  `published_at` (when ingestion last published to the database). HTTP 503 means
  the database check failed or rates are missing. Use the returned dates to
  judge freshness.



### 1.3: Infra and delivery

The reference deployment runs the API and ingestion job on Cloud Run, with PostgreSQL on Cloud SQL, raw snapshots in Cloud Storage, and scheduled ingestion through Cloud Scheduler. The local setup uses Docker Compose.

## 2. Repo structure

The application lives in `src/exchange_rates/`, with separate directories for SQL, tests, and documentation.

| Path | What’s inside |
| --- | --- |
| `src/exchange_rates/api/` | FastAPI routes for exchange-rate queries, health, and readiness. |
| `src/exchange_rates/ingestion/` | Source clients, snapshot and replay commands, data validation, and transactional publication to PostgreSQL. |
| `src/exchange_rates/database/` | Shared PostgreSQL connection configuration and the migration runner. |
| `database/` | SQL migrations that define the schema and reporting views, plus database grants and local user setup. |
| `.github/workflows/` | GitHub Actions tests, dependency audits, and container build checks. |
| `tests/` | Unit tests and PostgreSQL integration tests covering the API and ingestion pipeline. |
| `scripts/` | Standalone DuckDB pipeline scripts. |
| `docs/` | Guides for local development, the API contract, and operations. |

The root `Dockerfile` builds the shared image for the API and ingestion job. `compose.yaml` starts the API and PostgreSQL locally.


### Python requirements

- `requirements.txt` installs Requests and DuckDB for the original assessment pipeline.
- `requirements-dev.txt` adds pytest to the original assessment dependencies.
- `requirements-production.txt` installs the current application in editable mode using the dependencies declared in `pyproject.toml`.
- `requirements-production.lock` pins the runtime dependency versions used by the Docker build.
- `requirements-production-dev.txt` installs the pinned runtime dependencies and adds the editable application with its development extras for local development and CI.


## 3. Design decisions and trade-offs: 

### 3.1: Ingestion and data modeling:
1. **Why this schedule?**: The Frankfurter API collects information from many banks that publish their data on different schedules - calling the API twice ensures we capture any change/update.
2. **Why is the reporting layer a view?** The reporting model is a non-materialized view which requires no refresh in the daily ingestion. The reason is that it's a lot of data (days since 2026-01-01 * all possible combinations of currency pairs) and so, it's better to calculate on demand.  This also saves us a separate refresh during ingestion. We can consider materialization if measured query performance justified it.
3. **What's up with atomic publication?**: We'll publish prepared database changes in a single transaction so if loading fails, we roll back the changes so the customer-facing API doesn't see partially updated data.
4. **Logical joins instead of FKs in reprting layer**: Use of a logical join instead of FKs to prevent rejection and pipeline interruption in case of an orphaned code - which is then retained in the core tables but the inner join excludes them for reporting.

### 3.2: Infra:
5. **Cloud Run instead of Cloud Composer**: This is a small, sequential workflow which can easily be handled by Cloud Scheduler + Run. This helps us avoid the cost and operational overhead of maintaining the Cloud Composer environment. We can consider the latter if and when the workflow grows and requires many complex dependencies.
6. **CloudSQL vs BigQuery**: We're looking at a relatively small dataset for an API that primarily requires fast, predictable lookups (by currency codes and dates) as opposed to complex, historical analytical processing.

### 3.3 API Set up:
7. The emphasis on (requested date vs date of exchange rate) in the JSON response is because we might not have the record for a specific date (holidays, pipeline didn't run etc) and it's better to clarify what's being given.
8. The default for date (if not provided by the user) is latest common effective date between the country/currency pairs on or before the requested date.
9. What about countries that have multiple currencies? I'd talk with the Product to see what they're looking for but possible solutions:
    1. Allow data for the multiple currencies to show up in response
    2. Allow users to specify currency code in the payload as well
    3. Curate a specific table that selects a 'default' currency and send only that response

## 4. Cost Analysis

From November 1–30, 2026, Google Cloud recorded **$17.93 USD in usage charges** and **$17.93 in credits and discounts**, leaving **$0.00 due** for the billing period.

### 4.1 Cost by service

| Google Cloud service | Usage charges | Credits and discounts | Net cost |
| --- | ---: | ---: | ---: |
| Cloud SQL | $17.76 | −$17.76 | $0.00 |
| Cloud Run | $0.17 | −$0.17 | $0.00 |
| Artifact Registry | $0.00 | $0.00 | $0.00 |
| Cloud Build | $0.00 | $0.00 | $0.00 |
| Cloud Logging | $0.00 | $0.00 | $0.00 |
| Cloud Scheduler | $0.00 | $0.00 | $0.00 |
| Cloud Storage | $0.00 | $0.00 | $0.00 |
| Secret Manager | $0.00 | $0.00 | $0.00 |
| **Total** | **$17.93** | **−$17.93** | **$0.00** |

Cloud SQL accounted for about 99% of usage charges and was fully covered by a promotional credit. A spending-based discount covered the Cloud Run charges. Amounts were summed from the unrounded values in the billing export and rounded to cents for display.

## 5. Examples for you to try: 

### 5.1 Basic examples: 
Use 'PER' and 'AUS'

### 5.2 Countries with more than one currency: 
The API requires only the country code to work. It will pick up the official currency for those countries, but what about cases when a country has more than 1 currency? 

Take for example, the State of Palestine (country code 'PSE'), which reports 3 currencies (EGP, ILS, JOD)? 

In that case, the API response will tell you all three currencies and you can specify the one you're looking for into the corresponding currency parameter, and voila! 


### 5.3 Timezone differences: 

The API uses the exchange-rate provider’s publication date for both countries, regardless of their local time zones. If you request a specific date, the API returns the latest rate published on or before that date. The response includes effective_date so you can see which day’s rate you got.

For example, if it’s already Tuesday in Australia and still Monday in Peru, a PER → AUS request for Tuesday returns Monday’s rate if Monday is the latest available publication. If you leave requested_date blank, the API uses the latest available rate as of today in UTC.
