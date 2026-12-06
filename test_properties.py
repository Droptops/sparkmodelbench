# SPDX-License-Identifier: AGPL-3.0-only
"""Generated regression contracts. Run: .venv/bin/python -m unittest test_properties.

Domains are explicit: these tests explore finite valid metrics and mocked protocol
responses, not real engines. Historical provenance is in docs/bug-history.md.
"""
import copy
import io
import json
import math
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import re
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from hypothesis import example, given, settings, strategies as st

import card
import fidelity
import field_guide
from leaderboard import build as lb
import needles
from verification.counterexamples import build_family_fixture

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
    @given(st.integers(-100, 100), st.integers(1, 40), st.integers(1, 100))
    def test_unique_tokens_validate_capacity_before_sampling(self, lo, capacity, excess):
        rng = random.Random(0)
        hi = lo + capacity - 1
        for count in (-excess, capacity + excess):
            with patch.object(rng, 'randint', side_effect=AssertionError('unexpected sampling')), \
                 self.assertRaises(ValueError):
                needles._unique_tokens(rng, count, 'k', lo, hi, 6)
        for count in (0, capacity):
            tokens = needles._unique_tokens(rng, count, 'k', lo, hi, 6)
            self.assertEqual(len(set(tokens)), count)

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
    def score_response(self, mode, values, usage, generated=-999, skip=0):
        if mode == 'echo':
            data = {'choices': [{'logprobs': {'token_logprobs': [*values, generated]}}]}
        elif mode == 'prompt_logprobs':
            data = {'prompt_logprobs': [{'7': {'logprob': value}} for value in values]}
        else:
            data = {'meta_info': {'input_token_logprobs': [[value, 7] for value in values]}}
        data['usage'] = usage
        with patch.object(fidelity.urllib.request, 'urlopen', return_value=io.BytesIO(json.dumps(data).encode())):
            return fidelity._score_chunk('http://fixture', 'm', '', 'text', skip, api_mode=mode)

    @given(st.sampled_from(['echo', 'prompt_logprobs', 'sglang_generate']), st.integers(0, 64),
           st.sampled_from([False, True, '0', -(10**400), 10**400]))
    @example('echo', 0, False)
    def test_only_numeric_representable_logprobs_contribute(self, mode, good, invalid):
        result = self.score_response(mode, [-1] * good + [invalid] * (64 - good), {'prompt_tokens': 64})
        if good < 32:
            self.assertIn('unsupported', result)
        else:
            self.assertEqual((result['scored_tokens'], result['non_finite'], result['mean_nll']), (good, 64 - good, 1))

    @given(st.integers(0, 63), st.sampled_from([None, False, 'missing']), st.integers(2, 1000))
    @example(63, None, 100)
    def test_malformed_echo_slot_cannot_shift_generated_tokens_into_the_prompt(self, position, malformed, loss):
        content = [{'logprob': -1} for _ in range(64)]
        content[position] = malformed
        data = {'choices': [{'logprobs': {'content': [*content, {'logprob': -loss}]}}], 'usage': {'prompt_tokens': 64}}
        with patch.object(fidelity.urllib.request, 'urlopen', return_value=io.BytesIO(json.dumps(data).encode())):
            result = fidelity._score_chunk('http://fixture', 'm', '', 'text', 0)
        self.assertEqual((result['scored_tokens'], result['mean_nll']), (63, 1.0))

    @given(st.sampled_from(['echo', 'prompt_logprobs', 'sglang_generate']),
           st.sampled_from([{'prompt_tokens': -8}, {'prompt_tokens': False}, {'prompt_tokens': 0},
                            {'prompt_tokens': 64.0}, 'bad', [], False]))
    def test_malformed_prompt_usage_cannot_certify_a_fidelity_chunk(self, mode, usage):
        self.assertIn('unsupported', self.score_response(mode, [-1] * 64, usage))

    @given(st.integers(2, 10), st.sampled_from(['echo', 'prompt_logprobs', 'sglang_generate']), st.booleans())
    def test_overflow_cannot_publish_an_infinite_fidelity_measurement(self, chunks, mode, overflows_chunk):
        loss = 1e308 if overflows_chunk else 2e306
        row = self.score_response(mode, [-loss] * 64, {'prompt_tokens': 64})
        if overflows_chunk:
            self.assertIn('unsupported', row)
            return
        summary = fidelity._aggregate([row] * chunks)
        self.assertTrue(math.isclose(summary['mean_nll'], loss, rel_tol=1e-12),
                        f"aggregate mean {summary['mean_nll']} for identical losses of {loss}")
        json.dumps(summary, allow_nan=False)

    def test_readme_short_chunk_counts_match_frozen_corpus(self):
        count = len(json.loads((ROOT / 'fidelity_corpus.json').read_bytes())['short'])
        readme = (ROOT / 'README.md').read_text(encoding='utf-8')
        numbers = re.findall(r'\b(\d+)(?:-chunks?\s+short\b|\s+short(?:\s+[\w/-]+){0,2}\s+chunks?\b)',
                             readme, re.IGNORECASE)
        self.assertTrue(numbers, 'No short-corpus count found in README')
        self.assertEqual([int(number) for number in numbers], [count] * len(numbers))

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
        result = self.score_response(mode, values, {'prompt_tokens': len(values)}, generated, skip=32)
        self.assertEqual(result['scored_tokens'], len(values) - 32)
        self.assertAlmostEqual(result['mean_nll'], -sum(values[32:]) / (len(values) - 32), places=5)
        self.assertGreaterEqual(result['mean_nll'], 0)
        self.assertTrue(math.isfinite(result['ppl']))

    @given(st.sampled_from(['echo', 'prompt_logprobs', 'sglang_generate']), st.integers(1, 8))
    def test_fallback_selects_first_supported_mode_and_reuses_it(self, supported, chunks):
        modes = ['echo', 'prompt_logprobs', 'sglang_generate']
        seen = []
        replies = {
            'echo': {'choices': [{'logprobs': {'token_logprobs': [-1] * 64}}]},
            'prompt_logprobs': {'prompt_logprobs': [{'7': {'logprob': -1}}] * 64},
            'sglang_generate': {'meta_info': {'input_token_logprobs': [[-1, 7, 'x']] * 64}},
        }

        def respond(request, timeout):
            body = json.loads(request.data)
            if request.full_url.endswith('/generate'):
                self.assertIs(body['return_logprob'], True)
                mode = 'sglang_generate'
            else:
                self.assertTrue(request.full_url.endswith('/v1/completions'))
                mode = 'echo' if body.get('echo') else 'prompt_logprobs'
                self.assertEqual(body['logprobs'] if mode == 'echo' else body['prompt_logprobs'],
                                 1 if mode == 'echo' else 0)
            seen.append(mode)
            data = dict(replies[mode], usage={'prompt_tokens': 64}) if mode == supported else {}
            return io.BytesIO(json.dumps(data).encode())
        with tempfile.TemporaryDirectory() as tmp:
            corpus = Path(tmp) / 'corpus.json'
            corpus.write_text(json.dumps({'short': [dict(id=str(i), category='code', text='text')
                                                     for i in range(chunks)]}))
            with patch.object(fidelity.urllib.request, 'urlopen', side_effect=respond):
                summary, raw = fidelity.measure_fidelity('http://fixture', 'm', '', corpus, 0, False, {})
        self.assertTrue(summary['supported'])
        self.assertEqual(summary['api_mode'], supported)
        self.assertEqual(seen, modes[:modes.index(supported) + 1] + [supported] * (chunks - 1))
        self.assertEqual(len(raw['chunks']), chunks)

    @given(st.floats(0, 80, allow_nan=False, allow_infinity=False), st.booleans(),
           st.sampled_from(['localhost', '127.0.0.1', '[::1]', 'remote.example']))
    def test_memory_guard_only_applies_to_local_sglang_under_threshold(self, available, sglang, host):
        short = dict(id='a', category='code', text='short')
        long = dict(id='b', category='code', text='long')
        measurement = dict(prompt_tokens=64, scored_tokens=32, nll_sum=32, mean_nll=1,
                           ppl=math.e, non_finite=0, wall_s=1)
        with tempfile.TemporaryDirectory() as tmp:
            corpus = Path(tmp) / 'corpus.json'
            corpus.write_text(json.dumps({'short': [short], 'long_32k': long}))
            with patch.object(fidelity, '_local_mem_available_gib', return_value=available, create=True), \
                 patch.object(fidelity, '_is_sglang_server', return_value=sglang, create=True), \
                 patch.object(fidelity, '_score_chunk', return_value=measurement) as score:
                summary, raw = fidelity.measure_fidelity(f'http://{host}:8000', 'm', '', corpus, 0, False, {})
        guarded = host != 'remote.example' and sglang and available < 40
        expected = ['short'] if guarded else ['short', 'long']
        self.assertEqual([call.args[3] for call in score.call_args_list], expected)
        self.assertEqual([row['id'] for row in raw['chunks']], ['a'] if guarded else ['a', 'b'])
        self.assertEqual('skip' in summary['long_32k'], guarded)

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
    @given(interval=st.integers(1, 8), eighths=st.integers(1, 7))
    def test_stream_receipts_respect_schedule_after_early_wake(self, interval, eighths):
        clock = threading.local()

        def elapsed():
            return getattr(clock, 'elapsed', 0)

        def sleep(duration):
            # Each real worker returns early from its first sleep. The next sleep
            # completes the rest of the requested interval.
            clock.elapsed = elapsed() + duration * (eighths / 8 if elapsed() == 0 else 1)

        with patch.object(field_guide, 'time', SimpleNamespace(monotonic=elapsed, sleep=sleep)), \
             patch.object(field_guide.urllib.request, 'urlopen', side_effect=lambda *a, **kw: io.BytesIO(b'')):
            result = field_guide.capture('http://fixture', 'm', '', 'salt',
                                         dict(depth=12, interval_s=interval, output=400), False)
        self.assertEqual([r['start_s'] for r in result['requests']], [i * interval for i in range(4)])

    @given(epoch=st.integers(0, 2**32), scheduled=st.integers(1, 128),
           early_ticks=st.lists(st.integers(0, 127), min_size=2, max_size=8),
           late_ticks=st.integers(0, 16))
    def test_staggered_start_waits_through_early_wakes(self, epoch, scheduled, early_ticks, late_ticks):
        early = [scheduled * tick / 128 for tick in sorted(early_ticks)]
        actual = scheduled + late_ticks / 128
        readings = [epoch + elapsed for elapsed in [*early, actual]]
        with patch.object(field_guide.time, 'monotonic', side_effect=readings), \
             patch.object(field_guide.time, 'sleep') as sleep:
            self.assertEqual(field_guide._wait_for_start(epoch, scheduled), actual)
        self.assertEqual([args[0] for args, _ in sleep.call_args_list], [scheduled - t for t in early])

    @given(done=st.booleans(), visible=st.booleans(),
           prompts=st.one_of(st.integers(0, 2), st.sampled_from([None, True, '2', 1.5])),
           finish=st.sampled_from(['stop', 'length', None, 'error']),
           tokens=st.one_of(st.integers(399, 401), st.sampled_from([400.0, '400', None])))
    @example(done=True, visible=True, prompts=0, finish='length', tokens=400)
    @example(done=True, visible=True, prompts=True, finish='stop', tokens=400.0)
    @example(done=True, visible=True, prompts='2', finish='stop', tokens=400)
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
        expected = (done and visible and type(prompts) is int and prompts > 0 and
                    finish in ('stop', 'length') and type(tokens) is int and tokens == 400)
        self.assertEqual(result['complete'], expected)
        self.assertEqual(len(result['requests']), 4)
        self.assertEqual(len({r['prompt_sha256'] for r in result['requests']}), 4)
        for receipt in result['requests']:
            self.assertEqual(receipt['complete'], expected)
            self.assertEqual(receipt['usage']['completion_tokens'], tokens)
            self.assertGreaterEqual(receipt['start_s'], receipt['scheduled_s'])


class ScoringProperties(unittest.TestCase):
    @given(st.integers(1, 2**60), st.integers(0, 2**60))
    @example(1, 2**54)
    def test_nll_finite_token_credit_uses_the_observed_fraction(self, scored, rejected):
        from fractions import Fraction
        credit = lb._nll_bucket_score(1.0, 1.0, non_finite=rejected, scored_tokens=scored)
        self.assertEqual(credit, float(Fraction(4 * scored, scored + rejected)))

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

    @given(st.lists(st.tuples(st.integers(1, 100), st.integers(1, 10)), min_size=2, max_size=5),
           st.integers(101, 10000), st.integers(11, 100))
    def test_disjoint_family_and_display_preserve_published_runs(self, measurements, speed_b, nll_b):
        family_a = [(f'a-{i}', 'A', 'Display A', speed, nll)
                    for i, (speed, nll) in enumerate(measurements)]
        before = build_family_fixture(lb, family_a)
        after = build_family_fixture(lb, [*family_a, ('b', 'B', 'Display B', speed_b, nll_b)])
        self.assertEqual(set(before['model_families']), {'A'})
        self.assertEqual(set(after['model_families']), {'A', 'B'})
        self.assertEqual(before['run_count'], len(family_a))
        self.assertEqual(after['run_count'], len(family_a) + 1)
        # The single current package sets its family's decode anchor and earns full credit.
        winner, = [row for row in before['runs'] if row['is_current_best']]
        self.assertEqual(before['family_anchors']['A']['best_decode_gm'],
                         winner['metrics']['decode']['code']['tokens_s'])
        self.assertEqual(winner['composite']['pillars']['decode'], lb.SCORING_WEIGHTS['decode'])
        self.assertEqual(before['family_anchors']['A'], after['family_anchors']['A'])
        self.assertEqual(before['fidelity_anchors']['Display A'], after['fidelity_anchors']['Display A'])
        # Full published rows include scores, winner and archive links, and their relative order.
        self.assertEqual(before['runs'], [row for row in after['runs'] if row['model_family'] == 'A'])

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
        rendered = card.render(result)
        self.assertIn('Skipped on this chat-only endpoint', rendered)
        self.assertNotIn('Outside the declared context limit', rendered)


class ReceiptProperties(unittest.TestCase):
    def test_fidelity_and_needle_sidecars_match_the_primary_result(self):
        for result_file in (ROOT / 'leaderboard/runs').glob('*/result.json'):
            lanes = json.loads(result_file.read_bytes())['lanes']
            for lane in ('fidelity', 'needles'):
                sidecar = result_file.with_name(lane + '.json')
                if sidecar.is_file() and lane in lanes:
                    with self.subTest(run=result_file.parent.name, lane=lane):
                        self.assertEqual(json.loads(sidecar.read_bytes())['summary'], lanes[lane])

    def test_verified_quantized_derivatives_cannot_be_labeled_official_lossless(self):
        # The two pinned model cards in docs/bug-history.md identify these derivatives.
        derivatives = {
            ('RadixArk/Qwen4-35B-A3B-NVFP4', '7d83fac3c8f038eebf69d6373e332853fb5001a7'),
            ('Enntity/Qwen4-35B-A3B-NVFP4', '1b897f6298f069b4c738eed6fb00499cdb82ea90'),
        }
        for entry_file in (ROOT / 'leaderboard/runs').glob('*/entry.json'):
            appliance = json.loads(entry_file.with_name('result.json').read_bytes())['appliance']
            if (appliance.get('model'), appliance.get('model_revision')) in derivatives:
                with self.subTest(run=entry_file.parent.name):
                    self.assertNotEqual(json.loads(entry_file.read_bytes())['fidelity'], 'lossless')

    def test_explicit_unedited_quality_counts_match_artifact_verdicts(self):
        pattern = r'\b(\d+)\s*/\s*(\d+)\s+(?:artifacts passed grading|RigMark Quality in the full unedited run)\b'
        for entry_file in (ROOT / 'leaderboard/runs').glob('*/entry.json'):
            notes = json.loads(entry_file.read_bytes()).get('notes', '')
            for passed, total in re.findall(pattern, notes, re.IGNORECASE):
                quality = json.loads(entry_file.with_name('result.json').read_bytes())['lanes']['quality']
                with self.subTest(run=entry_file.parent.name):
                    self.assertEqual((int(passed), int(total)),
                                     (sum(task['passed'] for task in quality.values()), len(quality)))


class SocialCardProperties(unittest.TestCase):
    generator_path = ROOT / "docs" / "assets" / "make_cards.py"

    @settings(max_examples=10)
    @given(st.text(alphabet="aA09éΔ漢𐐀<&", min_size=1, max_size=16),
           st.sampled_from(["banner", "social"]))
    @example("Δ漢<&", "banner")
    @example("𐐀<&", "social")
    def test_utf8_leaderboard_labels_reach_the_browser(self, family, variant):
        import html
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder) / "data.json"
            output = Path(folder) / "input.html"
            data.write_text(json.dumps({"tiers": [], "run_count": 1, "runs": [{
                "id": "sample", "model_family": family, "engine_display": family,
                "tp_tier": "tp1", "composite": {"total": 1, "pillars": {}}
            }]}, ensure_ascii=False), encoding="utf-8")
            # Capture the real staged HTML at the browser boundary. A C locale
            # and disabled UTF-8 mode expose reliance on implicit text encodings.
            probe = """
import shutil, sys
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit
from urllib.request import url2pathname
source, data, out, variant = sys.argv[1:]
sys.path.insert(0, str(Path(source).parent))
import make_cards as cards
cards.DATA_PATH = Path(data)
def capture(cmd, **kwargs):
    shutil.copyfile(url2pathname(urlsplit(cmd[-1]).path), out)
with patch('subprocess.run', capture):
    document = cards.render_html(variant, cards.load_summary(), 'data:,')
    cards.screenshot('chrome', document, out, 1280, 640)
"""
            env = dict(os.environ, PYTHONUTF8="0", PYTHONCOERCECLOCALE="0", LC_ALL="C")
            result = subprocess.run([sys.executable, "-c", probe, str(self.generator_path),
                                     str(data), str(output), variant], env=env, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr.decode("ascii", errors="backslashreplace"))
            document = output.read_bytes().decode("utf-8")
            self.assertIn(f'<strong class="lb-fam">{html.escape(family)}</strong>', document)
            self.assertIn("Needles &amp; ΔNLL", document)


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

    @settings(max_examples=16)
    @given(st.one_of(st.booleans(), st.none(), st.integers(-2, 2), st.text(max_size=8),
                     st.lists(st.integers(), max_size=2)))
    @example("false")
    def test_status_credit_requires_boolean_evidence(self, value):
        cases = [
            ({"portable": value}, lambda r: r["portable"]),
            ({"lanes": {"quality": {"q": {"passed": value}}}}, lambda r: r["metrics"]["quality"]["tasks"][0]["passed"]),
            ({"lanes": {"quality": {"q": {"finished": value}}}}, lambda r: r["metrics"]["quality"]["tasks"][0]["finished"]),
            ({"lanes": {"c4": {"1": {"complete": value, "streams": [{}]}}}}, lambda r: r["metrics"]["c4"]["all_complete"]),
            ({"lanes": {"fidelity": {"supported": value}}}, lambda r: r["metrics"]["fidelity"]["supported"]),
        ]
        for fields, read in cases:
            run, errors = self.check_submission(mutate_result=lambda r: r.update(fields))
            if type(value) is bool or value is None:
                self.assertFalse(errors)
                self.assertIs(read(run), value is True)
            else:
                self.assertIsNone(run)
                self.assertTrue(errors)

    @settings(max_examples=16)
    @given(st.one_of(st.booleans(), st.floats(allow_nan=False, allow_infinity=False),
                     st.integers(max_value=-1), st.text(max_size=8)))
    @example(True)
    @example(400.0)
    def test_raw_token_samples_require_nonnegative_integers(self, value):
        lanes = [{"decode": {"code": {"output_tokens": [value]}}}, {"quality": {"q": {"tokens": value}}}]
        for round_name in ("warmup", "1"):
            for field in ("prompt_tokens", "completion_tokens"):
                lanes.append({"c4": {round_name: {"streams": [{"usage": {field: value}}]}}})
        for lane in lanes:
            run, errors = self.check_submission(mutate_result=lambda r: r.update(lanes=lane))
            self.assertIsNone(run)
            self.assertTrue(errors)

    @given(st.booleans(), st.one_of(st.none(), st.integers(0, 400)),
           st.one_of(st.none(), st.integers(0, 400)))
    @example(True, 20, 0)
    @example(True, None, None)
    @example(False, 0, 0)
    def test_complete_c4_rounds_distinguish_missing_and_measured_zero_counts(self, complete, prompts, tokens):
        row = {"complete": complete, "streams": [{"usage": {"prompt_tokens": prompts, "completion_tokens": tokens}}]}
        run, errors = self.check_submission(mutate_result=lambda r: r["lanes"].update(c4={"1": row}))
        if complete and (prompts == 0 or tokens == 0):
            self.assertIsNone(run)
            self.assertTrue(errors)
        else:
            self.assertFalse(errors)
            self.assertEqual(run["metrics"]["c4"]["token_completion_rate"], complete if tokens is None else tokens >= 350)

    @given(st.integers(1, 8192), st.sampled_from([-1, 0, 1]), st.booleans())
    @example(400, -1, True)
    def test_declared_c4_completion_agrees_with_that_receipts_output_cap(self, cap, offset, complete):
        count = cap + offset
        row = {"complete": complete, "streams": [{"usage": {"prompt_tokens": 8, "completion_tokens": count}}]}
        run, errors = self.check_submission(mutate_result=lambda r:
            r.update(protocol={"c4": {"output": cap}}, lanes={"c4": {"1": row}}))
        self.assertEqual(run is None, complete and count != cap)
        self.assertEqual(bool(errors), run is None)

    @given(st.booleans(), st.lists(st.booleans(), max_size=4), st.booleans())
    @example(True, [], True)
    @example(False, [True], False)
    def test_c4_summary_requires_a_measured_stream_to_claim_completion(self, warmup, measured, has_streams):
        rounds = {"warmup": {"complete": True, "streams": [{}]}} if warmup else {}
        for i, complete in enumerate(measured):
            rounds[str(i)] = {"complete": complete, "wall_s": 1, "streams": [{}] if has_streams else []}
        run, errors = self.check_submission(mutate_result=lambda r: r["lanes"].update(c4=rounds))
        if any(measured) and not has_streams:
            self.assertTrue(errors)
            self.assertIsNone(run)
        elif rounds:
            self.assertFalse(errors)
            self.assertEqual(run["metrics"]["c4"]["all_complete"], bool(measured) and all(measured) and has_streams)
        else:
            self.assertFalse(errors)
            self.assertIsNone(run["metrics"]["c4"])

    @given(st.sampled_from(["short", "long_32k", "overall"]),
           st.one_of(st.none(), st.integers(0, 10)), st.one_of(st.none(), st.floats(0, 10)))
    @example("long_32k", 0, None)
    @example("long_32k", 0, 1.0)
    def test_nll_observations_require_a_mean_and_compatible_token_evidence(self, name, count, mean):
        lane = {"supported": True, name: {"scored_tokens": count, "mean_nll": mean}}
        run, errors = self.check_submission(mutate_result=lambda r: r["lanes"].update(fidelity=lane))
        if count == 0 and mean is not None:
            self.assertIsNone(run)
            self.assertTrue(errors)
        else:
            self.assertFalse(errors)
            if name == "long_32k":
                self.assertEqual(run["metrics"]["fidelity"]["long_32k_status"] == "verified", mean is not None)

    @given(st.lists(st.integers(0, 100_000), max_size=12),
           st.lists(st.integers(0, 100_000), max_size=12))
    @example([1249, 1349], [160, 160, 160])
    @example([], [])
    def test_c4_median_and_quality_total_use_raw_wall_times(self, round_ticks, task_ticks):
        from statistics import median

        round_walls = [ticks / 10_000 for ticks in round_ticks]
        task_walls = [ticks / 10_000 for ticks in task_ticks]
        c4 = {'warmup': {'wall_s': 1000}, 'untimed': {}}
        c4.update({str(i): {'wall_s': wall} for i, wall in enumerate(round_walls)})
        quality = {str(i): {'wall_s': wall} for i, wall in enumerate(task_walls)}
        run, errors = self.check_submission(mutate_result=lambda r: r['lanes'].update(c4=c4, quality=quality))
        self.assertFalse(errors)

        expected_median = round(median(round_walls), 2) if round_walls else None
        total = 0.0
        for wall in task_walls:
            total += wall
        self.assertEqual(run['metrics']['c4']['median_wall_s'], expected_median)
        self.assertEqual(run['metrics']['quality']['total_wall_s'], round(total, 1) if task_walls else None)

    @given(st.lists(st.tuples(st.booleans(), st.booleans()), min_size=1, max_size=16))
    def test_artifact_verdicts_are_independent_of_conversation_completion(self, outcomes):
        tasks = {f'task-{i}': dict(passed=passed, finished=finished)
                 for i, (passed, finished) in enumerate(outcomes)}
        run, errors = self.check_submission(mutate_result=lambda r: r['lanes'].update(quality=tasks))
        self.assertFalse(errors)
        summary = run['metrics']['quality']
        self.assertEqual(summary['passed'], sum(passed for passed, _ in outcomes))
        self.assertEqual(summary['raw_passed'], summary['passed'])
        self.assertEqual({row['task']: (row['passed'], row['finished']) for row in summary['tasks']},
                         {name: (task['passed'], task['finished']) for name, task in tasks.items()})

    @given(st.text(st.characters(min_codepoint=128, exclude_categories=('Cs',)), min_size=1, max_size=12))
    @settings(max_examples=20)
    def test_cli_preserves_utf8_metadata_and_writes_canonical_lf_bytes(self, suffix):
        label = 'Spark ' + suffix
        entry = dict(id='fixture', date='2026-12-06', model_family='family', model_display=label,
                     engine_display='engine', engine_vendor='vendor', hardware_short=label,
                     hardware_group=label, precision_short='BF16', fidelity='lossless', provenance='community')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / 'leaderboard/build.py'
            run = script.parent / 'runs/fixture'
            run.mkdir(parents=True)
            shutil.copyfile(lb.__file__, script)
            (run / 'entry.json').write_bytes(json.dumps(entry, ensure_ascii=False).encode('utf-8'))
            (run / 'result.json').write_bytes(b'{"appliance":{},"lanes":{}}')
            (root / 'protocol.json').write_bytes(b'{"version":2}')
            out = root / 'site/data/leaderboard.json'
            out.parent.mkdir(parents=True)
            out.write_bytes(b'previous')
            command = [sys.executable, '-X', 'utf8=0', str(script)]
            for args in (['--check'], []):
                result = subprocess.run(command + args, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                if args:
                    self.assertEqual(out.read_bytes(), b'previous')
            raw = out.read_bytes()
        payload = json.loads(raw.decode('utf-8'))
        self.assertEqual(payload['hardware_groups'], [label])
        self.assertEqual(payload['runs'][0]['model_display'], label)
        self.assertEqual(payload['runs'][0]['hardware_short'], label)
        self.assertEqual(raw, (json.dumps(payload, indent=2, allow_nan=False) + '\n').encode('utf-8'))

    @given(st.sampled_from(lb.REQUIRED_ENTRY_FIELDS), st.sampled_from([None, '', ' \t', False, True, 1]))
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

    @given(st.one_of(st.integers(-1024, 1024), st.floats(-1024, 1024), st.booleans(), st.none(), st.text()))
    def test_memory_tier_requires_positive_numeric_capacity(self, capacity):
        run, errors = self.check_submission(lambda entry: entry.update(min_memory_gb=capacity))
        if type(capacity) in (int, float) and capacity > 0:
            self.assertFalse(errors)
            self.assertEqual(run['min_memory_gb'], capacity)
        else:
            self.assertIsNone(run)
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

    @given(st.sets(st.integers(0, 9), min_size=1), st.sets(st.integers(0, 10)))
    def test_quality_override_task_names_must_exist(self, task_ids, selected):
        tasks = {f'task-{i}': {'passed': False} for i in task_ids}
        run, errors = self.check_submission(
            lambda entry: entry.update(quality_passed_tasks=[f'task-{i}' for i in sorted(selected)]),
            lambda result: result['lanes'].update(quality=tasks))
        if selected <= task_ids:
            self.assertFalse(errors)
            effective = {row['task'] for row in run['metrics']['quality']['tasks'] if row['passed']}
            self.assertEqual(effective, {f'task-{i}' for i in selected})
        else:
            self.assertIsNone(run)
            self.assertTrue(errors)

    @given(st.lists(st.one_of(st.none(), st.integers(0, 100)), max_size=8))
    def test_cold_cache_verification_requires_observed_zeroes(self, cached):
        row = dict(tokens_s=100, ttft_s=1, cached_tokens=cached)
        compiled, errors = self.check_submission(mutate_result=lambda r: r['lanes'].update(
            prefill={'8192': {'cold': row, 'warm_replay': row}}))
        self.assertFalse(errors)
        self.assertEqual(compiled['metrics']['cold_cache_verified'],
                         bool(cached) and all(value == 0 for value in cached))

    @given(st.booleans())
    def test_boolean_measurements_are_rejected(self, boolean):
        run, errors = self.check_submission(mutate_result=lambda r: r['lanes'].update(
            decode={'code': {'tokens_s': boolean}}))
        self.assertIsNone(run)
        self.assertTrue(errors)

    @given(st.sampled_from(['cold', 'warm_replay']), st.sampled_from([False, [False], [0.0], '0', {}]))
    def test_cache_counts_are_type_checked(self, phase, bad_counts):
        row = dict(ttft_s=1.2, tokens_s=123, cached_tokens=[0])
        prefill = {'8192': {'cold': dict(row), 'warm_replay': dict(row)}}
        prefill['8192'][phase]['cached_tokens'] = bad_counts
        run, errors = self.check_submission(mutate_result=lambda r: r['lanes'].update(prefill=prefill))
        self.assertIsNone(run)
        self.assertTrue(errors)
        if phase == 'cold':
            result = dict(model='test', appliance=dict(hardware='cpu', serving_engine='fixture'),
                          suite='abc', comparison_id='one', portable=False, errors={}, lanes={'prefill': prefill})
            self.assertIn('unverified', card.render(result))


def json_token_sequences():
    strings = st.tuples(st.text(' ab"\\/\n\té漢🧪', max_size=12), st.booleans()).map(
        lambda pair: json.dumps(pair[0], ensure_ascii=pair[1]))
    numbers = st.from_regex(r'-?(0|[1-9][0-9]{0,4})(\.[0-9]{1,4})?([eE][+-]?[0-9]{1,2})?', fullmatch=True)
    scalar = st.one_of(strings, numbers, st.sampled_from(['true', 'false', 'null'])).map(lambda token: [token])

    def enclose(start, entries, end):
        tokens = [start]
        for i, entry in enumerate(entries):
            if i:
                tokens.append(',')
            tokens.extend(entry)
        return [*tokens, end]

    def containers(children):
        members = st.tuples(strings, children).map(lambda pair: [pair[0], ':', *pair[1]])
        return st.one_of(st.lists(children, max_size=4).map(lambda xs: enclose('[', xs, ']')),
                         st.lists(members, max_size=4).map(lambda xs: enclose('{', xs, '}')))

    return st.recursive(scalar, containers, max_leaves=16)


class PublishedSnapshotTest(unittest.TestCase):
    @given(json_token_sequences(), st.lists(st.text(' \t\r\n', max_size=5), min_size=1, max_size=10))
    @example(['{', '" spaced key "', ':', '[', r'"quote=\" backslash=\\ slash=\/ literal=é escaped=\u00E9"',
              ',', '{', '"n"', ':', '-0.000e+00', '}', ',', '-0', ',', '12E-02', ']', '}'], ['\r\n', ' \t'])
    def test_pages_compaction_preserves_json_tokens(self, tokens, whitespace):
        from scripts.stage_pages import compact_json

        source = ''.join(whitespace[i % len(whitespace)] + token for i, token in enumerate(tokens)) + whitespace[-1]
        compact = compact_json(source.encode('utf-8'))
        self.assertEqual(compact, ''.join(tokens).encode('utf-8'))
        self.assertEqual(compact_json(compact), compact)

    def assert_published_history(self, revision=None):
        def git(*args):
            return subprocess.check_output(['git', *args], cwd=ROOT, encoding='utf-8')

        artifact = 'site/data/leaderboard.json'
        previous = set()
        for rev in git('rev-list', '--first-parent', revision or 'HEAD', '--', artifact).splitlines():
            snapshot = json.loads(git('show', f'{rev}:{artifact}'))
            previous.update(row['id'] for row in snapshot['runs'])
        if revision:
            files = git('ls-tree', '-r', '--name-only', revision, '--', 'leaderboard/runs').splitlines()
            current = {Path(path).parent.name for path in files if path.endswith('/entry.json')}
            compiled = json.loads(git('show', f'{revision}:{artifact}'))
        else:
            current = {path.parent.name for path in (ROOT / 'leaderboard/runs').glob('*/entry.json')}
            compiled = json.loads((ROOT / artifact).read_bytes())
        self.assertEqual(sorted(previous - current), [], 'previously published runs missing from sources')
        self.assertCountEqual(current, [run['id'] for run in compiled['runs']])

    def test_every_submitted_run_is_in_the_sources_and_published_once(self):
        self.assert_published_history()

    def test_rebuilds_frozen_v6_leaderboard_byte_for_byte(self):
        revision = 'd0a2fcda3cc0ac3bc47c1624867996a485964f63'
        inputs = subprocess.check_output(['git', 'archive', '--format=zip', revision,
                                          'protocol.json', 'leaderboard/runs'], cwd=ROOT)
        expected = subprocess.check_output(['git', 'show', f'{revision}:site/data/leaderboard.json'], cwd=ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with ZipFile(io.BytesIO(inputs)) as archive:
                archive.extractall(root)
            output = root / 'leaderboard.json'
            with patch.object(lb, 'ROOT', root), patch.object(lb, 'RUNS_DIR', root / 'leaderboard/runs'), \
                 patch.object(lb, 'OUT_PATH', output), patch('builtins.print'):
                self.assertEqual(lb.build(check_only=True), 0)
                self.assertFalse(output.exists())
                self.assertEqual(lb.build(), 0)
            self.assertTrue(output.read_bytes() == expected, f'compiled bytes differ from {revision}')


if __name__ == '__main__':
    unittest.main()
