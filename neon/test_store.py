# SPDX-License-Identifier: AGPL-3.0-only
"""Run DB checks only against a disposable database via TEST_DATABASE_URL."""
import copy
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import unittest
from uuid import uuid4

from hypothesis import given, strategies as st

from neon.store import export_snapshot, import_snapshot, prepare_snapshot, query_runs

SNAPSHOT = json.loads((Path(__file__).resolve().parent.parent / "site/data/leaderboard.json").read_text())


class SnapshotProperties(unittest.TestCase):
    @given(st.permutations(list(SNAPSHOT)))
    def test_object_key_order_does_not_change_content_address(self, keys):
        reordered = {key: SNAPSHOT[key] for key in keys}
        self.assertEqual(prepare_snapshot(reordered)[0], prepare_snapshot(SNAPSHOT)[0])

    @given(st.sampled_from(SNAPSHOT["runs"]))
    def test_duplicate_ids_are_rejected(self, run):
        data = copy.deepcopy(SNAPSHOT)
        data["runs"].append(run)
        with self.assertRaisesRegex(ValueError, "duplicate run id"):
            prepare_snapshot(data)

    @given(st.integers().filter(lambda n: n != SNAPSHOT["run_count"]))
    def test_inconsistent_counts_are_rejected(self, count):
        data = {**SNAPSHOT, "run_count": count}
        with self.assertRaisesRegex(ValueError, "run_count"):
            prepare_snapshot(data)

    @given(st.booleans(), st.sampled_from(("run_count", "active_run_count")), st.booleans())
    def test_equal_valued_noninteger_counts_are_rejected(self, present, key, as_bool):
        runs = [{**SNAPSHOT["runs"][0], "is_current_best": True}] if present else []
        data = dict(runs=runs, run_count=len(runs), active_run_count=len(runs))
        data[key] = bool(len(runs)) if as_bool else float(len(runs))
        with self.assertRaisesRegex(ValueError, key):
            prepare_snapshot(data)

    @given(st.sampled_from([{}, [], None, {"runs": {}}, {"runs": ""}, {"runs": [None]}]))
    def test_snapshot_structure_requires_an_object_and_array_of_objects(self, invalid):
        if isinstance(invalid, dict):
            invalid = {"run_count": 0, "active_run_count": 0, **invalid}
        with self.assertRaises(ValueError):
            prepare_snapshot(invalid)


@unittest.skipUnless(os.environ.get("TEST_DATABASE_URL"), "set TEST_DATABASE_URL to a disposable Postgres database")
class PostgresIntegration(unittest.TestCase):
    def setUp(self):
        import psycopg
        self.conn = psycopg.connect(os.environ["TEST_DATABASE_URL"])
        self.conn.execute("BEGIN")

    def tearDown(self):
        # All tests, including schema creation, roll back their outer transaction.
        self.conn.rollback()
        self.conn.close()

    def test_exact_roundtrip_idempotency_and_query_scope(self):
        first = import_snapshot(self.conn, SNAPSHOT)
        self.assertEqual(import_snapshot(self.conn, copy.deepcopy(SNAPSHOT)), first)
        self.assertEqual(export_snapshot(self.conn), SNAPSHOT)
        count = self.conn.execute("SELECT count(*) FROM sparkmodelbench.runs WHERE snapshot_sha=%s", (first,)).fetchone()[0]
        self.assertEqual(count, SNAPSHOT["run_count"])
        for model in {r["model_family"] for r in SNAPSHOT["runs"]}:
            for tier in {r["tp_tier"] for r in SNAPSHOT["runs"]}:
                for history in (False, True):
                    expected = {r["id"] for r in SNAPSHOT["runs"] if r["model_family"] == model
                                and r["tp_tier"] == tier and (history or r["is_current_best"])}
                    actual = {r["id"] for r in query_runs(self.conn, model, tier, history)}
                    self.assertEqual(actual, expected)
        self.assertEqual(query_runs(self.conn, "'; DROP TABLE sparkmodelbench.runs; --"), [])
        self.assertEqual(query_runs(self.conn, tier="' OR true --"), [])
        self.assertEqual(export_snapshot(self.conn), SNAPSHOT)

    def test_failed_import_preserves_current_and_rolls_back_new_rows(self):
        import psycopg

        import_snapshot(self.conn, SNAPSHOT)
        changed = copy.deepcopy(SNAPSHOT)
        changed["runs"][0]["notes"] += " transaction test"
        new_digest, _ = prepare_snapshot(changed)

        class FailBeforePublish:
            def transaction(inner):
                return self.conn.transaction()

            def execute(inner, sql, params=None):
                if "INSERT INTO sparkmodelbench.current_snapshot" in sql:
                    raise RuntimeError("simulated disconnect before publish")
                return self.conn.execute(sql, params)

        with self.assertRaisesRegex(RuntimeError, "simulated disconnect"):
            import_snapshot(FailBeforePublish(), changed)
        self.assertEqual(export_snapshot(self.conn), SNAPSHOT)
        count = self.conn.execute("SELECT count(*) FROM sparkmodelbench.snapshots WHERE sha256=%s", (new_digest,)).fetchone()[0]
        self.assertEqual(count, 0)
        with self.assertRaises(ValueError):
            import_snapshot(self.conn, {**SNAPSHOT, "run_count": float(SNAPSHOT["run_count"])})
        with self.assertRaises(psycopg.errors.UntranslatableCharacter):
            import_snapshot(self.conn, {**SNAPSHOT, "notes": "\0"})
        self.assertEqual(export_snapshot(self.conn), SNAPSHOT)

    def test_new_snapshot_retains_old_history_without_querying_stale_rows(self):
        first = import_snapshot(self.conn, SNAPSHOT)
        changed = copy.deepcopy(SNAPSHOT)
        removed = changed["runs"].pop()
        changed["run_count"] -= 1
        changed["active_run_count"] -= removed["is_current_best"]
        second = import_snapshot(self.conn, changed)
        self.assertNotEqual(first, second)
        self.assertEqual(export_snapshot(self.conn), changed)
        self.assertNotIn(removed["id"], {r["id"] for r in query_runs(self.conn, history=True)})
        count = self.conn.execute("SELECT count(*) FROM sparkmodelbench.runs WHERE snapshot_sha=%s", (first,)).fetchone()[0]
        self.assertEqual(count, SNAPSHOT["run_count"])

    def test_concurrent_first_and_later_publications(self):
        import psycopg
        from psycopg import sql

        schema = "mirror_test_" + uuid4().hex

        class IsolatedSchema:
            """Run production SQL with only the target schema name changed."""
            def __init__(self, conn):
                self.conn = conn
                self.transaction = conn.transaction

            def execute(self, statement, params=None):
                return self.conn.execute(statement.replace("sparkmodelbench", schema), params)

        first, second = [
            dict(runs=[{**SNAPSHOT["runs"][0], "id": label, "is_current_best": True}],
                 run_count=1, active_run_count=1) for label in ("first", "second")
        ]
        dsn = os.environ["TEST_DATABASE_URL"]
        self.conn.rollback()
        self.conn.autocommit = True
        self.conn.execute("SET statement_timeout = '5s'")
        with psycopg.connect(dsn, autocommit=True) as a, psycopg.connect(dsn, autocommit=True) as b:
            for conn in (a, b):
                conn.execute("SET statement_timeout = '10s'")
            writer, competitor, reader = map(IsolatedSchema, (a, b, self.conn))
            try:
                with ThreadPoolExecutor(max_workers=1) as pool:
                    for previous in (None, second):
                        with a.transaction():
                            import_snapshot(writer, first)
                            future = pool.submit(import_snapshot, competitor, second)
                            # Wait for a real lock conflict before committing the first writer.
                            deadline = time.monotonic() + 5
                            while not self.conn.execute(
                                "SELECT %s = ANY(pg_blocking_pids(%s))",
                                (a.info.backend_pid, b.info.backend_pid)
                            ).fetchone()[0]:
                                if future.done():
                                    future.result()
                                self.assertLess(time.monotonic(), deadline, "writers did not contend")
                                time.sleep(0.01)
                            if previous is None:
                                self.assertIsNone(self.conn.execute(
                                    "SELECT to_regnamespace(%s)", (schema,)).fetchone()[0])
                            else:
                                self.assertEqual(export_snapshot(reader), previous)
                        self.assertEqual(future.result(), prepare_snapshot(second)[0])
                        self.assertEqual(export_snapshot(reader), second)
                        self.assertEqual(query_runs(reader), second["runs"])
                # A versionless publication may deliberately reselect an older digest.
                import_snapshot(writer, first)
                self.assertEqual(export_snapshot(reader), first)
                self.assertEqual(reader.execute("SELECT count(*) FROM sparkmodelbench.snapshots").fetchone()[0], 2)
            finally:
                a.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))


if __name__ == "__main__":
    unittest.main()
