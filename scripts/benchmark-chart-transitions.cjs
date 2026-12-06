// SPDX-License-Identifier: AGPL-3.0-only
// npm run bench:charts -- --output artifacts/chart-transitions-windows.json
// --original and --previous accept a Git revision or a saved copy of site/app.js.
const { existsSync, readFileSync, statSync, writeFileSync } = require('node:fs');
const os = require('node:os');
const { resolve } = require('node:path');
const { parseArgs } = require('node:util');
const { root, openHarness, benchmarkDatasetRef, historicalHtmlRef, historicalFile, resolveCommit, sha256, sha256LF,
  benchmarkRoute: route, viewport, variantOrders, startRoute, comparisonPages } = require('./frontend-harness.cjs');

const { values } = parseArgs({ options: {
  original: { type: 'string', default: 'd0a2fcd' },
  previous: { type: 'string', default: 'aa3c022' },
  output: { type: 'string' },
} });
const warmups = 5, samples = 31;
const modes = ['decode', 'prefill', 'concurrency', 'c4', 'composite'];
const round = time => Number(time.toFixed(3));

function source(reference) {
  const file = resolve(root, reference);
  if (existsSync(file) && statSync(file).isFile()) return { file: reference, js: readFileSync(file, 'utf8') };
  const commit = resolveCommit(reference);
  return { commit, js: historicalFile(commit, 'app.js').toString('utf8') };
}

async function trial(page, url, verify) {
  await startRoute(page, url);
  return page.evaluate(({ modes, verify }) => {
    const find = selector => document.querySelector(selector);
    if (find('[data-chart-svg]') || document.querySelectorAll('tr[data-id]').length !== 23)
      throw Error('Expected the supplied route to start with 23 visible rows and closed charts');
    const measure = action => {
      void document.body.offsetHeight;
      const start = performance.now();
      action();
      void document.body.offsetHeight;
      return Number((performance.now() - start).toFixed(3));
    };
    const toggle = () => find('[data-toggle-chart]').click();
    const observations = [];
    const snapshot = () => {
      if (verify) observations.push([location.search, find('.leaderboard-table').innerText,
        find('[data-chart-caption]').textContent, find('[data-chart-svg]').innerHTML, find('[data-chart-legend]').innerHTML]);
    };
    const cycle = () => modes.map(mode => {
      const ms = measure(() => find('[data-mode="' + mode + '"]').click());
      snapshot();
      return ms;
    });
    const firstOpen = measure(toggle);
    snapshot();
    const first = cycle(), repeatModes = cycle();
    const close = measure(toggle);
    if (find('[data-chart-svg]')) throw Error('Closed chart is still present');
    const reopen = measure(toggle);
    snapshot();
    return { observations, times: { firstOpen, firstModes: first.slice(0, -1),
      firstCompositeRevisit: first.at(-1), repeatModes, close, reopen } };
  }, { modes, verify });
}

(async () => {
  const sources = { original: source(values.original), previous: source(values.previous), current: source('site/app.js') };
  const variants = Object.keys(sources);
  // Rotate all six orders to distribute warmup, background load and run-order effects.
  const orders = variantOrders(variants);
  const harness = await openHarness({ datasetRef: benchmarkDatasetRef });
  try {
    const pages = await comparisonPages(harness.browser, Object.fromEntries(variants.map(v => [v, sources[v].js])));
    const trials = [];
    for (let i = 0; i < warmups + samples; i++) {
      const order = orders[i % orders.length], times = {}, snapshots = {};
      for (const variant of order) {
        const result = await trial(pages[variant], harness.url + route, i === 0);
        if (i === 0) snapshots[variant] = sha256(JSON.stringify(result.observations));
        times[variant] = result.times;
      }
      if (i === 0 && snapshots.current !== snapshots.previous)
        throw Error('The displayed table, chart, legend, caption or URL differs from the previous chart implementation');
      if (i >= warmups) trials.push({ order, times });
    }
    const summarize = key => Object.fromEntries(Object.keys(trials[0].times[key]).map(operation => {
      const times = trials.flatMap(trial => trial.times[key][operation]).sort((a, b) => a - b);
      const middle = Math.floor(times.length / 2);
      const median = times.length % 2 ? times[middle] : (times[middle - 1] + times[middle]) / 2;
      return [operation, { n: times.length, median: round(median),
        p95: times[Math.ceil(times.length * 0.95) - 1] }];
    }));
    const result = { dataset: harness.dataset, historicalHtmlRef,
      browser: harness.browser.version(), platform: os.platform() + ' ' + os.release(), cpu: os.cpus()[0].model,
      node: process.version, playwright: require('playwright/package.json').version, route, viewport, visibleRows: 23,
      units: 'ms per synthetic click including handler and forced layout; excludes input delay and paint',
      method: 'Fresh document per round. External HTTPS is blocked. Five warmups then 31 measured rounds. Times rounded to 0.001 ms.',
      operations: { firstOpen: 'First open, drawing composite', firstModes: modes.slice(0, -1),
        firstCompositeRevisit: 'First return to composite', repeatModes: modes, close: 'Close composite', reopen: 'Reopen composite' },
      warmups, samples, sources: Object.fromEntries(Object.entries(sources).map(([key, { js, ...ref }]) =>
        [key, { ...ref, sha256LF: sha256LF(js) }])),
      summary: Object.fromEntries(variants.map(key => [key, summarize(key)])), trials,
    };
    if (values.output) writeFileSync(values.output, JSON.stringify(result, null, 2) + '\n');
    console.log(JSON.stringify(values.output ? result.summary : result, null, 2));
  } finally { await harness.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
