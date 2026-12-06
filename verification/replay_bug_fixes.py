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
from verification.counterexamples import ROOT, module_at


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
]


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
        for revision in (fix + '^', fix, None):
            path = 'leaderboard/build.py' if module_name == 'lb' else module_name + '.py'
            module = module_at(path, revision is None, revision)
            with patch.object(properties, module_name, module):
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
    replay_windows_encoding()
    replay_card_export()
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
