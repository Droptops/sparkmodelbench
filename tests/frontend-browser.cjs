// SPDX-License-Identifier: AGPL-3.0-only
const assert = require('node:assert/strict');
const { readFileSync, mkdirSync } = require('node:fs');
const { execFileSync } = require('node:child_process');
const { resolve } = require('node:path');
const { root, openHarness } = require('../scripts/frontend-harness.cjs');

(async () => {
  const harness = await openHarness();
  try {
    const page = await harness.browser.newPage({ viewport: { width: 1440, height: 1000 } });
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.route('https://**', route => route.abort());
    const original = execFileSync('git', ['show', 'd0a2fcd:site/app.js'], { cwd: root, encoding: 'utf8' });
    const routes = ['', '?history=1', '?fidelity=lossless', '?model=Qwen4-35B-A3B&sort=engine&dir=desc&chart=0', '?model=Ling-3.2-air&chart=prefill', '?q=TensorFold&sort=c8_agg'];
    for (const query of routes) {
      await page.route('**/app.js', route => route.fulfill({ contentType: 'text/javascript', body: original }));
      await page.goto(harness.url + '/' + query);
      await page.waitForSelector('tr[data-id]');
      const before = await page.locator('#leaderboardRoot').innerText();
      const beforeIds = await page.locator('tr[data-id]').evaluateAll(rows => rows.map(row => row.dataset.id));
      await page.unroute('**/app.js');
      await page.reload();
      await page.waitForSelector('tr[data-id]');
      assert.equal(await page.locator('#leaderboardRoot').innerText(), before, `visible content for ${query}`);
      assert.deepEqual(await page.locator('tr[data-id]').evaluateAll(rows => rows.map(row => row.dataset.id)), beforeIds);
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
    await page.locator('[data-toggle-chart]').click();
    const rowsBeforeChart = await page.locator('.leaderboard-table tbody').innerText();
    for (const mode of ['decode', 'prefill', 'concurrency', 'c4', 'composite']) {
      await page.evaluate(() => { window.savedTable = document.querySelector('.leaderboard-table'); });
      await page.locator(`[data-mode="${mode}"]`).click();
      assert.ok(await page.evaluate(() => window.savedTable === document.querySelector('.leaderboard-table')), 'mode switch preserves table DOM');
      assert.equal(await page.locator('.leaderboard-table tbody').innerText(), rowsBeforeChart);
      assert.equal(await page.locator('[data-chart-svg] svg').count(), 1);
    }
    const count = await page.locator('tr[data-id]').count();
    await page.locator('#historyToggle').click();
    assert.ok(await page.locator('tr[data-id]').count() > count);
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
    const fixture = JSON.parse(readFileSync(resolve(root, 'site/data/leaderboard.json'), 'utf8'));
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
    await page.unroute('**/data/leaderboard.json');
    await page.goto(harness.url + '/?model=Qwen4-35B-A3B&sort=engine&dir=desc&chart=0');
    await page.waitForSelector('tr[data-id]');
    mkdirSync(resolve(root, 'artifacts'), { recursive: true });
    await page.screenshot({ path: resolve(root, 'artifacts/frontend-desktop.png'), fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    assert.equal(await page.locator('tr[data-id]').count(), 23);
    assert.ok(await page.locator('.table-scroll').evaluate(el => el.scrollWidth > el.clientWidth), 'wide metrics table scrolls on mobile');
    await page.screenshot({ path: resolve(root, 'artifacts/frontend-mobile.png'), fullPage: true });
    assert.deepEqual(errors, []);
    console.log('Passed 6 baseline route comparisons, desktop/mobile smoke, sorting, drawer history, all chart modes, filters, theme, modal, and cross-tier/XSS regressions.');
  } finally { await harness.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
