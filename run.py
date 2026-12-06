#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Run the versioned suite against a serving endpoint."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys

from card import render
from fidelity import measure_fidelity
from field_guide import capture
from needles import run_needles

ROOT = Path(__file__).resolve().parent
PERF = ROOT / "upstream/rigmark"
QUALITY = ROOT / "upstream/rigmark-quality"
PLAN = json.loads((ROOT / "protocol.json").read_text())


def write(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=2) + "\n")
    tmp.replace(path)


def revision(path):
    return subprocess.check_output(["git", "-C", path, "rev-parse", "HEAD"], text=True).strip()


def _is_token_count(value):
    return type(value) is int and value >= 0


def _quality_tokens(events):
    """Return a total only when every model turn reported an integer count."""
    if not isinstance(events, list) or not events:
        return None
    total = 0
    for event in events:
        usage = event.get("usage") if isinstance(event, dict) else None
        count = usage.get("completion_tokens") if isinstance(usage, dict) else None
        if not _is_token_count(count):
            return None
        total += count
    return total


def _c4_transport_error(stream):
    if stream.get("error"):
        return stream["error"]
    usage = stream["usage"]
    if usage is not None and not isinstance(usage, dict):
        return "usage must be an object"
    if not stream["done"] or not usage:
        return "missing DONE/usage"
    for field in ("prompt_tokens", "completion_tokens"):
        if field in usage and not _is_token_count(usage[field]):
            return f"usage.{field} must be a nonnegative integer"
    return None


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--base-url", required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--metadata", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--comparison-id", default="sparkmodelbench-v1")
    p.add_argument("--trial", help="fresh shared text salt for a matched comparison")
    p.add_argument("--effort", choices=["low", "medium", "xhigh", "default"], default="low")
    p.add_argument("--portable", action="store_true", help="chat-only endpoint: skip exact prefill and use standard C4 chat fields")
    p.add_argument("--lanes", nargs="+", choices=["decode", "prefill", "c4", "quality", "needles", "fidelity", "concurrency"],
                   default=["decode", "prefill", "c4", "quality", "needles", "fidelity"],
                   help="concurrency (RigMark's 1/2/4/8-request sweep) runs only when named")
    args = p.parse_args()
    dirty = subprocess.check_output(["git", "-C", ROOT, "diff", "--name-only", "HEAD", "--",
                                     "run.py", "protocol.json", "field_guide.py",
                                     "fidelity.py", "needles.py", "fidelity_corpus.json"])
    if dirty:
        p.error("commit changes to measured workload files before starting a run")
    if len(args.lanes) != len(set(args.lanes)):
        p.error("each lane can be requested once")
    pins = {}
    for path in (PERF, QUALITY):
        pin = subprocess.check_output(["git", "-C", ROOT, "rev-parse",
                                       "HEAD:" + path.relative_to(ROOT).as_posix()], text=True).strip()
        if revision(path) != pin or subprocess.check_output(["git", "-C", path, "status", "--porcelain"]):
            p.error(f"restore the pinned clean submodule at {path}")
        pins[path.name] = pin
    sys.path.insert(0, str(PERF))
    import bench
    meta = bench.load_metadata(args.metadata)
    base = bench.validate_base_url(args.base_url)
    key = os.getenv("OPENAI_API_KEY", "")
    client = bench.Client(base, key, 1800)
    prompts, _ = bench.load_prompts(PERF / "prompts.json")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    trial = args.trial or secrets.token_hex(12)
    result = {"suite": revision(ROOT), "protocol": PLAN, "upstreams": pins,
              "model": args.model, "appliance": meta, "trial": trial,
              "comparison_id": args.comparison_id, "effort": args.effort, "portable": args.portable,
              "requested": args.lanes, "lanes": {}, "errors": {}}
    summary = out / "result.json"
    write(summary, result)
    for lane in args.lanes:
        print(f"Starting {lane}", flush=True)
        try:
            if lane == "decode":
                cmd = [sys.executable, "-X", "utf8", PERF / "bench.py", "--model", args.model, "--base-url", base,
                       "--metadata", args.metadata.resolve(), "--label", "decode",
                       "--comparison-id", args.comparison_id, "--runs", str(PLAN["decode_runs"]),
                       "--decode-tokens", str(PLAN["decode_cap"]), "--skip-concurrency",
                       "--skip-prefill", "--output", out / "rigmark.json"]
                if args.effort != "default":
                    cmd.extend(["--extra-body", json.dumps({"reasoning_effort": args.effort})])
                subprocess.run(cmd, check=True)
                data = json.loads((out / "rigmark.json").read_text())["decode"]
                result["lanes"][lane] = {name: {"tokens_s": row["decode_tokens_per_second"]["median"],
                                                "last_s": row["time_to_last_output_seconds"]["median"],
                                                "output_tokens": [r["completion_tokens"] for r in row["runs"]],
                                                "gate": row["completion_gate"]}
                                         for name, row in data.items()}
            elif lane == "prefill":
                curve = result["lanes"][lane] = {}
                for depth in PLAN["prefill_depths"]:
                    if args.portable:
                        curve[depth] = {"skip": "chat-only mode; RigMark exact prefill requires token-ID completions"}
                        continue
                    if depth + 8 > meta["context_limit"]:
                        curve[depth] = {"skip": "context limit including output reserve"}
                        continue
                    record = bench.run_prefill(client, args.model, prompts, [depth],
                                               PLAN["prefill_pairs"], args.comparison_id)[str(depth)]
                    curve[depth] = {k: {"ttft_s": v["ttft_seconds"]["median"],
                                        "tokens_s": v["effective_prefill_tokens_per_second"]["median"],
                                        "cached_tokens": [r["cached_prompt_tokens"] for r in v["runs"]]}
                                    for k,v in record.items()}
                    write(out / f"prefill-{depth}.json", record)
                    write(summary, result)
            elif lane == "concurrency":
                plan = PLAN["concurrency"]
                extra = {} if args.effort == "default" else {"reasoning_effort": args.effort}
                record = bench.run_concurrency(client, args.model, prompts, plan["levels"], plan["rounds"],
                                               plan["output"], plan["seed"], extra, plan["workload"],
                                               args.comparison_id)
                write(out / "concurrency.json", record)
                result["lanes"][lane] = {
                    level: {"aggregate_tokens_s": r["aggregate_end_to_end_tokens_per_second"]["median"],
                            "stream_tokens_s": r["per_stream_decode_tokens_per_second"]["median"],
                            "stream_ttft_s": r["per_stream_ttft_seconds"]["median"],
                            "output_tokens": [row["completion_tokens"] for row in r["rounds"]]}
                    for level, r in record.items()}
            elif lane == "c4":
                rounds = result["lanes"][lane] = {}
                transport_errors = []
                for i in range(PLAN["c4"]["repetitions"] + 1):
                    record = capture(base, args.model, key, f"{trial}-{i}", PLAN["c4"], args.portable)
                    write(out / f"c4-{i}.json", record)
                    for r in record["requests"]:
                        error = _c4_transport_error(r)
                        if error:
                            transport_errors.append(f"round {i} stream {r['stream']}: {error}")
                    rounds["warmup" if i == 0 else str(i)] = {
                        "complete": record["complete"], "wall_s": record["wall_s"],
                        "streams": [{k: r[k] for k in ("ttft_s","max_visible_gap_s","usage")}
                                    for r in record["requests"]]}
                    write(summary, result)
                if transport_errors:
                    raise RuntimeError("; ".join(transport_errors))
            elif lane == "fidelity":
                plan = PLAN["fidelity"]
                summary_fid, raw_fid = measure_fidelity(
                    base, args.model, key, ROOT / plan["corpus"],
                    meta.get("context_limit"), args.portable, plan)
                write(out / "fidelity.json", raw_fid)
                result["lanes"][lane] = summary_fid
            elif lane == "needles":
                summary_ndl, raw_ndl = run_needles(
                    base, args.model, key, meta.get("context_limit"),
                    args.effort, PLAN["needles"])
                write(out / "needles.json", raw_ndl)
                result["lanes"][lane] = summary_ndl
            else:
                cmd = [sys.executable, "-X", "utf8", QUALITY / "rigmark", "quality", "run", "--model", args.model, "--endpoint",
                       base + "/v1", "--output", out / "quality", "--seconds", str(PLAN["task_seconds"]),
                       "--max-output-tokens", str(PLAN["task_output_cap"])]
                for task in PLAN["quality_tasks"]:
                    cmd.extend(["--task", task])
                if args.effort != "default":
                    cmd.extend(["--reasoning-effort", args.effort])
                if key:
                    cmd.extend(["--api-key-env", "OPENAI_API_KEY"])
                subprocess.run(cmd, check=True)
                tasks = result["lanes"][lane] = {}
                for task in PLAN["quality_tasks"]:
                    r = json.loads((out / "quality" / f"{args.model.replace('/', '-')}-{task}.json").read_text(encoding="utf-8"))
                    tasks[task] = {"passed": r["artefact_passed"], "finished": r["conversation_finished"],
                                   "wall_s": r["elapsed_seconds"], "failure": r["failure"],
                                   "tokens": _quality_tokens(r["events"])}
        except (RuntimeError, ValueError, KeyError, OSError, subprocess.CalledProcessError) as exc:
            result["errors"][lane] = str(exc)
            print(f"{lane} failed: {exc}", file=sys.stderr, flush=True)
        write(summary, result)
    (out / "CARD.md").write_text(render(result), encoding="utf-8")
    files = sorted(f for f in out.rglob("*") if f.is_file())
    manifest = "".join(
        f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.relative_to(out).as_posix()}\n" for f in files)
    (out / "SHA256SUMS").write_bytes(manifest.encode("utf-8"))
    print(summary)
    return int(bool(result["errors"]))


if __name__ == "__main__":
    sys.exit(main())
