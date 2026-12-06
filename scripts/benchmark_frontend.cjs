// SPDX-License-Identifier: AGPL-3.0-only
// Run: node scripts/benchmark_frontend.cjs [baseline-git-ref]
// Requires Playwright and Chromium (CHROMIUM_PATH overrides /usr/bin/chromium).
const { readFileSync } = require('node:fs');
const { execFileSync } = require('node:child_process');
const { resolve } = require('node:path');
const { root, openHarness, benchmarkDatasetRef, historicalHtmlRef, useHistoricalHtml } = require('./frontend-harness.cjs');

const baseRef = process.argv[2] || 'd0a2fcd';
const sources = {
  baseline: execFileSync('git', ['show', `${baseRef}:site/app.js`], { cwd: root, encoding: 'utf8' }),
  current: readFileSync(resolve(root, 'site/app.js'), 'utf8'),
};
(async () => {
  const harness = await openHarness({ datasetRef: benchmarkDatasetRef });
  const { browser } = harness;
  try {
    const results = {};
    let baselineText;
    for (const [name, source] of Object.entries(sources)) {
      const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
      if (name === 'baseline') await useHistoricalHtml(page);
      await page.route('https://**', route => route.abort());
      await page.route(/\/app\.js(?:\?.*)?$/, route => route.fulfill({ contentType: 'text/javascript', body: source.replace(/  boot\(\);/, '  globalThis.__benchmark = { state, render, fmt, renderModelCard, filteredRuns };\n  boot();') }));
      await page.goto(`${harness.url}/?model=Qwen4-35B-A3B&sort=engine&dir=desc&chart=0`);
      await page.waitForSelector('tr[data-id]');
      const tableText = await page.locator('#leaderboardRoot').innerText();
      if (name === 'baseline') baselineText = tableText;
      else if (tableText !== baselineText) throw new Error('Supplied route table content changed');
      results[name] = await page.evaluate(() => {
        const { render, fmt, renderModelCard, filteredRuns, state } = globalThis.__benchmark;
        const median = a => a.sort((x, y) => x - y)[Math.floor(a.length / 2)];
        const measure = action => {
          for (let i = 0; i < 5; i++) action();
          const times = [];
          for (let i = 0; i < 31; i++) {
            const start = performance.now(); action(); times.push(performance.now() - start);
          }
          return median(times);
        };
        const runs = filteredRuns();
        let sink;
        const timings = {
          format_1000_values_ms: measure(() => { for (let i = 0; i < 1000; i++) sink = fmt(i + 0.23456, 2); }),
          table_html_ms: measure(() => { sink = renderModelCard(state.model, runs); }),
          table_render_layout_ms: measure(() => { render(); sink = document.body.offsetHeight; }),
        };
        document.querySelector('[data-toggle-chart]').click();
        let mode = false;
        timings.chart_mode_switch_layout_ms = measure(() => {
          mode = !mode;
          document.querySelector(`[data-mode="${mode ? 'decode' : 'composite'}"]`).click();
          sink = document.body.offsetHeight;
        });
        timings.visible_runs = runs.length;
        return timings;
      });
      await page.close();
    }
    results.speedup = Object.fromEntries(Object.keys(results.baseline).filter(k => k.endsWith('_ms')).map(k => [k, Number((results.baseline[k] / results.current[k]).toFixed(2))]));
    console.log(JSON.stringify({ baseline_ref: baseRef, historicalHtmlRef, dataset: harness.dataset, browser: await browser.version(), samples: 31, viewport: '1440x1000', ...results }, null, 2));
  } finally { await harness.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
