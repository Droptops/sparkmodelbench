# SPDX-License-Identifier: AGPL-3.0-only
"""Generated regression contracts. Run: .venv/bin/python -m unittest test_properties.

Domains are explicit: these tests explore finite valid metrics and mocked protocol
responses, not real engines. Historical provenance is in docs/bug-history.md.
"""
import copy
import io
import json
import math
from pathlib import Path
import random
import subprocess
import sys
import re
import tempfile
import unittest
from unittest.mock import patch

from hypothesis import given, settings, strategies as st

from card import render
import fidelity
import field_guide
from leaderboard import build as lb
import needles

settings.register_profile("regression", max_examples=60, deadline=None, derandomize=True)
settings.load_profile("regression")
ROOT = Path(__file__).resolve().parent
POSITIVE = st.floats(min_value=0.1, max_value=10000, allow_nan=False, allow_infinity=False)
LOGPROB = st.floats(min_value=-50, max_value=0, allow_nan=False, allow_infinity=False)


def metrics(**overrides):
    value = dict(quality=dict(passed=10, total=12), gates_passed=15, gates_total=15,
                 needles=None, fidelity=None, c4=None, prefill={}, decode={}, concurrency={})
    value.update(overrides)
    return value


class NeedlesProperties(unittest.TestCase):
    @given(st.integers(0, 2**32), st.integers(3, 100))
    def test_seeded_tables_have_unique_two_hop_answers(self, seed, rows):
        table, keys, codes, values = needles._build_table(seed, rows)
        self.assertEqual((table, keys, codes, values), needles._build_table(seed, rows))
        for column in (keys, codes, values):
            self.assertEqual(len(set(column)), rows)
        mapping_a = dict(re.findall(r'(k\d{6}) -> (c\d{6})', table))
        mapping_b = dict(re.findall(r'(c\d{6}) = (\d{8})', table))
        self.assertEqual([mapping_b[mapping_a[k]] for k in keys], values)
        targets = needles._stratified_indices(random.Random(seed), rows, 3)
        self.assertEqual(len(set(targets)), 3)
        self.assertTrue(all(0 <= i < rows for i in targets))

    @given(st.integers(10000000, 99999999), st.integers(10000000, 99999999))
    def test_thinking_never_supplies_the_visible_answer(self, answer, hidden):
        expected = str(answer)
        self.assertEqual(needles.grade_answer(f'<think>{answer}', expected), (False, None))
        self.assertEqual(needles.grade_answer(f'<think>{hidden}</think> {answer}', expected),
                         (True, expected))
        self.assertEqual(needles.grade_answer(f'<think>{answer}</think>', expected), (False, None))
        self.assertFalse(needles.grade_answer(f'9{answer}9', expected)[0])

    @given(depth=st.integers(1, 200000), reserve=st.integers(1, 8192),
           offset=st.integers(-5, 5))
    def test_output_reserve_is_included_at_context_boundary(self, depth, reserve, offset):
        limit = max(1, depth + reserve + offset)
        config = dict(seed=1, depths=[dict(depth=depth, rows=3)], tables_per_depth=1,
                      queries_per_table=1, max_tokens=reserve)
        response = dict(content='', finish_reason='stop', prompt_tokens=1,
                        cached_prompt_tokens=0, completion_tokens=0, wall_s=0)
        with patch.object(needles, '_ask', return_value=response) as ask:
            summary, raw = needles.run_needles('http://fixture', 'm', '', limit, 'low', config)
        fits = depth + reserve <= limit
        self.assertEqual(ask.call_count, int(fits))
        self.assertEqual(summary['total'], int(fits))
        self.assertEqual(len(raw['cases']), int(fits))
        self.assertEqual('skip' in summary['depths'][str(depth)], not fits)


class FidelityProperties(unittest.TestCase):
    @given(st.lists(st.one_of(st.none(), LOGPROB), min_size=1, max_size=100))
    def test_three_endpoint_formats_extract_identical_tokens(self, values):
        echo = {'choices': [{'logprobs': {'token_logprobs': values}}]}
        prompt = {'prompt_logprobs': [None if x is None else {'7': {'logprob': x}}
                                     for x in values]}
        sglang = {'meta_info': {'input_token_logprobs': [[x, 7, 'token'] for x in values]}}
        self.assertEqual(fidelity._extract_echo_logprobs(echo), values)
        self.assertEqual(fidelity._extract_prompt_logprobs(prompt), values)
        self.assertEqual(fidelity._extract_sglang_generate_logprobs(sglang), values)

    @given(LOGPROB, LOGPROB)
    def test_ambiguous_prompt_token_is_rejected(self, actual, alternative):
        data = {'prompt_logprobs': [{'1': {'logprob': actual}, '2': {'logprob': alternative}}]}
        self.assertIsNone(fidelity._extract_prompt_logprobs(data))

    @given(st.lists(LOGPROB, min_size=64, max_size=160), LOGPROB,
           st.sampled_from(['echo', 'prompt_logprobs', 'sglang_generate']))
    def test_score_uses_prompt_tokens_and_excludes_generated_suffix(self, values, generated, mode):
        if mode == 'echo':
            data = {'choices': [{'logprobs': {'token_logprobs': values + [generated]}}]}
        elif mode == 'prompt_logprobs':
            data = {'prompt_logprobs': [{'7': {'logprob': v}} for v in values]}
        else:
            data = {'meta_info': {'input_token_logprobs': [[v, 7, 'x'] for v in values]}}
        data['usage'] = {'prompt_tokens': len(values)}
        with patch.object(fidelity.urllib.request, 'urlopen',
                          return_value=io.BytesIO(json.dumps(data).encode())):
            result = fidelity._score_chunk('http://fixture', 'm', '', 'text', 32, api_mode=mode)
        self.assertEqual(result['scored_tokens'], len(values) - 32)
        self.assertAlmostEqual(result['mean_nll'], -sum(values[32:]) / (len(values) - 32), places=5)
        self.assertGreaterEqual(result['mean_nll'], 0)
        self.assertTrue(math.isfinite(result['ppl']))

    @given(st.sampled_from(['echo', 'prompt_logprobs', 'sglang_generate']), st.integers(1, 8))
    def test_fallback_selects_first_supported_mode_and_reuses_it(self, supported, chunks):
        modes = ['echo', 'prompt_logprobs', 'sglang_generate']
        seen = []
        row = dict(prompt_tokens=64, scored_tokens=32, nll_sum=32, mean_nll=1,
                   ppl=math.e, non_finite=0, wall_s=0)
        def score(*args, api_mode, **kwargs):
            seen.append(api_mode)
            return dict(row) if api_mode == supported else {'unsupported': 'fixture'}
        with tempfile.TemporaryDirectory() as tmp:
            corpus = Path(tmp) / 'corpus.json'
            corpus.write_text(json.dumps({'short': [dict(id=str(i), category='code', text='text')
                                                     for i in range(chunks)]}))
            with patch.object(fidelity, '_score_chunk', side_effect=score):
                summary, raw = fidelity.measure_fidelity('http://fixture', 'm', '', corpus, 0, False, {})
        self.assertTrue(summary['supported'])
        self.assertEqual(summary['api_mode'], supported)
        self.assertEqual(seen, modes[:modes.index(supported) + 1] + [supported] * (chunks - 1))
        self.assertEqual(len(raw['chunks']), chunks)

    @given(st.floats(0, 80, allow_nan=False, allow_infinity=False), st.booleans(),
           st.sampled_from(['localhost', '127.0.0.1', '[::1]', 'remote.example']))
    def test_memory_guard_only_applies_to_local_sglang_under_threshold(self, available, sglang, host):
        with patch.object(fidelity, '_local_mem_available_gib', return_value=available), \
             patch.object(fidelity, '_is_sglang_server', return_value=sglang):
            reason = fidelity._sglang_long_memory_guard(f'http://{host}:8000', '', 'echo')
        self.assertEqual(bool(reason), host != 'remote.example' and sglang and available < 40)

    @given(st.lists(st.tuples(st.integers(1, 10000), st.integers(0, 50)), min_size=1, max_size=30))
    def test_aggregate_is_token_weighted_and_partition_independent(self, chunks):
        rows = [dict(scored_tokens=n, nll_sum=n * loss, non_finite=0, wall_s=0)
                for n, loss in chunks]
        result = fidelity._aggregate(rows)
        self.assertEqual(result['scored_tokens'], sum(n for n, _ in chunks))
        expected = sum(n * loss for n, loss in chunks) / sum(n for n, _ in chunks)
        self.assertAlmostEqual(result['mean_nll'], expected, places=5)
        self.assertEqual(result, fidelity._aggregate(list(reversed(rows))))


class C4Properties(unittest.TestCase):
    @given(done=st.booleans(), visible=st.booleans(), prompts=st.integers(0, 2),
           finish=st.sampled_from(['stop', 'length', None, 'error']), tokens=st.integers(399, 401))
    @settings(max_examples=40)
    def test_incomplete_streams_keep_receipts_and_cannot_be_complete(self, done, visible, prompts, finish, tokens):
        def response(*args, **kwargs):
            frames = []
            if visible:
                frames.append({'choices': [{'delta': {'content': 'x'}}]})
            frames.append({'choices': [{'delta': {}, 'finish_reason': finish}],
                           'usage': {'prompt_tokens': prompts, 'completion_tokens': tokens}})
            data = b''.join(b'data: ' + json.dumps(f).encode() + b'\n\n' for f in frames)
            return io.BytesIO(data + (b'data: [DONE]\n\n' if done else b''))
        with patch.object(field_guide.urllib.request, 'urlopen', side_effect=response):
            result = field_guide.capture('http://fixture', 'm', '', 'salt',
                                        dict(depth=12, interval_s=0, output=400), False)
        expected = done and visible and prompts > 0 and finish in ('stop', 'length') and tokens == 400
        self.assertEqual(result['complete'], expected)
        self.assertEqual(len(result['requests']), 4)
        self.assertEqual(len({r['prompt_sha256'] for r in result['requests']}), 4)
        for receipt in result['requests']:
            self.assertEqual(receipt['complete'], expected)
            self.assertEqual(receipt['usage']['completion_tokens'], tokens)
            self.assertGreaterEqual(receipt['start_s'], receipt['scheduled_s'])


class ScoringProperties(unittest.TestCase):
    @given(st.integers(0, 12), st.integers(0, 15), st.integers(0, 24))
    def test_quality_and_recall_are_bounded_and_monotone(self, quality, gates, recall):
        base = metrics(quality=dict(passed=quality, total=12), gates_passed=gates,
                       needles=dict(passed=recall, total=24, depths_run=4, depths_total=4))
        first = lb.compute_composite(base)
        improved = copy.deepcopy(base)
        improved['quality']['passed'] = min(12, quality + 1)
        improved['gates_passed'] = min(15, gates + 1)
        improved['needles']['passed'] = min(24, recall + 1)
        second = lb.compute_composite(improved)
        self.assertGreaterEqual(second['total'], first['total'])
        for name, value in first['pillars'].items():
            self.assertTrue(0 <= value <= lb.SCORING_WEIGHTS[name])
        self.assertTrue(0 <= first['total'] <= 100)

    @given(POSITIVE, st.floats(0.01, 5, allow_nan=False, allow_infinity=False),
           st.floats(0.01, 5, allow_nan=False, allow_infinity=False))
    def test_fidelity_penalizes_absolute_drift_symmetrically(self, ref, a, b):
        near, far = sorted((a, b))
        self.assertAlmostEqual(lb._nll_bucket_score(ref + near, ref),
                               lb._nll_bucket_score(ref - near, ref), places=9)
        self.assertGreaterEqual(lb._nll_bucket_score(ref + near, ref) + 1e-10,
                                lb._nll_bucket_score(ref + far, ref))

    @given(st.lists(POSITIVE, min_size=1, max_size=12))
    def test_family_anchors_are_permutation_invariant(self, speeds):
        runs = [dict(fidelity='calibrated', metrics=metrics(
            decode={k: dict(tokens_s=s) for k in ('code', 'prose', 'structured')},
            prefill={'8192': dict(cold_tokens_s=s)},
            c4=dict(median_wall_s=100 / s, max_gap_s=1))) for s in speeds]
        self.assertEqual(lb.compute_family_anchors(runs), lb.compute_family_anchors(runs[::-1]))
        anchor = lb.compute_family_anchors(runs)
        self.assertEqual(anchor['best_decode_gm'], round(max(speeds), 2))
        self.assertEqual(anchor['best_cold_by_depth']['8192'], round(max(speeds), 1))

    @given(st.floats(1, 100, allow_nan=False, allow_infinity=False),
           st.floats(1, 5, allow_nan=False, allow_infinity=False))
    def test_always_thinking_families_reward_faster_completed_token_streams(self, wall, slowdown):
        def run(seconds, fidelity_class, visible):
            return dict(fidelity=fidelity_class, metrics=metrics(c4=dict(
                median_wall_s=seconds, max_gap_s=None if not visible else 0.5,
                all_complete=visible, token_completion_rate=1, visible_completion_rate=int(visible))))
        fast, slow = run(wall, 'lossless', False), run(wall * slowdown, 'lossy', True)
        anchors = lb.compute_family_anchors([fast, slow])
        self.assertTrue(anchors['c4_always_thinking'])
        score_fast = lb.compute_composite(fast['metrics'], family_anchor=anchors)
        score_slow = lb.compute_composite(slow['metrics'], family_anchor=anchors)
        self.assertGreaterEqual(score_fast['pillars']['c4'], score_slow['pillars']['c4'])

    @given(st.integers(2, 9))
    @settings(max_examples=8)
    def test_packaging_preserves_every_run_and_selects_newest_equal_score(self, count):
        exemplar = json.loads(next((ROOT / 'leaderboard/runs').glob('*/entry.json')).read_text())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runs = root / 'runs'
            runs.mkdir()
            (root / 'protocol.json').write_text('{"version":2}')
            for i in range(count):
                slug = f'run-{i}'
                path = runs / slug
                path.mkdir()
                entry = dict(exemplar, id=slug, package='same', date=f'2026-12-{i+1:02}')
                for key in ('quality_passed_override', 'quality_passed_tasks'):
                    entry.pop(key, None)
                (path / 'entry.json').write_text(json.dumps(entry))
                (path / 'result.json').write_text('{"appliance":{},"lanes":{}}')
            out = root / 'leaderboard.json'
            with patch.object(lb, 'ROOT', root), patch.object(lb, 'RUNS_DIR', runs), \
                 patch.object(lb, 'OUT_PATH', out), patch('builtins.print'):
                self.assertEqual(lb.build(), 0)
            payload = json.loads(out.read_text())
        self.assertEqual({r['id'] for r in payload['runs']}, {f'run-{i}' for i in range(count)})
        self.assertEqual(payload['active_run_count'], 1)
        winner = f'run-{count-1}'
        for row in payload['runs']:
            self.assertEqual(row['is_current_best'], row['id'] == winner)
            self.assertEqual(row['superseded_by'], None if row['id'] == winner else winner)
            self.assertEqual(row['history_count'], count - 1)


class RunnerProperties(unittest.TestCase):
    @given(st.sampled_from(['decode', 'prefill', 'c4', 'quality', 'needles', 'fidelity', 'concurrency']),
           st.integers(2, 5))
    @settings(max_examples=14)
    def test_duplicate_lanes_are_rejected_before_any_network_or_output(self, lane, repetitions):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'output'
            command = [sys.executable, str(ROOT / 'run.py'), '--model', 'fixture',
                       '--base-url', 'http://127.0.0.1:1', '--metadata', str(Path(tmp) / 'missing.json'),
                       '--out', str(output), '--lanes', *([lane] * repetitions)]
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('each lane can be requested once', result.stderr)
            self.assertFalse(output.exists())

    @given(st.lists(st.integers(1, 1000000), min_size=1, max_size=12, unique=True))
    def test_portable_prefill_skip_is_not_mislabeled_as_context_failure(self, depths):
        result = dict(model='fixture', appliance=dict(hardware='cpu', serving_engine='fixture'),
                      suite='abc', comparison_id='one', portable=True, errors={},
                      lanes={'prefill': {str(d): {'skip': 'chat-only mode'} for d in depths}})
        card = render(result)
        self.assertIn('Skipped on this chat-only endpoint', card)
        self.assertNotIn('Outside the declared context limit', card)


class SubmissionProperties(unittest.TestCase):
    def check_submission(self, mutate_entry=lambda x: None, mutate_result=lambda x: None):
        exemplar = json.loads(next((ROOT / 'leaderboard/runs').glob('*/entry.json')).read_text())
        entry = dict(exemplar, id='fixture')
        for key in ('quality_passed_override', 'quality_passed_tasks'):
            entry.pop(key, None)
        result = dict(appliance={}, lanes={})
        mutate_entry(entry)
        mutate_result(result)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'fixture'
            path.mkdir()
            (path / 'entry.json').write_text(json.dumps(entry))
            (path / 'result.json').write_text(json.dumps(result))
            return lb.load_and_validate_run(path)

    @given(st.sampled_from(lb.REQUIRED_ENTRY_FIELDS), st.sampled_from([None, '', False]))
    def test_required_fields_cannot_be_empty(self, field, value):
        compiled, errors = self.check_submission(lambda e: e.update({field: value}))
        self.assertIsNone(compiled)
        self.assertTrue(errors)

    @given(st.sampled_from([float('nan'), float('inf'), float('-inf')]))
    def test_nonfinite_metadata_cannot_pass_check_then_fail_serialization(self, value):
        for mutate in (lambda e: e.update(min_memory_gb=value),
                       lambda e: e.update(notes={'nested': value})):
            compiled, errors = self.check_submission(mutate)
            self.assertIsNone(compiled)
            self.assertTrue(errors)

    @given(st.one_of(st.floats(max_value=-0.0001, allow_nan=False, allow_infinity=False),
                     st.sampled_from([float('nan'), float('inf'), float('-inf')])) )
    def test_nonfinite_or_negative_measurements_are_rejected(self, value):
        compiled, errors = self.check_submission(mutate_result=lambda r: r['lanes'].update(
            decode={'code': {'tokens_s': value}}))
        self.assertIsNone(compiled)
        self.assertTrue(errors)

    @given(total=st.integers(0, 100), excess=st.integers(1, 100))
    def test_pass_count_cannot_exceed_total(self, total, excess):
        compiled, errors = self.check_submission(mutate_result=lambda r: r['lanes'].update(
            decode={'code': {'gate': {'passed': total + excess, 'total': total}}}))
        self.assertIsNone(compiled)
        self.assertTrue(errors)

    @given(st.integers(1, 100), st.booleans())
    def test_missing_totals_and_string_counts_cannot_create_credit(self, passed, as_text):
        value = str(passed) if as_text else passed
        for lanes in (
            {'decode': {'code': {'gate': {'passed': value}}, 'prose': {'gate': {'total': 1}}}},
            {'needles': {'passed': value}},
            {'needles': {'depths': {'8192': {'passed': value}}}},
        ):
            compiled, errors = self.check_submission(mutate_result=lambda r: r.update(lanes=lanes))
            self.assertIsNone(compiled)
            self.assertTrue(errors)

    @given(st.sampled_from(['non_finite', 'scored_tokens']),
           st.one_of(st.text(), st.booleans(), st.integers(max_value=-1), st.floats()))
    def test_fidelity_counts_are_typed_before_scoring(self, field, invalid):
        bucket = {'mean_nll': 1, 'non_finite': 1, 'scored_tokens': 1, field: invalid}
        compiled, errors = self.check_submission(mutate_result=lambda r: r['lanes'].update(
            fidelity={'supported': True, 'short': bucket}))
        self.assertIsNone(compiled)
        self.assertTrue(errors)

    @given(st.sampled_from(['package', 'tp_tier']),
           st.one_of(st.none(), st.integers(), st.lists(st.text()), st.dictionaries(st.text(), st.text())))
    def test_group_keys_cannot_crash_package_selection(self, field, invalid):
        compiled, errors = self.check_submission(lambda e: e.update({field: invalid}))
        self.assertIsNone(compiled)
        self.assertTrue(errors)

    @given(st.floats(min_value=1e307, max_value=1e308, allow_infinity=False), st.booleans())
    @settings(max_examples=12)
    def test_check_and_write_reject_derived_overflow_without_touching_output(self, huge, use_median):
        exemplar = json.loads(next((ROOT / 'leaderboard/runs').glob('*/entry.json')).read_text())
        if use_median:
            # Two equal, individually finite inputs overflow statistics.median's sum.
            huge = max(huge, 1e308)
            lanes = {'fidelity': {'supported': True, 'short': {'mean_nll': huge}}}
        else:
            lanes = {'prefill': {'8192': {'cold': {'ttft_s': huge, 'tokens_s': 1},
                                         'warm_replay': {'ttft_s': .001, 'tokens_s': 1}}}}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runs = root / 'runs'
            runs.mkdir()
            (root / 'protocol.json').write_text('{"version":2}')
            for i in range(2):
                path = runs / f'run-{i}'
                path.mkdir()
                entry = dict(exemplar, id=path.name)
                for key in ('quality_passed_override', 'quality_passed_tasks'):
                    entry.pop(key, None)
                (path / 'entry.json').write_text(json.dumps(entry))
                (path / 'result.json').write_text(json.dumps({'appliance': {}, 'lanes': lanes}))
            out = root / 'leaderboard.json'
            out.write_text('previous valid artifact')
            with patch.object(lb, 'ROOT', root), patch.object(lb, 'RUNS_DIR', runs), \
                 patch.object(lb, 'OUT_PATH', out), patch('builtins.print'):
                self.assertEqual(lb.build(check_only=True), 1)
                self.assertEqual(lb.build(), 1)
            self.assertEqual(out.read_text(), 'previous valid artifact')

    @given(st.one_of(st.integers(1, 100), st.integers(-100, -1),
                     st.sampled_from([True, False, 0.5, '0', None])))
    def test_quality_override_is_bounded_integer_or_absent(self, override):
        compiled, errors = self.check_submission(lambda e: e.update(quality_passed_override=override))
        if override is None:
            self.assertIsNotNone(compiled)
            self.assertFalse(errors)
        else:
            self.assertIsNone(compiled)
            self.assertTrue(errors)

    @given(st.lists(st.one_of(st.none(), st.integers(0, 100)), max_size=8))
    def test_cold_cache_verification_requires_observed_zeroes(self, cached):
        row = dict(tokens_s=100, ttft_s=1, cached_tokens=cached)
        compiled, errors = self.check_submission(mutate_result=lambda r: r['lanes'].update(
            prefill={'8192': {'cold': row, 'warm_replay': row}}))
        self.assertFalse(errors)
        self.assertEqual(compiled['metrics']['cold_cache_verified'],
                         bool(cached) and all(value == 0 for value in cached))


if __name__ == '__main__':
    unittest.main()
