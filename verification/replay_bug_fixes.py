#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Run the same property example before and after each historical fix."""
import json
import subprocess
import sys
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
]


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
    for fix, module_name, test_class, method, args in CASES:
        test = test_class(method)
        example = getattr(test, method).hypothesis.inner_test
        for revision in (fix + '^', fix, None):
            module = module_at(module_name + '.py', revision is None, revision)
            with patch.object(properties, module_name, module):
                if revision == fix + '^':
                    with test.assertRaises(AssertionError) as failure:
                        example(test, *args)
                    print(f'{fix} parent rejected: {str(failure.exception).splitlines()[0]}')
                else:
                    example(test, *args)
                    print(f'{revision or "working tree"} passed {method}')
    for fix in ('f2784ff', '185193b'):
        replay_runner(fix)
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
