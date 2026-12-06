#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Run the same property example before and after each historical fix."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import test_properties as properties
import test_runner_properties as runner_tests
from neon import test_store as mirror_tests
from verification.counterexamples import ROOT, module_at


RECEIPT_FIX = '95b6134'

CASES = [
    ('9a1004e', 'card', properties.RunnerProperties,
     'test_portable_prefill_skip_is_not_mislabeled_as_context_failure', ([8192, 32768],)),
    ('2f7eb7c', 'field_guide', properties.C4Properties,
     'test_incomplete_streams_keep_receipts_and_cannot_be_complete', (True, True, 0, 'length', 400)),
    ('82d04aa', 'needles', properties.NeedlesProperties,
     'test_output_reserve_is_included_at_context_boundary', (128, 8, -1)),
    ('8d1730b', 'fidelity', properties.FidelityProperties,
     'test_fallback_selects_first_supported_mode_and_reuses_it', ('prompt_logprobs', 3)),
    ('3347a31', 'fidelity', properties.FidelityProperties,
     'test_fallback_selects_first_supported_mode_and_reuses_it', ('sglang_generate', 3)),
    ('0272c09', 'fidelity', properties.FidelityProperties,
     'test_memory_guard_only_applies_to_local_sglang_under_threshold', (16, True, 'localhost')),
    ('bfb41b0', 'field_guide', properties.C4Properties,
     'test_stream_receipts_respect_schedule_after_early_wake', (1, 4)),
    ('2505e63', 'needles', properties.NeedlesProperties,
     'test_unique_tokens_validate_capacity_before_sampling', (0, 1, 1)),
    ('4ac18cb', 'card', properties.SubmissionProperties, 'test_cache_counts_are_type_checked', ('cold', [False])),
    (RECEIPT_FIX, 'field_guide', properties.C4Properties,
     'test_incomplete_streams_keep_receipts_and_cannot_be_complete', (True, True, True, 'stop', 400)),
    (RECEIPT_FIX, 'field_guide', properties.C4Properties,
     'test_incomplete_streams_keep_receipts_and_cannot_be_complete', (True, True, 8, 'stop', 400.0)),
    (RECEIPT_FIX, 'lb', properties.ScoringProperties,
     'test_nll_finite_token_credit_uses_the_observed_fraction', (1, 2**54)),
    (RECEIPT_FIX, 'runner', runner_tests.RunnerBoundaryProperties,
     'test_quality_token_total_requires_all_model_turn_counts', ([8], 0, {'usage': {'completion_tokens': True}})),
    (RECEIPT_FIX, 'runner', runner_tests.RunnerBoundaryProperties,
     'test_quality_token_total_requires_all_model_turn_counts', ([8], 1, {'usage': {'completion_tokens': -1}})),
    ('7dcbd39', 'fidelity', properties.FidelityProperties,
     'test_only_numeric_representable_logprobs_contribute', ('echo', 0, False)),
    ('7dcbd39', 'fidelity', properties.FidelityProperties,
     'test_malformed_echo_slot_cannot_shift_generated_tokens_into_the_prompt', (63, None, 100)),
    ('7dcbd39', 'fidelity', properties.FidelityProperties,
     'test_malformed_prompt_usage_cannot_certify_a_fidelity_chunk', ('echo', {'prompt_tokens': -8})),
    ('7dcbd39', 'fidelity', properties.FidelityProperties,
     'test_overflow_cannot_publish_an_infinite_fidelity_measurement', (2, 'echo', True)),
    ('7dcbd39', 'fidelity', properties.FidelityProperties,
     'test_overflow_cannot_publish_an_infinite_fidelity_measurement', (2, 'echo', False)),
]

BUILDER_CASES = [
    ('fc7d132', 'test_required_fields_cannot_be_empty', ('model_display', ' \t')),
    ('fc7d132', 'test_nonfinite_metadata_cannot_pass_check_then_fail_serialization', (float('inf'),)),
    ('fc7d132', 'test_memory_tier_requires_positive_numeric_capacity', (0,)),
    ('fc7d132', 'test_nonfinite_or_negative_measurements_are_rejected', (-1.0,)),
    ('fc7d132', 'test_pass_count_cannot_exceed_total', (1, 1)),
    ('fc7d132', 'test_quality_override_is_bounded_integer_or_absent', (1,)),
    ('fc7d132', 'test_quality_override_task_names_must_exist', ({0}, {1})),
    ('aa3c022', 'test_missing_totals_and_string_counts_cannot_create_credit', (1, True)),
    ('aa3c022', 'test_fidelity_counts_are_typed_before_scoring', ('scored_tokens', 1.5)),
    ('aa3c022', 'test_group_keys_cannot_crash_package_selection', ('package', [])),
    ('aa3c022', 'test_check_and_write_reject_derived_overflow_without_touching_output', (1e308, True)),
    ('4ac18cb', 'test_boolean_measurements_are_rejected', (False,)),
    ('4ac18cb', 'test_cache_counts_are_type_checked', ('warm_replay', [0.0])),
    (RECEIPT_FIX, 'test_status_credit_requires_boolean_evidence', ('false',)),
    (RECEIPT_FIX, 'test_raw_token_samples_require_nonnegative_integers', (400.0,)),
    (RECEIPT_FIX, 'test_complete_c4_rounds_distinguish_missing_and_measured_zero_counts', (True, 20, 0)),
    (RECEIPT_FIX, 'test_complete_c4_rounds_distinguish_missing_and_measured_zero_counts', (True, 0, 20)),
    (RECEIPT_FIX, 'test_declared_c4_completion_agrees_with_that_receipts_output_cap', (400, -1, True)),
    (RECEIPT_FIX, 'test_declared_c4_completion_agrees_with_that_receipts_output_cap', (400, 1, True)),
    (RECEIPT_FIX, 'test_c4_summary_requires_a_measured_stream_to_claim_completion', (True, [], True)),
    (RECEIPT_FIX, 'test_c4_summary_requires_a_measured_stream_to_claim_completion', (False, [True], False)),
    (RECEIPT_FIX, 'test_nll_observations_require_a_mean_and_compatible_token_evidence', ('long_32k', 0, None)),
    *((RECEIPT_FIX, 'test_nll_observations_require_a_mean_and_compatible_token_evidence', (bucket, 0, 1.0))
      for bucket in ('short', 'long_32k', 'overall')),
]


def replay_c4_transport():
    test = runner_tests.RunnerBoundaryProperties()
    parent = RECEIPT_FIX + '^'
    # Isolate the capture exception from the runner incorrectly returning success once capture is repaired.
    for capture_rev, runner_rev in ((parent, parent), (RECEIPT_FIX, parent),
                                    (RECEIPT_FIX, RECEIPT_FIX), (None, None)):
        capture = module_at('field_guide.py', capture_rev is None, capture_rev)
        runner = module_at('run.py', runner_rev is None, runner_rev)
        with patch.multiple(runner_tests, field_guide=capture, runner=runner):
            check = test.test_c4_transport_keeps_raw_streams_and_reports_invalid_usage
            if capture_rev == parent:
                with test.assertRaisesRegex(AttributeError, "'str' object has no attribute 'get'"):
                    check()
                print(f'{RECEIPT_FIX} parent failed capture of scalar C4 usage')
            elif runner_rev == parent:
                with test.assertRaisesRegex(AssertionError, '0 != 1'):
                    check()
                print(f'{RECEIPT_FIX} parent runner returned success for malformed C4 usage with fixed capture')
            else:
                check()
                print(f'{runner_rev or "working tree"} passed C4 capture and runner error/receipt cases')


def replay_windows_encoding():
    if sys.platform != 'win32':
        return
    test = properties.SubmissionProperties()
    example = test.test_cli_preserves_utf8_metadata_and_writes_canonical_lf_bytes.hypothesis.inner_test
    for revision in ('bfb41b0^', 'bfb41b0', None):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'build.py'
            if revision:
                source = subprocess.check_output(['git', 'show', f'{revision}:leaderboard/build.py'], cwd=ROOT)
            else:
                source = (ROOT / 'leaderboard/build.py').read_bytes()
            path.write_bytes(source)
            with patch.object(properties.lb, '__file__', str(path)):
                if revision == 'bfb41b0^':
                    with test.assertRaises(AssertionError):
                        example(test, '\u0394\u6f22')
                    print('bfb41b0 parent rejected canonical Windows CLI output')
                else:
                    example(test, '\u0394\u6f22')
                    print(f'{revision or "working tree"} passed canonical Windows CLI output')

    runner_test = runner_tests.RunnerBoundaryProperties()
    for fix, require_lf in [('45dbf4b', False), ('60dd09b', True)]:
        for revision in (fix + '^', fix, None):
            runner = module_at('run.py', revision is None, revision)
            with patch.object(runner_tests, 'runner', runner):
                args = ('漢', 'receipt Δ', ['β', '猫'], b'\x00\xff\r\n')
                if revision == fix + '^':
                    with runner_test.assertRaises((AssertionError, UnicodeError)):
                        runner_test.assert_receipt_bundle(*args, require_lf=require_lf)
                    print(f'{fix} parent rejected Windows receipt bundle')
                else:
                    runner_test.assert_receipt_bundle(*args, require_lf=require_lf)
                    print(f'{revision or "working tree"} passed Windows receipt bundle (require_lf={require_lf})')


def replay_card_export():
    test = properties.SocialCardProperties()
    example = test.test_utf8_leaderboard_labels_reach_the_browser.hypothesis.inner_test
    for revision in ('fca77e6^', 'fca77e6', None):
        with tempfile.TemporaryDirectory() as tmp:
            if revision:
                test.generator_path = Path(tmp) / 'make_cards.py'
                test.generator_path.write_bytes(subprocess.check_output(
                    ['git', 'show', revision + ':docs/assets/make_cards.py'], cwd=ROOT))
            else:
                test.generator_path = properties.SocialCardProperties.generator_path
            if revision == 'fca77e6^':
                with test.assertRaises(AssertionError):
                    example(test, 'Δ漢<&', 'banner')
                print('fca77e6 parent failed Unicode card export')
            else:
                example(test, 'Δ漢<&', 'banner')
                print(f'{revision or "working tree"} passed Unicode card export')


def replay_mirror_validation():
    fix = '0be72f8'
    test = mirror_tests.SnapshotProperties()
    shape = test.test_snapshot_structure_requires_an_object_and_array_of_objects.hypothesis.inner_test
    counts = test.test_equal_valued_noninteger_counts_are_rejected.hypothesis.inner_test
    examples = [
        (shape, (value,), error) for value, error in [
            ({}, KeyError), ([], TypeError), (None, TypeError),
            ({'runs': {}}, AssertionError), ({'runs': ''}, AssertionError), ({'runs': [None]}, AttributeError),
        ]
    ]
    for present in (False, True):
        for key in ('run_count', 'active_run_count'):
            for as_bool in (False, True):
                examples.append((counts, (present, key, as_bool), AssertionError))
    for revision in (fix + '^', fix, None):
        store = module_at('neon/store.py', revision is None, revision)
        with patch.object(mirror_tests, 'prepare_snapshot', store.prepare_snapshot):
            store.prepare_snapshot(dict(runs=[], run_count=0, active_run_count=0))
            for example, args, error in examples:
                if revision == fix + '^':
                    with test.assertRaises(error) as failure:
                        example(test, *args)
                    print(f'{fix} parent rejected {example.__name__}{args!r}: {failure.exception}')
                else:
                    example(test, *args)
                    print(f'{revision or "working tree"} passed {example.__name__}{args!r}')


def replay_runner(fix):
    check = runner_tests.RunnerBoundaryProperties()
    for revision in (fix + '^', fix, None):
        runner = module_at('run.py', revision is None, revision)
        plan = runner.PLAN if revision is None else json.loads(subprocess.check_output(
            ['git', 'show', f'{revision}:protocol.json'], cwd=ROOT))
        # The historical runners predate two of the fixture's optional lane hooks.
        with patch.object(runner_tests, 'runner', runner), patch.multiple(
                runner, create=True, run_needles=None, measure_fidelity=None):
            fixture = runner_tests.RunnerFixture(context_limit=1048576)
            if fix == 'f2784ff':
                args = ['--lanes', 'prefill']
                status, _, _ = fixture.execute(args, plan)
                check.assertEqual(status, 0)
                shared = [([depth], 3) for depth in runner_tests.PREFILL_DEPTHS]
                check.assertEqual(fixture.prefills, shared)
                fixture.prefills.clear()
                if revision == fix + '^':
                    status, _, _ = fixture.execute([*args, '--extended'], plan)
                    check.assertEqual(status, 0)
                    check.assertEqual(fixture.prefills, shared + [([524288], 3), ([1048568], 3)])
                    result = 'extended sweep requested 524288 and 1048568 after the five shared depths'
                else:
                    with check.assertRaises(SystemExit) as rejected:
                        fixture.execute([*args, '--extended'], plan)
                    check.assertEqual(rejected.exception.code, 2)
                    check.assertFalse(fixture.prefills)
                    result = 'five shared depths through 262144; --extended rejected before any request'
            else:
                status, _, _ = fixture.execute(['--lanes', 'quality'], plan)
                check.assertEqual(status, 0)
                command, = fixture.commands
                seconds = command[command.index('--seconds') + 1]
                cap = command[command.index('--max-output-tokens') + 1]
                check.assertEqual(seconds, '180' if revision == fix + '^' else '300')
                check.assertEqual(cap, '8192')
                result = f'quality CLI received --seconds {seconds} --max-output-tokens {cap}'
            print(f'{revision or "working tree"}: {result}')


def main():
    cases = CASES + [(fix, 'lb', properties.SubmissionProperties, method, args)
                     for fix, method, args in BUILDER_CASES]
    for fix, module_name, test_class, method, args in cases:
        test = test_class(method)
        example = getattr(test, method).hypothesis.inner_test
        owner = runner_tests if module_name == 'runner' else properties
        path = {'lb': 'leaderboard/build.py', 'runner': 'run.py'}.get(module_name, module_name + '.py')
        for revision in (fix + '^', fix, None):
            module = module_at(path, revision is None, revision)
            with patch.object(owner, module_name, module):
                if revision == fix + '^':
                    with test.assertRaises(AssertionError) as failure:
                        example(test, *args)
                    message = str(failure.exception).splitlines()[0][:160]
                    print(f'{fix} parent rejected {method}: {message}')
                else:
                    example(test, *args)
                    print(f'{revision or "working tree"} passed {method}')
    for fix in ('f2784ff', '185193b'):
        replay_runner(fix)
    replay_c4_transport()
    replay_windows_encoding()
    replay_card_export()
    replay_mirror_validation()
    publication = properties.PublishedSnapshotTest()
    for fix in ('59de0fd', 'd0a2fcd'):
        with publication.assertRaises(AssertionError) as failure:
            publication.assert_published_history(fix + '^')
        print(f'{fix} parent rejected: {str(failure.exception).splitlines()[0]}')
        publication.assert_published_history(fix)
        print(f'{fix} passed publication history')
    publication.assert_published_history()
    print('working tree passed publication history')


if __name__ == '__main__':
    main()
