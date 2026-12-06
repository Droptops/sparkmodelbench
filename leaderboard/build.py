#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Validate leaderboard runs and compile site/data/leaderboard.json."""
import argparse
from functools import partial
import io
import json
import math
from operator import itemgetter
import os
from pathlib import Path
from stat import S_IMODE
from statistics import median
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parent.parent
RUNS_DIR = ROOT / "leaderboard" / "runs"
OUT_PATH = ROOT / "site" / "data" / "leaderboard.json"

REQUIRED_ENTRY_FIELDS = (
    "id",
    "date",
    "model_family",
    "model_display",
    "engine_display",
    "engine_vendor",
    "hardware_short",
    "hardware_group",
    "precision_short",
    "fidelity",
    "provenance",
)
VALID_PROVENANCE = {"enntity-verified", "community"}
VALID_FIDELITY = {"lossless", "calibrated", "lossy"}

SCORING_WEIGHTS = {
    "quality": 25,
    "fidelity": 20,
    "c4": 20,
    "prefill": 15,
    "decode": 12,
    "concurrency": 8,
}

# Fixed distribution-fidelity anchors (nats above per-model reference NLL).
FIDELITY_DEADBAND_NATS = 0.015
FIDELITY_SPAN_NATS = 0.12
FIDELITY_UNVERIFIED_CREDIT = 0.45

# Conservative cold-prefill credit for chat-only endpoints lacking /v1/completions
# that still completed long-context C4 or 2-hop needle prompts.
PREFILL_UNVERIFIED_CREDIT = 0.25

# Replay cache scoring: <= 0.25s TTFT or >= 30x speedup over cold TTFT earns full credit.
REPLAY_INSTANT_TTFT_S = 0.25
REPLAY_FULL_SPEEDUP = 30.0
PREFILL_SCORED_DEPTHS = ("8192", "32768", "65536", "131072")


def _round(v, digits=2):
    if v is None:
        return None
    if type(v) is bool:
        raise ValueError("expected a numeric measurement, received a boolean")
    return round(v, digits)


def _geomean(values):
    nums = [v for v in values if isinstance(v, (int, float)) and v > 0]
    if not nums:
        return None
    return math.exp(sum(math.log(x) for x in nums) / len(nums))


def _decode_speed(metrics):
    decode = metrics["decode"]
    return _geomean(decode.get(work, {}).get("tokens_s") for work in ("code", "prose", "structured"))


def _cold_speeds(prefill):
    speeds = {}
    for depth in PREFILL_SCORED_DEPTHS:
        row = prefill.get(depth)
        if row and not row.get("skip") and row.get("cold_tokens_s"):
            speeds[depth] = row["cold_tokens_s"]
    return speeds


def _relative_speed(speed, anchor):
    return min(1.0, speed / max(anchor or speed, 1e-6)) if speed else 0.0


def _conc_weighted(conc):
    c4_agg = conc.get("4", {}).get("aggregate_tokens_s")
    c8_agg = conc.get("8", {}).get("aggregate_tokens_s")
    if c4_agg is not None and c8_agg is not None:
        return 0.4 * c4_agg + 0.6 * c8_agg
    if c8_agg is not None:
        return c8_agg
    return c4_agg


def _nll_bucket_score(mean_nll, ref_nll, non_finite=0, scored_tokens=0, max_pts=4.0):
    """Score one prompt-logprob bucket (short or 32K) against its official-checkpoint anchor.

    Uses absolute drift |mean_nll - ref_nll| beyond a 0.015-nat kernel-noise deadband so both
    degraded (+ΔNLL) and logit-flattened/smoothed (-ΔNLL) lossy re-quants are detected fairly.
    """
    if mean_nll is None or ref_nll is None:
        return max_pts * FIDELITY_UNVERIFIED_CREDIT
    drift = abs(mean_nll - ref_nll)
    excess = max(0.0, drift - FIDELITY_DEADBAND_NATS)
    base = max_pts * max(0.0, 1.0 - excess / FIDELITY_SPAN_NATS)
    if non_finite and scored_tokens:
        base *= scored_tokens / (scored_tokens + non_finite)
    return base


def compute_family_anchors(family_runs):
    """Compute per-model_family serving performance anchors for fair relative scoring."""
    dec_gms = []
    c4_walls = []
    official_c4 = []
    best_cold_by_depth = {}
    max_prefill_depths = 0
    conc_vals = []

    for r in family_runs:
        m = r["metrics"]
        dec_gm = _decode_speed(m)
        if dec_gm:
            dec_gms.append(dec_gm)

        c4 = m.get("c4")
        if c4 and c4.get("median_wall_s"):
            c4_walls.append(c4["median_wall_s"])
            if r.get("fidelity") in ("lossless", "calibrated"):
                official_c4.append(c4)

        cold = _cold_speeds(m.get("prefill") or {})
        for depth, speed in cold.items():
            best_cold_by_depth[depth] = max(best_cold_by_depth.get(depth, 0.0), speed)
        max_prefill_depths = max(max_prefill_depths, len(cold))

        cm = _conc_weighted(m.get("concurrency") or {})
        if cm:
            conc_vals.append(cm)

    # Detect always-thinking model families (where official checkpoints lack an
    # enable_thinking=false toggle and emit all 400 C4 tokens as reasoning).
    always_thinking_count = sum(
        1 for c in official_c4
        if c.get("max_gap_s") is None and (c.get("token_completion_rate") or 0.0) >= 0.9
    )
    c4_always_thinking = bool(official_c4) and (always_thinking_count * 2 >= len(official_c4))

    return {
        "best_decode_gm": _round(max(dec_gms, default=None)),
        "best_c4_wall_s": _round(min(c4_walls, default=None)),
        "c4_always_thinking": c4_always_thinking,
        "best_cold_by_depth": {d: _round(v, 1) for d, v in best_cold_by_depth.items()},
        "max_prefill_depths": max_prefill_depths,
        "best_conc_weighted": _round(max(conc_vals, default=None)),
    }


def _quality_points(quality_rate, gate_rate):
    return 20.0 * quality_rate + 5.0 * gate_rate


def compute_composite(metrics, fidelity_anchor=None, family_anchor=None):
    """Compute transparent 0-100 SparkIndex composite score with 6 pillars.

    45% Absolute Quality, Long-Context Recall & Distribution Fidelity:
      - Agentic Quality & Gates (25 pts): 20 * (12-task quality pass rate)
            + 5 * (15 decode completion gates pass rate)
      - Long-Context Recall & Fidelity (20 pts):
            12 * (2-hop needles pass rate) * (0.85 + 0.15 * depths_run / depths_total)
            + 4 * short prompt-logprob fidelity (|ΔNLL| <= 0.015 full; 0 at 0.135; 1.8 if unverified)
            + 4 * 32K prompt-logprob fidelity (|ΔNLL| <= 0.015 full; 0 at 0.135; 1.8 if unverified)

    55% Per-Model Normalized Serving Performance:
      - Real-World Staggered C4 (20 pts):
            Standard families: 14 * (best_wall / wall) + 3 * min(1, 2.0s / max_gap_s)
                + 3 * visible_completion_rate
            Always-thinking families (no thinking-off switch on official template):
                17 * (best_wall / wall) + 3 * token_completion_rate
      - Long-Context Prefill & Replay (15 pts):
            9 * mean(cold_d / best_cold_d across depths run) * (0.85 + 0.15 * depths_run / max_depths)
                (or 25% = 2.25 conservative credit on chat-only engines that passed long-context lanes)
            + 6 * log_speedup_score(cold_ttft / replay_ttft; full 6 at <=0.25s or >=30x; 0 at <=1x)
      - Interactive Decode (12 pts): 12 * (geomean(code, prose, struct) / best_family_geomean)
      - Multi-Stream Concurrency (8 pts): 8 * ((0.4*C4 + 0.6*C8) / best_family_conc)
    """
    fam = family_anchor or {}

    # 1. Agentic Quality & Output Gates (25)
    q = metrics["quality"]
    q_rate = (q["passed"] / q["total"]) if q["total"] else 0.0
    g_rate = (metrics["gates_passed"] / metrics["gates_total"]) if metrics["gates_total"] else 0.0
    p_quality = _quality_points(q_rate, g_rate)

    # 2. Long-Context Recall & Distribution Fidelity (20)
    needles = metrics.get("needles")
    if needles and needles.get("total"):
        depths_total = max(int(needles.get("depths_total") or 4), 1)
        depths_run = int(needles.get("depths_run") or 0)
        cov_factor = 0.85 + 0.15 * min(1.0, depths_run / depths_total)
        p_needles = 12.0 * (needles["passed"] / needles["total"]) * cov_factor
    else:
        p_needles = 0.0

    fid = metrics.get("fidelity") or {}
    anchor = fidelity_anchor or {}
    if fid.get("supported"):
        p_fid_short, p_fid_long = (
            _nll_bucket_score(
                fid.get(f"{name}_nll"), anchor.get(f"{name}_nll"),
                non_finite=fid.get(f"{name}_non_finite", 0),
                scored_tokens=fid.get(f"{name}_tokens", 0),
            )
            for name in ("short", "long_32k")
        )
    else:
        p_fid_short = p_fid_long = 4.0 * FIDELITY_UNVERIFIED_CREDIT
    p_fidelity = p_needles + p_fid_short + p_fid_long

    # 3. Real-World Staggered C4 (20)
    c4 = metrics["c4"]
    best_wall = fam.get("best_c4_wall_s")
    always_thinking = bool(fam.get("c4_always_thinking"))
    c4_wall_pts = c4_gap_pts = c4_comp_pts = 0.0
    if c4 and c4.get("median_wall_s"):
        wall = max(c4["median_wall_s"], 0.1)
        wall_ratio = min(1.0, (best_wall or wall) / wall)
        if always_thinking:
            rate = c4.get("token_completion_rate")
            if rate is None:
                rate = float(bool(c4.get("all_complete")))
            c4_wall_pts = 17.0 * wall_ratio
        else:
            c4_wall_pts = 14.0 * wall_ratio
            gap = c4.get("max_gap_s")
            c4_gap_pts = 3.0 * min(1.0, 2.0 / max(gap, 0.1)) if gap is not None else 0.0
            rate = 1.0 if c4.get("all_complete") else c4.get("visible_completion_rate")
        if rate is not None:
            c4_comp_pts = 3.0 * min(1.0, max(0.0, rate))
    p_c4 = c4_wall_pts + c4_gap_pts + c4_comp_pts

    # 4. Long-Context Prefill & Prefix Replay (15 = 9 cold + 6 replay)
    pf = metrics["prefill"]
    best_cold = fam.get("best_cold_by_depth") or {}
    max_depths = max(int(fam.get("max_prefill_depths") or 0), 1)
    cold_ratios = [_relative_speed(speed, best_cold.get(depth)) for depth, speed in _cold_speeds(pf).items()]

    cold_unverified = False
    if cold_ratios:
        cov = 0.85 + 0.15 * min(1.0, len(cold_ratios) / max_depths)
        cold_pts = 9.0 * (sum(cold_ratios) / len(cold_ratios)) * cov
    else:
        cold_unverified = bool((c4 and c4.get("median_wall_s")) or (needles and needles.get("total")))
        cold_pts = 9.0 * PREFILL_UNVERIFIED_CREDIT if cold_unverified else 0.0

    replay_pts = 0.0
    replay_speedup = None
    for d in ("32768", "8192"):
        row = pf.get(d) or {}
        if not row.get("skip") and row.get("replay_ttft_s") is not None and row.get("cold_ttft_s"):
            rep_t = row["replay_ttft_s"]
            cold_t = row["cold_ttft_s"]
            speedup = cold_t / max(rep_t, 0.001)
            replay_speedup = _round(speedup, 1)
            if rep_t <= REPLAY_INSTANT_TTFT_S:
                replay_pts = 6.0
            elif speedup > 1.0:
                replay_pts = 6.0 * min(1.0, max(0.0, math.log(speedup) / math.log(REPLAY_FULL_SPEEDUP)))
            break
    p_prefill = cold_pts + replay_pts

    # 5. Interactive Decode (12)
    p_decode = 12.0 * _relative_speed(_decode_speed(metrics), fam.get("best_decode_gm"))

    # 6. Multi-Stream Concurrency (8)
    cm = _conc_weighted(metrics["concurrency"])
    p_conc = 8.0 * _relative_speed(cm, fam.get("best_conc_weighted"))

    total = p_quality + p_fidelity + p_c4 + p_prefill + p_decode + p_conc
    return {
        "total": round(total, 1),
        "pillars": {
            "quality": round(p_quality, 1),
            "fidelity": round(p_fidelity, 1),
            "c4": round(p_c4, 1),
            "prefill": round(p_prefill, 1),
            "decode": round(p_decode, 1),
            "concurrency": round(p_conc, 1),
        },
        "subscores": {
            "needles": round(p_needles, 1),
            "fidelity_short": round(p_fid_short, 1),
            "fidelity_32k": round(p_fid_long, 1),
            "c4_wall": round(c4_wall_pts, 1),
            "c4_gap": round(c4_gap_pts, 1),
            "c4_complete": round(c4_comp_pts, 1),
            "c4_always_thinking": always_thinking,
            "cold_prefill": round(cold_pts, 1),
            "cold_prefill_unverified": cold_unverified,
            "replay": round(replay_pts, 1),
            "replay_speedup": replay_speedup,
        },
    }


def _counts(row):
    passed, total = row.get("passed", 0), row.get("total", 0)
    if type(passed) is not int or type(total) is not int or not 0 <= passed <= total:
        raise ValueError("expected integer 0 <= passed <= total")
    return passed, total


def _flag(row, key):
    value = row.get(key)
    if value is None:
        return False
    if type(value) is not bool:
        raise ValueError(f"{key}: expected a boolean or null")
    return value


def _token_count(value, field, nullable=False):
    if value is None and nullable:
        return None
    if type(value) is not int or value < 0:
        raise ValueError(f"{field}: expected a nonnegative integer")
    return value


def _validate_measurements(value, path="lanes"):
    """Reject impossible measurements before they can influence family anchors."""
    if isinstance(value, dict):
        if "passed" in value and "total" in value:
            _counts(value)
        for key, item in value.items():
            if key in ("non_finite", "scored_tokens"):
                _token_count(item, f"{path}.{key}", nullable=key == "scored_tokens")
            _validate_measurements(item, f"{path}.{key}")
    elif isinstance(value, list):
        for i, item in enumerate(value):
            _validate_measurements(item, f"{path}[{i}]")
    elif type(value) in (int, float) and (not math.isfinite(value) or value < 0):
        raise ValueError(f"{path}: expected a finite, nonnegative measurement")


def load_and_validate_run(run_dir: Path):
    """Return validation errors for malformed submissions, never a partial run."""
    try:
        compiled, errors = _load_run(run_dir)
        # Metadata is published too: --check must not accept NaN/Infinity that
        # the strict JSON writer would later reject (including nested fields).
        if compiled is not None:
            json.dumps(compiled, allow_nan=False)
        return (None if errors else compiled), errors
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, OSError) as exc:
        return None, [f"{run_dir.name}: invalid submission: {exc}"]


def _fidelity_summary(lane):
    if not isinstance(lane, dict) or not lane:
        return None
    corpus = str(lane.get("corpus_sha256", ""))[:12]
    if not _flag(lane, "supported"):
        reason = lane.get("reason", "unsupported")
        return dict(supported=False, reason=reason, corpus_sha256=corpus,
                    short_nll=None, short_delta_nll=None, long_32k_status="unsupported",
                    long_32k_note=reason, long_32k_nll=None, long_32k_delta_nll=None,
                    overall_nll=None, non_finite=0)

    summary = dict(supported=True, api_mode=lane.get("api_mode"), corpus_sha256=corpus)
    for name in ("short", "long_32k", "overall"):
        bucket = lane.get(name) or {}
        if bucket.get("mean_nll") is not None and bucket.get("scored_tokens") == 0:
            raise ValueError(f"fidelity {name}: a mean NLL needs at least one scored token")
        if name == "overall":
            summary.update(overall_nll=_round(bucket.get("mean_nll"), 4), overall_ppl=_round(bucket.get("ppl"), 4),
                           non_finite=int(bucket.get("non_finite", 0)), wall_s=_round(bucket.get("wall_s")))
            continue
        if name == "long_32k":
            status, note = "unsupported", None
            if bucket.get("mean_nll") is not None:
                status = "verified"
            elif "skip" in bucket:
                status, note = "skipped", str(bucket["skip"])
            elif "error" in bucket:
                status, note = "capped", str(bucket["error"])
            summary.update(long_32k_status=status, long_32k_note=note)
        summary[f"{name}_nll"] = _round(bucket.get("mean_nll"), 4)
        summary[f"{name}_ppl"] = _round(bucket.get("ppl"), 4)
        summary[f"{name}_tokens"] = bucket.get("scored_tokens")
        summary[f"{name}_non_finite"] = int(bucket.get("non_finite", 0))
        summary[f"{name}_delta_nll"] = None
    return summary


def _load_run(run_dir: Path):
    errors = []
    entry_path = run_dir / "entry.json"
    result_path = run_dir / "result.json"
    conc_path = run_dir / "concurrency.json"

    for path in (entry_path, result_path):
        if not path.is_file():
            return None, [f"{run_dir.name}: missing {path.name}"]

    entry = json.loads(entry_path.read_text(encoding="utf-8"))
    result = json.loads(result_path.read_text(encoding="utf-8"))

    for field in REQUIRED_ENTRY_FIELDS:
        if not isinstance(entry.get(field), str) or not entry[field].strip():
            errors.append(f"{run_dir.name}: entry.json missing required field '{field}'")

    memory = entry.get("min_memory_gb", 64)
    if type(memory) not in (int, float) or not math.isfinite(memory) or memory <= 0:
        errors.append(f"{run_dir.name}: min_memory_gb must be finite and positive")
    for field in ("package", "tp_tier"):
        if field in entry and not isinstance(entry[field], str):
            errors.append(f"{run_dir.name}: {field} must be a string")

    if entry.get("id") != run_dir.name:
        errors.append(f"{run_dir.name}: entry.json id '{entry.get('id')}' != directory name")

    if entry.get("provenance") not in VALID_PROVENANCE:
        errors.append(f"{run_dir.name}: invalid provenance '{entry.get('provenance')}'")

    if entry.get("fidelity") not in VALID_FIDELITY:
        errors.append(f"{run_dir.name}: invalid fidelity '{entry.get('fidelity')}' (expected {sorted(VALID_FIDELITY)})")

    if "lanes" not in result or "appliance" not in result:
        errors.append(f"{run_dir.name}: result.json missing 'lanes' or 'appliance'")
        return None, errors

    if errors:
        return None, errors

    lanes = dict(result["lanes"])
    if "concurrency" not in lanes and conc_path.is_file():
        conc_data = json.loads(conc_path.read_text(encoding="utf-8"))
        if "lanes" in conc_data and "concurrency" in conc_data["lanes"]:
            lanes["concurrency"] = conc_data["lanes"]["concurrency"]
        elif isinstance(conc_data, dict) and isinstance(conc_data.get("1"), dict) and "aggregate_tokens_s" in conc_data["1"]:
            lanes["concurrency"] = conc_data

    _validate_measurements(lanes)

    appliance = result["appliance"]

    # Decode summary
    decode_lane = lanes.get("decode", {})
    decode = {}
    gates_passed = 0
    gates_total = 0
    for workload in ("code", "prose", "structured"):
        row = decode_lane.get(workload)
        if row:
            gp, gt = _counts(row.get("gate", {}))
            gates_passed += gp
            gates_total += gt
            samples = row.get("output_tokens")
            if samples is not None and not isinstance(samples, list):
                raise ValueError("decode output_tokens must be an array of counts or null")
            decode[workload] = {
                "tokens_s": _round(row.get("tokens_s"), 2),
                "last_s": _round(row.get("last_s"), 2),
                "output_tokens": round(median(_token_count(n, "output_tokens") for n in samples)) if samples else None,
                "gate_passed": gp,
                "gate_total": gt,
            }

    # Prefill summary
    prefill = {}
    cold_cache_checks = []
    for depth_key, row in lanes.get("prefill", {}).items():
        depth = str(depth_key)
        if "skip" in row:
            prefill[depth] = {"skip": row["skip"]}
        else:
            cold = row["cold"]
            replay = row["warm_replay"]
            for sample in (cold, replay):
                counts = sample.get("cached_tokens")
                if counts is not None and (not isinstance(counts, list) or
                        any(n is not None and type(n) is not int for n in counts)):
                    raise ValueError(f"prefill {depth}: cached_tokens must be an array of integer counts or nulls")
            observed = cold.get("cached_tokens") or []
            verified = bool(observed) and all(n == 0 for n in observed)
            cold_cache_checks.append(verified)
            prefill[depth] = {
                "cold_ttft_s": _round(cold.get("ttft_s"), 3),
                "cold_tokens_s": _round(cold.get("tokens_s"), 1),
                "replay_ttft_s": _round(replay.get("ttft_s"), 3),
                "replay_tokens_s": _round(replay.get("tokens_s"), 1),
                "cold_cache_verified": verified,
            }

    # Staggered C4 summary
    c4_lane = lanes.get("c4", {})
    protocol = result.get("protocol")
    c4_plan = protocol.get("c4") if isinstance(protocol, dict) else None
    output_cap = None
    if c4_lane and isinstance(c4_plan, dict):
        output_cap = _token_count(c4_plan.get("output"), "protocol.c4.output", nullable=True)
    c4_rounds = []
    measured_walls = []
    measured_gaps = []
    measured_all_complete = True
    measured_streams_total = 0
    measured_streams_tok_done = 0
    measured_streams_vis_done = 0
    for name, row in c4_lane.items():
        streams = row.get("streams", [])
        complete = _flag(row, "complete")
        if not isinstance(streams, list) or (complete and not streams):
            raise ValueError(f"C4 {name}: expected a stream array with evidence for a completed round")
        gaps = [s["max_visible_gap_s"] for s in streams if s.get("max_visible_gap_s") is not None]
        max_gap = max(gaps, default=None)
        c4_rounds.append({
            "round": name,
            "wall_s": _round(row.get("wall_s"), 2),
            "ttfts_s": [_round(s.get("ttft_s"), 2) for s in streams],
            "max_gap_s": _round(max_gap, 2),
            "complete": complete,
        })
        for stream in streams:
            usage = stream.get("usage")
            if usage is None:
                usage = {}
            prompts = _token_count(usage.get("prompt_tokens"), "prompt_tokens", nullable=True)
            tokens = _token_count(usage.get("completion_tokens"), "completion_tokens", nullable=True)
            if complete and (prompts == 0 or tokens == 0):
                raise ValueError(f"C4 {name}: a complete stream cannot have a measured zero token count")
            if complete and output_cap is not None and tokens is not None and tokens != output_cap:
                raise ValueError(f"C4 {name}: complete stream count {tokens} differs from protocol cap {output_cap}")
            if name != "warmup":
                measured_streams_tok_done += complete if tokens is None else tokens >= 350
                measured_streams_vis_done += stream.get("max_visible_gap_s") is not None or complete
        if name == "warmup":
            continue
        if row.get("wall_s") is not None:
            measured_walls.append(row["wall_s"])
        if max_gap is not None:
            measured_gaps.append(max_gap)
        measured_all_complete = measured_all_complete and complete
        measured_streams_total += len(streams)

    c4_summary = None
    if c4_rounds:
        c4_summary = {
            "median_wall_s": _round(median(measured_walls), 2) if measured_walls else None,
            "max_gap_s": _round(max(measured_gaps, default=None)),
            "all_complete": bool(measured_streams_total) and measured_all_complete,
            "token_completion_rate": _round(measured_streams_tok_done / measured_streams_total, 4) if measured_streams_total else None,
            "visible_completion_rate": _round(measured_streams_vis_done / measured_streams_total, 4) if measured_streams_total else None,
            "rounds": c4_rounds,
        }

    # Quality summary
    quality_lane = lanes.get("quality", {})
    quality_passed_tasks = set(entry.get("quality_passed_tasks") or [])
    quality_tasks = []
    q_passed = 0
    q_total = len(quality_lane)
    q_wall_total = 0.0
    for task_name, row in quality_lane.items():
        raw_passed = _flag(row, "passed")
        q_passed += raw_passed
        eff_passed = (task_name in quality_passed_tasks) if quality_passed_tasks else raw_passed
        wall = row.get("wall_s")
        if isinstance(wall, (int, float)):
            q_wall_total += wall
        quality_tasks.append({
            "task": task_name,
            "passed": eff_passed,
            "raw_passed": raw_passed,
            "finished": _flag(row, "finished"),
            "wall_s": _round(wall, 2),
            "tokens": _token_count(row.get("tokens"), "quality tokens", nullable=True),
            "failure": row.get("failure"),
        })

    q_override = entry.get("quality_passed_override")
    if q_override is not None and (type(q_override) is not int or not 0 <= q_override <= q_total):
        raise ValueError("quality_passed_override must be an integer between zero and task count")
    if quality_passed_tasks - quality_lane.keys():
        raise ValueError("quality_passed_tasks names tasks absent from the quality lane")
    quality_summary = {
        "passed": q_override if q_override is not None else q_passed,
        "raw_passed": q_passed,
        "total": q_total,
        "total_wall_s": _round(q_wall_total, 1) if q_total else None,
        "has_footnote": q_override is not None,
        "tasks": quality_tasks,
    }

    # Long-context 2-hop needles summary
    needles_lane = lanes.get("needles")
    needles_summary = None
    if isinstance(needles_lane, dict) and needles_lane:
        depths_out = {}
        for depth_key, row in (needles_lane.get("depths") or {}).items():
            if "skip" in row:
                depths_out[str(depth_key)] = {"skip": row["skip"]}
            else:
                passed, total = _counts(row)
                depths_out[str(depth_key)] = {
                    "passed": passed,
                    "total": total,
                    "prompt_tokens_median": row.get("prompt_tokens_median"),
                    "wall_s": _round(row.get("wall_s"), 2),
                }
        passed, total = _counts(needles_lane)
        needles_summary = {
            "passed": passed,
            "total": total,
            "pass_rate": _round(needles_lane.get("pass_rate"), 4),
            "depths_run": sum("skip" not in depth for depth in depths_out.values()),
            "depths_total": len(depths_out) or 4,
            "wall_s": _round(needles_lane.get("wall_s"), 2),
            "depths": depths_out,
        }

    metrics = {
        "decode": decode,
        "gates_passed": gates_passed,
        "gates_total": gates_total,
        "prefill": prefill,
        "cold_cache_verified": bool(cold_cache_checks) and all(cold_cache_checks),
        "c4": c4_summary,
        "quality": quality_summary,
        "needles": needles_summary,
        "fidelity": _fidelity_summary(lanes.get("fidelity")),
        "concurrency": {str(level): {key: _round(row.get(key)) for key in
                                     ("aggregate_tokens_s", "stream_tokens_s", "stream_ttft_s")}
                        for level, row in lanes.get("concurrency", {}).items()},
    }

    compiled = {
        "id": entry["id"],
        "package": entry.get("package") or entry["id"],
        "is_current_best": True,
        "superseded_by": None,
        "history_count": 0,
        **{key: entry[key] for key in ("date", "model_family", "model_display", "engine_display", "engine_vendor")},
        "engine_tag": entry.get("engine_tag", ""),
        **{key: entry[key] for key in ("hardware_short", "hardware_group")},
        "tp_tier": entry.get("tp_tier", "tp1-128gb"),
        "tp_tier_label": entry.get("tp_tier_label", "TP=1 · 128 GB Class"),
        "min_memory_gb": memory,
        "memory_range": entry.get("memory_range", ""),
        "precision_short": entry["precision_short"],
        "fidelity": entry["fidelity"],
        "fidelity_label": entry.get("fidelity_label", ""),
        "provenance": entry["provenance"],
        **{key: entry.get(key, "") for key in ("source_url", "card_url", "notes", "quality_note")},
        "suite": str(result.get("suite", ""))[:12],
        "v2_backfill": result.get("v2_backfill"),
        "comparison_id": result.get("comparison_id", ""),
        "effort": result.get("effort", "low"),
        "portable": _flag(result, "portable"),
        "context_limit": appliance.get("context_limit"),
        "errors": result.get("errors", {}),
        "appliance": appliance,
        "composite": None,
        "metrics": metrics,
    }
    return compiled, errors


def build(check_only=False):
    try:
        return _build(check_only)
    except (KeyError, ValueError, TypeError, OverflowError) as exc:
        print(f"VALIDATION ERROR: invalid derived leaderboard: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"Leaderboard I/O error: {exc}", file=sys.stderr)
        return 1


def _publish_snapshot(path, contents):
    """Expose the complete bytes at one same-filesystem replace."""
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        previous_mode = S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        previous_mode = None
    pending = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    # Exclusive creation isolates publishers. New outputs retain the normal umask.
    opener = partial(os.open, mode=0o666 if previous_mode is None else 0o600)
    staged = io.open(pending, "xb", opener=opener)
    try:
        with staged:
            if staged.write(contents) != len(contents):
                raise OSError("short write while staging leaderboard")
            staged.flush()
            if previous_mode is not None and os.name == "posix":
                os.fchmod(staged.fileno(), previous_mode)
            os.fsync(staged.fileno())
        os.replace(pending, path)
    except BaseException:
        pending.unlink(missing_ok=True)
        raise


def _group_runs(runs, *fields):
    groups = {}
    key = itemgetter(*fields)
    for run in runs:
        groups.setdefault(key(run), []).append(run)
    return groups


def _fidelity_anchors(runs):
    """Pick a per-display median independently for each measured fidelity bucket."""
    anchors = {}
    for display, model_runs in sorted(_group_runs(runs, "model_display").items()):
        buckets = {}
        for name in ("short", "long_32k"):
            field = f"{name}_nll"
            measured = []
            for run in model_runs:
                fid = run["metrics"]["fidelity"]
                if fid and fid.get("supported") and fid.get(field) is not None:
                    measured.append((run["fidelity"], fid))
            buckets[field] = buckets[f"{name}_tier"] = None
            for tier in ("lossless", "calibrated", "observed"):
                values = [fid[field] for level, fid in measured if tier == "observed" or level == tier]
                if values:
                    anchor = _round(median(values), 4)
                    buckets[field], buckets[f"{name}_tier"] = anchor, tier
                    for _, fid in measured:
                        fid[f"{name}_delta_nll"] = _round(fid[field] - anchor, 4)
                    break
        if buckets["short_nll"] is not None or buckets["long_32k_nll"] is not None:
            anchors[display] = buckets
    return anchors


def _score_family(group, anchor_runs, fidelity_anchors):
    anchor = compute_family_anchors(anchor_runs)
    for run in group:
        run["composite"] = compute_composite(run["metrics"], fidelity_anchors.get(run["model_display"]), anchor)
    return anchor


def _build(check_only=False):
    if not RUNS_DIR.is_dir():
        print(f"Error: {RUNS_DIR} does not exist", file=sys.stderr)
        return 1

    all_errors = []
    runs = []
    for run_dir in sorted(p for p in RUNS_DIR.iterdir() if p.is_dir()):
        compiled, errs = load_and_validate_run(run_dir)
        all_errors.extend(errs)
        if compiled:
            runs.append(compiled)

    if all_errors:
        for err in all_errors:
            print(f"VALIDATION ERROR: {err}", file=sys.stderr)
        return 1

    fidelity_anchors = _fidelity_anchors(runs)
    family_anchors = {}
    active_count = 0
    for family, group in sorted(_group_runs(runs, "model_family").items()):
        # Select package winners on all-run anchors, then publish on winner-only anchors.
        anchors = _score_family(group, group, fidelity_anchors)
        packages = _group_runs(group, "tp_tier", "package")
        active_count += len(packages)
        for versions in packages.values():
            winner = max(versions, key=lambda r: (r["composite"]["total"], r["date"], r["id"]))
            for run in versions:
                run["history_count"] = len(versions) - 1
                run["is_current_best"] = run is winner
                run["superseded_by"] = None if run is winner else winner["id"]
        if len(packages) < len(group):
            anchors = _score_family(group, (r for r in group if r["is_current_best"]), fidelity_anchors)
        family_anchors[family] = anchors

    runs.sort(key=lambda r: (not r["is_current_best"], -r["composite"]["total"], r["id"]))

    tiers = [dict(id=tier, label=group[0]["tp_tier_label"], min_memory_gb=min(r["min_memory_gb"] for r in group))
             for tier, group in _group_runs(runs, "tp_tier").items()]
    payload = {
        "schema_version": 6,
        "protocol_version": json.loads((ROOT / "protocol.json").read_text(encoding="utf-8"))["version"],
        "scoring_weights": SCORING_WEIGHTS,
        "fidelity_anchors": fidelity_anchors,
        "family_anchors": family_anchors,
        "run_count": len(runs),
        "active_run_count": active_count,
        "tiers": sorted(tiers, key=lambda tier: (-tier["min_memory_gb"], tier["id"])),
        "model_families": list(family_anchors),
        "hardware_groups": sorted({r["hardware_group"] for r in runs}),
        "runs": runs,
    }

    # Validate derived anchors and ratios in --check too: finite inputs can
    # overflow during aggregation. Never approve an unserializable artifact.
    serialized = json.dumps(payload, indent=2, allow_nan=False) + "\n"
    if not check_only:
        _publish_snapshot(OUT_PATH, serialized.encode("utf-8"))
        print(f"Wrote {len(runs)} runs to {OUT_PATH.relative_to(ROOT)}")
    else:
        print(f"Validated {len(runs)} runs cleanly.")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Validate only without writing output")
    args = parser.parse_args()
    return build(check_only=args.check)


if __name__ == "__main__":
    sys.exit(main())
