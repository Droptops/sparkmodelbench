// SPDX-License-Identifier: AGPL-3.0-only
// Differential sort regression against a known behavior baseline.
// Usage: node tests/frontend-sort-browser.cjs [baseline-ref]
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { root, openHarness, useHistoricalHtml } = require('../scripts/frontend-harness.cjs');
const baselineRef = process.argv[2] || 'fc7d132';
const sortKeys = ['composite', 'engine', 'quality', 'needles', 'fidelity_nll', 'c4_wall',
  'decode_code', 'decode_prose', 'decode_structured', 'prefill_32k', 'replay_32k', 'c8_agg'];
const queries = ['', '?history=1', '?fidelity=lossless',
  '?model=Qwen4-35B-A3B&sort=engine&dir=desc&chart=0',
  ...['composite', 'decode', 'prefill', 'concurrency', 'c4'].map(mode => `?model=Qwen4-35B-A3B&history=1&chart=${mode}`)];

async function snapshot(page) {
  return page.evaluate(() => {
    const normalize = (text) => text.replace(/\s+/g, ' ').trim();
    const markup = (element) => element ? normalize(element.innerHTML).replace(/>\s+</g, '><') : '';
    return {
      query: location.search,
      cards: Array.from(document.querySelectorAll('.model-card'), card => ({
        header: normalize(card.querySelector('.model-card-header').textContent),
        sorting: Array.from(card.querySelectorAll('th[data-sort]'), th => [th.dataset.sort, normalize(th.className)]),
        rows: Array.from(card.querySelectorAll('tr[data-id]'), tr => ({
          id: tr.dataset.id, class: normalize(tr.className),
          cells: Array.from(tr.cells, td => ({ class: normalize(td.className), html: markup(td) })),
        })),
        chart: markup(card.querySelector('[data-chart-svg]')),
        caption: normalize(card.querySelector('[data-chart-caption]')?.textContent || ''),
        legend: markup(card.querySelector('[data-chart-legend]')),
      })),
    };
  });
}


(async () => {
  const harness = await openHarness();
  let clicks = 0;
  try {
    const baseline = execFileSync('git', ['show', `${baselineRef}:site/app.js`], { cwd: root, encoding: 'utf8' });
    const before = await harness.browser.newPage();
    await useHistoricalHtml(before);
    const after = await harness.browser.newPage();
    const errors = [];
    for (const page of [before, after]) {
      page.on('pageerror', error => errors.push(error.message));
      await page.route('https://**', route => route.abort());
    }
    await before.route('**/app.js', route => route.fulfill({ contentType: 'text/javascript', body: baseline }));
    for (const query of queries) {
      for (const page of [before, after]) {
        await page.goto(harness.url + '/' + query);
        await page.waitForSelector('tr[data-id]');
      }
      assert.deepEqual(await snapshot(after), await snapshot(before), `initial ${query}`);
      // Revisiting keys after different sorts exposes ties accidentally following DOM order.
      for (const key of [...sortKeys, 'engine', 'quality', 'composite']) {
        for (let direction = 0; direction < 2; direction++) {
          for (const page of [before, after]) {
            await page.evaluate(sort => document.querySelector(`th[data-sort="${sort}"]`).click(), key);
          }
          clicks++;
          const label = `${query || 'all'} sort=${key} click=${direction + 1}`;
          assert.deepEqual(await snapshot(after), await snapshot(before), label);
        }
      }
    }
    assert.deepEqual(errors, []);
    console.log(`Passed ${clicks} differential sort transitions across ${queries.length} routes against ${baselineRef}; cell markup, ranks, headers, charts, and stable ties preserved.`);
  } finally { await harness.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
