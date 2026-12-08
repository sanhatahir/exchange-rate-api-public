# Local development

Use this guide to run the API and database on your own computer so you can try
changes before deploying them.

Python 3.13 is the tested version. Runtime versions are pinned in
`requirements-production.lock`. Install development dependencies in a separate
environment; the existing `.env` file is never read automatically.

```powershell
python -m venv .venv-production
.\.venv-production\Scripts\Activate.ps1
python -m pip install -r requirements-production.lock
python -m pip install -e ".[dev]"
```

If Docker Desktop is available, from the repository root:

```powershell
docker compose up --build -d
```

This initializes a local PostgreSQL 16 database, creates separate local users,
applies schema/permissions, and serves the API at `http://127.0.0.1:8080`.
The local passwords in Compose and `database/local-users.sql` are disposable demo values;
choose independent generated passwords for GCP. Database and API ports bind only
to localhost. Cloud Run IAM is enforced by Google when deployed; local HTTP has
no authentication and should remain on localhost.

Fetch a first source bundle without requiring GCP credentials:

```powershell
python -m exchange_rates.ingestion.cli snapshot --start 2026-01-01 --output data/raw/demo-snapshot.json
```

The output path must not already exist. To load it into the local database:

```powershell
$env:PGHOST = '127.0.0.1'
$env:PGPORT = '5432'
$env:PGDATABASE = 'exchange'
$env:PGUSER = 'exchange_ingestion'
$env:PGPASSWORD = 'local-ingestion-only'
python -m exchange_rates.ingestion.cli replay --snapshot data/raw/demo-snapshot.json

Invoke-RestMethod 'http://127.0.0.1:8080/v1/exchange-rate?source_country=PER&target_country=AUS'
```

With an existing local PostgreSQL server instead of Docker, create a dedicated
database and the `exchange_api` and `exchange_ingestion` login users. Set `PGHOST`,
`PGPORT`, `PGDATABASE`, `PGUSER`, and `PGPASSWORD` to the database **owner** and run:

```powershell
python -m exchange_rates.database.migrate --permissions
```

Then use the ingestion user to load data, and switch to the API user's credentials
before running `python -m exchange_rates.api.serve`. The API defaults to port 8080 and
respects `PORT`. `PGSSLMODE` defaults to `prefer`; use the appropriate verified TLS
settings for remote direct database connections. Cloud SQL's mounted socket uses
the platform's authenticated encrypted connector transport.

Stop local containers with `docker compose down`. Data persists in the Docker
volume. No teardown command in this guide deletes a database or its volume.

## Tests

```powershell
python -m pytest -q
```

Without `POSTGRES_TEST_DSN`, PostgreSQL integration tests are explicitly skipped;
the remaining tests use local fixtures and mocked HTTP/database boundaries.
When only Part 1 dependencies are installed, production test modules skip cleanly.
For the complete suite, create a **disposable** database named `exchange_test`
on a local test PostgreSQL cluster and configure an owner connection:

```powershell
$env:POSTGRES_TEST_DSN = 'postgresql://postgres:YOUR_LOCAL_TEST_PASSWORD@localhost:5432/exchange_test'
python -m pytest -q
```

Integration tests truncate the application's tables in that test database and
create fixed test login roles. Use a dedicated test cluster, never a cloud or
shared database. The database name must end in `_test`.

The GitHub Actions workflow provisions disposable PostgreSQL 16, runs the entire
suite, and builds the Linux container.

To upgrade runtime dependencies, run `python -m pip install -e ".[dev]"` in a clean
Python 3.13 environment, test, and run `python -m exchange_rates.lock` (requires the
development dependency `packaging`). Review and commit the resulting lock file.
