-- Run as the database owner after creating the two dedicated login users.
-- These users must not own the database, schemas, or tables.
DO $$ BEGIN
 IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'exchange_reader') THEN
  CREATE ROLE exchange_reader NOLOGIN;
 END IF;
 IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'exchange_writer') THEN
  CREATE ROLE exchange_writer NOLOGIN;
 END IF;
END $$;
REVOKE ALL ON SCHEMA core, mart FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA core, mart FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA mart TO exchange_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA mart TO exchange_reader;
GRANT USAGE ON SCHEMA core TO exchange_writer;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA core TO exchange_writer;
ALTER DEFAULT PRIVILEGES IN SCHEMA mart GRANT SELECT ON TABLES TO exchange_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA core GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO exchange_writer;
GRANT exchange_reader TO exchange_api;
GRANT exchange_writer TO exchange_ingestion;
-- Cloud SQL user attributes can remain elevated independently of memberships.
ALTER ROLE exchange_api NOCREATEDB NOCREATEROLE;
ALTER ROLE exchange_ingestion NOCREATEDB NOCREATEROLE;
-- Console-created built-in Cloud SQL users can initially have this elevated role.
DO $$ BEGIN
 IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'cloudsqlsuperuser') THEN
  REVOKE cloudsqlsuperuser FROM exchange_api, exchange_ingestion;
 END IF;
END $$;
