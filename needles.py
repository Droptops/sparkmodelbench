# SPDX-License-Identifier: AGPL-3.0-only
"""Seeded multi-depth 2-hop long-context needle retrieval over /v1/chat/completions."""
import json
import random
import re
from statistics import median
import time
import urllib.error
import urllib.request


def _unique_tokens(rng, count, prefix, lo, hi, width):
    if not 0 <= count <= hi - lo + 1:
        raise ValueError("unique token count exceeds the available range or is negative")
    seen = set()
    out = []
    while len(out) < count:
        token = f"{prefix}{rng.randint(lo, hi):0{width}d}"
        if token not in seen:
            seen.add(token)
            out.append(token)
    return out


def _build_table(seed, rows):
    rng = random.Random(seed)
    keys = _unique_tokens(rng, rows, "k", 0, 999999, 6)
    codes = _unique_tokens(rng, rows, "c", 0, 999999, 6)
    vals = _unique_tokens(rng, rows, "", 10000000, 99999999, 8)
    table_a = "\n".join(f"{k} -> {c}" for k, c in zip(keys, codes))
    order = list(range(rows))
    rng.shuffle(order)
    table_b = "\n".join(f"{codes[j]} = {vals[j]}" for j in order)
    prefix = f"Table A maps keys to codes:\n{table_a}\n\nTable B maps codes to values:\n{table_b}"
    return prefix, keys, codes, vals


def _stratified_indices(rng, rows, count):
    indices = []
    for q in range(count):
        lo = int(rows * (q / count + 0.08 / count))
        hi = max(lo, int(rows * ((q + 1) / count - 0.08 / count)) - 1)
        indices.append(rng.randint(lo, min(rows - 1, hi)))
    return indices


def strip_thinking(text):
    if not text:
        return ""
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    if "<think>" in cleaned:
        cleaned = cleaned.split("<think>", 1)[0]
    return cleaned.strip()


def grade_answer(content, expected):
    visible = strip_thinking(content)
    nums = re.findall(r"\b\d{8}\b", visible)
    got = nums[-1] if nums and len(nums) <= 3 else None
    return got == expected, got


def _ask(base, model, key, prompt, effort, max_tokens, seed, timeout=900):
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0,
        "top_p": 1,
        "seed": seed,
        "max_tokens": max_tokens,
        "stream": False,
    }
    if effort != "default":
        body["reasoning_effort"] = effort
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(
        base + "/v1/chat/completions",
        json.dumps(body).encode("utf-8"),
        headers=headers,
    )
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    elapsed = time.monotonic() - t0
    if isinstance(data, dict) and data.get("error"):
        raise RuntimeError(str(data["error"])[:200])
    choice = data["choices"][0]
    msg = choice.get("message") or {}
    usage = data.get("usage") or {}
    details = usage.get("prompt_tokens_details") or {}
    cached = details.get("cached_tokens")
    if cached is None:
        cached = usage.get("cached_tokens")
    return {
        "content": msg.get("content") or "",
        "finish_reason": choice.get("finish_reason"),
        "prompt_tokens": usage.get("prompt_tokens"),
        "cached_prompt_tokens": cached,
        "completion_tokens": usage.get("completion_tokens"),
        "wall_s": round(elapsed, 2),
    }


def run_needles(base, model, key, context_limit, effort, settings):
    seed = int(settings["seed"])
    tables_per_depth = int(settings["tables_per_depth"])
    queries_per_table = int(settings["queries_per_table"])
    max_tokens = int(settings.get("max_tokens", 2048))
    timeout = int(settings.get("timeout_s", 900))

    cases = []
    depth_summary = {}
    total_passed = 0
    total_cases = 0
    total_wall = 0.0

    for spec in settings["depths"]:
        depth = int(spec["depth"])
        rows = int(spec["rows"])
        dkey = str(depth)
        if context_limit and depth + max_tokens > context_limit:
            depth_summary[dkey] = {"skip": f"context limit ({context_limit}) including output reserve"}
            continue
        d_passed = 0
        d_total = 0
        d_wall = 0.0
        d_prompt_tokens = []
        for t_idx in range(tables_per_depth):
            t_seed = seed + depth * 100 + t_idx
            prefix, keys, codes, vals = _build_table(t_seed, rows)
            q_rng = random.Random(t_seed + 17)
            targets = _stratified_indices(q_rng, rows, queries_per_table)
            for q_idx, row_idx in enumerate(targets):
                target_key = keys[row_idx]
                target_code = codes[row_idx]
                expected = vals[row_idx]
                prompt = (
                    f"{prefix}\n\n"
                    f"Find the code for key {target_key} in Table A, then find that code's value in Table B. "
                    "Reply with the 8-digit value only."
                )
                t0 = time.monotonic()
                try:
                    resp = _ask(base, model, key, prompt, effort, max_tokens, seed, timeout=timeout)
                    passed, got = grade_answer(resp["content"], expected)
                    err = None
                except (OSError, ValueError, KeyError, IndexError, RuntimeError, urllib.error.URLError) as exc:
                    resp = {
                        "content": "",
                        "finish_reason": None,
                        "prompt_tokens": None,
                        "cached_prompt_tokens": None,
                        "completion_tokens": None,
                        "wall_s": round(time.monotonic() - t0, 2),
                    }
                    passed, got, err = False, None, str(exc)[:200]
                d_total += 1
                total_cases += 1
                if passed:
                    d_passed += 1
                    total_passed += 1
                d_wall += resp["wall_s"]
                total_wall += resp["wall_s"]
                if isinstance(resp["prompt_tokens"], int):
                    d_prompt_tokens.append(resp["prompt_tokens"])
                cases.append({
                    "depth": depth,
                    "table": t_idx,
                    "query": q_idx,
                    "key": target_key,
                    "code": target_code,
                    "expected": expected,
                    "got": got,
                    "passed": passed,
                    "finish_reason": resp["finish_reason"],
                    "prompt_tokens": resp["prompt_tokens"],
                    "cached_prompt_tokens": resp["cached_prompt_tokens"],
                    "completion_tokens": resp["completion_tokens"],
                    "wall_s": resp["wall_s"],
                    "output_tail": resp["content"][-120:],
                    "error": err,
                })
        depth_summary[dkey] = {
            "passed": d_passed,
            "total": d_total,
            "prompt_tokens_median": int(round(median(d_prompt_tokens))) if d_prompt_tokens else None,
            "wall_s": round(d_wall, 2),
        }

    summary = {
        "passed": total_passed,
        "total": total_cases,
        "pass_rate": round(total_passed / total_cases, 4) if total_cases else None,
        "wall_s": round(total_wall, 2),
        "depths": depth_summary,
    }
    return summary, {"summary": summary, "cases": cases}
