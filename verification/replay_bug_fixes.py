#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Run the same property example before and after each historical fix."""
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import test_properties as properties
from verification.counterexamples import module_at


CASES = [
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
