// SPDX-License-Identifier: AGPL-3.0-only
(() => {
  const PILLARS = [
    { key: "quality", label: "Quality & Gates", short: "Qual", max: 25, color: "#34d399" },
    { key: "fidelity", label: "Recall & Fidelity", short: "Fid", max: 20, color: "#2dd4bf" },
    { key: "c4", label: "Staggered C4", short: "C4", max: 20, color: "#00e5ff" },
    { key: "prefill", label: "Prefill & Replay", short: "Prefill", max: 15, color: "#a78bfa" },
    { key: "decode", label: "Decode", short: "Decode", max: 12, color: "#ff9f1c" },
    { key: "concurrency", label: "Concurrency", short: "Conc", max: 8, color: "#f472b6" },
  ];

  const FIDELITY_META = {
    lossless: { cls: "fid-lossless", icon: "◆", label: "Lossless" },
    calibrated: { cls: "fid-calibrated", icon: "◈", label: "Calibrated" },
    lossy: { cls: "fid-lossy", icon: "⚠", label: "Lossy" },
  };

  const TIER_DESCRIPTIONS = {
    "tp2-256gb": "2× NVIDIA DGX Spark · Dual-Rail ConnectX-7 RoCE v2 · Requires TP=2",
    "tp1-128gb": "1× NVIDIA DGX Spark · Single-Node Unified Memory · Runs at TP=1",
  };

  const BASE_TITLE = "SparkModelBench · Enntity Labs Inference Leaderboard";
  const VALID_FIDELITIES = new Set(["all", "lossless", "calibrated", "lossy"]);
  const VALID_CHART_MODES = new Set(["composite", "decode", "prefill", "concurrency", "c4"]);
  const VALID_SORT_KEYS = new Set([
    "composite",
    "engine",
    "quality",
    "needles",
    "fidelity_nll",
    "c4_wall",
    "decode_code",
    "decode_prose",
    "decode_structured",
    "prefill_32k",
    "replay_32k",
    "c8_agg",
  ]);
  const LOWER_IS_BETTER_SORTS = new Set(["replay_32k", "c4_wall", "engine", "fidelity_nll"]);

  const state = {
    data: null,
    tier: "all",
    model: "all",
    fidelity: "all",
    search: "",
    sortKey: "composite",
    sortDir: "desc",
    showHistory: false,
    activeRunId: null,
    openCharts: new Set(),
    chartModeByModel: new Map(),
    colorMap: new Map(),
  };

  function normSlug(str) {
    return String(str ?? "")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "");
  }

  function resolveTier(raw) {
    if (!raw || !state.data) return "all";
    const s = normSlug(raw);
    if (!s || s === "all") return "all";
    for (const t of state.data.tiers) {
      if (t.id.toLowerCase() === raw.trim().toLowerCase() || normSlug(t.id) === s) return t.id;
    }
    const matches = state.data.tiers.filter(
      (t) => normSlug(t.id).includes(s) || normSlug(t.label).includes(s)
    );
    return matches.length === 1 ? matches[0].id : "all";
  }

  function resolveModelQuery(raw) {
    if (!raw || !state.data) return { model: "all", search: "" };
    const trimmed = raw.trim();
    const low = trimmed.toLowerCase();
    const slug = normSlug(trimmed);
    if (!slug || low === "all") return { model: "all", search: "" };

    const families = state.data.model_families || [];
    // 1. Exact or punctuation-insensitive match on model_family (e.g. Qwen3.8-27B / qwen38-27b)
    const exactFam = families.find((f) => f.toLowerCase() === low || normSlug(f) === slug);
    if (exactFam) return { model: exactFam, search: "" };

    // 2. Unique prefix match on model_family (e.g. ling -> Ling-3.2-air, not Inkling-2-Mini)
    const prefFams = families.filter((f) => f.toLowerCase().startsWith(low) || normSlug(f).startsWith(slug));
    if (prefFams.length === 1) return { model: prefFams[0], search: "" };

    // 3. Unique substring match on model_family (e.g. 27b, flash-next)
    const subFams = families.filter((f) => f.toLowerCase().includes(low) || normSlug(f).includes(slug));
    if (subFams.length === 1) return { model: subFams[0], search: "" };

    // 3. Exact or unique match on model_display (e.g. LingSante-3.2-air / lingsante)
    const displays = [...new Set(state.data.runs.map((r) => r.model_display))];
    const exactDisp = displays.find((d) => d.toLowerCase() === low || normSlug(d) === slug);
    const subDisps = exactDisp
      ? [exactDisp]
      : displays.filter((d) => d.toLowerCase().includes(low) || normSlug(d).includes(slug));
    if (subDisps.length === 1) {
      const sample = state.data.runs.find((r) => r.model_display === subDisps[0]);
      if (sample) {
        return {
          model: sample.model_family,
          search: sample.model_display !== sample.model_family ? sample.model_display : "",
        };
      }
    }

    // 4. Multi-family prefix/substring (e.g. ?model=qwen -> shows all Qwen models via search)
    if (subFams.length > 1) return { model: "all", search: trimmed };

    return { model: "all", search: trimmed };
  }

  function buildShareUrl(overrides = {}) {
    const tier = overrides.tier !== undefined ? overrides.tier : state.tier;
    const model = overrides.model !== undefined ? overrides.model : state.model;
    const fidelity = overrides.fidelity !== undefined ? overrides.fidelity : state.fidelity;
    const search = overrides.search !== undefined ? overrides.search : state.search;
    const sortKey = overrides.sortKey !== undefined ? overrides.sortKey : state.sortKey;
    const sortDir = overrides.sortDir !== undefined ? overrides.sortDir : state.sortDir;
    const showHistory = overrides.showHistory !== undefined ? overrides.showHistory : state.showHistory;
    const runId = overrides.runId !== undefined ? overrides.runId : state.activeRunId;
    const chartMode =
      overrides.chart !== undefined
        ? overrides.chart
        : model !== "all"
          ? state.openCharts.has(model)
            ? state.chartModeByModel.get(model) || "composite"
            : "0"
          : null;

    const params = new URLSearchParams();
    if (tier && tier !== "all") params.set("tier", tier);
    if (model && model !== "all") params.set("model", model);
    if (fidelity && fidelity !== "all") params.set("fidelity", fidelity);
    if (search && search.trim()) params.set("q", search.trim());
    if (sortKey && sortKey !== "composite") {
      params.set("sort", sortKey);
      const defaultDir = LOWER_IS_BETTER_SORTS.has(sortKey) ? "asc" : "desc";
      if (sortDir && sortDir !== defaultDir) params.set("dir", sortDir);
    } else if (sortDir === "asc") {
      params.set("sort", "composite");
      params.set("dir", "asc");
    }
    if (showHistory) params.set("history", "1");
    if (chartMode && chartMode !== "composite") {
      params.set("chart", chartMode);
    }
    if (runId) params.set("run", runId);

    const qs = params.toString();
    const base = `${window.location.origin}${window.location.pathname}`;
    return qs ? `${base}?${qs}` : base;
  }

  function updateDocumentTitle() {
    if (state.activeRunId && state.data) {
      const r = state.data.runs.find((x) => x.id === state.activeRunId);
      if (r) {
        document.title = `${r.engine_display} · ${r.model_display} · SparkModelBench`;
        return;
      }
    }
    if (state.model !== "all") {
      document.title = `${state.model} · SparkModelBench`;
      return;
    }
    if (state.search.trim()) {
      document.title = `${state.search.trim()} · SparkModelBench`;
      return;
    }
    if (state.tier !== "all" && state.data) {
      const t = state.data.tiers.find((x) => x.id === state.tier);
      if (t) {
        document.title = `${t.label} · SparkModelBench`;
        return;
      }
    }
    document.title = BASE_TITLE;
  }

  function syncUrl(push = false) {
    updateDocumentTitle();
    try {
      const nextUrl = buildShareUrl();
      if (nextUrl === window.location.href) return;
      if (push) window.history.pushState(null, "", nextUrl);
      else window.history.replaceState(null, "", nextUrl);
    } catch (_) {
      // Ignore history restrictions on file:// origins
    }
  }

  function applyUrlParams() {
    const params = new URLSearchParams(window.location.search);
    state.tier = resolveTier(params.get("tier"));
    state.model = "all";
    state.search = "";
    state.fidelity = "all";
    state.sortKey = "composite";
    state.sortDir = "desc";
    state.showHistory = false;
    state.activeRunId = null;
    state.openCharts.clear();
    state.chartModeByModel.clear();

    const rawModel = params.get("model") || params.get("family");
    if (rawModel) {
      const resolved = resolveModelQuery(rawModel);
      state.model = resolved.model;
      if (resolved.search) state.search = resolved.search;
    }

    const rawQuery = params.get("q") ?? params.get("search");
    if (rawQuery !== null && rawQuery.trim()) {
      state.search = rawQuery.trim();
    }

    const rawFid = (params.get("fidelity") || "").trim().toLowerCase();
    if (VALID_FIDELITIES.has(rawFid)) {
      state.fidelity = rawFid;
    }

    const rawHist = (params.get("history") || "").trim().toLowerCase();
    state.showHistory = rawHist === "1" || rawHist === "true" || rawHist === "all";

    const rawSort = (params.get("sort") || "").trim().toLowerCase();
    if (VALID_SORT_KEYS.has(rawSort)) {
      state.sortKey = rawSort;
      state.sortDir = LOWER_IS_BETTER_SORTS.has(rawSort) ? "asc" : "desc";
    }
    const rawDir = (params.get("dir") || "").trim().toLowerCase();
    if (rawDir === "asc" || rawDir === "desc") {
      state.sortDir = rawDir;
    }

    // If a specific run is requested, ensure it isn't hidden by mismatched tier/model
    const rawRun = (params.get("run") || "").trim();
    const matchedRun = rawRun
      ? state.data.runs.find((r) => r.id.toLowerCase() === rawRun.toLowerCase())
      : null;
    if (matchedRun) {
      state.activeRunId = matchedRun.id;
      if (!rawModel) state.model = matchedRun.model_family;
    }

    // Reconcile tier vs model so a direct ?model= link never lands on an empty screen
    if (state.model !== "all" && state.tier !== "all") {
      const hasInTier = state.data.runs.some(
        (r) => r.model_family === state.model && r.tp_tier === state.tier
      );
      if (!hasInTier) state.tier = "all";
    }

    // Chart visibility & mode from ?chart=
    const rawChart = (params.get("chart") ?? params.get("charts") ?? "").trim().toLowerCase();
    const chartDisabled = rawChart === "0" || rawChart === "false" || rawChart === "off" || rawChart === "none";
    if (state.model !== "all") {
      if (!chartDisabled) {
        state.openCharts.add(state.model);
        if (VALID_CHART_MODES.has(rawChart)) {
          state.chartModeByModel.set(state.model, rawChart);
        }
      }
    } else if (VALID_CHART_MODES.has(rawChart)) {
      for (const fam of state.data.model_families || []) {
        state.openCharts.add(fam);
        state.chartModeByModel.set(fam, rawChart);
      }
    }

    updateDocumentTitle();
  }

  function visibleBaseRuns() {
    if (!state.data) return [];
    return state.showHistory
      ? state.data.runs
      : state.data.runs.filter((r) => r.is_current_best !== false);
  }

  function packageHistoryFor(run) {
    if (!state.data || !run) return [];
    const pkg = run.package || run.id;
    return state.data.runs
      .filter(
        (x) =>
          (x.package || x.id) === pkg &&
          x.model_family === run.model_family &&
          x.tp_tier === run.tp_tier
      )
      .sort((a, b) => {
        if ((b.is_current_best !== false) !== (a.is_current_best !== false)) {
          return b.is_current_best !== false ? 1 : -1;
        }
        return (b.date || "").localeCompare(a.date || "") || (b.composite?.total || 0) - (a.composite?.total || 0);
      });
  }

  function syncToolbarControls() {
    renderTierTabs();
    renderModelTabs();
    const histBtn = $("historyToggle");
    if (histBtn && state.data) {
      const archived = state.data.runs.filter((r) => r.is_current_best === false).length;
      histBtn.hidden = archived === 0;
      histBtn.classList.toggle("active", state.showHistory);
      histBtn.setAttribute("aria-pressed", String(state.showHistory));
      const cnt = $("historyCount");
      if (cnt) cnt.textContent = state.showHistory ? `all ${state.data.runs.length}` : `+${archived}`;
    }
    const fidEl = $("fidelityFilter");
    if (fidEl) fidEl.value = state.fidelity;
    const searchEl = $("searchInput");
    if (searchEl) searchEl.value = state.search;
  }

  async function copyShareLink(url, btn) {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(url);
      } else {
        const ta = document.createElement("textarea");
        ta.value = url;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        document.body.removeChild(ta);
      }
      if (btn) {
        const orig = btn.dataset.origLabel || btn.textContent;
        btn.dataset.origLabel = orig;
        btn.textContent = "Copied ✓";
        btn.classList.add("copied");
        clearTimeout(btn._copyTimer);
        btn._copyTimer = setTimeout(() => {
          btn.textContent = orig;
          btn.classList.remove("copied");
        }, 1600);
      }
    } catch (_) {
      window.prompt("Copy link:", url);
    }
  }

  const $ = (id) => document.getElementById(id);

  const numberFormats = new Map();

  function fmt(v, digits = 2) {
    if (v === null || v === undefined || Number.isNaN(v)) return "—";
    if (!numberFormats.has(digits)) {
      numberFormats.set(digits, new Intl.NumberFormat("en-US", {
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      }));
    }
    return numberFormats.get(digits).format(Number(v));
  }

  function fmtInt(v) {
    if (v === null || v === undefined || Number.isNaN(v)) return "—";
    return Math.round(Number(v)).toLocaleString("en-US");
  }

  function fmtSigned(v, digits = 4) {
    if (v === null || v === undefined || Number.isNaN(v)) return "—";
    const n = Number(v);
    if (Math.abs(n) < Math.pow(10, -digits) / 2) return `0.${"0".repeat(digits)}`;
    return `${n > 0 ? "+" : "−"}${Math.abs(n).toFixed(digits)}`;
  }

  function fmtCtx(v) {
    if (!v) return "";
    if (v >= 1048576) return "1M ctx";
    return `${Math.round(v / 1024)}K ctx`;
  }

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function fidelityBadge(run, showDetail = false) {
    const f = FIDELITY_META[run.fidelity] || FIDELITY_META.calibrated;
    const tip = run.fidelity_label || run.precision_short || f.label;
    const text = showDetail && run.fidelity_label ? `${f.icon} ${f.label} · ${run.fidelity_label}` : `${f.icon} ${f.label}`;
    return `<span class="fid-badge ${f.cls}" title="${esc(tip)}">${esc(text)}</span>`;
  }

  function assignColors(runs) {
    state.colorMap.clear();
    const compPalette = ["#34d399", "#a78bfa", "#fb7185", "#2dd4bf", "#818cf8"];
    const byModel = new Map();
    for (const r of runs) {
      if (!byModel.has(r.model_family)) byModel.set(r.model_family, []);
      byModel.get(r.model_family).push(r);
    }
    for (const list of byModel.values()) {
      let idx = 0;
      for (const r of list) {
        if (r.engine_vendor === "Enntity" && !r.engine_display.includes("Strict")) {
          state.colorMap.set(r.id, r.model_display.includes("LingSante") ? "#fb923c" : "#ff9f1c");
        } else if (r.engine_vendor === "Enntity") {
          state.colorMap.set(r.id, "#00e5ff");
        } else {
          state.colorMap.set(r.id, compPalette[idx++ % compPalette.length]);
        }
      }
    }
  }

  function colorFor(run) {
    return state.colorMap.get(run.id) || "#00e5ff";
  }

  function getSortValue(run, key) {
    const m = run.metrics;
    switch (key) {
      case "composite":
        return run.composite?.total ?? null;
      case "engine":
        return `${run.engine_display} ${run.model_display}`.toLowerCase();
      case "quality":
        return m.quality.total ? m.quality.passed / m.quality.total : -1;
      case "needles":
        return m.needles?.total ? m.needles.passed / m.needles.total : -1;
      case "fidelity_nll": {
        const f = m.fidelity;
        if (!f || !f.supported) return null;
        const ds = f.short_delta_nll != null ? Math.abs(f.short_delta_nll) : null;
        const dl = f.long_32k_delta_nll != null ? Math.abs(f.long_32k_delta_nll) : null;
        if (ds != null && dl != null) return Math.max(ds, dl);
        return dl ?? ds;
      }
      case "c4_wall":
        return m.c4?.median_wall_s ?? null;
      case "decode_code":
        return m.decode.code?.tokens_s ?? null;
      case "decode_prose":
        return m.decode.prose?.tokens_s ?? null;
      case "decode_structured":
        return m.decode.structured?.tokens_s ?? null;
      case "prefill_32k":
        return m.prefill["32768"]?.cold_tokens_s ?? null;
      case "replay_32k":
        return m.prefill["32768"]?.replay_ttft_s ?? null;
      case "c8_agg":
        return m.concurrency["8"]?.aggregate_tokens_s ?? null;
      default:
        return null;
    }
  }

  function sortRuns(list) {
    const dir = state.sortDir === "asc" ? 1 : -1;
    return [...list].sort((a, b) => {
      const va = getSortValue(a, state.sortKey);
      const vb = getSortValue(b, state.sortKey);
      if (va === null && vb === null) return 0;
      if (va === null) return 1;
      if (vb === null) return -1;
      if (typeof va === "string") return va.localeCompare(vb) * dir;
      return (va - vb) * dir;
    });
  }

  function filteredRuns() {
    const q = state.search.trim().toLowerCase();
    return visibleBaseRuns().filter((r) => {
      if (state.tier !== "all" && r.tp_tier !== state.tier) return false;
      if (state.model !== "all" && r.model_family !== state.model) return false;
      if (state.fidelity !== "all" && r.fidelity !== state.fidelity) return false;
      if (q) {
        const hay = [
          r.model_family,
          r.model_display,
          r.engine_display,
          r.engine_vendor,
          r.precision_short,
          r.fidelity,
          r.fidelity_label,
          r.hardware_short,
          r.memory_range,
          r.appliance?.drafter || "",
        ]
          .join(" ")
          .toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }

  function renderTierTabs() {
    const tierTabs = $("tierTabs");
    if (!tierTabs || !state.data) return;
    const base = visibleBaseRuns();
    const tierCounts = { all: base.length };
    for (const r of base) {
      tierCounts[r.tp_tier] = (tierCounts[r.tp_tier] || 0) + 1;
    }

    const tierItems = [{ id: "all", label: "All Tiers" }, ...state.data.tiers];
    tierTabs.innerHTML = tierItems
      .map((t) => {
        const active = t.id === state.tier ? "tier-active" : "";
        return `<button class="tab-btn ${active}" data-tier="${esc(t.id)}" role="tab" aria-selected="${t.id === state.tier}">
          ${esc(t.label)} <span class="tab-count">${tierCounts[t.id] || 0}</span>
        </button>`;
      })
      .join("");
  }

  function initToolbar() {
    const tierTabs = $("tierTabs");
    renderTierTabs();

    tierTabs.addEventListener("click", (e) => {
      const btn = e.target.closest(".tab-btn");
      if (!btn) return;
      state.tier = btn.dataset.tier;
      state.model = "all";
      renderModelTabs();
      tierTabs.querySelectorAll(".tab-btn").forEach((b) => {
        const act = b.dataset.tier === state.tier;
        b.classList.toggle("tier-active", act);
        b.setAttribute("aria-selected", String(act));
      });
      syncUrl(true);
      render();
    });

    const histBtn = $("historyToggle");
    if (histBtn) {
      histBtn.addEventListener("click", () => {
        state.showHistory = !state.showHistory;
        syncToolbarControls();
        syncUrl(true);
        render();
      });
    }

    syncToolbarControls();

    $("fidelityFilter").value = state.fidelity;
    $("fidelityFilter").addEventListener("change", (e) => {
      state.fidelity = e.target.value;
      syncUrl(true);
      render();
    });

    $("searchInput").value = state.search;
    $("searchInput").addEventListener("input", (e) => {
      state.search = e.target.value;
      syncUrl(false);
      render();
    });
  }

  function renderModelTabs() {
    const modelTabs = $("modelTabs");
    const scoped = visibleBaseRuns().filter((r) => state.tier === "all" || r.tp_tier === state.tier);
    const counts = { all: scoped.length };
    const order = [];
    for (const r of scoped) {
      if (!counts[r.model_family]) order.push(r.model_family);
      counts[r.model_family] = (counts[r.model_family] || 0) + 1;
    }
    const items = ["all", ...order];
    modelTabs.innerHTML = items
      .map((m) => {
        const label = m === "all" ? "All Models" : m;
        const active = m === state.model ? "active" : "";
        return `<button class="tab-btn ${active}" data-model="${esc(m)}" role="tab" aria-selected="${m === state.model}">
          ${esc(label)} <span class="tab-count">${counts[m] || 0}</span>
        </button>`;
      })
      .join("");

    modelTabs.onclick = (e) => {
      const btn = e.target.closest(".tab-btn");
      if (!btn) return;
      state.model = btn.dataset.model;
      if (state.model !== "all") {
        state.openCharts.add(state.model);
      }
      modelTabs.querySelectorAll(".tab-btn").forEach((b) => {
        const act = b.dataset.model === state.model;
        b.classList.toggle("active", act);
        b.setAttribute("aria-selected", String(act));
      });
      syncUrl(true);
      render();
    };
  }

  function renderPillarStack(pillars, cls = "mini-stack") {
    return `<div class="${cls}" title="${PILLARS.map((p) => `${p.label}: ${fmt(pillars[p.key], 1)}/${p.max}`).join(" · ")}">
      ${PILLARS.map((p) => `<div class="pillar-seg" style="width:${Math.max(0, pillars[p.key] || 0)}%;background:${p.color}"></div>`).join("")}
    </div>`;
  }

  function renderRingSvg(score, strokeColor, size = 72) {
    const r = 27;
    const circ = 2 * Math.PI * r;
    const pct = Math.max(0, Math.min(1, score / 100));
    const offset = circ * (1 - pct);
    return `<div class="ring-wrap" style="width:${size}px;height:${size}px">
      <svg viewBox="0 0 64 64" width="${size}" height="${size}">
        <circle cx="32" cy="32" r="${r}" fill="none" stroke="var(--border)" stroke-width="5" />
        <circle cx="32" cy="32" r="${r}" fill="none" stroke="${strokeColor}" stroke-width="5"
          stroke-linecap="round" stroke-dasharray="${circ.toFixed(1)}" stroke-dashoffset="${offset.toFixed(1)}"
          transform="rotate(-90 32 32)" />
      </svg>
      <div class="ring-val">${fmt(score, 1)}<span>INDEX</span></div>
    </div>`;
  }

  function thHtml(key, label, unit, num = true) {
    const isAct = state.sortKey === key;
    const cls = ["sortable", num ? "num" : "", isAct ? `active ${state.sortDir}` : ""].filter(Boolean).join(" ");
    const unitHtml = unit ? `<br><span class="th-unit">${unit}</span>` : "";
    return `<th class="${cls}" data-sort="${key}">${label}${unitHtml} <span class="sort-ind"></span></th>`;
  }

  function renderModelCard(modelFamily, rawRuns) {
    const runs = sortRuns(rawRuns);
    const chartOpen = state.openCharts.has(modelFamily);
    const chartMode = state.chartModeByModel.get(modelFamily) || "composite";
    const memRange = runs[0]?.memory_range || "";
    const hwShort = runs[0]?.hardware_short || "";

    const maxScore = Math.max(...runs.map((r) => r.composite?.total || 0), 1);
    const maxCode = Math.max(...runs.map((r) => r.metrics.decode.code?.tokens_s || 0), 1);
    const maxProse = Math.max(...runs.map((r) => r.metrics.decode.prose?.tokens_s || 0), 1);
    const maxStruct = Math.max(...runs.map((r) => r.metrics.decode.structured?.tokens_s || 0), 1);
    const maxP32 = Math.max(...runs.map((r) => r.metrics.prefill["32768"]?.cold_tokens_s || 0), 1);
    const maxC8 = Math.max(...runs.map((r) => r.metrics.concurrency["8"]?.aggregate_tokens_s || 0), 1);
    const bestRep32 = Math.min(...runs.map((r) => r.metrics.prefill["32768"]?.replay_ttft_s ?? Infinity));
    const bestC4 = Math.min(...runs.map((r) => r.metrics.c4?.median_wall_s ?? Infinity));
    const showBest = runs.length > 1;

    const rowsHtml = runs
      .map((r, i) => {
        const m = r.metrics;
        const c = colorFor(r);
        const q = m.quality;
        const qCls = q.passed === q.total && q.total > 0 ? "badge-pass" : q.passed > 0 ? "badge-partial" : "badge-fail";
        const qLabel = `${q.passed}/${q.total}${q.has_footnote ? "*" : ""}`;

        const gatesOk = m.gates_passed === m.gates_total;
        const gateHtml = `<span class="badge ${gatesOk ? "badge-neutral" : "badge-partial"}" title="RigMark decode completion gates">${m.gates_passed}/${m.gates_total} gates</span>`;
        const coldHtml = m.cold_cache_verified ? `<span class="badge-verified-sm" title="Zero cached tokens verified on all cold prefill passes">Cold ✓</span>` : "";

        const score = r.composite.total;
        const sub = r.composite.subscores || {};
        const code = m.decode.code?.tokens_s ?? null;
        const prose = m.decode.prose?.tokens_s ?? null;
        const struct = m.decode.structured?.tokens_s ?? null;
        const p32 = m.prefill["32768"]?.cold_tokens_s ?? null;
        const rep32 = m.prefill["32768"]?.replay_ttft_s ?? null;
        const repSpd = sub.replay_speedup;
        const c4 = m.c4?.median_wall_s ?? null;
        const c4AlwaysThink = Boolean(sub.c4_always_thinking);
        const c4Inc = m.c4 && (c4AlwaysThink ? (m.c4.token_completion_rate ?? 1) < 1 : !m.c4.all_complete);
        const c8 = m.concurrency["8"]?.aggregate_tokens_s ?? null;

        const ndl = m.needles;
        let ndlHtml = `<span class="metric-main">—</span>`;
        if (ndl && ndl.total) {
          const ndlCls = ndl.passed === ndl.total ? "badge-pass" : ndl.passed / ndl.total >= 0.85 ? "badge-partial" : "badge-fail";
          const skipTag = ndl.depths_run < ndl.depths_total ? `<div class="metric-sub">${ndl.depths_run}/${ndl.depths_total} depths</div>` : `<div class="metric-sub">16K–128K</div>`;
          ndlHtml = `<span class="badge ${ndlCls}" title="2-hop long-context needle retrieval">${ndl.passed}/${ndl.total}</span>${skipTag}`;
        }

        const fid = m.fidelity;
        let fidHtml = `<span class="metric-main">—</span>`;
        if (fid) {
          if (fid.supported) {
            const has32 = fid.long_32k_status === "verified";
            const dShort = fid.short_delta_nll;
            const dLong = fid.long_32k_delta_nll;
            const mainDelta = has32
              ? (Math.abs(dLong ?? 0) >= Math.abs(dShort ?? 0) ? dLong : dShort)
              : dShort;
            const absDelta = mainDelta != null ? Math.abs(mainDelta) : null;
            const dCls = absDelta != null && absDelta <= 0.015 ? "badge-pass" : absDelta != null && absDelta <= 0.05 ? "badge-partial" : "badge-fail";
            const dLbl = mainDelta != null ? (absDelta < 0.0005 ? "ref" : fmtSigned(mainDelta, 3)) : fmt(fid.short_nll, 3);
            const subLbl = has32 ? `32K ✓` : fid.long_32k_status === "capped" ? `short only` : `short`;
            const tip = `Short NLL ${fmt(fid.short_nll, 4)} (Δ ${fmtSigned(dShort, 4)})${has32 ? ` · 32K NLL ${fmt(fid.long_32k_nll, 4)} (Δ ${fmtSigned(dLong, 4)})` : ` · 32K ${fid.long_32k_status}`}`;
            fidHtml = `<span class="badge ${dCls}" title="${esc(tip)}">${esc(dLbl)}</span><div class="metric-sub">${esc(subLbl)}</div>`;
          } else {
            fidHtml = `<span class="badge badge-neutral" title="${esc(fid.reason || "Prompt logprobs unsupported")}">unver</span><div class="metric-sub">no logprob</div>`;
          }
        }

        const variantTag = r.model_display !== modelFamily ? `<span class="badge badge-neutral">${esc(r.model_display)}</span>` : "";
        const isArchived = r.is_current_best === false;
        const histTag = isArchived
          ? `<span class="badge badge-archived" title="Historical measurement; click to compare versions">historical</span>`
          : r.history_count > 0
            ? `<span class="badge badge-history" title="Click row to compare ${r.history_count + 1} recorded versions for this package">+${r.history_count} prev</span>`
            : "";

        const metricCell = (val, max, label = fmt(val, 1)) => `<td class="num">
          <div class="metric-cell">
            <span class="metric-main ${showBest && val === max ? "metric-best" : ""}">${label}</span>
            ${val !== null ? `<div class="mini-bar"><div class="mini-bar-fill" style="width:${Math.max(4, (val / max) * 100)}%;background:${c}"></div></div>` : ""}
          </div>
        </td>`;

        return `<tr data-id="${esc(r.id)}" class="${isArchived ? "row-archived" : ""}">
          <td class="col-rank ${i === 0 ? "rank-1" : ""}">${i + 1}</td>
          <td>
            <div class="model-cell">
              <div class="model-line">
                <span class="dot-color" style="background:${c}"></span>
                <span class="engine-name">${esc(r.engine_display)}</span>
                ${variantTag}
                ${fidelityBadge(r)}
                ${r.engine_vendor === "Enntity" ? `<span class="badge badge-enntity">Enntity</span>` : ""}
              </div>
              <div class="model-sub">
                <span>${esc(r.precision_short)}</span>
                ${r.context_limit ? `<span>· ${fmtCtx(r.context_limit)}</span>` : ""}
                ${gateHtml}
                ${coldHtml}
                ${histTag}
              </div>
            </div>
          </td>
          <td class="num">
            <div class="metric-cell">
              <span class="score-pill ${showBest && score === maxScore ? "top-score" : ""}">${fmt(score, 1)}</span>
              ${renderPillarStack(r.composite.pillars)}
            </div>
          </td>
          <td class="num">
            <span class="badge ${qCls}">${qLabel}</span>
            ${q.total_wall_s ? `<div class="metric-sub">${fmt(q.total_wall_s, 1)}s</div>` : ""}
          </td>
          <td class="num">${ndlHtml}</td>
          <td class="num">${fidHtml}</td>
          <td class="num">
            <span class="metric-main ${showBest && c4 === bestC4 ? "metric-best" : ""}">${c4 !== null ? `${fmt(c4, 2)}s${c4Inc ? "*" : ""}` : "—"}</span>
            ${m.c4?.max_gap_s != null ? `<div class="metric-sub">gap ${fmt(m.c4.max_gap_s, 2)}s</div>` : c4AlwaysThink && c4 !== null ? `<div class="metric-sub">thinking</div>` : ""}
          </td>
          ${metricCell(code, maxCode)}
          ${metricCell(prose, maxProse)}
          ${metricCell(struct, maxStruct)}
          ${metricCell(p32, maxP32, p32 !== null ? fmtInt(p32) : r.errors?.prefill ? "404*" : "—")}
          <td class="num">
            <span class="metric-main ${showBest && rep32 === bestRep32 ? "metric-best" : ""}">${rep32 !== null ? `${fmt(rep32, 2)}s` : "—"}</span>
            ${rep32 !== null && repSpd != null ? `<div class="metric-sub">${repSpd >= 1.15 ? `${repSpd >= 10 ? Math.round(repSpd) : fmt(repSpd, 1)}×` : "no cache"}</div>` : ""}
          </td>
          ${metricCell(c8, maxC8)}
        </tr>`;
      })
      .join("");

    const chartPanel = chartOpen
      ? `<div class="model-chart-panel" data-chart-model="${esc(modelFamily)}">
          <div class="chart-bar-head">
            <span class="chart-caption" data-chart-caption="${esc(modelFamily)}"></span>
            <div class="segmented" data-chart-tabs="${esc(modelFamily)}">
              ${[
                ["composite", "SparkIndex"],
                ["decode", "Decode"],
                ["prefill", "Cold Prefill"],
                ["concurrency", "Concurrency"],
                ["c4", "Staggered C4"],
              ]
                .map(
                  ([k, lbl]) =>
                    `<button class="seg-btn ${chartMode === k ? "active" : ""}" data-mode="${k}">${lbl}</button>`
                )
                .join("")}
            </div>
          </div>
          <div class="chart-svg-slot" data-chart-svg="${esc(modelFamily)}"></div>
          <div class="chart-legend" data-chart-legend="${esc(modelFamily)}"></div>
        </div>`
      : "";

    return `<section class="model-card hud-card">
      <div class="model-card-header">
        <div class="model-card-title-wrap">
          <h3 class="model-card-title">${esc(modelFamily)}</h3>
          ${memRange ? `<span class="mem-pill">${esc(memRange)}</span>` : ""}
          <span class="mem-pill">${esc(hwShort)}</span>
        </div>
        <div class="model-card-actions">
          <button class="chart-toggle-btn share-link-btn" data-copy-model="${esc(modelFamily)}" type="button" title="Copy direct link to ${esc(modelFamily)}">
            Link ↗
          </button>
          <button class="chart-toggle-btn ${chartOpen ? "open" : ""}" data-toggle-chart="${esc(modelFamily)}" type="button">
            ${chartOpen ? "Hide Charts ▴" : "Charts ▾"}
          </button>
        </div>
      </div>
      ${chartPanel}
      <div class="table-scroll">
        <table class="leaderboard-table">
          <thead>
            <tr>
              <th class="col-rank">#</th>
              ${thHtml("engine", "Engine &amp; Fidelity", "", false)}
              ${thHtml("composite", "SparkIndex", "/ 100")}
              ${thHtml("quality", "Quality", "12 tasks")}
              ${thHtml("needles", "Needles", "2-hop")}
              ${thHtml("fidelity_nll", "Fidelity", "ΔNLL")}
              ${thHtml("c4_wall", "Stag. C4", "wall (s)")}
              ${thHtml("decode_code", "Code", "tok/s")}
              ${thHtml("decode_prose", "Prose", "tok/s")}
              ${thHtml("decode_structured", "Struct", "tok/s")}
              ${thHtml("prefill_32k", "Prefill 32K", "tok/s")}
              ${thHtml("replay_32k", "Replay 32K", "TTFT (s)")}
              ${thHtml("c8_agg", "C8 Agg", "tok/s")}
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>
    </section>`;
  }

  function render() {
    const root = $("leaderboardRoot");
    const runs = filteredRuns();
    if (!runs.length) {
      root.innerHTML = `<div class="hud-card empty-state">No benchmark runs match your current filters.</div>`;
      return;
    }

    // Group by tier (preserving tier order from leaderboard.json), then by model_family
    const tiersToRender = [];
    for (const tierMeta of state.data.tiers) {
      const tierRuns = runs.filter((r) => r.tp_tier === tierMeta.id);
      if (!tierRuns.length) continue;
      const byModel = new Map();
      for (const r of tierRuns) {
        if (!byModel.has(r.model_family)) byModel.set(r.model_family, []);
        byModel.get(r.model_family).push(r);
      }
      tiersToRender.push({ tierMeta, byModel });
    }

    root.innerHTML = tiersToRender
      .map(({ tierMeta, byModel }) => {
        const isTp1 = tierMeta.id.startsWith("tp1");
        const desc = TIER_DESCRIPTIONS[tierMeta.id] || `Min ${tierMeta.min_memory_gb} GB memory`;
        const modelsHtml = [...byModel.entries()].map(([mf, mRuns]) => renderModelCard(mf, mRuns)).join("");
        return `<div class="tier-group" data-tier="${esc(tierMeta.id)}">
          <div class="tier-header">
            <div class="tier-title-wrap">
              <span class="tp-pill ${isTp1 ? "tp1" : ""}">${esc(tierMeta.label)}</span>
              <span class="tier-sub">${esc(desc)}</span>
            </div>
          </div>
          ${modelsHtml}
        </div>`;
      })
      .join("");

    for (const card of root.querySelectorAll(".model-card")) {
      const panel = card.querySelector("[data-chart-model]");
      if (!panel) continue;
      const mf = panel.dataset.chartModel;
      const tier = card.closest("[data-tier]").dataset.tier;
      drawModelChart(mf, sortRuns(runs.filter((r) => r.tp_tier === tier && r.model_family === mf)), panel);
    }
  }

  function handleLeaderboardClick(e) {
    const target = e.target.closest("[data-id], [data-sort], [data-copy-model], [data-toggle-chart], [data-mode]");
    if (!target) return;
    const { id, sort, copyModel, toggleChart, mode } = target.dataset;
    if (id) return openDrawer(state.data.runs.find((r) => r.id === id));
    if (copyModel) {
      return copyShareLink(buildShareUrl({ tier: "all", model: copyModel, search: "", runId: null,
        chart: state.chartModeByModel.get(copyModel) || "composite" }), target);
    }
    if (sort) {
      state.sortDir = state.sortKey === sort ? (state.sortDir === "desc" ? "asc" : "desc")
        : LOWER_IS_BETTER_SORTS.has(sort) ? "asc" : "desc";
      state.sortKey = sort;
    } else if (toggleChart) {
      if (state.openCharts.has(toggleChart)) state.openCharts.delete(toggleChart);
      else state.openCharts.add(toggleChart);
    } else if (mode) {
      const mf = target.closest("[data-chart-model]").dataset.chartModel;
      state.chartModeByModel.set(mf, mode);
      // A chart-mode change does not change any table rows.
      for (const panel of $("leaderboardRoot").querySelectorAll("[data-chart-model]")) {
        if (panel.dataset.chartModel !== mf) continue;
        panel.querySelectorAll("[data-mode]").forEach((b) => b.classList.toggle("active", b.dataset.mode === mode));
        const tier = panel.closest("[data-tier]").dataset.tier;
        drawModelChart(mf, sortRuns(filteredRuns().filter((r) => r.tp_tier === tier && r.model_family === mf)), panel);
      }
      if (state.model === mf) syncUrl(false);
      return;
    }
    syncUrl(false);
    render();
  }

  /* ---------------- Per-Model SVG Charts ---------------- */

  function showTooltip(e, html) {
    const tip = $("tooltip");
    tip.innerHTML = html;
    tip.hidden = false;
    const pad = 14;
    const x = Math.min(window.innerWidth - tip.offsetWidth - pad, e.clientX + pad);
    const y = Math.min(window.innerHeight - tip.offsetHeight - pad, e.clientY + pad);
    tip.style.left = `${Math.max(pad, x)}px`;
    tip.style.top = `${Math.max(pad, y)}px`;
  }

  function hideTooltip() {
    $("tooltip").hidden = true;
  }

  function bindTooltips(container) {
    container.querySelectorAll(".chart-hit").forEach((el) => {
      el.style.cursor = "pointer";
      el.addEventListener("mousemove", (e) => showTooltip(e, el.dataset.tip));
      el.addEventListener("mouseleave", hideTooltip);
    });
  }

  function drawModelChart(modelFamily, runs, panel) {
    const slot = panel.querySelector("[data-chart-svg]");
    const legend = panel.querySelector("[data-chart-legend]");
    const caption = panel.querySelector("[data-chart-caption]");
    if (!slot) return;

    const mode = state.chartModeByModel.get(modelFamily) || "composite";
    if (mode === "composite") {
      caption.textContent = "SparkIndex 6-pillar breakdown (0–100 · 45% absolute quality/recall/fidelity + 55% per-model serving)";
      renderCompositeChart(slot, legend, runs);
    } else if (mode === "decode") {
      caption.textContent = "Median single-stream decode throughput (tok/s, higher is better)";
      renderDecodeChart(slot, legend, runs);
    } else if (mode === "prefill") {
      caption.textContent = "Cold prefill throughput across 8K–256K prompt depths (tok/s, higher is better)";
      renderLineChart(slot, legend, runs, {
        xKeys: ["8192", "32768", "65536", "131072", "262144"],
        xLabels: ["8K", "32K", "64K", "128K", "256K"],
        getVal: (r, k) => r.metrics.prefill[k]?.cold_tokens_s ?? null,
        unit: "tok/s",
        formatY: (v) => (v >= 1000 ? `${(v / 1000).toFixed(1)}K` : String(Math.round(v))),
      });
    } else if (mode === "concurrency") {
      caption.textContent = "RigMark concurrency aggregate throughput across C1–C8 (tok/s, higher is better)";
      renderLineChart(slot, legend, runs, {
        xKeys: ["1", "2", "4", "8"],
        xLabels: ["C1", "C2", "C4", "C8"],
        getVal: (r, k) => r.metrics.concurrency[k]?.aggregate_tokens_s ?? null,
        unit: "tok/s",
        formatY: (v) => String(Math.round(v)),
      });
    } else {
      caption.textContent = "Staggered C4 (4×16K cold arrivals, 1s apart) median wall time (seconds, lower is better)";
      renderC4Chart(slot, legend, runs);
    }
  }

  function shortEngineLabel(r) {
    const base = r.model_display !== r.model_family ? `${r.engine_display} (${r.model_display})` : r.engine_display;
    return base.length > 30 ? base.slice(0, 29) + "…" : base;
  }

  function renderCompositeChart(container, legend, runs) {
    const sorted = [...runs].sort((a, b) => (b.composite?.total || 0) - (a.composite?.total || 0));
    const rowH = 34;
    const padL = 220;
    const padR = 76;
    const padT = 10;
    const padB = 24;
    const W = 920;
    const H = padT + sorted.length * rowH + padB;
    const plotW = W - padL - padR;

    let svg = `<svg viewBox="0 0 ${W} ${H}" width="100%" style="max-width:100%;display:block">`;
    for (let v = 0; v <= 100; v += 20) {
      const x = padL + (v / 100) * plotW;
      svg += `<line x1="${x}" y1="${padT}" x2="${x}" y2="${H - padB}" stroke="var(--border)" stroke-dasharray="${v === 0 ? "" : "3,4"}" />`;
      svg += `<text x="${x}" y="${H - 6}" text-anchor="middle" fill="var(--text-dim)" font-size="10.5" font-family="var(--font-mono)">${v}</text>`;
    }

    sorted.forEach((r, idx) => {
      const y0 = padT + idx * rowH;
      const fidIcon = FIDELITY_META[r.fidelity]?.icon || "";
      svg += `<text x="${padL - 12}" y="${y0 + 20}" text-anchor="end" fill="var(--text)" font-size="12" font-weight="600">${esc(shortEngineLabel(r))}</text>`;

      let cursorX = padL;
      const sub = r.composite.subscores || {};
      PILLARS.forEach((p) => {
        const val = r.composite.pillars[p.key] || 0;
        if (val <= 0) return;
        const segW = (val / 100) * plotW;
        let detail = "";
        if (p.key === "fidelity") {
          detail = `<br><span style='color:var(--text-muted)'>Needles ${fmt(sub.needles, 1)}/12 · Short ${fmt(sub.fidelity_short, 1)}/4 · 32K ${fmt(sub.fidelity_32k, 1)}/4</span>`;
        } else if (p.key === "prefill") {
          const spd = sub.replay_speedup != null ? ` (${sub.replay_speedup >= 10 ? Math.round(sub.replay_speedup) : fmt(sub.replay_speedup, 1)}×)` : "";
          detail = `<br><span style='color:var(--text-muted)'>Cold ${fmt(sub.cold_prefill, 1)}/9${sub.cold_prefill_unverified ? " (unver)" : ""} · Replay ${fmt(sub.replay, 1)}/6${spd}</span>`;
        } else if (p.key === "c4") {
          detail = sub.c4_always_thinking
            ? `<br><span style='color:var(--text-muted)'>Wall ${fmt(sub.c4_wall, 1)}/17 · Complete ${fmt(sub.c4_complete, 1)}/3</span>`
            : `<br><span style='color:var(--text-muted)'>Wall ${fmt(sub.c4_wall, 1)}/14 · Gap ${fmt(sub.c4_gap, 1)}/3 · Complete ${fmt(sub.c4_complete, 1)}/3</span>`;
        }
        const tip = `<strong>${esc(r.engine_display)}</strong> (${esc(r.fidelity)})<br>${p.label}: <span class='mono'>${fmt(val, 1)} / ${p.max}</span>${detail}<br>Total SparkIndex: <span class='mono'>${fmt(r.composite.total, 1)}</span>`;
        svg += `<rect class="chart-hit" data-tip="${esc(tip)}" x="${cursorX.toFixed(1)}" y="${y0 + 7}" width="${Math.max(1.5, segW - 1.5).toFixed(1)}" height="16" rx="3" fill="${p.color}" opacity="0.92" />`;
        cursorX += segW;
      });

      const fidColor = r.fidelity === "lossy" ? "var(--red)" : r.fidelity === "lossless" ? "var(--green-bright)" : "var(--cyan)";
      svg += `<text x="${cursorX + 8}" y="${y0 + 19}" fill="var(--text)" font-size="11.5" font-weight="700" font-family="var(--font-mono)">${fmt(r.composite.total, 1)} <tspan fill="${fidColor}" font-size="10">${fidIcon}</tspan></text>`;
    });

    svg += `</svg>`;
    container.innerHTML = svg;
    legend.innerHTML = PILLARS.map(
      (p) => `<span class="legend-item"><span class="legend-dot" style="background:${p.color}"></span>${p.label} (${p.max})</span>`
    ).join("");
    bindTooltips(container);
  }

  function renderDecodeChart(container, legend, runs) {
    const rowH = 40;
    const padL = 220;
    const padR = 60;
    const padT = 10;
    const padB = 24;
    const W = 920;
    const H = padT + runs.length * rowH + padB;
    const plotW = W - padL - padR;

    const maxV = Math.max(
      ...runs.flatMap((r) => [
        r.metrics.decode.code?.tokens_s || 0,
        r.metrics.decode.prose?.tokens_s || 0,
        r.metrics.decode.structured?.tokens_s || 0,
      ]),
      10
    );
    const niceMax = Math.ceil(maxV / 20) * 20;

    const workloads = [
      { key: "structured", label: "Structured", color: "#00e5ff" },
      { key: "code", label: "Code", color: "#ff9f1c" },
      { key: "prose", label: "Prose", color: "#a78bfa" },
    ];

    let svg = `<svg viewBox="0 0 ${W} ${H}" width="100%" style="max-width:100%;display:block">`;
    for (let i = 0; i <= 5; i++) {
      const val = (niceMax / 5) * i;
      const x = padL + (val / niceMax) * plotW;
      svg += `<line x1="${x}" y1="${padT}" x2="${x}" y2="${H - padB}" stroke="var(--border)" stroke-dasharray="${i === 0 ? "" : "3,4"}" />`;
      svg += `<text x="${x}" y="${H - 6}" text-anchor="middle" fill="var(--text-dim)" font-size="10.5" font-family="var(--font-mono)">${Math.round(val)}</text>`;
    }

    runs.forEach((r, idx) => {
      const y0 = padT + idx * rowH;
      svg += `<text x="${padL - 12}" y="${y0 + 21}" text-anchor="end" fill="var(--text)" font-size="12" font-weight="600">${esc(shortEngineLabel(r))}</text>`;
      workloads.forEach((wl, wi) => {
        const val = r.metrics.decode[wl.key]?.tokens_s;
        if (val == null) return;
        const barY = y0 + 4 + wi * 10;
        const barW = Math.max(2, (val / niceMax) * plotW);
        svg += `<rect class="chart-hit" data-tip="${esc(`<strong>${esc(r.engine_display)}</strong><br>${wl.label}: <span class='mono'>${fmt(val, 2)} tok/s</span>`)}" x="${padL}" y="${barY}" width="${barW}" height="8" rx="3" fill="${wl.color}" opacity="0.92" />`;
        if (wi === 1) {
          svg += `<text x="${padL + barW + 6}" y="${barY + 7}" fill="var(--text-muted)" font-size="10" font-family="var(--font-mono)">${fmt(val, 1)}</text>`;
        }
      });
    });

    svg += `</svg>`;
    container.innerHTML = svg;
    legend.innerHTML = workloads
      .map((w) => `<span class="legend-item"><span class="legend-dot" style="background:${w.color}"></span>${w.label} tok/s</span>`)
      .join("");
    bindTooltips(container);
  }

  function renderLineChart(container, legend, runs, cfg) {
    const W = 920;
    const H = 250;
    const padL = 62;
    const padR = 28;
    const padT = 16;
    const padB = 30;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;

    const allVals = runs.flatMap((r) => cfg.xKeys.map((k) => cfg.getVal(r, k))).filter((v) => v !== null);
    const maxV = Math.max(...allVals, 10);
    const niceMax = maxV > 1000 ? Math.ceil(maxV / 1000) * 1000 : Math.ceil(maxV / 50) * 50;

    const xAt = (i) => padL + (i / Math.max(1, cfg.xKeys.length - 1)) * plotW;
    const yAt = (v) => padT + plotH - (v / niceMax) * plotH;

    let svg = `<svg viewBox="0 0 ${W} ${H}" width="100%" style="max-width:100%;display:block">`;
    for (let i = 0; i <= 4; i++) {
      const val = (niceMax / 4) * i;
      const y = yAt(val);
      svg += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="var(--border)" stroke-dasharray="${i === 0 ? "" : "3,4"}" />`;
      svg += `<text x="${padL - 8}" y="${y + 4}" text-anchor="end" fill="var(--text-dim)" font-size="10.5" font-family="var(--font-mono)">${cfg.formatY(val)}</text>`;
    }

    cfg.xLabels.forEach((lbl, i) => {
      const x = xAt(i);
      svg += `<line x1="${x}" y1="${padT}" x2="${x}" y2="${padT + plotH}" stroke="var(--border)" opacity="0.4" />`;
      svg += `<text x="${x}" y="${H - 8}" text-anchor="middle" fill="var(--text-muted)" font-size="11.5" font-family="var(--font-mono)">${lbl}</text>`;
    });

    runs.forEach((r) => {
      const pts = [];
      cfg.xKeys.forEach((k, i) => {
        const v = cfg.getVal(r, k);
        if (v !== null) pts.push({ label: cfg.xLabels[i], v, x: xAt(i), y: yAt(v) });
      });
      if (!pts.length) return;
      const c = colorFor(r);
      const d = pts.map((p, idx) => `${idx === 0 ? "M" : "L"}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
      svg += `<path d="${d}" fill="none" stroke="${c}" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round" opacity="0.92" />`;
      pts.forEach((p) => {
        const tip = `<strong>${esc(r.engine_display)}</strong> (${esc(r.fidelity)})<br>${p.label}: <span class='mono'>${fmt(p.v, 1)} ${cfg.unit}</span>`;
        svg += `<circle class="chart-hit" data-tip="${esc(tip)}" cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="4.2" fill="${c}" stroke="var(--bg-elevated-solid)" stroke-width="2" />`;
      });
    });

    svg += `</svg>`;
    container.innerHTML = svg;
    legend.innerHTML = runs
      .map((r) => `<span class="legend-item"><span class="legend-dot" style="background:${colorFor(r)}"></span>${esc(shortEngineLabel(r))}</span>`)
      .join("");
    bindTooltips(container);
  }

  function renderC4Chart(container, legend, runs) {
    const valid = runs.filter((r) => r.metrics.c4?.median_wall_s != null);
    const sorted = [...valid].sort((a, b) => a.metrics.c4.median_wall_s - b.metrics.c4.median_wall_s);
    const rowH = 34;
    const padL = 220;
    const padR = 135;
    const padT = 10;
    const padB = 24;
    const W = 920;
    const H = padT + sorted.length * rowH + padB;
    const plotW = W - padL - padR;

    const maxV = Math.max(...sorted.map((r) => r.metrics.c4.median_wall_s), 10);
    const niceMax = Math.ceil(maxV / 10) * 10;

    let svg = `<svg viewBox="0 0 ${W} ${H}" width="100%" style="max-width:100%;display:block">`;
    for (let i = 0; i <= 4; i++) {
      const val = (niceMax / 4) * i;
      const x = padL + (val / niceMax) * plotW;
      svg += `<line x1="${x}" y1="${padT}" x2="${x}" y2="${H - padB}" stroke="var(--border)" stroke-dasharray="${i === 0 ? "" : "3,4"}" />`;
      svg += `<text x="${x}" y="${H - 6}" text-anchor="middle" fill="var(--text-dim)" font-size="10.5" font-family="var(--font-mono)">${Math.round(val)}s</text>`;
    }

    sorted.forEach((r, idx) => {
      const y0 = padT + idx * rowH;
      const wall = r.metrics.c4.median_wall_s;
      const gap = r.metrics.c4.max_gap_s;
      const inc = !r.metrics.c4.all_complete;
      const c = colorFor(r);
      const barW = Math.max(4, (wall / niceMax) * plotW);

      const tip = `<strong>${esc(r.engine_display)}</strong><br>Median wall: <span class='mono'>${fmt(wall, 2)} s</span><br>Max visible gap: <span class='mono'>${fmt(gap, 2)} s</span>${inc ? "<br><em>Incomplete visible stream</em>" : ""}`;
      svg += `<text x="${padL - 12}" y="${y0 + 19}" text-anchor="end" fill="var(--text)" font-size="12" font-weight="600">${esc(shortEngineLabel(r))}</text>`;
      svg += `<rect class="chart-hit" data-tip="${esc(tip)}" x="${padL}" y="${y0 + 6}" width="${barW}" height="18" rx="4" fill="${c}" opacity="${inc ? "0.55" : "0.9"}" />`;
      svg += `<text x="${padL + barW + 8}" y="${y0 + 19}" fill="var(--text-muted)" font-size="11" font-family="var(--font-mono)">${fmt(wall, 2)}s${inc ? "*" : ""} <tspan fill="var(--text-dim)">(gap ${fmt(gap, 2)}s)</tspan></text>`;
    });

    svg += `</svg>`;
    container.innerHTML = svg;
    legend.innerHTML = `<span class="legend-item">Lower is better · 4×16K cold arrivals staggered 1s apart</span>`;
    bindTooltips(container);
  }

  /* ---------------- Detail Drawer ---------------- */

  function openDrawer(r, updateUrl = true) {
    const m = r.metrics;
    const app = r.appliance || {};
    state.activeRunId = r.id;
    $("drawerEyebrow").textContent = `${r.tp_tier_label} · ${r.model_family} · ${r.date} · SUITE ${r.suite}`;
    $("drawerTitle").textContent = `${r.engine_display} — ${r.model_display}`;
    $("drawerSub").textContent = `${r.hardware_short} · ${r.memory_range} · effort=${r.effort}`;

    const sections = [];

    const sub = r.composite.subscores || {};
    const repSpdLabel = sub.replay_speedup != null
      ? (sub.replay_speedup >= 1.15 ? ` (${sub.replay_speedup >= 10 ? Math.round(sub.replay_speedup) : fmt(sub.replay_speedup, 1)}×)` : " (no cache)")
      : "";
    const c4SubTxt = sub.c4_always_thinking
      ? `C4: ${fmt(sub.c4_wall, 1)}/17 wall + ${fmt(sub.c4_complete, 1)}/3 tok`
      : `C4: ${fmt(sub.c4_wall, 1)}/14 wall + ${fmt(sub.c4_gap, 1)}/3 gap + ${fmt(sub.c4_complete, 1)}/3 comp`;
    const prefSubTxt = `Prefill: ${fmt(sub.cold_prefill, 1)}/9 cold${sub.cold_prefill_unverified ? " (unver)" : ""} + ${fmt(sub.replay, 1)}/6 replay${repSpdLabel}`;
    const fidSubTxt = `Fid: ${fmt(sub.needles, 1)}/12 needles + ${fmt(sub.fidelity_short, 1)}/4 short + ${fmt(sub.fidelity_32k, 1)}/4 32K`;

    sections.push(`<div class="drawer-score-card">
      ${renderRingSvg(r.composite.total, colorFor(r), 74)}
      <div style="display:flex;flex-direction:column;gap:9px">
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
          ${fidelityBadge(r, true)}
          ${m.cold_cache_verified ? `<span class="badge-verified-sm">Cold Cache ✓</span>` : ""}
        </div>
        <div class="pillar-list">
          ${PILLARS.map(
            (p) => `<div class="pillar-mini" title="${esc(p.label)}">
            <div class="pillar-mini-k">${p.short || p.label.split(" ")[0]}</div>
            <div class="pillar-mini-v" style="color:${p.color}">${fmt(r.composite.pillars[p.key], 1)}<span style="font-size:0.64rem;color:var(--text-dim)">/${p.max}</span></div>
          </div>`
          ).join("")}
        </div>
        <div class="subscore-strip">
          <span>${esc(fidSubTxt)}</span>
          <span>${esc(c4SubTxt)}</span>
          <span>${esc(prefSubTxt)}</span>
        </div>
      </div>
    </div>`);

    if (r.notes || r.quality_note) {
      sections.push(`<div class="note-box">
        ${r.notes ? `<div>${esc(r.notes)}</div>` : ""}
        ${r.quality_note ? `<div style="margin-top:6px"><strong>Quality disclosure:</strong> ${esc(r.quality_note)}</div>` : ""}
      </div>`);
    }

    if (r.is_current_best === false && r.superseded_by) {
      const best = state.data.runs.find((x) => x.id === r.superseded_by);
      if (best) {
        sections.push(`<div class="superseded-banner">
          <span><strong>Historical measurement</strong> — superseded on the main list by <strong>${esc(best.engine_display)}</strong> (${fmt(best.composite?.total, 1)}).</span>
          <button class="btn btn-ghost" data-open-run="${esc(best.id)}" type="button">View current best →</button>
        </div>`);
      }
    }

    const links = [
      `<button id="drawerCopyLink" class="btn btn-ghost share-link-btn" type="button">Copy Run Link ↗</button>`,
    ];
    if (r.card_url) links.push(`<a class="btn btn-ghost" href="${esc(r.card_url)}" target="_blank" rel="noopener">View Scorecard (CARD.md) ↗</a>`);
    if (r.source_url) links.push(`<a class="btn btn-ghost" href="${esc(r.source_url)}" target="_blank" rel="noopener">Source Repo &amp; Receipts ↗</a>`);
    links.push(`<a class="btn btn-ghost" href="https://github.com/Enntity/sparkmodelbench/tree/main/leaderboard/runs/${esc(r.id)}" target="_blank" rel="noopener">Raw result.json ↗</a>`);
    sections.push(`<div class="drawer-links">${links.join("")}</div>`);

    const pkgRuns = packageHistoryFor(r);
    if (pkgRuns.length > 1) {
      sections.push(`<div class="drawer-section">
        <h3>Package Version History (${pkgRuns.length} recorded measurements)</h3>
        <table class="sub-table">
          <thead><tr><th>Date</th><th>Version</th><th class="num">SparkIndex</th><th class="num">Quality</th><th class="num">Code</th><th class="num">C8 Agg</th><th>Status</th></tr></thead>
          <tbody>
            ${pkgRuns
              .map((pr) => {
                const isThis = pr.id === r.id;
                const isBest = pr.is_current_best !== false;
                const stBadge = isBest
                  ? `<span class="badge badge-pass">${isThis ? "Current · Viewing" : "Current best"}</span>`
                  : `<span class="badge ${isThis ? "badge-history" : "badge-archived"}">${isThis ? "Viewing" : "Historical"}</span>`;
                return `<tr class="history-row-clickable ${isThis ? "history-row-current" : ""}" data-open-run="${esc(pr.id)}">
                  <td class="mono">${esc(pr.date)}</td>
                  <td>${esc(pr.engine_display)}</td>
                  <td class="num mono">${fmt(pr.composite?.total, 1)}</td>
                  <td class="num">${pr.metrics.quality.passed}/${pr.metrics.quality.total}</td>
                  <td class="num">${fmt(pr.metrics.decode.code?.tokens_s, 1)}</td>
                  <td class="num">${fmt(pr.metrics.concurrency["8"]?.aggregate_tokens_s, 1)}</td>
                  <td>${stBadge}</td>
                </tr>`;
              })
              .join("")}
          </tbody>
        </table>
      </div>`);
    }

    if (m.quality.tasks.length) {
      sections.push(`<div class="drawer-section">
        <h3>RigMark Quality (${m.quality.passed}/${m.quality.total}${m.quality.has_footnote ? "*" : ""} passed · ${fmt(m.quality.total_wall_s, 1)} s total)</h3>
        <table class="sub-table">
          <thead><tr><th>Task</th><th>Passed</th><th>Finished</th><th class="num">Seconds</th><th class="num">Output tokens</th></tr></thead>
          <tbody>
            ${m.quality.tasks
              .map(
                (t) => `<tr>
              <td class="mono">${esc(t.task)}</td>
              <td><span class="badge ${t.passed ? "badge-pass" : "badge-fail"}">${t.passed ? "Pass" : "Fail"}</span></td>
              <td>${t.finished ? "Yes" : esc(t.failure || "No")}</td>
              <td class="num">${fmt(t.wall_s, 2)}</td>
              <td class="num">${fmtInt(t.tokens)}</td>
            </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>`);
    }

    if (m.needles && m.needles.depths) {
      const nKeys = Object.keys(m.needles.depths).sort((a, b) => Number(a) - Number(b));
      sections.push(`<div class="drawer-section">
        <h3>Long-Context 2-Hop Needles (${m.needles.passed}/${m.needles.total} passed · ${fmt(m.needles.wall_s, 1)} s)</h3>
        <table class="sub-table">
          <thead><tr><th class="num">Target Depth</th><th class="num">Prompt Tokens</th><th>Passed</th><th class="num">Seconds</th></tr></thead>
          <tbody>
            ${nKeys
              .map((k) => {
                const d = m.needles.depths[k];
                if (d.skip) {
                  return `<tr><td class="num">${fmtInt(k)}</td><td colspan="3" style="color:var(--text-dim)">Skipped: ${esc(d.skip)}</td></tr>`;
                }
                const cls = d.passed === d.total ? "badge-pass" : d.passed > 0 ? "badge-partial" : "badge-fail";
                return `<tr>
                  <td class="num">${fmtInt(k)}</td>
                  <td class="num">${fmtInt(d.prompt_tokens_median)}</td>
                  <td><span class="badge ${cls}">${d.passed}/${d.total}</span></td>
                  <td class="num">${fmt(d.wall_s, 1)}</td>
                </tr>`;
              })
              .join("")}
          </tbody>
        </table>
      </div>`);
    }

    if (m.fidelity) {
      const f = m.fidelity;
      if (f.supported) {
        const lRow = f.long_32k_status === "verified"
          ? `<tr>
              <td>Long 32K (codebase)</td>
              <td class="num">${fmtInt(f.long_32k_tokens)}</td>
              <td class="num">${fmt(f.long_32k_nll, 4)}</td>
              <td class="num">${fmt(f.long_32k_ppl, 3)}</td>
              <td class="num">${fmtSigned(f.long_32k_delta_nll, 4)}</td>
              <td><span class="badge badge-pass">Verified</span></td>
            </tr>`
          : `<tr>
              <td>Long 32K (codebase)</td>
              <td colspan="4" style="color:var(--text-dim)">${esc(f.long_32k_note || f.long_32k_status)}</td>
              <td><span class="badge badge-partial">${esc(f.long_32k_status)}</span></td>
            </tr>`;
        sections.push(`<div class="drawer-section">
          <h3>Distribution Fidelity · Prompt Logprobs (API: <code>${esc(f.api_mode)}</code> · corpus <code>${esc(f.corpus_sha256)}</code>)</h3>
          <table class="sub-table">
            <thead><tr><th>Bucket</th><th class="num">Scored Tokens</th><th class="num">Mean NLL</th><th class="num">PPL</th><th class="num">ΔNLL vs Ref</th><th>Status</th></tr></thead>
            <tbody>
              <tr>
                <td>Short mixed (46 chunks)</td>
                <td class="num">${fmtInt(f.short_tokens)}</td>
                <td class="num">${fmt(f.short_nll, 4)}</td>
                <td class="num">${fmt(f.short_ppl, 3)}</td>
                <td class="num">${fmtSigned(f.short_delta_nll, 4)}</td>
                <td><span class="badge badge-pass">${f.short_non_finite ? `${f.short_non_finite} NaN` : "Verified"}</span></td>
              </tr>
              ${lRow}
            </tbody>
          </table>
        </div>`);
      } else {
        sections.push(`<div class="drawer-section">
          <h3>Distribution Fidelity · Prompt Logprobs</h3>
          <div class="note-box">Prompt logprobs unavailable on this endpoint (45% conservative credit applied): <code>${esc(f.reason || "unsupported")}</code></div>
        </div>`);
      }
    }

    const decRows = ["code", "prose", "structured"].filter((k) => m.decode[k]);
    if (decRows.length) {
      sections.push(`<div class="drawer-section">
        <h3>RigMark Decode (median of 5 samples)</h3>
        <table class="sub-table">
          <thead><tr><th>Workload</th><th class="num">Tok/s</th><th class="num">Last output (s)</th><th class="num">Median tokens</th><th class="num">Gates</th></tr></thead>
          <tbody>
            ${decRows
              .map((k) => {
                const d = m.decode[k];
                return `<tr>
                  <td>${k}</td>
                  <td class="num">${fmt(d.tokens_s, 2)}</td>
                  <td class="num">${fmt(d.last_s, 2)}</td>
                  <td class="num">${fmtInt(d.output_tokens)}</td>
                  <td class="num">${d.gate_passed}/${d.gate_total}</td>
                </tr>`;
              })
              .join("")}
          </tbody>
        </table>
      </div>`);
    }

    const pfKeys = Object.keys(m.prefill).sort((a, b) => Number(a) - Number(b));
    if (pfKeys.length) {
      sections.push(`<div class="drawer-section">
        <h3>RigMark Prefill (Cold vs Immediate Replay)</h3>
        <table class="sub-table">
          <thead><tr><th class="num">Prompt</th><th class="num">Cold TTFT (s)</th><th class="num">Cold tok/s</th><th class="num">Replay TTFT (s)</th><th class="num">Replay tok/s</th><th>Cold cache</th></tr></thead>
          <tbody>
            ${pfKeys
              .map((k) => {
                const p = m.prefill[k];
                if (p.skip) {
                  return `<tr><td class="num">${fmtInt(k)}</td><td colspan="5" style="color:var(--text-dim)">Skipped: ${esc(p.skip)}</td></tr>`;
                }
                return `<tr>
                  <td class="num">${fmtInt(k)}</td>
                  <td class="num">${fmt(p.cold_ttft_s, 2)}</td>
                  <td class="num">${fmt(p.cold_tokens_s, 1)}</td>
                  <td class="num">${fmt(p.replay_ttft_s, 3)}</td>
                  <td class="num">${fmtInt(p.replay_tokens_s)}</td>
                  <td>${p.cold_cache_verified ? `<span class="badge-verified-sm">0 cached ✓</span>` : `<span class="badge badge-partial">unverified</span>`}</td>
                </tr>`;
              })
              .join("")}
          </tbody>
        </table>
      </div>`);
    } else if (r.errors?.prefill) {
      sections.push(`<div class="drawer-section">
        <h3>RigMark Prefill</h3>
        <div class="note-box">Harness error on prefill lane: <code>${esc(r.errors.prefill)}</code></div>
      </div>`);
    }

    if (m.c4?.rounds?.length) {
      sections.push(`<div class="drawer-section">
        <h3>Staggered C4 (4×16K arrivals, 1s apart · median ${fmt(m.c4.median_wall_s, 2)} s)</h3>
        <table class="sub-table">
          <thead><tr><th>Round</th><th class="num">Wall (s)</th><th>Stream TTFTs (s)</th><th class="num">Max gap (s)</th><th>Complete</th></tr></thead>
          <tbody>
            ${m.c4.rounds
              .map(
                (rd) => `<tr>
              <td class="mono">${esc(rd.round)}</td>
              <td class="num">${fmt(rd.wall_s, 2)}</td>
              <td class="mono">${rd.ttfts_s.map((t) => fmt(t, 2)).join(", ")}</td>
              <td class="num">${fmt(rd.max_gap_s, 2)}</td>
              <td><span class="badge ${rd.complete ? "badge-pass" : "badge-partial"}">${rd.complete ? "4/4" : "Partial"}</span></td>
            </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>`);
    }

    const concKeys = Object.keys(m.concurrency).sort((a, b) => Number(a) - Number(b));
    if (concKeys.length) {
      sections.push(`<div class="drawer-section">
        <h3>RigMark Concurrency (short code, 256 out, median of 3 rounds)</h3>
        <table class="sub-table">
          <thead><tr><th class="num">Requests</th><th class="num">Aggregate tok/s</th><th class="num">Per-stream tok/s</th><th class="num">Per-stream TTFT (s)</th></tr></thead>
          <tbody>
            ${concKeys
              .map((k) => {
                const c = m.concurrency[k];
                return `<tr>
                  <td class="num">C${esc(k)}</td>
                  <td class="num">${fmt(c.aggregate_tokens_s, 2)}</td>
                  <td class="num">${fmt(c.stream_tokens_s, 2)}</td>
                  <td class="num">${fmt(c.stream_ttft_s, 2)}</td>
                </tr>`;
              })
              .join("")}
          </tbody>
        </table>
      </div>`);
    }

    const metaFields = [
      ["Hardware", app.hardware],
      ["Topology", app.topology],
      ["Model Checkpoint", app.model],
      ["Model Revision", app.model_revision],
      ["Context Limit", app.context_limit ? fmtInt(app.context_limit) : null],
      ["KV Cache Dtype", app.kv_cache_dtype],
      ["Serving Engine", app.serving_engine, true],
      ["Serving Image", app.serving_image, true],
      ["Quantisation", app.quantisation, true],
      ["Drafter / Speculation", app.drafter, true],
      ["Scheduler / Profile", app.scheduler, true],
    ].filter(([, v]) => v);

    sections.push(`<div class="drawer-section">
      <h3>Hardware &amp; Serving Stack Disclosure</h3>
      <div class="meta-grid">
        ${metaFields
          .map(
            ([k, v, full]) => `<div class="meta-item ${full ? "full" : ""}">
          <div class="meta-k">${esc(k)}</div>
          <div class="meta-v">${esc(v)}</div>
        </div>`
          )
          .join("")}
      </div>
    </div>`);

    $("drawerBody").innerHTML = sections.join("");
    $("drawerBody").querySelectorAll("[data-open-run]").forEach((el) => {
      el.addEventListener("click", () => {
        const nextRun = state.data.runs.find((x) => x.id === el.dataset.openRun);
        if (nextRun && nextRun.id !== r.id) openDrawer(nextRun, true);
      });
    });
    const copyBtn = $("drawerCopyLink");
    if (copyBtn) {
      copyBtn.addEventListener("click", () => {
        const url = buildShareUrl({ tier: "all", model: r.model_family, search: "", runId: r.id });
        copyShareLink(url, copyBtn);
      });
    }
    $("drawerBackdrop").hidden = false;
    $("detailDrawer").classList.add("open");
    $("detailDrawer").setAttribute("aria-hidden", "false");
    document.body.style.overflow = "hidden";
    if (updateUrl) syncUrl(true);
    else updateDocumentTitle();
  }

  function closeDrawer(updateUrl = true) {
    const hadRun = Boolean(state.activeRunId);
    state.activeRunId = null;
    $("detailDrawer").classList.remove("open");
    $("detailDrawer").setAttribute("aria-hidden", "true");
    $("drawerBackdrop").hidden = true;
    document.body.style.overflow = "";
    if (updateUrl && hadRun) syncUrl(true);
    else updateDocumentTitle();
  }

  function openAboutModal(scrollToSubmit = false) {
    $("modalBackdrop").hidden = false;
    $("aboutModal").hidden = false;
    document.body.style.overflow = "hidden";
    if (scrollToSubmit) {
      $("modalSubmitSection").scrollIntoView({ behavior: "smooth" });
    }
  }

  function closeAboutModal() {
    $("aboutModal").hidden = true;
    $("modalBackdrop").hidden = true;
    document.body.style.overflow = "";
  }

  function initTheme() {
    const saved = localStorage.getItem("smb-theme");
    if (saved === "light" || saved === "dark") {
      document.documentElement.dataset.theme = saved;
    }
    $("themeToggle").addEventListener("click", () => {
      const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
      document.documentElement.dataset.theme = next;
      localStorage.setItem("smb-theme", next);
    });
  }

  async function boot() {
    initTheme();
    $("leaderboardRoot").addEventListener("click", handleLeaderboardClick);
    $("drawerClose").addEventListener("click", () => closeDrawer(true));
    $("drawerBackdrop").addEventListener("click", () => closeDrawer(true));
    $("openAboutBtn").addEventListener("click", () => openAboutModal(false));
    $("footerAboutBtn").addEventListener("click", () => openAboutModal(false));
    $("openSubmitBtn").addEventListener("click", () => openAboutModal(true));
    $("modalClose").addEventListener("click", closeAboutModal);
    $("modalBackdrop").addEventListener("click", closeAboutModal);
    const brandLink = document.querySelector(".brand");
    if (brandLink) {
      brandLink.addEventListener("click", (e) => {
        if (!state.data) return;
        e.preventDefault();
        state.tier = "all";
        state.model = "all";
        state.fidelity = "all";
        state.search = "";
        state.sortKey = "composite";
        state.sortDir = "desc";
        state.showHistory = false;
        state.openCharts.clear();
        state.chartModeByModel.clear();
        closeDrawer(false);
        syncToolbarControls();
        syncUrl(true);
        render();
      });
    }
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        closeDrawer(true);
        closeAboutModal();
      }
    });

    try {
      const res = await fetch("data/leaderboard.json", { cache: "no-cache" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      state.data = await res.json();
      assignColors(state.data.runs);
      applyUrlParams();
      initToolbar();
      render();
      if (state.activeRunId) {
        const target = state.data.runs.find((x) => x.id === state.activeRunId);
        if (target) openDrawer(target, false);
      }
      window.addEventListener("popstate", () => {
        applyUrlParams();
        syncToolbarControls();
        render();
        if (state.activeRunId) {
          const target = state.data.runs.find((x) => x.id === state.activeRunId);
          if (target) openDrawer(target, false);
        } else {
          closeDrawer(false);
        }
      });
    } catch (err) {
      $("leaderboardRoot").innerHTML = `<div class="hud-card empty-state" style="color:var(--red)">Failed to load leaderboard data: ${esc(err.message)}</div>`;
    }
  }

  boot();
})();
