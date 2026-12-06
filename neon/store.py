#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Optional Neon/Postgres mirror; the static site remains the source of truth."""
import argparse
import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def prepare_snapshot(data):
    """Validate routing keys and hash canonical JSON before starting a transaction."""
    if not isinstance(data, dict) or not isinstance(data.get("runs"), list):
        raise ValueError("snapshot must be an object with a runs array")
    runs = data["runs"]
    ids = set()
    for run in runs:
        if not isinstance(run, dict):
            raise ValueError("each run must be an object")
        for key in ("id", "model_family", "tp_tier", "engine_display"):
            if not isinstance(run.get(key), str) or not run[key]:
                raise ValueError(f"missing/non-string {key}")
        if type(run.get("is_current_best")) is not bool:
            raise ValueError("is_current_best must be boolean")
        if run["id"] in ids:
            raise ValueError(f"duplicate run id: {run['id']}")
        ids.add(run["id"])
    for key, count in (("run_count", len(runs)), ("active_run_count", sum(r["is_current_best"] for r in runs))):
        if type(data.get(key)) is not int or data[key] != count:
            raise ValueError(f"{key} must be the integer {count}")
    raw = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest(), raw


def import_snapshot(conn, data):
    digest, raw = prepare_snapshot(data)
    with conn.transaction():
        # The singleton row does not exist when two writers initialize a new mirror.
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('sparkmodelbench.current_snapshot', 0))")
        conn.execute(Path(__file__).with_name("schema.sql").read_text())
        conn.execute("""INSERT INTO sparkmodelbench.snapshots (sha256, metadata)
            VALUES (%s, %s::jsonb - 'runs') ON CONFLICT DO NOTHING""", (digest, raw))
        conn.execute("""INSERT INTO sparkmodelbench.runs (snapshot_sha, position, payload)
            SELECT %s, ordinality - 1, value FROM jsonb_array_elements(%s::jsonb->'runs')
            WITH ORDINALITY ON CONFLICT DO NOTHING""", (digest, raw))
        conn.execute("""INSERT INTO sparkmodelbench.current_snapshot VALUES (true, %s)
            ON CONFLICT (singleton) DO UPDATE SET snapshot_sha = EXCLUDED.snapshot_sha""", (digest,))
    return digest


def query_runs(conn, model=None, tier=None, history=False):
    # Values are bound parameters, including user-supplied model/tier filters.
    return [row[0] for row in conn.execute("""
        SELECT r.payload FROM sparkmodelbench.runs r
        JOIN sparkmodelbench.current_snapshot c ON c.snapshot_sha = r.snapshot_sha
        WHERE (%s::text IS NULL OR r.model_family = %s)
          AND (%s::text IS NULL OR r.tp_tier = %s)
          AND (%s OR r.is_current_best)
        ORDER BY r.engine_display COLLATE "C" DESC, r.id
        """, (model, model, tier, tier, history))]


def export_snapshot(conn):
    row = conn.execute("""
        SELECT s.metadata || jsonb_build_object('runs', COALESCE(
            (SELECT jsonb_agg(r.payload ORDER BY r.position) FROM sparkmodelbench.runs r
             WHERE r.snapshot_sha = s.sha256), '[]'::jsonb))
        FROM sparkmodelbench.snapshots s
        JOIN sparkmodelbench.current_snapshot c ON c.snapshot_sha = s.sha256
        """).fetchone()
    if row is None:
        raise ValueError("no snapshot imported")
    return row[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    imp = commands.add_parser("import", help="atomically import a compiled snapshot")
    imp.add_argument("path", nargs="?", type=Path, default=ROOT / "site/data/leaderboard.json")
    query = commands.add_parser("query", help="query the current snapshot")
    query.add_argument("--model")
    query.add_argument("--tier")
    query.add_argument("--history", action="store_true")
    commands.add_parser("export", help="export the full current snapshot")
    args = parser.parse_args()
    if not os.environ.get("DATABASE_URL"):
        parser.error("set DATABASE_URL to a server-side Neon connection string")
    import psycopg  # Optional dependency; never imported by the static build/runner.
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        if args.command == "import":
            print(import_snapshot(conn, json.loads(args.path.read_text())))
        elif args.command == "export":
            print(json.dumps(export_snapshot(conn), ensure_ascii=False, allow_nan=False))
        else:
            print(json.dumps(query_runs(conn, args.model, args.tier, args.history),
                             ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
