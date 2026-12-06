// SPDX-License-Identifier: AGPL-3.0-only
// node scripts/benchmark-navigation.cjs [result.json] [--first-view|--hover|--sorts|--navigation] [baseline-ref]
const assert = require('node:assert/strict');
const { readFileSync, writeFileSync } = require('node:fs');
const { resolve } = require('node:path');
const os = require('node:os');
const { root, openHarness, benchmarkDatasetRef, historicalHtmlRef, benchmarkRoute: route,
  viewport, historicalFile, sha256LF: digest, comparisonPages, variantOrders,
  startRoute, observeFirstView, useHistoricalHtml } = require('./frontend-harness.cjs');

const [output, mode, baseline = 'd31407b9a7fbc2d212e70cc06a74a2ef6c3b4a6c'] = process.argv.slice(2);
const original = benchmarkDatasetRef;
const steps = [
  ['sortEngineAsc', 'click', 'th[data-sort="engine"]'],
  ['sortScore', 'click', 'th[data-sort="composite"]'],
  ['returnEngineAsc', 'click', 'th[data-sort="engine"]'],
  ['returnEngineDesc', 'click', 'th[data-sort="engine"]'],
  ['filterLossless', 'change', '#fidelityFilter', 'lossless'],
  ['clearFidelity', 'change', '#fidelityFilter', 'all'],
  ['searchPackage', 'input', '#searchInput', 'TensorFold'],
  ['narrowSearch', 'input', '#searchInput', 'TensorFold Native'],
  ['clearSearch', 'input', '#searchInput', ''],
  ['showHistory', 'click', '#historyToggle'],
  ['hideHistory', 'click', '#historyToggle'],
  ['allModels', 'click', '#modelTabs [data-model="all"]'],
  ['tierTwo', 'click', '#tierTabs [data-tier="tp2-256gb"]'],
  ['tierOne', 'click', '#tierTabs [data-tier="tp1-128gb"]'],
  ['allTiers', 'click', '#tierTabs [data-tier="all"]'],
  ['qwenModel', 'click', '#modelTabs [data-model="Qwen4-35B-A3B"]'],
  ['chartHistory', 'click', '#historyToggle'],
  ['chartCurrent', 'click', '#historyToggle'],
];
const warmups = 4, samples = 31;

async function pageTrials(pages, url, orders, measure) {
  const trials = [];
  for (let i = 0; i < warmups + samples; i++) {
    const order = orders[i % orders.length], times = {};
    for (const variant of order) {
      const page = pages[variant];
      await page.bringToFront();
      await page.goto(url);
      await page.waitForSelector('th[data-sort="engine"].desc');
      times[variant] = await measure(page);
    }
    if (i >= warmups) trials.push({ order, times });
  }
  return trials;
}

function quantiles(values) {
  const sorted = [...values].sort((a, b) => a - b);
  return { p50: sorted[Math.floor(values.length / 2)], p95: sorted[Math.ceil(values.length * .95) - 1] };
}

async function firstView(page) {
  await page.waitForFunction(() => Number.isFinite(window.firstTableLayout));
  const ms = await page.evaluate(() => window.firstTableLayout);
  assert.ok(ms > 0);
  return Number(ms.toFixed(3));
}

function sortTable(page) {
  return page.evaluate(() => {
    const headers = () => Array.from(document.querySelectorAll('.leaderboard-table th[data-sort]'));
    const keys = [...headers().map(th => th.dataset.sort), 'engine', 'quality', 'composite'];
    let elapsed = 0, placements = 0, newRows = 0;
    for (const key of keys) for (let click = 0; click < 2; click++) {
      const body = document.querySelector('.leaderboard-table tbody');
      const observer = new MutationObserver(() => {});
      observer.observe(body, { childList: true });
      const th = headers().find(h => h.dataset.sort === key);
      void document.body.offsetHeight;
      const start = performance.now();
      th.click();
      void document.body.offsetHeight;
      elapsed += performance.now() - start;
      for (const edit of observer.takeRecords()) placements += edit.addedNodes.length;
      observer.disconnect();
      if (!body.isConnected) newRows += document.querySelector('.leaderboard-table tbody').rows.length;
    }
    return { ms: Number(elapsed.toFixed(3)), placements, newRows };
  });
}

async function hoverPath(page) {
  await page.locator('[data-toggle-chart]').click();
  const first = page.locator('.chart-hit').first();
  await first.scrollIntoViewIfNeeded();
  return first.evaluate(mark => {
    const tip = document.getElementById('tooltip');
    mark.dispatchEvent(new MouseEvent('mouseleave'));
    mark.dispatchEvent(new MouseEvent('mouseout', { bubbles: true }));
    const box = mark.getBoundingClientRect();
    const observer = new MutationObserver(() => {});
    observer.observe(tip, { childList: true });
    const start = performance.now();
    for (let i = 0; i < 128; i++) {
      const fraction = (i % 32 + .5) / 32;
      mark.dispatchEvent(new MouseEvent('mousemove', { bubbles: true,
        clientX: box.left + fraction * box.width, clientY: box.top + box.height / 2 }));
      if (!tip.getBoundingClientRect().width) throw Error('Tooltip did not render');
    }
    const ms = Number((performance.now() - start).toFixed(3));
    const writes = observer.takeRecords().length;
    observer.disconnect();
    return { ms, writes };
  });
}

async function trial(page, url, verify) {
  await startRoute(page, url);
  return page.evaluate(({ steps, verify }) => {
    const all = selector => Array.from(document.querySelectorAll(selector));
    if (all('tr[data-id]').length !== 23) throw Error('Unexpected starting row count');
    const seen = new WeakSet(all('.model-card'));
    const times = [], reuse = [], snapshots = [], visible = [];
    const normalized = text => text.replace(/>\s+</g, '><').replace(/\s+/g, ' ').trim();
    for (const [label, kind, selector, value] of steps) {
      const control = document.querySelector(selector);
      if (!control) throw Error('Missing control for ' + label);
      if (kind === 'input') control.focus();
      void document.body.offsetHeight;
      const start = performance.now();
      if (kind === 'click') control.click();
      else { control.value = value; control.dispatchEvent(new Event(kind, { bubbles: true })); }
      void document.body.offsetHeight;
      times.push(Number((performance.now() - start).toFixed(3)));
      if (verify) {
        if (kind === 'input' && document.activeElement !== control) throw Error('Search lost focus');
        const cards = all('.model-card');
        const created = cards.filter(c => !seen.has(c)).length;
        cards.forEach(c => seen.add(c));
        reuse.push({ newCards: created, reusedCards: cards.length - created, rows: all('tr[data-id]').length });
        visible.push(JSON.stringify([location.search, normalized(document.querySelector('#leaderboardRoot').innerText),
          all('tr[data-id]').map(tr => tr.dataset.id)]));
        snapshots.push(JSON.stringify([visible.at(-1),
          cards.map(c => [c.closest('.tier-group').querySelector('.tp-pill').textContent, [...c.querySelectorAll('th[data-sort]')].map(th => [th.dataset.sort, th.className]),
            [...c.querySelectorAll('tr[data-id]')].map(row => [row.dataset.id, row.className, [...row.cells].map(td => [normalized(td.className), normalized(td.innerHTML)])]),
            normalized(c.querySelector('[data-chart-svg]')?.innerHTML || ''), normalized(c.querySelector('[data-chart-legend]')?.innerHTML || '')])]));
      }
    }
    return { times, reuse, snapshots, visible };
  }, { steps, verify });
}

async function checkCache(page, url) {
  await page.goto(url);
  await page.waitForSelector('tr[data-id]');
  return page.evaluate(() => {
    const input = document.querySelector('#searchInput');
    input.focus();
    function findCard(query) {
      input.value = query;
      input.setSelectionRange(0, Math.min(2, query.length));
      input.dispatchEvent(new Event('input', { bubbles: true }));
      if (document.activeElement !== input || input.selectionStart !== 0 || input.selectionEnd !== Math.min(2, query.length))
        throw Error('Rendering changed the search focus or selection');
      return document.querySelector('.model-card');
    }
    const queries = ['', 'TensorFold', 'vLLM', 'llama.cpp'];
    const cards = queries.map(findCard);
    const ids = cards.map(card => [...card.querySelectorAll('tr[data-id]')].map(row => row.dataset.id));
    if (new Set(ids.map(list => JSON.stringify(list))).size !== 4) throw Error('Eviction probe requires four distinct nonempty memberships');
    if (findCard(queries[1]) !== cards[1]) throw Error('Recently used membership was rebuilt');
    const full = findCard('');
    if (full === cards[0]) throw Error('A fourth membership retained the least-recently used card');
    const button = full.querySelector('[data-copy-model]');
    button.focus();
    full.querySelector('th[data-sort="engine"]').click();
    if (document.activeElement !== button) throw Error('Reordering rows blurred a retained card control');
    if (full.querySelector('[data-chart-svg]')) throw Error('Chart unexpectedly open before its first visit');
    full.querySelector('[data-toggle-chart]').click();
    const composite = full.querySelector('[data-chart-svg] svg');
    document.querySelector('#historyToggle').click();
    const historyRows = document.querySelectorAll('tr[data-id]').length;
    const historyChart = document.querySelector('[data-chart-svg] svg');
    if (!composite || !historyChart || historyRows <= ids[0].length || historyChart.innerHTML === composite.innerHTML)
      throw Error('History did not draw a chart for its larger membership');
    document.querySelector('[data-mode="decode"]').click();
    document.querySelector('#historyToggle').click();
    if (document.querySelector('.model-card') !== full || full.querySelector('.seg-btn.active')?.dataset.mode !== 'decode')
      throw Error('Restoring the smaller membership lost the selected chart mode');
    full.querySelector('[data-mode="composite"]').click();
    if (full.querySelector('[data-chart-svg] svg') !== composite) throw Error('Restoring the chart used the wrong cached frame');
    return { queries, visibleRows: ids.map(list => list.length), retainedRecent: true, evictedOldest: true, focusAndSelectionPreserved: true,
      chartNavigation: { coldOpen: true, rows: [ids[0].length, historyRows, ids[0].length], modeRestored: 'decode', compositeFrameRestored: true } };
  });
}

(async () => {
  const historic = (ref, name) => historicalFile(ref, name).toString('utf8');
  const sources = { original: historic(original, 'app.js'), baseline: historic(baseline, 'app.js'), current: readFileSync(resolve(root, 'site/app.js'), 'utf8') };
  const variants = Object.keys(sources), cold = {}, trials = [];
  const orders = variantOrders(variants);
  const originalMarkupDifferences = [];
  const h = await openHarness({ datasetRef: benchmarkDatasetRef, htmlRefs: mode === '--first-view' ? [original, baseline] : [] });
  try {
    const pages = await comparisonPages(h.browser, sources);
    const environment = { browser: h.browser.version(), platform: os.platform() + ' ' + os.release(), cpu: os.cpus()[0].model.trim(),
      dataset: h.dataset, viewport, route, original, baseline, warmups, samples, sourceHashesLF: Object.fromEntries(variants.map(v => [v, digest(sources[v])])),
      historicalHtmlRef, htmlHashesLF: {
        historic: digest(historic(historicalHtmlRef, 'index.html')),
        current: digest(readFileSync(resolve(root, 'site/index.html'), 'utf8')),
      }, sharedAssetsLF: { 'site/styles.css': digest(readFileSync(resolve(root, 'site/styles.css'), 'utf8')) } };
    if (['--first-view', '--hover', '--sorts'].includes(mode)) {
      const hover = mode === '--hover';
      if (hover) {
        environment.cssHashesLF = { current: environment.sharedAssetsLF['site/styles.css'] };
        delete environment.sharedAssetsLF;
        for (const [variant, ref] of Object.entries({ original, baseline })) {
          const css = historic(ref, 'styles.css');
          environment.cssHashesLF[variant] = digest(css);
          await pages[variant].route(/\/styles\.css(?:\?.*)?$/, route => route.fulfill({ contentType: 'text/css', body: css }));
        }
      } else if (mode === '--first-view') {
        delete environment.historicalHtmlRef;
        delete environment.htmlHashesLF.historic;
        for (const [variant, ref] of Object.entries({ original, baseline })) {
          const html = historic(ref, 'index.html');
          environment.htmlHashesLF[variant] = digest(html);
          await useHistoricalHtml(pages[variant], ref);
        }
        for (const page of Object.values(pages)) await page.addInitScript(observeFirstView);
      }
      const measure = { '--hover': hoverPath, '--first-view': firstView, '--sorts': sortTable }[mode];
      const trials = await pageTrials(pages, h.url + route, orders, measure);
      const summary = Object.fromEntries(variants.map(v => [v, quantiles(trials.map(t => t.times[v].ms ?? t.times[v]))]));
      const method = {
        '--hover': 'Milliseconds for 128 synthetic mouse moves across one composite chart mark, forcing tooltip geometry after every move. Each variant uses its own JavaScript and CSS. The child-list observer counts tooltip content writes. Excludes next paint.',
        '--first-view': 'Milliseconds from navigation time origin to first nonzero table layout with all 23 rows. Each variant uses its own HTML and JS, shared CSS and the frozen data. Warm Chromium on loopback, external HTTPS blocked. Includes the data fetch and initial rendering, through forced layout.',
        '--sorts': 'Milliseconds summed over 30 synthetic sort clicks through forced layout. Click every header twice, then engine, quality, composite twice each. Placements count insertions in retained bodies. New rows count the rows in each replacement body. Excludes next paint.',
      }[mode];
      const result = { ...environment, method, trials, summary };
      if (output) writeFileSync(output, JSON.stringify(result, null, 2) + '\n');
      console.log(JSON.stringify(result.summary));
      return;
    }
    const cacheCheck = await checkCache(pages.current, h.url + route);
    for (let i = 0; i < warmups + samples; i++) {
      const order = orders[i % orders.length], times = {}, verification = {};
      for (const variant of order) {
        const t = await trial(pages[variant], h.url + route, i === 0);
        times[variant] = t.times;
        if (i === 0) {
          verification[variant] = { full: t.snapshots.map(digest), visible: t.visible.map(digest) };
          cold[variant] = t.reuse;
        }
      }
      if (i === 0) for (const [j, step] of steps.entries()) {
        assert.equal(verification.current.full[j], verification.baseline.full[j], 'Current markup or state changed at ' + step[0]);
        assert.equal(verification.original.visible[j], verification.current.visible[j], 'Original visible result differs at ' + step[0]);
        if (verification.original.full[j] !== verification.current.full[j]) originalMarkupDifferences.push(step[0]);
      }
      if (i >= warmups) trials.push({ order, times });
    }
    const round = n => Number(n.toFixed(3));
    const summary = {};
    for (const v of variants) {
      summary[v] = {};
      for (let i = 0; i <= steps.length; i++) {
        const distribution = trials.map(t => i === steps.length ? t.times[v].reduce((a,b) => a+b, 0) : t.times[v][i]).sort((a,b) => a-b);
        summary[v][steps[i]?.[0] || 'all18Sum'] = { p50: round(distribution[Math.floor(samples / 2)]), p95: round(distribution[Math.ceil(samples * .95) - 1]) };
      }
    }
    const result = { ...environment, steps,
      method: 'Fresh document for each trial, historical HTML for historical JS, current HTML for current JS and shared CSS. Fixed 18-transition sequence, including first membership and sort changes and returns. Six rotating variant orders. Synthetic events through normal control handlers plus forced layout in milliseconds. External HTTPS blocked. No direct render() calls, input delay or next paint.',
      verification: 'Compared URL, card text, sort header classes, row/cell markup/ranks, chart SVG/legend after each step against branch baseline. Public revision checked for visible text, ordered IDs and URL. New/reused DOM card counts recorded in a separate initial correctness round.',
      originalMarkupDifferences, cacheCheck,
      cardCounts: cold, summary, trials };
    if (output) writeFileSync(output, JSON.stringify(result, null, 2) + '\n');
    console.log(JSON.stringify(output ? summary : result));
  } finally { await h.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
