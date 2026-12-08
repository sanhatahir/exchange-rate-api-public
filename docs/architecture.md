# Architecture

This page shows how the pieces fit together. A scheduled job collects and saves
exchange rates, and the public API reads those rates to answer requests.

The API and ingestion job share one installed Python package, `exchange_rates`,
and one container image. They use separate commands, Google service accounts,
and database users.

- `api/`: FastAPI lifecycle, HTTP endpoints, and server entry point.
- `ingestion/`: source clients, snapshots, validation, and atomic publication.
- `database/`: shared connection configuration and migration runner.
- `settings.py`: shared environment configuration.
- Root `database/`: SQL migrations, grants, and disposable local login setup.

The application does not import the assessment pipeline in `scripts/`.

Initial migration `001_initial.sql` is unchanged from the schema already applied
in Cloud SQL. This reorganization does not require rerunning cloud setup.
Add new numbered migrations for future schema changes; never rewrite an applied
migration. Apply grants as the same owner after migrations that add objects.
