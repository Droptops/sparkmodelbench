# Optional Neon snapshot mirror

The public leaderboard is a static GitHub Pages site with 51 runs at the audited
revision. A database is not required to serve it and adding a network request
would not by itself make it faster. This optional mirror makes compiled runs
queryable in Neon/Postgres without changing scores, benchmark measurements, or
the static deployment. It is not connected to the frontend and is not a claimed
performance improvement.

## Connect and import

Install/connect the Neon integration and select a development branch/database.
No Neon account or database was connected during this change; live Neon
provisioning, TLS connectivity, and service latency remain unverified.

Keep the connection string in the server environment or secret manager. Do not
put it in `site/`, a browser bundle, a committed `.env`, or a command argument.
Use the Neon-provided TLS connection options (including `sslmode=require`).
The importer role needs permission to create the dedicated `sparkmodelbench`
schema and its tables; query consumers can use a separate read-only role.

```sh
python3 -m venv .venv
.venv/bin/pip install -r neon/requirements.txt
python3 leaderboard/build.py --check
python3 leaderboard/build.py
# Set DATABASE_URL in your server's secret environment before running these.
.venv/bin/python neon/store.py import
.venv/bin/python neon/store.py query --model Qwen4-35B-A3B --tier tp1-128gb
.venv/bin/python neon/store.py query --model Qwen4-35B-A3B --history
.venv/bin/python neon/store.py export > /tmp/leaderboard-export.json
```

`import` prints a SHA-256 of canonical JSON. Reimporting identical data is
idempotent. Snapshot metadata and every run (including superseded runs and all
nested metrics) are retained. The importer transaction creates the schema,
inserts the snapshot and its rows, then updates a singleton current-snapshot
pointer. A failure rolls back the entire import. Concurrent writers serialize
on that pointer; the last committed publication becomes current. Old snapshots
remain retained and are never deleted by this command.

Generated columns prevent indexed routing fields from disagreeing with their
JSON payloads. All query values are bound parameters. Queries default to current
best runs; `--history` includes superseded runs in the current snapshot.
Model/tier filters are exact matches. Query order is descending engine name
using PostgreSQL's deterministic `C` collation, then ID; this is not the browser's
locale-aware ordering. Export reconstructs the complete snapshot in the original
run order, including metadata, so it can be compared structurally with the
compiled JSON.

## Verification

```sh
.venv/bin/pip install -r requirements-dev.txt -r neon/requirements.txt
.venv/bin/python -m unittest neon.test_store -v
# For DB checks, set TEST_DATABASE_URL to a disposable PostgreSQL database.
TEST_DATABASE_URL="$DATABASE_URL" .venv/bin/python -m unittest neon.test_store -v
```

Without `TEST_DATABASE_URL`, three database checks explicitly skip and the three
Hypothesis properties run. Database checks run in outer transactions that are
rolled back, including schema creation. They verify exact roundtrips, repeated
imports, all model/tier/history combinations, quoted query values, rollback of a
failure immediately before publication, and retention of older snapshots.

All six tests passed against a temporary local PostgreSQL 17 container. This
verifies PostgreSQL semantics, not a live Neon connection. The implementation
uses standard Postgres JSONB/generated columns and Psycopg 3.3.2.
