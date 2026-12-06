// SPDX-License-Identifier: AGPL-3.0-only
// FRONTEND_APP_REF selects historical JS. FRONTEND_TEST_SEED reproduces an action sequence.
const assert = require('node:assert/strict');
const { openHarness, historicalFile } = require('../scripts/frontend-harness.cjs');

function snapshot() {
  const one = selector => document.querySelector(selector);
  const model = one('#modelTabs [aria-selected=true]').dataset.model;
  const drawer = one('#detailDrawer').getAttribute('aria-hidden') === 'false';
  return {
    query: location.search, title: document.title, model, tier: one('#tierTabs [aria-selected=true]').dataset.tier,
    search: one('#searchInput').value, fidelity: one('#fidelityFilter').value, history: one('#historyToggle').getAttribute('aria-pressed'),
    rows: Array.from(document.querySelectorAll('tr[data-id]'), row => row.dataset.id),
    sort: one('th.active')?.outerHTML, charts: Array.from(document.querySelectorAll('.model-card'), card => [
      card.querySelector('[data-copy-model]').dataset.copyModel, card.querySelector('.seg-btn.active')?.dataset.mode || null,
    ]),
    drawer: drawer ? one('#drawerTitle').textContent : null, backdrop: !one('#drawerBackdrop').hidden,
  };
}

function performAction(random) {
  const one = selector => document.querySelector(selector);
  const actions = [];
  function click(selector, kind = 'push') {
    const elements = document.querySelectorAll(selector);
    if (!elements.length) return;
    const element = elements[(random >>> 8) % elements.length];
    actions.push({ kind, name: selector, run: () => element.click() });
  }
  if (one('#detailDrawer').getAttribute('aria-hidden') === 'false') {
    click('#drawerClose');
    click('#drawerBody .history-row-clickable:not(.history-row-current)');
  } else {
    click('tr[data-id]');
    click('#modelTabs [aria-selected=false]');
    click('#tierTabs [aria-selected=false]');
    click('#historyToggle:not([hidden])');
    click('th[data-sort]', 'replace');
    click('[data-toggle-chart]', 'replace');
    click('.seg-btn:not(.active)', 'replace');
    for (const [selector, values, event, kind] of [
      ['#fidelityFilter', ['all', 'lossless', 'calibrated', 'lossy'], 'change', 'push'],
      ['#searchInput', ['', 'vLLM', 'TensorFold'], 'input', 'replace'],
    ]) {
      const element = one(selector), value = values[(random >>> 16) % values.length];
      actions.push({ kind, name: selector + '=' + value, run() {
        element.value = value;
        element.dispatchEvent(new Event(event, { bubbles: true }));
      } });
    }
  }
  const action = actions[random % actions.length];
  action.run();
  return { kind: action.kind, name: action.name };
}

async function checkPanelReload(page, origin) {
  const query = '?sort=engine&dir=desc&history=1';
  await page.goto(origin + '/' + query);
  await page.waitForSelector('tr[data-id]');
  const selected = await page.evaluate(() => {
    const panels = new Map();
    for (const button of document.querySelectorAll('[data-toggle-chart]')) {
      const family = button.dataset.toggleChart;
      if (panels.has(family)) continue;
      const mode = panels.size ? 'decode' : 'prefill';
      button.click();
      button.closest('.model-card').querySelector('[data-mode=' + mode + ']').click();
      panels.set(family, mode);
      if (panels.size === 2) break;
    }
    return [...panels];
  });
  assert.equal(selected.length, 2);
  const expected = new URLSearchParams(query);
  for (const [family, mode] of selected.sort(([a], [b]) => a < b ? -1 : 1)) expected.append('panel', mode + ':' + family);
  assert.equal(new URL(page.url()).search, '?' + expected);
  const rendered = () => page.evaluate(() => Array.from(document.querySelectorAll('.model-chart-panel'), panel => [
    panel.dataset.chartModel, panel.querySelector('.seg-btn.active').dataset.mode,
    panel.querySelector('[data-chart-svg]').innerHTML, panel.querySelector('[data-chart-legend]').innerHTML,
    panel.querySelector('[data-chart-caption]').textContent,
  ]));
  const before = await rendered();
  await page.reload();
  await page.waitForSelector('.model-chart-panel');
  assert.deepEqual(await rendered(), before);
}

async function trace(page, url, seed) {
  await page.goto(url);
  await page.waitForSelector('tr[data-id]');
  const read = () => page.evaluate(snapshot);
  const stack = [await read()], actions = [];
  let cursor = 0, traversals = 0, random = seed;
  function record(state, kind) {
    if (kind === 'push' && state.query !== stack[cursor].query) stack.splice(++cursor, Infinity, state);
    else stack[cursor] = state;
  }
  async function move(delta) {
    if (delta < 0) await page.goBack(); else await page.goForward();
    actions.push(delta < 0 ? 'Back' : 'Forward');
    cursor += delta;
    const actual = await read(), expected = stack[cursor];
    for (const key of Object.keys(expected)) {
      assert.deepEqual(actual[key], expected[key], `seed ${seed}, ${actions.join(' → ')}: ${key}`);
    }
    traversals++;
  }

  // Minimal witness: select a row in All Models, close it, then return to the selection.
  await page.locator('tr[data-id]').first().click();
  record(await read(), 'push');
  await page.locator('#drawerClose').click();
  record(await read(), 'push');
  await move(-1);
  await move(1);
  for (let i = 0; i < 32; i++) {
    random = (Math.imul(random, 1664525) + 1013904223) >>> 0;
    const choice = random % 7;
    if (choice === 0 && cursor > 0) await move(-1);
    else if (choice === 1 && cursor < stack.length - 1) await move(1);
    else {
      const { kind, name } = await page.evaluate(performAction, random);
      actions.push(name);
      record(await read(), kind);
    }
  }
  while (cursor > 0) await move(-1);
  while (cursor < stack.length - 1) await move(1);
  return traversals;
}

(async () => {
  const harness = await openHarness();
  try {
    const page = await harness.browser.newPage();
    await page.route('https://**', r => r.abort());
    if (process.env.FRONTEND_APP_REF) {
      const body = historicalFile(process.env.FRONTEND_APP_REF, 'app.js');
      await page.route(/\/app\.js(?:\?.*)?$/, r => r.fulfill({ contentType: 'text/javascript', body }));
    }
    const seed = Number(process.env.FRONTEND_TEST_SEED || 0x5a17c0de) >>> 0;
    let traversals = 0;
    for (let i = 0; i < 4; i++) traversals += await trace(page, harness.url, (seed + i) >>> 0);
    await checkPanelReload(page, harness.url);
    // A standalone run link without an explicit model still opens that run in its own family.
    await page.goto(harness.url);
    const first = page.locator('tr[data-id]').first();
    const { id, family } = await first.evaluate(row => ({
      id: row.dataset.id, family: row.closest('.model-card').querySelector('[data-copy-model]').dataset.copyModel,
    }));
    await page.goto(harness.url + '/?' + new URLSearchParams({ run: id }));
    await page.waitForSelector('#detailDrawer[aria-hidden=false]');
    assert.equal((await page.evaluate(snapshot)).model, family);
    console.log(`Passed 4 generated browser history traces with ${traversals} Back/Forward traversals.`);
  } finally { await harness.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
