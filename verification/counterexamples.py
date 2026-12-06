#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Reproduce audit counterexamples, never call a serving endpoint.

Default uses the audited baseline Git objects so future fixes do not erase the
witnesses. --working-tree instead reports current behavior without requiring a
bug to remain present. A shallow checkout must include baseline d0a2fcd.
"""
import argparse
from contextlib import redirect_stdout
import copy
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import types
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BASELINE = "d0a2fcd"


def module_at(path, working_tree, revision=BASELINE):
    source = (ROOT / path).read_text(encoding="utf-8") if working_tree else subprocess.check_output(
        ["git", "show", f"{revision}:{path}"], cwd=ROOT, encoding="utf-8")
    module = types.ModuleType("audit_" + path.replace("/", "_"))
    module.__file__ = str(ROOT / path)
    exec(compile(source, module.__file__, "exec"), module.__dict__)
    return module


def metrics(passed=0, total=12, decode=None, concurrency=None):
    return dict(quality=dict(passed=passed, total=total), gates_passed=15,
                gates_total=15, needles=None, fidelity=None, c4=None, prefill={},
                decode={"code": {"tokens_s": decode}} if decode else {},
                concurrency={"8": {"aggregate_tokens_s": concurrency}} if concurrency else {})


def build_family_fixture(builder, samples):
    """Compile synthetic (run ID, family, display, decode speed, short NLL) receipts."""
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        runs = root / "runs"
        output = root / "leaderboard.json"
        (root / "protocol.json").write_text('{"version":2}')
        for run_id, family, display, speed, nll in samples:
            entry = dict(id=run_id, date="2026-12-06", model_family=family, model_display=display,
                         package="pkg", engine_display="engine", engine_vendor="vendor",
                         hardware_short="Spark", hardware_group="Spark", precision_short="BF16",
                         fidelity="lossless", provenance="community")
            lanes = {"fidelity": {"supported": True, "short": {"mean_nll": nll, "scored_tokens": 50}}}
            if speed is not None:
                lanes["decode"] = {"code": {"tokens_s": speed}}
            directory = runs / run_id
            directory.mkdir(parents=True)
            (directory / "entry.json").write_text(json.dumps(entry))
            (directory / "result.json").write_text(json.dumps({"appliance": {}, "lanes": lanes}))
        with patch.multiple(builder, ROOT=root, RUNS_DIR=runs, OUT_PATH=output), redirect_stdout(io.StringIO()):
            if builder.build() != 0:
                raise ValueError("Builder rejected synthetic family receipts")
        return json.loads(output.read_text())


def shared_display_witness(builder):
    first = ("run-a", "A", "shared", None, 1.0)
    second = ("run-b", "B", "shared", None, 2.0)
    def observe(samples):
        snapshot = build_family_fixture(builder, samples)
        row = next(row for row in snapshot["runs"] if row["id"] == "run-a")
        return dict(short_nll_anchor=snapshot["fidelity_anchors"]["shared"]["short_nll"],
                    sparkindex=row["composite"]["total"]), snapshot["family_anchors"]["A"]

    before, serving_before = observe([first])
    after, serving_after = observe([first, second])
    return dict(before=before, after=after, serving_anchor_unchanged=serving_before == serving_after)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--working-tree", action="store_true")
    args = parser.parse_args()
    b = module_at("leaderboard/build.py", args.working_tree)
    n = module_at("needles.py", args.working_tree)

    bad_counts = b.compute_composite(metrics(100, 1))["total"]
    nan_credit = b._nll_bucket_score(float("nan"), 1)

    # Four valid input runs; two versions of each package. Reproduce precisely
    # build's initial scoring -> winner selection -> active-only anchor scoring.
    inputs = [("A", 4, 12, 58), ("A", 3, 21, 58), ("B", 9, 32, 51), ("B", 2, 88, 64)]
    runs = [dict(id=str(i), package=p, fidelity="lossless", metrics=metrics(q, 12, d, c))
            for i, (p, q, d, c) in enumerate(inputs)]
    first_anchors = b.compute_family_anchors(runs)
    first = [b.compute_composite(r["metrics"], family_anchor=first_anchors)["total"] for r in runs]
    winners = [max(pair, key=lambda i: first[i]) for pair in ((0, 1), (2, 3))]
    final_anchors = b.compute_family_anchors([runs[i] for i in winners])
    final = [b.compute_composite(r["metrics"], family_anchor=final_anchors)["total"] for r in runs]
    reversed_winners = [i for i in winners if final[i ^ 1] > final[i]]

    full = metrics()
    full["prefill"] = {d: dict(cold_tokens_s=(1 if i == 3 else 100))
                       for i, d in enumerate(b.PREFILL_SCORED_DEPTHS)}
    partial = copy.deepcopy(full)
    del partial["prefill"][b.PREFILL_SCORED_DEPTHS[-1]]
    anchor = dict(best_cold_by_depth={d: 100 for d in b.PREFILL_SCORED_DEPTHS}, max_prefill_depths=4)
    full_score = b.compute_composite(full, family_anchor=anchor)["subscores"]["cold_prefill"]
    partial_score = b.compute_composite(partial, family_anchor=anchor)["subscores"]["cold_prefill"]

    nested = "<think>outer<think>inner</think>12345678</think>"
    nested_passed, got = n.grade_answer(nested, "12345678")

    # No gap is also produced by *one visible event*. It cannot establish that
    # all output was reasoning. This is a heuristic, not a model capability proof.
    thinking = dict(id="one-visible-event", fidelity="lossless", metrics=metrics())
    thinking["metrics"]["c4"] = dict(median_wall_s=1, max_gap_s=None, token_completion_rate=1)
    inferred_thinking = b.compute_family_anchors([thinking])["c4_always_thinking"]

    shared_display = shared_display_witness(b)
    report = dict(
        source="working-tree" if args.working_tree else BASELINE,
        unchecked_pass_counts=dict(total=bad_counts, violates_0_100=not 0 <= bad_counts <= 100),
        unchecked_nan_nll=dict(bucket_credit=nan_credit, max_credit=4),
        package_selection=dict(inputs=inputs, first_scores=first, winners=winners, final_scores=final, reversed_winners=reversed_winners),
        missing_depth_improves_prefill=dict(all_four=full_score, fastest_three=partial_score),
        nested_hidden_answer=dict(content=nested, passed=nested_passed, got=got),
        single_visible_event=dict(max_visible_gap=None, inferred_always_thinking=inferred_thinking),
        shared_display_across_families=shared_display,
    )
    if not args.working_tree:
        assert bad_counts > 100 and nan_credit == 4
        assert winners == [0, 2] and reversed_winners == [0]
        assert partial_score > full_score
        assert nested_passed and inferred_thinking
        assert shared_display == dict(
            before=dict(short_nll_anchor=1.0, sparkindex=5.8),
            after=dict(short_nll_anchor=1.5, sparkindex=1.8), serving_anchor_unchanged=True)
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
