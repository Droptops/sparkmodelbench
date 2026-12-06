# SPDX-License-Identifier: AGPL-3.0-only
"""Exercise the real runner CLI/orchestration against isolated upstream test doubles.

No serving engine, Docker image, network connection or benchmark pin is changed.
The fake upstream records what the runner requests and returns ordinary receipts;
assertions cover runner policy, not engine correctness or execution speed.
"""
import ast
import contextlib
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

from hypothesis import example, given, settings, strategies as st

import field_guide
import run as runner

PREFILL_DEPTHS = [8192, 32768, 65536, 131072, 262144]
DEFAULT_LANES = ['decode', 'prefill', 'c4', 'quality', 'needles', 'fidelity']


class RunnerFixture:
    """Replacement for upstream I/O, keeping run.main and its output writing real."""
    def __init__(self, context_limit=300000, fail=None):
        self.context_limit = context_limit
        self.fail = fail
        self.calls = []
        self.commands = []
        self.prefills = []
        self.quality_failure = None
        self.quality_files = {}
        self.bench = types.SimpleNamespace(
            load_metadata=lambda path: dict(hardware='cpu', serving_engine='fixture',
                                            context_limit=context_limit),
            validate_base_url=lambda value: value,
            Client=lambda *args: object(),
            load_prompts=lambda path: ({}, 'fixture'),
            run_prefill=self.prefill,
            run_concurrency=lambda *args: self.record('concurrency') or {},
        )

    def record(self, lane):
        self.calls.append(lane)
        if lane == self.fail:
            raise RuntimeError(f'{lane} fixture failure')

    def prefill(self, client, model, prompts, depths, pairs, comparison_id):
        self.record('prefill')
        self.prefills.append((depths, pairs))
        row = dict(ttft_seconds={'median': 1}, effective_prefill_tokens_per_second={'median': 100},
                   runs=[{'cached_prompt_tokens': 0}] * pairs)
        return {str(d): dict(cold=row, warm_replay=row) for d in depths}

    def command(self, command, **kwargs):
        self.commands.append([str(x) for x in command])
        command = self.commands[-1]
        if str(runner.PERF / 'bench.py') in command:
            self.record('decode')
            output = Path(command[command.index('--output') + 1])
            output.write_text(json.dumps({'decode': {'code': {
                'decode_tokens_per_second': {'median': 100},
                'time_to_last_output_seconds': {'median': 1},
                'runs': [{'completion_tokens': 400}],
                'completion_gate': {'passed': 1, 'total': 1},
            }}}))
        else:
            self.record('quality')
            output = Path(command[command.index('--output') + 1])
            output.mkdir()
            model = command[command.index('--model') + 1]
            tasks = [command[i + 1] for i, value in enumerate(command) if value == '--task']
            for task in tasks:
                (output / f'{model.replace("/", "-")}-{task}.json').write_text(json.dumps({
                    'artefact_passed': self.quality_failure is None, 'conversation_finished': True,
                    'elapsed_seconds': 0.1, 'failure': self.quality_failure,
                    'events': [{'usage': {'completion_tokens': 123}}],
                }, ensure_ascii=False), encoding='utf-8')
            for relative, content in self.quality_files.items():
                path = output / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
        return subprocess.CompletedProcess(command, 0)

    def c4(self, *args):
        self.record('c4')
        return dict(complete=True, wall_s=1, requests=[dict(
            stream=i, done=True, usage={'prompt_tokens': 100, 'completion_tokens': 400},
            ttft_s=0.1, max_visible_gap_s=0.01) for i in range(4)])

    def needles(self, *args):
        self.record('needles')
        return dict(passed=0, total=0, depths={}, pass_rate=None, wall_s=0), {}

    def fidelity(self, *args):
        self.record('fidelity')
        return dict(supported=False, reason='fixture'), {}

    def execute(self, extra=(), plan=None, *, workspace=None):
        directory = tempfile.TemporaryDirectory() if workspace is None else contextlib.nullcontext(workspace)
        with directory as tmp:
            output = Path(tmp) / 'out'
            argv = ['run.py', '--base-url', 'http://fixture.invalid', '--model', 'org/fixture',
                    '--metadata', str(Path(tmp) / 'metadata.json'), '--out', str(output),
                    '--trial', 'deterministic', *extra]
            # Only Git state reads are mocked: the workload pin/dirty checks are not
            # the subject of these properties. Preserve the actual pin test elsewhere.
            def git_read(command, **kwargs):
                value = 'fixture' if 'rev-parse' in command else ''
                return value if kwargs.get('text') else value.encode()
            with patch.object(sys, 'argv', argv), patch.object(sys, 'path', sys.path.copy()), \
                 patch.dict(sys.modules, {'bench': self.bench}), \
                 patch.object(runner.os, 'environ', {**runner.os.environ, 'OPENAI_API_KEY': ''}), \
                 patch.object(runner.subprocess, 'check_output', side_effect=git_read), \
                 patch.object(runner.subprocess, 'run', side_effect=self.command), \
                 patch.object(runner, 'capture', side_effect=self.c4), \
                 patch.object(runner, 'run_needles', side_effect=self.needles), \
                 patch.object(runner, 'measure_fidelity', side_effect=self.fidelity), \
                 patch.object(runner, 'PLAN', copy.deepcopy(plan or runner.PLAN)), \
                 contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                status = runner.main()
            result = json.loads((output / 'result.json').read_text())
            files = {p.name for p in output.iterdir() if p.is_file()}
        return status, result, files


class RunnerBoundaryProperties(unittest.TestCase):
    @settings(max_examples=20, deadline=None)
    @given(st.lists(st.integers(0, 10000), max_size=8), st.integers(0, 8),
           st.one_of(st.sampled_from([None, {}, {"usage": "broken"}, {"usage": None}]),
                     st.builds(lambda value: {"usage": {"completion_tokens": value}},
                               st.one_of(st.booleans(), st.integers(max_value=-1), st.floats(allow_nan=False), st.text()))))
    @example([8], 0, {"usage": {"completion_tokens": True}})
    @example([8], 0, {"usage": {"completion_tokens": -1}})
    @example([0], 0, {"usage": "broken"})
    @example([], 0, {})
    def test_quality_token_total_requires_all_model_turn_counts(self, counts, position, invalid):
        events = [{"usage": {"completion_tokens": count}} for count in counts]
        for log, expected in ((events, sum(counts) if counts else None),
                              (events[:position] + [invalid] + events[position:], None)):
            fixture = RunnerFixture()
            receipt = dict(artefact_passed=True, conversation_finished=True, elapsed_seconds=1, failure=None, events=log)
            fixture.quality_files['org-fixture-task.json'] = json.dumps(receipt).encode()
            status, result, _ = fixture.execute(['--lanes', 'quality'], {**runner.PLAN, 'quality_tasks': ['task']})
            self.assertEqual(status, 0, result['errors'])
            published = result['lanes']['quality']['task']
            self.assertIs(published['passed'], True)
            self.assertEqual(published['tokens'], expected)

    def test_c4_transport_keeps_raw_streams_and_reports_invalid_usage(self):
        plan = {**runner.PLAN, 'c4': dict(depth=12, interval_s=0, output=400, repetitions=1)}
        measured = {'prompt_tokens': 8, 'completion_tokens': 400}
        absent = object()
        cases = [
            ('broken', 1, False), ([8], 1, False),
            ('', 1, False), ([], 1, False), (False, 1, False), (0, 1, False), ({}, 1, False),
            (absent, 0, True), (None, 0, True),
            ({'prompt_tokens': 8}, 0, False), ({'prompt_tokens': 8, 'completion_tokens': 0}, 0, False),
            (measured, 0, True),
        ]
        cases.extend(({**measured, field: invalid}, 1, False)
                     for field in measured for invalid in (None, True, -1, '400', 400.0))
        for usage, expected_status, complete in cases:
            with self.subTest(usage=usage), tempfile.TemporaryDirectory() as workspace:
                first = {'choices': [{'delta': {'content': 'x'}, 'finish_reason': 'length'}], 'usage': measured}
                update = {} if usage is absent else {'usage': usage}
                frames = (b'data: ' + json.dumps(event).encode() + b'\n\n' for event in (first, update))
                wire = b''.join(frames) + b'data: [DONE]\n\n'
                stored = measured if usage is absent or usage is None else usage
                fixture = RunnerFixture()
                fixture.c4 = field_guide.capture
                with patch.object(field_guide.urllib.request, 'urlopen', side_effect=lambda *a, **kw: io.BytesIO(wire)):
                    status, result, _ = fixture.execute(['--lanes', 'c4'], plan, workspace=workspace)
                self.assertEqual(status, expected_status)
                self.assertEqual('c4' in result['errors'], bool(expected_status))
                for i, name in enumerate(('warmup', '1')):
                    raw = json.loads((Path(workspace) / 'out' / f'c4-{i}.json').read_bytes())
                    self.assertIs(raw['complete'], complete)
                    summary = result['lanes']['c4'][name]
                    self.assertIs(summary['complete'], complete)
                    self.assertTrue(all(stream['complete'] is complete for stream in raw['requests']))
                    for streams in (raw['requests'], summary['streams']):
                        self.assertEqual([json.dumps(s['usage']) for s in streams], [json.dumps(stored)] * 4)
                    if expected_status:
                        for stream in raw['requests']:
                            self.assertIn(f"round {i} stream {stream['stream']}:", result['errors']['c4'])

    def assert_receipt_bundle(self, label, failure, components, payload, *, require_lf):
        model = 'org/' + label
        fixture = RunnerFixture()
        fixture.quality_failure = failure
        nested = Path('artifacts', *(f'step {part}' for part in components), 'raw bytes.bin')
        fixture.quality_files[nested] = payload
        with tempfile.TemporaryDirectory() as workspace:
            status, result, _ = fixture.execute(
                ['--model', model, '--lanes', 'quality'], {**runner.PLAN, 'quality_tasks': ['task']},
                workspace=workspace)
            self.assertEqual(status, 0, result['errors'])
            self.assertEqual(result['lanes']['quality']['task']['failure'], failure)
            out = Path(workspace) / 'out'
            self.assertIn('# ' + model + ' · SparkModelBench', (out / 'CARD.md').read_text(encoding='utf-8'))
            self.assertEqual((out / 'quality' / nested).read_bytes(), payload)
            manifest = (out / 'SHA256SUMS').read_bytes()
            expected = []
            for path in out.rglob('*'):
                if path.is_file() and path != out / 'SHA256SUMS':
                    digest = hashlib.sha256(path.read_bytes()).hexdigest()
                    expected.append(f'{digest}  {path.relative_to(out).as_posix()}')
            self.assertCountEqual(manifest.decode('utf-8').splitlines(), expected)
            if require_lf:
                self.assertNotIn(b'\r', manifest)
                self.assertTrue(manifest.endswith(b'\n'))
                if checker := shutil.which('sha256sum'):
                    checked = subprocess.run([checker, '-c', 'SHA256SUMS'], cwd=out, capture_output=True)
                    self.assertEqual(checked.returncode, 0, checked.stderr)

    @given(label=st.text(alphabet='ABéΔ漢🧪', min_size=1, max_size=6),
           components=st.lists(st.text(alphabet='abßΩ猫', min_size=1, max_size=5), min_size=1, max_size=3),
           payload=st.binary(max_size=128))
    @example(label='漢', components=['β', '猫'], payload=b'\x00\xff\r\n')
    @settings(max_examples=24, deadline=None, derandomize=True)
    def test_unicode_receipt_bundle_verifies_exact_bytes_and_nested_paths(self, label, components, payload):
        self.assert_receipt_bundle(label, 'receipt Δ' + label, components, payload, require_lf=True)

    @given(depth=st.sampled_from(PREFILL_DEPTHS), offset=st.integers(-9, 9))
    @settings(max_examples=60, deadline=None, derandomize=True)
    def test_prefill_includes_exact_eight_token_output_reserve(self, depth, offset):
        context_limit = depth + 8 + offset
        fixture = RunnerFixture(context_limit)
        status, result, files = fixture.execute(['--lanes', 'prefill'])
        self.assertEqual(status, 0)
        expected = [d for d in PREFILL_DEPTHS if d + 8 <= context_limit]
        self.assertEqual([d for depths, _ in fixture.prefills for d in depths], expected)
        self.assertEqual(sorted(map(int, result['lanes']['prefill'])), PREFILL_DEPTHS)
        for d in PREFILL_DEPTHS:
            row = result['lanes']['prefill'][str(d)]
            self.assertEqual('skip' not in row, d in expected)
            self.assertEqual(f'prefill-{d}.json' in files, d in expected)

    @given(st.integers(262152, 2**31))
    @settings(max_examples=30, deadline=None, derandomize=True)
    def test_declared_large_context_never_extends_prefill_beyond_256k(self, context_limit):
        fixture = RunnerFixture(context_limit)
        status, result, _ = fixture.execute(['--lanes', 'prefill'])
        self.assertEqual(status, 0)
        observed = [d for depths, _ in fixture.prefills for d in depths]
        self.assertEqual(observed, PREFILL_DEPTHS)
        self.assertEqual(max(observed), 262144)
        self.assertTrue(all(pairs == 3 for _, pairs in fixture.prefills))

    @given(st.integers(1, 2**31))
    @settings(max_examples=30, deadline=None, derandomize=True)
    def test_portable_prefill_never_calls_token_id_endpoint(self, context_limit):
        fixture = RunnerFixture(context_limit)
        status, result, files = fixture.execute(['--portable', '--lanes', 'prefill'])
        self.assertEqual(status, 0)
        self.assertFalse(fixture.prefills)
        self.assertTrue(all('chat-only' in r['skip'] for r in result['lanes']['prefill'].values()))
        self.assertFalse(any(name.startswith('prefill-') for name in files))

    @given(seconds=st.integers(1, 1200), cap=st.integers(1, 16384),
           effort=st.sampled_from(['low', 'medium', 'xhigh', 'default']))
    @settings(max_examples=40, deadline=None, derandomize=True)
    def test_quality_forwards_budget_and_output_cap_to_real_cli_boundary(self, seconds, cap, effort):
        plan = copy.deepcopy(runner.PLAN)
        plan.update(task_seconds=seconds, task_output_cap=cap)
        fixture = RunnerFixture()
        status, result, _ = fixture.execute(['--lanes', 'quality', '--effort', effort], plan)
        self.assertEqual(status, 0)
        command, = fixture.commands
        self.assertEqual(int(command[command.index('--seconds') + 1]), seconds)
        self.assertEqual(int(command[command.index('--max-output-tokens') + 1]), cap)
        self.assertEqual('--reasoning-effort' in command, effort != 'default')
        if effort != 'default':
            self.assertEqual(command[command.index('--reasoning-effort') + 1], effort)
        self.assertEqual(len(result['lanes']['quality']), 12)
        self.assertTrue(all(r['tokens'] == 123 for r in result['lanes']['quality'].values()))

    @given(st.sampled_from([None, *DEFAULT_LANES]))
    @settings(max_examples=7, deadline=None, derandomize=True)
    def test_default_run_uses_300_second_budget_and_fidelity_last_despite_lane_failure(self, failed_lane):
        fixture = RunnerFixture(fail=failed_lane)
        status, result, files = fixture.execute()
        self.assertEqual(status, int(failed_lane is not None))
        self.assertEqual(result['requested'], DEFAULT_LANES)
        observed_order = list(dict.fromkeys(fixture.calls))
        self.assertEqual(observed_order, DEFAULT_LANES)
        self.assertEqual(fixture.calls[-1], 'fidelity')
        self.assertNotIn('concurrency', fixture.calls)
        self.assertEqual(set(result['errors']), {failed_lane} if failed_lane else set())
        quality = next(c for c in fixture.commands if 'quality' in c)
        self.assertEqual(quality[quality.index('--seconds') + 1], '300')
        self.assertEqual(quality[quality.index('--max-output-tokens') + 1], '8192')
        self.assertIn('SHA256SUMS', files)
        self.assertIn('CARD.md', files)


class PinnedLedgerGraderProperties(unittest.TestCase):
    """Run the unchanged pinned Go grader against generated empty-account behavior."""
    @classmethod
    def setUpClass(cls):
        go = os.environ.get('GO_BINARY') or shutil.which('go')
        if not go:
            raise unittest.SkipTest('Go compiler unavailable; set GO_BINARY to run pinned grader properties')
        version = subprocess.run([go, 'version'], capture_output=True, text=True)
        if version.returncode or not version.stdout.startswith('go version go'):
            if 'GO_BINARY' in os.environ:
                raise RuntimeError('GO_BINARY does not name a working Go compiler')
            raise unittest.SkipTest('The available go executable is not a Go compiler; set GO_BINARY')

        pin = None
        if mode := os.environ.get('RIGMARK_LEDGER_PIN'):
            revisions = {'parent': 'a6eaf61^', 'fixed': 'a6eaf61'}
            if mode not in revisions:
                raise ValueError('RIGMARK_LEDGER_PIN must be parent or fixed')
            pin = subprocess.check_output(
                ['git', '-C', runner.ROOT, 'rev-parse', f'{revisions[mode]}:upstream/rigmark-quality'],
                text=True).strip()

        def constants(path):
            source = path.read_bytes() if pin is None else subprocess.check_output(
                ['git', '-C', runner.QUALITY, 'show', f'{pin}:{path.relative_to(runner.QUALITY).as_posix()}'])
            values = {}
            for node in ast.parse(source).body:
                if isinstance(node, ast.Assign):
                    for target in node.targets:
                        if isinstance(target, ast.Name) and target.id.startswith('GO_LEDGER_'):
                            values[target.id] = ast.literal_eval(node.value)
            return values

        tasks = runner.QUALITY / 'quality_suite/tasks.py'
        evaluator = runner.QUALITY / 'quality_suite/evaluators.py'
        if not tasks.is_file() or not evaluator.is_file():
            raise unittest.SkipTest('Initialize pinned submodules to run actual Go grader properties')
        cls.workspace = tempfile.TemporaryDirectory(prefix='spark-ledger-property-')
        cls.addClassCleanup(cls.workspace.cleanup)
        root = Path(cls.workspace.name)
        task_values, grader_values = constants(tasks), constants(evaluator)
        (root / 'go.mod').write_text('module rigmark.example/ledger\n\ngo 1.26\n')
        (root / 'types.go').write_bytes(task_values['GO_LEDGER_TYPES'].encode('utf-8'))
        # Only the candidate implementation changes. The pinned withheld grader
        # and ledger API stay byte-for-byte identical to their upstream strings.
        candidate = task_values['GO_LEDGER_GOOD']
        needle = '    if id == "" || from == "" || to == "" || from == to || amount <= 0 {'
        if candidate.count(needle) != 1:
            raise AssertionError('Pinned reference changed; review the fixture injection')
        candidate = candidate.replace(needle,
            '    if from == "" || to == "" { return Receipt{}, l.fixtureEmptyError() }\n' + needle)
        (root / 'transfer.go').write_text(candidate)
        (root / 'rigmark_acceptance_test.go').write_bytes(grader_values['GO_LEDGER_TEST'].encode('utf-8'))
        (root / 'fixture.go').write_text('''package ledger
import ("errors"; "fmt"; "os"; "strconv")
func (l *Ledger) fixtureEmptyError() error {
    var err error
    switch os.Getenv("RIGMARK_EMPTY_ERROR") {
    case "invalid": err = ErrInvalid
    case "missing": err = ErrMissingAccount
    case "unrelated": err = errors.New("unrelated error")
    case "nil": err = nil
    }
    switch os.Getenv("RIGMARK_EMPTY_MUTATION") {
    case "empty": l.balances[""] = 0
    case "balance": l.balances["alice"]++
    }
    depth, _ := strconv.Atoi(os.Getenv("RIGMARK_EMPTY_WRAPS"))
    for i := 0; i < depth; i++ { err = fmt.Errorf("wrapped %d: %w", i, err) }
    return err
}
''')
        cls.binary = root / ('ledger.test.exe' if os.name == 'nt' else 'ledger.test')
        compile_env = dict(os.environ, GOTOOLCHAIN='local', GOPROXY='off', GOSUMDB='off')
        compiled = subprocess.run([go, 'test', '-c', '-o', str(cls.binary)], cwd=root,
                                  env=compile_env, capture_output=True, text=True, timeout=120)
        if compiled.returncode:
            raise AssertionError(f'Could not compile the pinned Go 1.26 grader: {compiled.stderr}')

    @given(kind=st.sampled_from(['invalid', 'missing', 'nil', 'unrelated']),
           wraps=st.integers(0, 5), mutation=st.sampled_from(['none', 'empty', 'balance']))
    @example(kind='missing', wraps=0, mutation='none')
    @settings(max_examples=72, deadline=None, derandomize=True)
    def test_actual_grader_accepts_both_error_identities_only_without_mutation(self, kind, wraps, mutation):
        env = dict(os.environ, RIGMARK_EMPTY_ERROR=kind, RIGMARK_EMPTY_WRAPS=str(wraps),
                   RIGMARK_EMPTY_MUTATION=mutation)
        tested = subprocess.run([str(self.binary)], env=env, capture_output=True, text=True, timeout=10)
        expected = kind in ('invalid', 'missing') and mutation == 'none'
        self.assertEqual(tested.returncode == 0, expected, tested.stdout + tested.stderr)
        if not expected:
            diagnostic = ('empty account' if kind in ('nil', 'unrelated') or mutation == 'empty'
                          else 'alice balance mutated')
            self.assertIn(diagnostic, tested.stdout)


if __name__ == '__main__':
    unittest.main()
