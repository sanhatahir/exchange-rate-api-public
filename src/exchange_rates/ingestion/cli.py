"""Fetch -> immutable snapshot -> validate saved bytes -> atomic PostgreSQL load."""
import argparse
import logging
import os
import time
from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

import psycopg

from exchange_rates.database.connections import connection_kwargs
from exchange_rates.ingestion.transform import prepare
from exchange_rates.ingestion.snapshots import read_snapshot, save_snapshot
from exchange_rates.ingestion.sources import fetch_sources

logger = logging.getLogger(__name__)


from exchange_rates.ingestion.load import publish


def run(args):
    started = time.monotonic()
    run_id = str(uuid4())
    snapshot_uri = args.snapshot
    try:
        if args.command != "replay":
            today = datetime.now(timezone.utc).date()
            start = args.start or today - timedelta(days=6)
            end = args.end or today
            if start > end or end > today:
                raise ValueError("Date range must have start <= end <= today (UTC)")
            captured_at = datetime.now(timezone.utc)
            countries, rates = fetch_sources(start, end)
            snapshot = dict(version=1, captured_at=captured_at.isoformat(),
                            requested_start=start.isoformat(), requested_end=end.isoformat(),
                            countries=countries, rates=rates)
            if args.command == "snapshot":
                snapshot_uri = args.output
            else:
                bucket = os.environ["RAW_BUCKET"]
                snapshot_uri = f"gs://{bucket}/snapshots/{captured_at:%Y/%m/%d}/{captured_at:%H%M%S}-{run_id}.json"
            save_snapshot(snapshot, snapshot_uri)
        logger.info("snapshot_saved run_id=%s snapshot=%s", run_id, snapshot_uri)
        prepared = prepare(read_snapshot(snapshot_uri))
        if args.command != "snapshot":
            with psycopg.connect(**connection_kwargs()) as conn:
                publish(conn, prepared)
        logger.info("ingestion_succeeded run_id=%s snapshot=%s countries=%s currencies=%s mappings=%s rates=%s latest_rate=%s duration_seconds=%.2f",
                    run_id, snapshot_uri, len(prepared.countries), len(prepared.currencies),
                    len(prepared.mappings), len(prepared.rates), max(row[0] for row in prepared.rates),
                    time.monotonic() - started)
    except Exception:
        logger.exception("ingestion_failed run_id=%s snapshot=%s duration_seconds=%.2f",
                         run_id, snapshot_uri, time.monotonic() - started)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("daily", "snapshot", "backfill"):
        command = commands.add_parser(name)
        command.add_argument("--start", type=date.fromisoformat,
                             required=name == "backfill")
        command.add_argument("--end", type=date.fromisoformat)
        if name == "snapshot":
            command.add_argument("--output", required=True)
    commands.add_parser("replay").add_argument("--snapshot", required=True)
    args = parser.parse_args()
    args.snapshot = getattr(args, "snapshot", None)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    run(args)


if __name__ == "__main__":
    main()
