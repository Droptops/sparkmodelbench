# SPDX-License-Identifier: AGPL-3.0-only
"""Run DB checks only against a disposable database via TEST_DATABASE_URL."""
import copy
import json
import os
from pathlib import Path
import unittest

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


if __name__ == "__main__":
    unittest.main()
