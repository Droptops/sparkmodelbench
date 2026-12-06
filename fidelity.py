# SPDX-License-Identifier: AGPL-3.0-only
"""Prompt-logprob distribution fidelity (short mixed + 32K long-context NLL)."""
import hashlib
import http.client
import json
import math
from pathlib import Path
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


def _local_mem_available_gib():
    meminfo = Path("/proc/meminfo")
    if not meminfo.is_file():
        return None
    try:
        for line in meminfo.read_text().splitlines():
            if line.startswith("MemAvailable:"):
                parts = line.split()
                if len(parts) >= 2:
                    return int(parts[1]) / (1024.0 * 1024.0)
    except OSError:
        return None
    return None


def _is_sglang_server(base, key):
    headers = {}
    if key:
        headers["Authorization"] = "Bearer " + key
    try:
        req = urllib.request.Request(base + "/v1/models", headers=headers)
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        for row in data.get("data") or []:
            if str(row.get("owned_by", "")).lower() == "sglang":
                return True
    except Exception:
        return False
    return False


def _sglang_long_memory_guard(base, key, api_mode, min_avail_gib=40.0):
    host = (urllib.parse.urlparse(base).hostname or "").lower()
    if host not in ("127.0.0.1", "localhost", "::1"):
        return None
    avail = _local_mem_available_gib()
    if avail is None or avail >= min_avail_gib:
        return None
    if api_mode == "sglang_generate" or _is_sglang_server(base, key):
        return (
            f"SGLang 32K prompt logprobs (~32 GiB unchunked logits) exceeds "
            f"{avail:.1f} GiB MemAvailable on unified-memory host"
        )
    return None


def _extract_echo_logprobs(data):
    choices = data.get("choices") or []
    if not choices:
        return None
    choice = choices[0]
    lp = choice.get("logprobs")
    if isinstance(lp, dict):
        if isinstance(lp.get("token_logprobs"), list):
            return lp["token_logprobs"]
        if isinstance(lp.get("content"), list):
            return [row.get("logprob") if isinstance(row, dict) else None for row in lp["content"]]
    return None


def _extract_prompt_logprobs(data):
    choices = data.get("choices") or []
    choice = choices[0] if choices else {}
    prompt_lp = choice.get("prompt_logprobs")
    if prompt_lp is None and isinstance(data, dict):
        prompt_lp = data.get("prompt_logprobs")
    if not isinstance(prompt_lp, list):
        return None
    out = []
    for row in prompt_lp:
        if row is None:
            out.append(None)
        elif isinstance(row, dict) and len(row) == 1:
            first = next(iter(row.values()))
            out.append(first.get("logprob") if isinstance(first, dict) else first)
        elif isinstance(row, dict) and row:
            # Some servers include top-1 alongside the prompt token even at prompt_logprobs=0;
            # reject ambiguous multi-entry slots unless only one entry has no rank or rank > 1.
            return None
        else:
            out.append(None)
    return out


def _extract_sglang_generate_logprobs(data):
    meta = data.get("meta_info") if isinstance(data, dict) else None
    if not isinstance(meta, dict):
        return None
    inp = meta.get("input_token_logprobs")
    if not isinstance(inp, list):
        return None
    out = []
    for row in inp:
        if isinstance(row, (list, tuple)) and row:
            out.append(row[0])
        elif isinstance(row, dict):
            out.append(row.get("logprob"))
        else:
            out.append(None)
    return out


def _score_chunk(base, model, key, text, skip_tokens, api_mode="echo", timeout=900):
    if api_mode == "sglang_generate":
        url = base + "/generate"
        body = {
            "text": text,
            "sampling_params": {"max_new_tokens": 1, "temperature": 0.0},
            "return_logprob": True,
            "logprob_start_len": 0,
        }
    else:
        url = base + "/v1/completions"
        body = {
            "model": model,
            "prompt": text,
            "max_tokens": 1,
            "temperature": 0,
        }
        if api_mode == "echo":
            body.update({"echo": True, "logprobs": 1})
        else:
            body["prompt_logprobs"] = 0
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(
        url,
        json.dumps(body).encode("utf-8"),
        headers=headers,
    )
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:200].strip()
        except OSError:
            pass
        finally:
            code = exc.code
            reason = exc.reason
            exc.close()
        if code in (400, 404, 405, 422, 501):
            return {"unsupported": f"HTTP {code}: {detail or reason}"}
        raise RuntimeError(f"HTTP {code}: {detail or reason}") from exc
    elapsed = time.monotonic() - t0
    if isinstance(data, dict) and data.get("error"):
        msg = str(data["error"])[:200]
        return {"unsupported": msg}
    if api_mode == "echo":
        raw_lps = _extract_echo_logprobs(data)
    elif api_mode == "prompt_logprobs":
        raw_lps = _extract_prompt_logprobs(data)
    else:
        raw_lps = _extract_sglang_generate_logprobs(data)
    if not raw_lps:
        return {"unsupported": f"server response omitted {api_mode} prompt logprobs"}
    usage = data.get("usage")
    if usage is not None and not isinstance(usage, dict):
        return {"unsupported": "usage must be an object"}
    prompt_tokens = (usage or {}).get("prompt_tokens")
    if prompt_tokens is None and isinstance(data.get("meta_info"), dict):
        prompt_tokens = data["meta_info"].get("prompt_tokens")
    if prompt_tokens is not None and (type(prompt_tokens) is not int or prompt_tokens <= 0):
        return {"unsupported": "prompt_tokens must be a positive integer when supplied"}
    if prompt_tokens is not None and len(raw_lps) >= prompt_tokens:
        prompt_lps = raw_lps[:prompt_tokens]
    elif api_mode in ("prompt_logprobs", "sglang_generate"):
        prompt_lps = raw_lps
    elif len(raw_lps) > 1:
        prompt_lps = raw_lps[:-1]
    else:
        return {"unsupported": "server did not echo prompt token logprobs"}
    if len(prompt_lps) < max(skip_tokens + 32, 64):
        return {"unsupported": f"echoed prompt logprobs too short ({len(prompt_lps)} tokens)"}
    tail = prompt_lps[skip_tokens:]
    nll_sum = 0.0
    scored = 0
    non_finite = 0
    for val in tail:
        if val is None:
            continue
        # Keep representable logprobs, allowing tiny positive noise that rounds to zero.
        if type(val) not in (int, float) or not -sys.float_info.max <= val <= 0.01:
            non_finite += 1
            continue
        nll_sum += -min(0.0, float(val))
        scored += 1
    if scored < 32:
        return {"unsupported": f"too few finite prompt logprobs ({scored})"}
    if not math.isfinite(nll_sum):
        return {"unsupported": "prompt negative log-likelihood sum exceeds the measurement range"}
    mean_nll = nll_sum / scored
    return {
        "prompt_tokens": prompt_tokens if prompt_tokens is not None else len(prompt_lps),
        "scored_tokens": scored,
        "nll_sum": round(nll_sum, 6),
        "mean_nll": round(mean_nll, 6),
        "ppl": round(math.exp(min(mean_nll, 50.0)), 4),
        "non_finite": non_finite,
        "wall_s": round(elapsed, 3),
    }


def _aggregate(rows):
    scored = sum(r["scored_tokens"] for r in rows)
    nll_sum = sum(r["nll_sum"] for r in rows)
    non_finite = sum(r["non_finite"] for r in rows)
    wall_s = sum(r["wall_s"] for r in rows)
    mean_nll = (nll_sum / scored) if scored else None
    if scored and math.isinf(nll_sum):
        mean_nll = math.fsum(r["nll_sum"] / scored for r in rows)
    return {
        "chunks": len(rows),
        "scored_tokens": scored,
        "mean_nll": round(mean_nll, 6) if mean_nll is not None else None,
        "ppl": round(math.exp(min(mean_nll, 50.0)), 4) if mean_nll is not None else None,
        "non_finite": non_finite,
        "wall_s": round(wall_s, 2),
    }


def measure_fidelity(base, model, key, corpus_path, context_limit, portable, settings):
    corpus_file = Path(corpus_path)
    raw_bytes = corpus_file.read_bytes()
    corpus_sha = hashlib.sha256(raw_bytes).hexdigest()
    corpus = json.loads(raw_bytes.decode("utf-8"))
    skip_tokens = int(settings.get("skip_tokens", corpus.get("skip_tokens", 32)))
    timeout = int(settings.get("timeout_s", 900))

    chunks = []

    def unsupported(reason):
        summary = {"supported": False, "reason": reason, "corpus_sha256": corpus_sha}
        return summary, {"summary": summary, "chunks": chunks}

    def score(item, mode):
        return _score_chunk(base, model, key, item["text"], skip_tokens, api_mode=mode, timeout=timeout)

    if portable:
        return unsupported("chat-only portable mode; prompt logprobs require /v1/completions")

    api_mode = None
    for item in corpus["short"]:
        if api_mode is None:
            reasons = []
            for api_mode in ("echo", "prompt_logprobs", "sglang_generate"):
                rec = score(item, api_mode)
                if "unsupported" not in rec:
                    break
                reasons.append(f"{api_mode}: {rec['unsupported']}")
            else:
                return unsupported("; ".join(reasons))
        else:
            rec = score(item, api_mode)
            if "unsupported" in rec:
                return unsupported(rec["unsupported"])
        chunks.append({"id": item["id"], "category": item["category"], "bucket": "short", **rec})

    short_count = len(chunks)
    long_item = corpus.get("long_32k")
    long_summary = None
    if long_item:
        min_ctx = int(long_item.get("min_context", 36864))
        guard = _sglang_long_memory_guard(base, key, api_mode)
        if context_limit and context_limit < min_ctx:
            long_summary = {"skip": f"context limit ({context_limit}) below {min_ctx}"}
        elif guard:
            long_summary = {"skip": guard}
        else:
            try:
                rec = score(long_item, api_mode)
            except (RuntimeError, OSError, ValueError, http.client.HTTPException) as exc:
                rec = {"unsupported": str(exc)[:200]}
            if "unsupported" in rec:
                long_summary = {"error": rec["unsupported"]}
            else:
                chunks.append({"id": long_item["id"], "category": long_item["category"], "bucket": "long_32k", **rec})
                long_summary = {k: rec[k] for k in ("prompt_tokens", "scored_tokens", "mean_nll", "ppl",
                                                    "non_finite", "wall_s")}

    summary = {
        "supported": True,
        "api_mode": api_mode,
        "corpus_sha256": corpus_sha,
        "skip_tokens": skip_tokens,
        "short": _aggregate(chunks[:short_count]),
        "long_32k": long_summary,
        "overall": _aggregate(chunks),
    }
    return summary, {"summary": summary, "chunks": chunks}
