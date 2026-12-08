"""Environment settings shared by application entry points."""
import os


def database_settings():
    return dict(host=os.environ["PGHOST"], dbname=os.environ["PGDATABASE"],
                user=os.environ["PGUSER"], password=os.environ["PGPASSWORD"],
                port=int(os.getenv("PGPORT", "5432")), connect_timeout=10,
                sslmode=os.getenv("PGSSLMODE", "prefer"),
                options="-c statement_timeout=5000 -c lock_timeout=5000")
