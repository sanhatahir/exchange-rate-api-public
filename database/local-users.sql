-- Disposable local Docker database only; these passwords are never for GCP.
CREATE USER exchange_api PASSWORD 'local-api-only';
CREATE USER exchange_ingestion PASSWORD 'local-ingestion-only';
