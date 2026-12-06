# Optional Neon snapshot mirror

The public leaderboard is a static GitHub Pages site. A database is not
required to serve it and adding a network request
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
pointer. A failure rolls back the entire import. A transaction-scoped advisory
lock serializes importers before schema initialization, including on the first
publication. The first commit makes the schema visible. At PostgreSQL's default
`READ COMMITTED` isolation, readers then see the snapshot committed when each
statement starts. The last committed publication becomes current. Old snapshots
remain in storage and publishing an older digest again deliberately reselects it.

Generated columns prevent indexed routing fields from disagreeing with their
JSON payloads. All query values are bound parameters. Queries default to current
best runs; `--history` includes superseded runs in the current snapshot.
Model/tier filters are exact matches. Query order is descending engine name
using PostgreSQL's deterministic `C` collation, then ID; this is not the browser's
locale-aware ordering. Export reconstructs the complete snapshot in the original
run order, including metadata, so it can be compared structurally with the
compiled JSON. The importer requires a JSON object containing an array of run
objects and integer counts equal to its total and active rows. Boolean and
floating-point counts fail validation.

PostgreSQL JSONB limits this comparison for arbitrary input. It rejects U+0000
and unpaired surrogate escapes. For representable numbers, Python equality
requires that the JSONB number read back by the driver compares equal to the
original Python value. For example, import
`{"runs":[],"run_count":0,"active_run_count":0,"value":1e23}` and export it.
PostgreSQL expands the exponent and Python reads the integer
`100000000000000000000000`, which compares unequal to the original binary64
float. An input value of `-0.0` returns `0.0`, which compares equal but
has a different canonical JSON hash. The digest identifies the canonical input.

## Verification

```sh
.venv/bin/pip install -r requirements-dev.txt -r neon/requirements.txt
.venv/bin/python -m unittest neon.test_store -v
# For DB checks, set TEST_DATABASE_URL to a disposable PostgreSQL database.
TEST_DATABASE_URL="$DATABASE_URL" .venv/bin/python -m unittest neon.test_store -v
```

Five Hypothesis properties run offline. Setting `TEST_DATABASE_URL` also runs
four database tests covering roundtrips, repeated imports, all model/tier/history
filters, quoted query values and rollback after validation, JSONB conversion or
publication fails. Single-session tests roll back their outer transactions. A
multi-session test creates and drops its own uniquely named schema so writers
can really commit. It confirms database-level contention, then checks visibility
before and after each commit on both a fresh and an initialized mirror. Before
the lock fix the second writer failed on the fresh schema with SQLSTATE `23505`
at `pg_namespace_nspname_index`.

All nine tests passed against a temporary loopback PostgreSQL 17.12 cluster with
Psycopg 3.3.2. Full exports also reproduced the compiled 51-run snapshot at
`d0a2fcd` and the 52-run snapshot at `6857d72`, including their original
canonical input digests.
