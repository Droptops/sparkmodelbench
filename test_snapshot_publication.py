# SPDX-License-Identifier: AGPL-3.0-only
"""Exercise publication at the build entry point on a real local filesystem."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager, redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
from stat import S_IMODE
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from hypothesis import example, given, settings, strategies as st

from leaderboard import build as lb


@contextmanager
def intercept_binary_writes(hook):
    real_open = io.open

    def open_stream(file, mode="r", *args, **kwargs):
        stream = real_open(file, mode, *args, **kwargs)
        if mode in ("wb", "xb"):
            write = stream.write
            stream.write = lambda data: hook(stream, write, data)
        return stream

    with patch.object(io, "open", open_stream):
        yield


class SnapshotPublication(unittest.TestCase):
    def setUp(self):
        contexts = ExitStack()
        self.addCleanup(contexts.close)
        root = Path(contexts.enter_context(TemporaryDirectory()))
        self.protocol = root / "protocol.json"
        self.protocol.write_bytes(b'{"version":1}')
        runs = root / "runs"
        runs.mkdir()
        self.output = root / "site/data/leaderboard.json"
        contexts.enter_context(patch.multiple(lb, ROOT=root, RUNS_DIR=runs, OUT_PATH=self.output))
        contexts.enter_context(redirect_stdout(io.StringIO()))
        contexts.enter_context(redirect_stderr(io.StringIO()))
        self.assertEqual(lb.build(), 0)
        self.previous = self.output.read_bytes()

    def assert_only_previous(self):
        self.assertEqual(self.output.read_bytes(), self.previous)
        self.assertEqual(list(self.output.parent.iterdir()), [self.output])

    @settings(max_examples=20, deadline=None)
    @given(st.integers(0, 10000), st.booleans())
    @example(7, True)
    @example(0, False)
    def test_write_failure_preserves_published_bytes_at_every_observation(self, offset, raises):
        observed = []

        def fail_after_prefix(stream, write, data):
            prefix = offset % len(data)
            write(data[:prefix])
            stream.flush()
            observed.append(self.output.read_bytes())
            if raises:
                raise OSError("simulated full volume")
            return prefix

        with intercept_binary_writes(fail_after_prefix):
            status = lb.build()
        self.assertEqual(status, 1)
        self.assertEqual(observed, [self.previous])
        self.assert_only_previous()

    def test_sync_or_replace_failure_preserves_old_or_absent_destination(self):
        for exists in (True, False):
            if not exists:
                self.output.unlink()
            for operation in ("fsync", "replace"):
                with self.subTest(exists=exists, operation=operation), \
                     patch.object(os, operation, side_effect=OSError("injected failure")):
                    self.assertEqual(lb.build(), 1)
                    if exists:
                        self.assert_only_previous()
                    else:
                        self.assertEqual(list(self.output.parent.iterdir()), [])

    def test_readers_observe_only_whole_overlapping_submissions(self):
        paused, resume = threading.Event(), threading.Event()
        snapshots = {}
        for version in (2, 3):
            payload = dict(json.loads(self.previous), protocol_version=version)
            snapshots[version] = (json.dumps(payload, indent=2) + "\n").encode()

        def pause_writer(stream, write, data):
            if data != snapshots[2]:
                return write(data)
            first = write(data[:7])
            stream.flush()
            paused.set()
            if not resume.wait(timeout=10):
                raise TimeoutError("waiting for competing publisher")
            return first + write(data[7:])

        self.protocol.write_bytes(b'{"version":2}')
        with ThreadPoolExecutor(max_workers=1) as pool, intercept_binary_writes(pause_writer):
            writer = pool.submit(lb.build)
            try:
                self.assertTrue(paused.wait(timeout=10))
                self.assertEqual(self.output.read_bytes(), self.previous)
                # The first writer already serialized v2. A second build reads v3.
                self.protocol.write_text('{"version":3}', encoding="utf-8")
                self.assertEqual(lb.build(), 0)
                self.assertEqual(self.output.read_bytes(), snapshots[3])
            finally:
                resume.set()
            self.assertEqual(writer.result(timeout=10), 0)
        self.assertEqual(self.output.read_bytes(), snapshots[2])
        self.assertEqual(list(self.output.parent.iterdir()), [self.output])

    def test_open_reader_keeps_whole_previous_generation(self):
        self.protocol.write_bytes(b'{"version":2}')
        with self.output.open("rb") as reader:
            result = lb.build()
            self.assertEqual(reader.read(), self.previous)
        # Some platforms reject replacement while a reader has the old file open.
        if result:
            self.assert_only_previous()
            self.assertEqual(lb.build(), 0)
        self.assertEqual(json.loads(self.output.read_bytes())["protocol_version"], 2)

    def test_corruption_and_validation_only_never_publish(self):
        self.assertEqual(lb.build(check_only=True), 0)
        self.assert_only_previous()
        for invalid in (b"\xff", b"{", b"{}"):
            self.protocol.write_bytes(invalid)
            for check in (True, False):
                self.assertEqual(lb.build(check_only=check), 1)
                self.assert_only_previous()
        self.protocol.write_bytes(b'{"version":1}')
        run = lb.RUNS_DIR / "bad"
        run.mkdir()
        (run / "entry.json").write_bytes(b"{")
        (run / "result.json").write_bytes(b"{}")
        self.assertEqual(lb.build(), 1)
        self.assert_only_previous()

    @unittest.skipUnless(os.name == "posix", "POSIX permission bits")
    def test_create_uses_normal_permissions_and_rebuild_keeps_existing_mode(self):
        ordinary = self.output.with_name("ordinary-file")
        ordinary.touch()
        self.assertEqual(S_IMODE(self.output.stat().st_mode), S_IMODE(ordinary.stat().st_mode))
        self.output.chmod(0o640)
        self.assertEqual(lb.build(), 0)
        self.assertEqual(S_IMODE(self.output.stat().st_mode), 0o640)
