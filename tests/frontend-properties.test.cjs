// SPDX-License-Identifier: AGPL-3.0-only
// Deterministic generated properties. Reproduce with FRONTEND_TEST_SEED=<integer>.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { execFileSync } = require('node:child_process');

const seed = Number(process.env.FRONTEND_TEST_SEED || 0x5a17c0de) >>> 0;
function property(count, check) {
  let state = seed;
  const random = () => ((state = (Math.imul(1664525, state) + 1013904223) >>> 0) / 2 ** 32);
  const pick = (xs) => xs[Math.floor(random() * xs.length)];
  for (let i = 0; i < count; i++) {
    try { check({ random, pick, i }); }
    catch (error) { error.message += ` (seed=${seed}, case=${i})`; throw error; }
  }
}

function app() {
  const filename = path.join(__dirname, '../site/app.js');
  const source = process.env.FRONTEND_APP_REF ? execFileSync('git',
    ['show', process.env.FRONTEND_APP_REF + ':site/app.js'], { cwd: path.join(__dirname, '..'), encoding: 'utf8' })
    : fs.readFileSync(filename, 'utf8');
  assert.match(source, /\n  boot\(\);\s*\}\)\(\);\s*$/);
  const context = vm.createContext({
    URLSearchParams, console,
    window: { location: new URL('https://example.test/sparkmodelbench/') },
    document: { title: '' },
  });
  vm.runInContext(source.replace(/\n  boot\(\);/, `\n  globalThis.app = {
    state, buildShareUrl, applyUrlParams, resolveModelQuery, resolveTier,
    visibleBaseRuns, filteredRuns, packageHistoryFor, sortRuns, getSortValue,
    fmt, fmtInt, esc, drawModelChart, VALID_SORT_KEYS, VALID_FIDELITIES, VALID_CHART_MODES,
    drawModelTabs: typeof renderTabs === "function" ? () => renderTabs("model") : renderModelTabs,
  };`), context, { filename });
  context.app.state.data = JSON.parse(fs.readFileSync(path.join(__dirname, '../site/data/leaderboard.json')));
  return { ...context.app, window: context.window, document: context.document };
}
const ids = (runs) => Array.from(runs, (r) => r.id);

test('HTML cache keys identify the exact script and stylesheet blobs', () => {
  const cwd = path.join(__dirname, '..'), ref = process.env.FRONTEND_APP_REF;
  const git = (...args) => execFileSync('git', args, { cwd, encoding: 'utf8' }).trim();
  const html = ref ? git('show', ref + ':site/index.html') : fs.readFileSync(path.join(cwd, 'site/index.html'), 'utf8');
  for (const [attribute, name] of [['src', 'app.js'], ['href', 'styles.css']]) {
    const file = 'site/' + name;
    const blob = ref ? git('rev-parse', ref + ':' + file) : git('hash-object', file);
    assert.ok(html.includes(`${attribute}="${name}?v=${blob.slice(0, 12)}"`), name + ' needs its current cache key');
  }
});

function run(id, random, pick) {
  const value = () => pick([null, 0, Math.floor(random() * 10000) / 10]);
  return {
    id: String(id), package: `package-${id % 5}`,
    model_family: pick(['Alpha', 'Beta']), model_display: `Model ${id % 3}`,
    engine_display: pick(['Engine A', 'engine b', 'Engine C']), engine_vendor: 'Test',
    tp_tier: pick(['tp1', 'tp2']), fidelity: pick(['lossless', 'lossy', 'calibrated']),
    is_current_best: pick([true, false, undefined]), date: `2026-12-0${id % 8 + 1}`,
    composite: { total: value() },
    metrics: {
      quality: { passed: id % 12, total: 12 },
      needles: { passed: id % 24, total: 24 },
      fidelity: { supported: true, short_delta_nll: value(), long_32k_delta_nll: value() },
      c4: { median_wall_s: value() },
      decode: Object.fromEntries(['code', 'prose', 'structured'].map((k) => [k, { tokens_s: value() }])),
      prefill: { 32768: { cold_tokens_s: value(), replay_ttft_s: value() } },
      concurrency: { 8: { aggregate_tokens_s: value() } },
    },
  };
}

test('supplied route retains engine descending order and disabled charts', () => {
  const a = app();
  a.window.location.search = '?model=Qwen4-35B-A3B&sort=engine&dir=desc&chart=0';
  a.applyUrlParams();
  assert.equal(a.state.model, 'Qwen4-35B-A3B');
  assert.equal(a.state.sortKey, 'engine');
  assert.equal(a.state.sortDir, 'desc');
  assert.equal(a.state.openCharts.size, 0);
  assert.ok(a.filteredRuns().length > 0);
  assert.equal(new URL(a.buildShareUrl()).search, a.window.location.search);
});

test('canonical model URL state round-trips for every sort direction, filter and chart mode', () => {
  const a = app();
  property(1200, ({ pick }) => {
    const model = pick(a.state.data.model_families);
    const tiers = ['all', ...new Set(a.state.data.runs.filter((r) => r.model_family === model).map((r) => r.tp_tier))];
    const chart = pick(['0', ...a.VALID_CHART_MODES]);
    const expected = {
      model, tier: pick(tiers), fidelity: pick([...a.VALID_FIDELITIES]),
      sortKey: pick([...a.VALID_SORT_KEYS]), sortDir: pick(['asc', 'desc']),
      search: pick(['', 'vLLM', 'é 中 & + ? #', '<engine>', '"quoted"']),
      showHistory: pick([true, false]), activeRunId: null,
    };
    Object.assign(a.state, expected);
    a.state.openCharts.clear();
    a.state.chartModeByModel.clear();
    if (chart !== '0') {
      a.state.openCharts.add(model);
      a.state.chartModeByModel.set(model, chart);
    }
    const url = a.buildShareUrl();
    a.window.location = new URL(url);
    a.applyUrlParams();
    for (const [key, value] of Object.entries(expected)) assert.equal(a.state[key], value, key);
    assert.equal(a.state.openCharts.has(model), chart !== '0');
    if (chart !== '0') assert.equal(a.state.chartModeByModel.get(model) || 'composite', chart);
    assert.equal(a.buildShareUrl(), url);
  });
});

test('unknown URL values normalize idempotently and stale state is cleared', () => {
  const a = app();
  property(300, ({ random, pick }) => {
    const params = new URLSearchParams();
    for (const key of ['tier', 'model', 'fidelity', 'sort', 'dir', 'history', 'chart', 'run']) {
      params.set(key, pick(['', '?&+', 'unknown', String(random()), '   ']));
    }
    a.state.openCharts.add('stale');
    a.state.chartModeByModel.set('stale', 'decode');
    a.window.location.search = params.toString();
    a.applyUrlParams();
    assert.equal(a.state.openCharts.has('stale'), false);
    assert.equal(a.state.chartModeByModel.has('stale'), false);
    assert.ok(a.VALID_SORT_KEYS.has(a.state.sortKey));
    assert.ok(a.VALID_FIDELITIES.has(a.state.fidelity));
    assert.ok(['asc', 'desc'].includes(a.state.sortDir));
    const canonical = a.buildShareUrl();
    a.window.location = new URL(canonical);
    a.applyUrlParams();
    assert.equal(a.buildShareUrl(), canonical);
  });
});

test('aggregate chart URLs round-trip exact open families and modes in a stable order', () => {
  const a = app(), modes = [...a.VALID_CHART_MODES];
  property(300, ({ i, pick }) => {
    const families = ['name:' + i, 'A:B&+ ?#', '機械', 'constructor', '__proto__'];
    a.state.data.model_families = i % 2 ? families : [...families].reverse();
    a.state.openCharts.clear();
    a.state.chartModeByModel.clear();
    const common = pick(modes);
    const expected = [];
    for (const family of families) {
      const mode = [null, 'composite', common, pick([null, ...modes])][i % 4];
      if (mode) {
        a.state.openCharts.add(family);
        a.state.chartModeByModel.set(family, mode);
        expected.push([family, mode]);
      }
    }
    const url = new URL(a.buildShareUrl());
    const ordered = [...expected].sort(([a], [b]) => a < b ? -1 : 1);
    const uniform = expected.length === families.length && expected.every(([, mode]) => mode === expected[0][1]);
    assert.equal(url.searchParams.get('chart'), uniform ? expected[0][1] : null);
    assert.deepEqual(url.searchParams.getAll('panel'), uniform ? [] : ordered.map(([name, mode]) => mode + ':' + name));
    a.window.location = url;
    a.applyUrlParams();
    assert.deepEqual([...a.state.openCharts].sort(), ordered.map(([family]) => family));
    for (const [family, mode] of expected) assert.equal(a.state.chartModeByModel.get(family), mode);
    assert.equal(a.buildShareUrl(), url.href);
  });
  const params = new URLSearchParams({ chart: 'prefill' });
  for (const value of ['invalid', 'decode:unknown', 'c4:機械', '0:機械', 'unknown:constructor']) params.append('panel', value);
  a.window.location.search = params.toString();
  a.applyUrlParams();
  assert.equal(a.state.openCharts.has('機械'), false);
  assert.equal(a.state.chartModeByModel.get('constructor'), 'prefill');
});

test('literal receipt IDs take priority over case-insensitive run aliases', () => {
  const a = app(), sample = a.state.data.runs[0];
  property(160, ({ i, pick }) => {
    const suffix = pick([' +:', '&?', '機械', '-']) + i, upper = 'Run' + suffix, lower = 'run' + suffix;
    const ids = [upper, lower, ' ' + lower + ' '];
    a.state.data.runs = (i % 2 ? ids : [...ids].reverse()).map(id => ({ ...sample, id }));
    for (const id of ids) {
      a.window.location = new URL(a.buildShareUrl({ model: 'all', runId: id }));
      a.applyUrlParams();
      assert.equal(a.state.activeRunId, id);
      assert.equal(a.state.model, 'all');
    }
    a.state.data.runs = [{ ...sample, id: upper }];
    a.window.location.search = new URLSearchParams({ run: lower }).toString();
    a.applyUrlParams();
    assert.equal(a.state.activeRunId, upper);
    assert.equal(a.state.model, sample.model_family);
  });
});

test('exact and punctuation-insensitive family links resolve and incompatible tiers reconcile', () => {
  const a = app();
  for (const family of a.state.data.model_families) {
    for (const query of [family, family.toLowerCase(), family.replace(/[^a-z0-9]/gi, '')]) {
      assert.equal(a.resolveModelQuery(query).model, family);
    }
    for (const tier of a.state.data.tiers) {
      a.window.location.search = new URLSearchParams({ model: family, tier: tier.id }).toString();
      a.applyUrlParams();
      assert.ok(a.filteredRuns().length > 0, `${family}/${tier.id}`);
    }
  }
});

test('literal family links round-trip even when another name has the same slug', () => {
  const a = app();
  property(180, ({ i, pick }) => {
    const first = 'A-' + i;
    const names = [first, 'A' + i, 'a' + i, pick(['星河', 'β', '★', '機械']), 'constructor', '__proto__'];
    a.state.data.model_families = names;
    a.state.data.runs = names.map(model_family => ({ model_family, model_display: model_family, tp_tier: 'tp1' }));
    for (const model of names) {
      const url = a.buildShareUrl({ model, tier: 'all', search: '', chart: '0' });
      a.window.location = new URL(url);
      a.applyUrlParams();
      assert.equal(a.state.model, model);
      assert.deepEqual(Array.from(a.filteredRuns(), r => r.model_family), [model]);
    }
  });
});

test('model tabs count eligible rows in first-seen order for every family key', () => {
  const a = app(), container = {};
  a.document.getElementById = () => container;
  property(200, ({ random, pick }) => {
    const names = ['constructor', '__proto__', 'toString', '2', '10', 'Model A', '星河'];
    const runs = Array.from({ length: Math.floor(random() * 28) }, () => ({
      model_family: pick(names), tp_tier: pick(['one', 'two']), is_current_best: pick([true, false]),
    }));
    a.state.data.runs = runs;
    a.state.tier = pick(['all', 'one', 'two']);
    a.state.showHistory = pick([true, false]);
    a.drawModelTabs();
    const visible = runs.filter(r => (a.state.showHistory || r.is_current_best) &&
      (a.state.tier === 'all' || r.tp_tier === a.state.tier));
    const families = [...new Set(visible.map(r => r.model_family))];
    const expected = [['all', visible.length], ...families.map(f => [f, visible.filter(r => r.model_family === f).length])];
    const actual = Array.from(container.innerHTML.matchAll(/data-model="([^"]+)"[^>]*>[^<]*<span class="tab-count">(\d+)</g),
      ([, name, count]) => [name, Number(count)]);
    assert.deepEqual(actual, expected);
  });
});

test('sorting is nonmutating, stable, idempotent, monotone and null-last', () => {
  const a = app();
  property(500, ({ random, pick }) => {
    const runs = Array.from({ length: 5 + Math.floor(random() * 40) }, (_, i) => run(i, random, pick));
    a.state.sortKey = pick([...a.VALID_SORT_KEYS]);
    a.state.sortDir = pick(['asc', 'desc']);
    const before = JSON.stringify(runs);
    const sorted = a.sortRuns(runs);
    assert.equal(JSON.stringify(runs), before);
    assert.deepEqual([...ids(sorted)].sort(), [...ids(runs)].sort());
    assert.deepEqual(ids(a.sortRuns(sorted)), ids(sorted));
    for (let i = 1; i < sorted.length; i++) {
      const left = a.getSortValue(sorted[i - 1], a.state.sortKey);
      const right = a.getSortValue(sorted[i], a.state.sortKey);
      if (left === null) assert.equal(right, null);
      if (left === null || right === null) continue;
      const cmp = typeof left === 'string' ? left.localeCompare(right) : left - right;
      assert.ok(a.state.sortDir === 'asc' ? cmp <= 0 : cmp >= 0);
      if (cmp === 0) assert.ok(runs.indexOf(sorted[i - 1]) < runs.indexOf(sorted[i]));
    }
  });
});

test('history and tier/model/fidelity filters partition runs without loss or duplication', () => {
  const a = app();
  property(100, ({ random, pick }) => {
    const runs = Array.from({ length: 50 }, (_, i) => run(i, random, pick));
    a.state.data = { ...a.state.data, runs };
    Object.assign(a.state, { tier: 'all', model: 'all', fidelity: 'all', search: '', showHistory: true });
    assert.deepEqual(ids(a.filteredRuns()), ids(runs));
    for (const [stateKey, runKey] of [['tier', 'tp_tier'], ['model', 'model_family'], ['fidelity', 'fidelity']]) {
      const partition = [];
      for (const value of new Set(runs.map((r) => r[runKey]))) {
        a.state[stateKey] = value;
        const filtered = a.filteredRuns();
        assert.ok(filtered.every((r) => r[runKey] === value));
        partition.push(...ids(filtered));
      }
      assert.deepEqual(partition.sort(), ids(runs).sort());
      a.state[stateKey] = 'all';
    }
    a.state.showHistory = false;
    assert.deepEqual(ids(a.filteredRuns()), ids(runs.filter((r) => r.is_current_best !== false)));
    const allCurrent = new Set(ids(a.filteredRuns()));
    a.state.fidelity = 'lossless';
    assert.ok(a.filteredRuns().every((r) => allCurrent.has(r.id) && r.fidelity === 'lossless'));
  });
});

test('search is case-insensitive, trims whitespace, and matches each disclosed field', () => {
  const a = app();
  const fields = ['model_family', 'model_display', 'engine_display', 'engine_vendor', 'precision_short',
    'fidelity', 'fidelity_label', 'hardware_short', 'memory_range', 'drafter'];
  property(120, ({ random, pick, i }) => {
    const target = run(i, random, pick);
    const marker = `UniqueToken${i}`;
    const field = pick(fields);
    if (field === 'drafter') target.appliance = { drafter: marker };
    else target[field] = marker;
    a.state.data = { ...a.state.data, runs: [target] };
    Object.assign(a.state, { tier: 'all', model: 'all', fidelity: 'all', showHistory: true, search: `  ${marker.toUpperCase()}  ` });
    assert.deepEqual(ids(a.filteredRuns()), [target.id]);
    a.state.search += '-absent';
    assert.equal(a.filteredRuns().length, 0);
  });
});

test('package history is isolated by package, model and tier; current measurements lead', () => {
  const a = app();
  property(150, ({ random, pick }) => {
    const runs = Array.from({ length: 70 }, (_, i) => run(i, random, pick));
    a.state.data = { ...a.state.data, runs };
    const target = pick(runs);
    const history = a.packageHistoryFor(target);
    assert.ok(history.includes(target));
    const expected = runs.filter((r) => (r.package || r.id) === (target.package || target.id) && r.model_family === target.model_family && r.tp_tier === target.tp_tier);
    assert.deepEqual(ids(history).sort(), ids(expected).sort());
    let archived = false;
    for (const r of history) {
      if (r.is_current_best === false) archived = true;
      else assert.equal(archived, false);
    }
  });
});

test('number formatting preserves legacy locale output including rounding and missing values', () => {
  const a = app();
  const legacy = (value, digits) => value == null || Number.isNaN(value) ? '—' : Number(value).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
  const edges = [null, undefined, NaN, Infinity, -Infinity, 0, -0, Number.MIN_VALUE, Number.MAX_VALUE, '0', '12.3', '', 'invalid'];
  property(2000, ({ random, pick }) => {
    const value = pick([...edges, (random() - 0.5) * 10 ** Math.floor(random() * 18)]);
    const digits = Math.floor(random() * 7);
    assert.equal(a.fmt(value, digits), legacy(value, digits));
    const integer = value == null || Number.isNaN(value) ? '—' : Math.round(Number(value)).toLocaleString('en-US');
    assert.equal(a.fmtInt(value), integer);
  });
});

test('HTML escaping round-trips text without leaving attribute delimiters or markup', () => {
  const a = app();
  property(500, ({ random, pick }) => {
    const input = Array.from({ length: Math.floor(random() * 50) }, () => pick(['&', '<', '>', '"', "'", 'a', ' ', '中', '🧪', '\n'])).join('');
    const escaped = a.esc(input);
    assert.doesNotMatch(escaped, /[<>\"]/);
    assert.doesNotMatch(escaped, /&(?!amp;|lt;|gt;|quot;)/);
    const decoded = escaped.replace(/&quot;/g, '"').replace(/&gt;/g, '>').replace(/&lt;/g, '<').replace(/&amp;/g, '&');
    assert.equal(decoded, input);
  });
});

function chartPanel() {
  const elements = Object.fromEntries(['svg', 'legend', 'caption'].map((name) => [
    `[data-chart-${name}]`, { innerHTML: '', textContent: '', querySelectorAll: () => [] },
  ]));
  return { elements, querySelector: (selector) => elements[selector] };
}
const decodeEntities = (text) => text.replace(/&quot;/g, '"').replace(/&gt;/g, '>').replace(/&lt;/g, '<').replace(/&amp;/g, '&');

test('all chart modes keep arbitrary engine metadata inert inside tooltip HTML', () => {
  const a = app();
  const baseline = a.state.data.runs.find((r) => r.metrics.c4 && Object.keys(r.metrics.concurrency).length);
  property(100, ({ pick, i }) => {
    const run = JSON.parse(JSON.stringify(baseline));
    const payload = pick(['<img src=x onerror=alert(1)>', '</strong><script>bad()</script>', '&lt;svg onload=alert(1)&gt;', '" data-x="<bad>', '<!-- comment -->']) + i;
    run.engine_display = payload;
    run.fidelity = payload;
    for (const mode of a.VALID_CHART_MODES) {
      a.state.chartModeByModel.set(run.model_family, mode);
      const panel = chartPanel();
      a.drawModelChart(run.model_family, [run], panel);
      const html = panel.elements['[data-chart-svg]'].innerHTML;
      const tips = [...html.matchAll(/data-tip="([^"]*)"/g)];
      assert.ok(tips.length, mode);
      for (const [, attribute] of tips) {
        const tooltip = decodeEntities(attribute);
        assert.ok(tooltip.includes(`<strong>${a.esc(payload)}</strong>`), mode);
        assert.doesNotMatch(tooltip, /<(?:img|script|svg|bad)\b|<!--/i);
      }
    }
  });
});

test('chart rendering is confined to its supplied panel even for repeated model families', () => {
  const a = app();
  const run = a.state.data.runs.find((r) => r.metrics.c4);
  const first = chartPanel();
  const second = chartPanel();
  for (const mode of a.VALID_CHART_MODES) {
    a.state.chartModeByModel.set(run.model_family, mode);
    a.drawModelChart(run.model_family, [run], first);
    const firstHtml = first.elements['[data-chart-svg]'].innerHTML;
    a.drawModelChart(run.model_family, [{ ...run, engine_display: 'SECOND TIER ONLY' }], second);
    assert.equal(first.elements['[data-chart-svg]'].innerHTML, firstHtml);
    assert.ok(second.elements['[data-chart-svg]'].innerHTML.includes('SECOND TIER ONLY'));
    assert.ok(!firstHtml.includes('SECOND TIER ONLY'));
  }
});
