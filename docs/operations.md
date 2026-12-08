# Ingestion and recovery

Use this guide to refresh exchange rates, fill gaps in the data, or recover
from a failed update.

Runtime commands (also usable as Cloud Run job arguments):

| Command | Behavior |
| --- | --- |
| `python -m exchange_rates.ingestion.cli daily` | Fetch countries and seven calendar days of USD rates; archive to GCS; load atomically |
| `python -m exchange_rates.ingestion.cli backfill --start 2026-01-01` | Fetch historical rates through today; archive and load |
| `python -m exchange_rates.ingestion.cli replay --snapshot gs://BUCKET/snapshots/OBJECT.json` | Load a saved bundle without calling the sources |
| `python -m exchange_rates.ingestion.cli snapshot --start 2026-01-01 --output PATH.json` | Fetch, save locally, and validate; no PostgreSQL writes |

`daily`, `backfill`, and `snapshot` accept `--start` and `--end`; `backfill`
requires `--start`. The first two require `RAW_BUCKET` as a bucket name, not a
`gs://` URI. Replay accepts either a local path or GCS URI.

Each object contains the raw country and rate responses, fetch timestamp, and
requested date range. Objects have unique names and are created with a
does-not-exist precondition. The loader reads the saved object back before
validation. Empty or invalid data fails the run and preserves the last database
state. USD=1 rows are generated for each actual publication date.

All reference tables and rate upserts publish in one transaction. Countries and
currency mappings reflect the current source snapshot; rates retain history.
An advisory lock serializes writers. A publication timestamp rejects an older
snapshot after a newer one has been loaded, preventing delayed jobs or old replay
from overwriting corrections. Replaying the current snapshot is idempotent.

For a rebuild, initialize an **empty replacement database**, replay the initial
backfill followed by subsequent bundles in `captured_at` order, and verify before
switching the API. Backfill must run before scheduled daily jobs. To fill an old
gap in an already-active database, run a **new backfill fetch** for that range.
Logs identify snapshots, run IDs, record counts, latest rate date, and duration;
failed runs exit nonzero. Fetching retries transient failures up to three times
with exponential backoff and jitter. Retry-After is honored up to 60 seconds;
longer requests fail the job rather than retrying too early.

Country-to-currency mappings are current reference data, not historical mappings.
This matches the proposal and Part 1; historically accurate currency changes
would need an effective-dated reference model.

The live country source annotates some codes with footnotes (`IMP[G]`, `JEP[G]`,
`TVD[G]`). The loader removes those markers while retaining the distinct currency
codes; it does not substitute GBP or AUD. Unpublished currencies return
`rate_unavailable` for non-identity conversions.
Frankfurter also publishes longer asset symbols such as `USDT`. These remain in
raw snapshots but are excluded from the three-letter rate model, with a logged
count. Three-letter orphan quotes may remain in core data; only country-associated
currencies appear in reporting. See the [source's coverage documentation](https://frankfurter.dev/).
