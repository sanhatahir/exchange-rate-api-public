"""Apply versioned schema and permissions using a separate owner connection."""
import argparse
import hashlib
import sys
from pathlib import Path

import psycopg

from exchange_rates.database.connections import connection_kwargs

REPOSITORY_DATABASE = Path(__file__).resolve().parents[3] / "database"
ROOT = (REPOSITORY_DATABASE if (REPOSITORY_DATABASE / "migrations").is_dir()
        else Path(sys.prefix) / "share/exchange_rates/database")


def migrate(conn):
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(731063)")
        conn.execute("CREATE SCHEMA IF NOT EXISTS operations")
        conn.execute("""CREATE TABLE IF NOT EXISTS operations.migrations (
            version integer PRIMARY KEY, checksum text NOT NULL, applied_at timestamptz DEFAULT now())""")
        migrations = sorted((ROOT / "migrations").glob("[0-9]*_*.sql"))
        if not migrations:
            raise ValueError("No SQL migrations found")
        versions = [int(path.name.split("_", 1)[0]) for path in migrations]
        if versions != sorted(set(versions)):
            raise ValueError("Migration versions must be unique and ordered; use zero-padded names")
        for version, path in zip(versions, migrations):
            body = path.read_text(encoding="utf-8")
            checksum = hashlib.sha256(body.encode()).hexdigest()
            previous = conn.execute("SELECT checksum FROM operations.migrations WHERE version=%s", (version,)).fetchone()
            if previous and previous[0] != checksum:
                raise ValueError("Applied migration changed; add a new versioned migration instead")
            if not previous:
                conn.execute(body)
                conn.execute("INSERT INTO operations.migrations (version,checksum) VALUES (%s,%s)", (version, checksum))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--permissions", action="store_true",
                        help="Also grant roles to existing exchange_api and exchange_ingestion users")
    args = parser.parse_args()
    with psycopg.connect(**connection_kwargs()) as conn:
        migrate(conn)
        if args.permissions:
            conn.execute((ROOT / "permissions.sql").read_text(encoding="utf-8"))
    print("Database initialization complete")


if __name__ == "__main__":
    main()
