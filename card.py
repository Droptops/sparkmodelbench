#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Render a SparkModelBench result without querying the endpoint."""
import argparse
import json
from pathlib import Path
from statistics import median


def number(value):
    return "—" if value is None else f"{value:,.2f}"


def render(result):
    lanes = result["lanes"]
    meta = result["appliance"]
    lines = [f"# {result['model']} · SparkModelBench", "",
             f"{meta['hardware']} · {meta['serving_engine']}", "",
             "Serving measurements and quality tasks by **Alex Ellis, OpenFaaS Ltd**. "
             "[RigMark](https://github.com/alexellis/rigmark) · "
             "[RigMark Quality](https://github.com/alexellis/rigmark-quality). "
             "Enntity adds staggered C4, prompt-logprob fidelity, and 2-hop long-context needles.", "",
             f"Comparison `{result['comparison_id']}` · suite `{result['suite'][:12]}`", ""]
    if "quality" in lanes:
        lines.extend(["## RigMark Quality · task completion", "", "| Task | Checks passed | Finished | Seconds | Output tokens |",
                      "|---|---|---|---:|---:|"])
        for task, row in lanes["quality"].items():
            lines.append(f"| {task} | {row['passed']} | {row['finished']} | {number(row['wall_s'])} | "
                         f"{row['tokens'] if row['tokens'] is not None else '—'} |")
        lines.append("")
    if "fidelity" in lanes:
        fid = lanes["fidelity"]
        lines.extend(["## Enntity · distribution fidelity (prompt-logprob NLL)", ""])
        if not fid.get("supported"):
            lines.extend([f"Unsupported: {fid.get('reason', 'unknown')}.", ""])
        else:
            lines.extend(["| Bucket | Scored tokens | Mean NLL (nats) | Perplexity | Non-finite | Seconds |",
                          "|---|---:|---:|---:|---:|---:|"])
            for label, key in (("Short mix", "short"), ("Long 32K doc", "long_32k"), ("Overall", "overall")):
                row = fid.get(key)
                if not row:
                    continue
                if "skip" in row:
                    lines.append(f"| {label} | — | — | — | — | skipped ({row['skip']}) |")
                elif "error" in row:
                    lines.append(f"| {label} | — | — | — | — | error ({row['error']}) |")
                else:
                    nll_s = f"{row['mean_nll']:.5f}" if row.get("mean_nll") is not None else "—"
                    lines.append(f"| {label} | {row.get('scored_tokens', 0):,} | {nll_s} | "
                                 f"{number(row.get('ppl'))} | {row.get('non_finite', 0)} | {number(row.get('wall_s'))} |")
            lines.append("")
    if "needles" in lanes:
        ndl = lanes["needles"]
        lines.extend(["## Enntity · long-context 2-hop needles", "",
                      f"Overall: **{ndl.get('passed', 0)}/{ndl.get('total', 0)}** "
                      f"({number((ndl.get('pass_rate') or 0) * 100)}%) in {number(ndl.get('wall_s'))} s.", "",
                      "| Target depth | Median prompt tokens | Passed | Seconds |",
                      "|---:|---:|---:|---:|"])
        for depth, row in (ndl.get("depths") or {}).items():
            if "skip" in row:
                lines.append(f"| {depth} | — | skipped ({row['skip']}) | — |")
            else:
                pt = f"{row['prompt_tokens_median']:,}" if row.get("prompt_tokens_median") is not None else "—"
                lines.append(f"| {depth} | {pt} | {row['passed']}/{row['total']} | {number(row.get('wall_s'))} |")
        lines.append("")
    if "decode" in lanes:
        lines.extend(["## RigMark · generation, median", "", "| Workload | Tok/s | Last output (s) | Output tokens | Gates |",
                      "|---|---:|---:|---:|---:|"])
        for name, r in lanes["decode"].items():
            gates = r["gate"]
            lines.append(f"| {name} | {number(r['tokens_s'])} | {number(r['last_s'])} | "
                         f"{median(r['output_tokens']):g} | {gates['passed']}/{gates['total']} |")
        lines.append("")
    if "concurrency" in lanes:
        plan = result["protocol"]["concurrency"]
        lines.extend(["## RigMark · concurrency", "",
                      f"{plan['workload'].capitalize()} prompts started together, {plan['output']} output tokens each, "
                      f"median of {plan['rounds']} rounds. Aggregate throughput includes prefill and scheduling.", "",
                      "| Requests | Aggregate tok/s | Per-stream tok/s | Per-stream TTFT (s) |", "|---:|---:|---:|---:|"])
        for level, r in lanes["concurrency"].items():
            lines.append(f"| {level} | {number(r['aggregate_tokens_s'])} | {number(r['stream_tokens_s'])} | "
                         f"{number(r['stream_ttft_s'])} |")
        lines.append("")
    if "c4" in lanes:
        lines.extend(["## SparkGLM · staggered C4", "", "| Round | Wall (s) | Stream TTFT (s) | Longest visible gap (s) | Full streams |",
                      "|---|---:|---|---:|---|"])
        valid = []
        for name, r in lanes["c4"].items():
            ttft = ", ".join(number(s["ttft_s"]) for s in r["streams"])
            gaps = [s["max_visible_gap_s"] for s in r["streams"] if s["max_visible_gap_s"] is not None]
            lines.append(f"| {name} | {number(r['wall_s'])} | {ttft} | {number(max(gaps, default=None))} | {r['complete']} |")
            if name != "warmup" and r["complete"]:
                valid.append(r["wall_s"])
        if len(valid) == result["protocol"]["c4"]["repetitions"]:
            lines.extend(["", f"Median measured wall time **{number(median(valid))} s**."])
        lines.append("")
    if "prefill" in lanes:
        lines.extend(["## RigMark · prefill", ""])
        if result["portable"]:
            lines.extend(["Skipped on this chat-only endpoint. Exact-depth prefill requires RigMark's token-ID completion path.", ""])
        else:
            lines.extend(["| Prompt tokens | First TTFT (s) | First tok/s | Replay TTFT (s) | Replay tok/s | First cache evidence |",
                          "|---:|---:|---:|---:|---:|---|"])
        skipped = []
        for depth, r in lanes["prefill"].items():
            if "skip" in r:
                skipped.append(str(depth))
            else:
                first, replay = r["cold"], r["warm_replay"]
                observed = first.get("cached_tokens")
                verified = isinstance(observed, list) and bool(observed) and all(type(n) is int and n == 0 for n in observed)
                lines.append(f"| {depth} | {number(first['ttft_s'])} | {number(first['tokens_s'])} | "
                             f"{number(replay['ttft_s'])} | {number(replay['tokens_s'])} | "
                             f"{'zero cached tokens reported' if verified else 'unverified'} |")
        if skipped and not result["portable"]:
            lines.extend(["", "Outside the declared context limit including output reserve: " + ", ".join(skipped) + "."])
        lines.append("")
    for lane, error in result["errors"].items():
        lines.append(f"**{lane} harness error** — {error}")
    return "\n".join(lines).rstrip() + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("result", type=Path)
    args = parser.parse_args()
    print(render(json.loads(args.result.read_text())), end="")
