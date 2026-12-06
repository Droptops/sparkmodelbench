// SPDX-License-Identifier: AGPL-3.0-only
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const { existsSync, readFileSync, mkdirSync } = require('node:fs');
const { execFileSync } = require('node:child_process');
const { resolve } = require('node:path');
const { root, openHarness, useHistoricalHtml } = require('../scripts/frontend-harness.cjs');

async function readDrawers(page) {
  return page.evaluate(() => Array.from(document.querySelectorAll('tr[data-id]'), row => {
    row.click();
    const drawer = document.getElementById('detailDrawer');
    const snapshot = { id: row.dataset.id, text: drawer.innerText,
      html: drawer.innerHTML.replace(/>\s+</g, '><') };
    document.getElementById('drawerClose').click();
    return snapshot;
  }));
}

async function checkTooltipMovement(page) {
  const samples = await page.evaluate(() => {
    const mark = document.querySelector('.chart-hit');
    const tip = document.getElementById('tooltip');
    let first;
    return Array.from({ length: 32 }, (_, i) => {
      const x = (i * 173) % (innerWidth + 1);
      const y = i % 2 ? innerHeight - 1 : (i * 97) % innerHeight;
      mark.dispatchEvent(new MouseEvent('mousemove', { bubbles: true, clientX: x, clientY: y }));
      first ||= tip.firstElementChild;
      const box = tip.getBoundingClientRect();
      return { same: tip.firstElementChild === first, visible: !tip.hidden,
        dx: box.x - Math.max(14, Math.min(x + 14, innerWidth - box.width - 14)),
        dy: box.y - Math.max(14, Math.min(y + 14, innerHeight - box.height - 14)) };
    });
  });
  for (const s of samples) {
    assert.ok(s.same && s.visible, 'moving within one chart mark preserves tooltip content');
    assert.ok(Math.abs(s.dx) < 1 && Math.abs(s.dy) < 1, 'tooltip follows pointer and stays inside viewport');
  }
}

// Compare identical rows under the table-width fix and today's styles. The
// reference adapts to available fonts and to new or unusually long names.
async function checkTableLayout(page, url) {
  const reference = await page.context().newPage();
  const css = execFileSync('git', ['show', '385992b:site/styles.css'], { cwd: root });
  await reference.route('https://**', route => route.abort());
  await reference.route(/\/styles\.css(?:\?.*)?$/, route => route.fulfill({ contentType: 'text/css', body: css }));
  const { model_families } = JSON.parse(readFileSync(resolve(root, 'site/data/leaderboard.json')));
  const widths = [360, 390, 768, ...Array.from({ length: 9 }, (_, i) => 960 + 80 * i)];
  let fitted = 0;
  let scrolled = 0;
  try {
    for (const model of model_families) {
      const route = url + '/?' + new URLSearchParams({ model, chart: '0' });
      await Promise.all([reference, page].map(async tab => {
        await tab.goto(route);
        await tab.locator('tr[data-id]').first().waitFor();
        assert.deepEqual([...new Set(await tab.locator('.model-card-title').allTextContents())], [model]);
      }));
      for (const width of widths) {
        await Promise.all([reference, page].map(tab => tab.setViewportSize({ width, height: 900 })));
        const expected = await reference.locator('.table-scroll').evaluateAll(tables =>
          tables.map(table => table.scrollWidth - table.clientWidth));
        const actual = await page.locator('.table-scroll').evaluateAll(tables => tables.map(table => {
          table.scrollLeft = table.scrollWidth;
          const last = table.querySelector('thead th:last-child').getBoundingClientRect();
          const box = table.getBoundingClientRect();
          const reachable = last.left >= box.left - 1 && last.right <= box.right + 1;
          table.scrollLeft = 0;
          const scrollable = ['auto', 'scroll'].includes(getComputedStyle(table).overflowX);
          return { overflow: table.scrollWidth - table.clientWidth, reachable, scrollable };
        }));
        assert.equal(actual.length, expected.length);
        for (const [i, { overflow, reachable, scrollable }] of actual.entries()) {
          assert.ok(overflow <= expected[i] + 1, `${model} at ${width}px needs ${overflow}px scroll, historical budget ${expected[i]}px`);
          assert.ok(reachable, `${model} at ${width}px hides its last column`);
          if (expected[i] === 0) fitted++;
          if (overflow > 1) {
            assert.ok(scrollable, `${model} at ${width}px prevents horizontal scrolling`);
            scrolled++;
          }
        }
      }
    }
    assert.ok(fitted && scrolled, 'exercise tables that fit and tables that need scrolling');
  } finally { await reference.close(); }
}

(async () => {
  const harness = await openHarness();
  try {
    const context = await harness.browser.newContext({ viewport: { width: 1440, height: 1000 } });
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.route('https://**', route => route.abort());
    const original = execFileSync('git', ['show', 'd0a2fcd:site/app.js'], { cwd: root, encoding: 'utf8' });
    const routes = ['', '?history=1', '?fidelity=lossless', '?model=Qwen4-35B-A3B&sort=engine&dir=desc&chart=0', '?model=Ling-3.2-air&chart=prefill', '?q=TensorFold&sort=c8_agg'];
    for (const query of routes) {
      const restoreHtml = await useHistoricalHtml(page);
      await page.route('**/app.js', route => route.fulfill({ contentType: 'text/javascript', body: original }));
      await page.goto(harness.url + '/' + query);
      await page.waitForSelector('tr[data-id]');
      const before = await page.locator('#leaderboardRoot').innerText();
      const beforeIds = await page.locator('tr[data-id]').evaluateAll(rows => rows.map(row => row.dataset.id));
      const drawers = query === '?history=1' ? await readDrawers(page) : null;
      await page.unroute('**/app.js');
      await restoreHtml();
      await page.reload();
      await page.waitForSelector('tr[data-id]');
      assert.equal(await page.locator('#leaderboardRoot').innerText(), before, `visible content for ${query}`);
      assert.deepEqual(await page.locator('tr[data-id]').evaluateAll(rows => rows.map(row => row.dataset.id)), beforeIds);
      if (drawers) {
        const currentDrawers = await readDrawers(page);
        assert.deepEqual(currentDrawers, drawers, 'current and archived detail drawers');
        const corpus = readFileSync(resolve(root, 'fidelity_corpus.json'));
        const chunkCount = JSON.parse(corpus).short.length;
        const corpusHash = createHash('sha256').update(corpus).digest('hex').slice(0, 12);
        const { runs } = JSON.parse(readFileSync(resolve(root, 'site/data/leaderboard.json')));
        for (const run of runs) {
          const drawer = currentDrawers.find(row => row.id === run.id);
          assert.ok(drawer, `missing drawer for ${run.id}`);
          const count = drawer.text.match(/Short mixed \((\d+) chunks?\)/i);
          if (!run.metrics.fidelity?.supported) {
            assert.equal(count, null, run.id);
          } else if (run.metrics.fidelity.corpus_sha256 === corpusHash) {
            const dir = resolve(root, 'leaderboard/runs', run.id);
            const result = JSON.parse(readFileSync(resolve(dir, 'result.json')));
            assert.equal(result.lanes.fidelity.short.chunks, chunkCount, run.id);
            const sidecar = resolve(dir, 'fidelity.json');
            if (existsSync(sidecar)) {
              const { chunks } = JSON.parse(readFileSync(sidecar));
              assert.equal(chunks.filter(row => row.bucket === 'short').length, chunkCount, run.id);
            }
            assert.equal(Number(count?.[1]), chunkCount, run.id);
          }
        }
      }
    }
    await page.goto(harness.url + '/?model=Qwen4-35B-A3B&sort=engine&dir=desc&chart=0');
    await page.waitForSelector('tr[data-id]');
    assert.equal(await page.locator('[data-chart-model]').count(), 0);
    await page.locator('[data-sort="engine"]').click();
    assert.equal(new URL(page.url()).searchParams.get('dir'), null); // engine defaults ascending
    await page.locator('tr[data-id]').first().click();
    assert.equal(await page.locator('#detailDrawer').getAttribute('aria-hidden'), 'false');
    assert.ok(new URL(page.url()).searchParams.get('run'));
    await page.locator('#drawerClose').click();
    await page.goBack();
    assert.equal(await page.locator('#detailDrawer').getAttribute('aria-hidden'), 'false');
    await page.keyboard.press('Escape');
    const originalTable = await page.locator('.leaderboard-table').elementHandle();
    await page.locator('[data-toggle-chart]').click();
    assert.ok(await originalTable.evaluate(table => table.isConnected), 'opening charts preserves the table');
    const rowsBeforeChart = await page.locator('.leaderboard-table tbody').innerText();
    for (const mode of ['decode', 'prefill', 'concurrency', 'c4', 'composite']) {
      await page.evaluate(() => { window.savedTable = document.querySelector('.leaderboard-table'); });
      await page.locator(`[data-mode="${mode}"]`).click();
      assert.ok(await page.evaluate(() => window.savedTable === document.querySelector('.leaderboard-table')), 'mode switch preserves table DOM');
      assert.equal(await page.locator('.leaderboard-table tbody').innerText(), rowsBeforeChart);
      assert.equal(await page.locator('[data-chart-svg] svg').count(), 1);
    }
    const firstChart = await page.locator('[data-chart-svg]').innerHTML();
    await page.locator('[data-toggle-chart]').click();
    assert.equal(await page.locator('[data-chart-model]').count(), 0, 'closed panels are absent from the document');
    assert.ok(await originalTable.evaluate(table => table.isConnected), 'closing charts preserves the table');
    await page.locator('[data-toggle-chart]').click();
    assert.equal(await page.locator('[data-chart-svg]').innerHTML(), firstChart);
    await page.locator('.chart-hit').first().hover();
    assert.ok(await page.locator('#tooltip').isVisible(), 'restored charts retain working tooltips');
    await checkTooltipMovement(page);
    await page.evaluate(() => document.querySelector('#historyToggle').click());
    assert.ok(await page.locator('#tooltip').isHidden(), 'changing membership hides a detached mark');
    await page.locator('#historyToggle').click();
    const count = await page.locator('tr[data-id]').count();
    await page.locator('#historyToggle').click();
    assert.ok(await page.locator('tr[data-id]').count() > count);
    assert.notEqual(await page.locator('[data-chart-svg]').innerHTML(), firstChart, 'history invalidates chart data');
    await page.locator('#searchInput').fill('zzzz nonexistent benchmark');
    assert.equal(await page.locator('tr[data-id]').count(), 0);
    await page.locator('#searchInput').fill('');
    await page.locator('#themeToggle').click();
    assert.equal(await page.locator('html').getAttribute('data-theme'), 'light');
    await page.locator('#openAboutBtn').click();
    assert.ok(await page.locator('#aboutModal').isVisible());
    await page.keyboard.press('Escape');
    assert.ok(await page.locator('#aboutModal').isHidden());

    // A generated same-family, second-tier run used to overwrite the first chart.
    const published = JSON.parse(readFileSync(resolve(root, 'site/data/leaderboard.json'), 'utf8'));
    const fixture = structuredClone(published);
    const run = structuredClone(fixture.runs.find(r => r.model_family === 'Qwen4-35B-A3B' && r.metrics.c4?.median_wall_s != null && r.metrics.prefill['32768']?.cold_tokens_s != null && r.metrics.concurrency['8']?.aggregate_tokens_s != null));
    run.id = 'cross-tier-generated'; run.tp_tier = 'tp2-256gb'; run.is_current_best = true;
    run.engine_display = '<img src=x onerror="window.tooltipInjection=true">';
    fixture.runs.push(run);
    await page.route('**/data/leaderboard.json', route => route.fulfill({ json: fixture }));
    await page.goto(harness.url + '/?model=Qwen4-35B-A3B');
    await page.waitForSelector('[data-chart-model]');
    assert.equal(await page.locator('[data-chart-svg] svg').count(), 2);
    for (const mode of ['composite', 'decode', 'prefill', 'concurrency', 'c4']) {
      await page.locator(`[data-mode="${mode}"]`).last().click();
      assert.equal(await page.locator('[data-chart-svg] svg').count(), 2);
      assert.equal(await page.locator(`[data-chart-tabs] [data-mode="${mode}"].active`).count(), 2);
      const firstTier = page.locator('[data-tier="tp2-256gb"]');
      assert.ok((await firstTier.locator('.chart-hit').first().getAttribute('data-tip')).includes('&lt;img'), `escaped tooltip in ${mode}`);
      await firstTier.locator('.chart-hit').first().hover();
      assert.equal(await page.locator('#tooltip img').count(), 0);
      assert.equal(await page.evaluate(() => Boolean(window.tooltipInjection)), false);
      assert.ok(await page.locator('#tooltip').isVisible());
    }
    const historicalCorpus = execFileSync('git', ['show', '6a1c9a7^:fidelity_corpus.json'], { cwd: root });
    const oldDigest = createHash('sha256').update(historicalCorpus).digest('hex').slice(0, 12);
    const oldCount = JSON.parse(historicalCorpus).short.length;
    const probe = fixture.runs.find(r => r.metrics.fidelity?.supported);
    for (const [digest, expected] of [[oldDigest, `Short mixed (${oldCount} chunks)`],
                                      ['ffffffffffff', 'Short mixed'], ['', 'Short mixed']]) {
      probe.metrics.fidelity.corpus_sha256 = digest;
      await page.goto(harness.url + '/?' + new URLSearchParams({ run: probe.id }));
      const bucket = page.locator('#detailDrawer').getByRole('cell', { name: /^Short mixed/ });
      assert.equal(await bucket.innerText(), expected, `corpus ${digest}`);
    }
    const families = ['constructor', '__proto__', 'toString', '10', '2', 'A-4', 'A4', 'β', '星河'];
    fixture.model_families = families;
    fixture.runs.forEach((r, i) => { r.model_family = families[i % families.length]; });
    await page.goto(harness.url + '/?chart=0');
    await page.waitForSelector('tr[data-id]');
    for (const history of [false, true]) {
      if (history) await page.locator('#historyToggle').click();
      const visible = fixture.runs.filter(r => history || r.is_current_best !== false);
      const expected = new Map([['all', visible.length]]);
      for (const run of visible) expected.set(run.model_family, (expected.get(run.model_family) || 0) + 1);
      const tabs = await page.locator('#modelTabs [data-model]').evaluateAll(items =>
        items.map(t => [t.dataset.model, Number(t.querySelector('.tab-count').textContent)]));
      assert.deepEqual(tabs, [...expected], 'all visible families have accurate counts in first-seen order');
    }
    await page.unroute('**/data/leaderboard.json');
    await checkTableLayout(page, harness.url);
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.goto(harness.url + '/?model=Qwen4-35B-A3B&sort=engine&dir=desc&chart=0');
    await page.waitForSelector('tr[data-id]');
    mkdirSync(resolve(root, 'artifacts'), { recursive: true });
    await page.screenshot({ path: resolve(root, 'artifacts/frontend-desktop.png'), fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    const expectedIds = published.runs.filter(r => r.model_family === 'Qwen4-35B-A3B' && r.is_current_best !== false)
      .map(r => r.id).sort();
    const shownIds = await page.locator('tr[data-id]').evaluateAll(rows => rows.map(row => row.dataset.id).sort());
    assert.deepEqual(shownIds, expectedIds, 'mobile Qwen route shows every active run');
    assert.ok(await page.locator('.table-scroll').evaluate(el => el.scrollWidth > el.clientWidth), 'wide metrics table scrolls on mobile');
    await page.screenshot({ path: resolve(root, 'artifacts/frontend-mobile.png'), fullPage: true });
    assert.deepEqual(errors, []);
    console.log('Passed 6 baseline route comparisons, generated table-width checks, desktop/mobile smoke, sorting, drawer history, all chart modes, filters, theme, modal, and cross-tier/XSS regressions.');
  } finally { await harness.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
