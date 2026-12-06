// SPDX-License-Identifier: AGPL-3.0-only
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { resolve } = require('node:path');
const { root, openHarness } = require('../scripts/frontend-harness.cjs');

test('placeChildren preserves protected headers and orders every subset by node identity', async () => {
  const harness = await openHarness();
  try {
    const page = await harness.browser.newPage();
    const source = readFileSync(resolve(root, 'site/app.js'), 'utf8');
    const exposed = source.replace(/\n  boot\(\);/, '\n  globalThis.reconcile = placeChildren;');
    assert.notEqual(source, exposed);
    await page.addScriptTag({ content: exposed });
    const counts = await page.evaluate(() => {
      const subsets = ids => [[], ...ids.flatMap(id => subsets(ids.filter(i => i !== id)).map(tail => [id, ...tail]))];
      const cases = subsets([0, 1, 2, 3]);
      const element = () => document.createElement('i');
      const counts = { moveBefore: 0, insertBefore: 0 };
      if (!Element.prototype.moveBefore) throw Error('This check requires a browser supporting Element.moveBefore');
      for (const method of Object.keys(counts)) for (const start of [0, 1, 2]) {
        for (const initial of cases) for (const desired of cases) {
          const parent = element(), parking = element(), nodes = Array.from({ length: 4 }, element);
          const prefix = Array.from({ length: start }, element);
          parent.append(...prefix, ...initial.map(i => nodes[i]));
          for (const i of [0, 2]) if (!nodes[i].parentElement) parking.append(nodes[i]);
          if (method === 'insertBefore') parent.moveBefore = undefined;
          const observer = new MutationObserver(() => {});
          observer.observe(parent, { childList: true });
          const target = desired.map(i => nodes[i]);
          globalThis.reconcile(parent, target, start);
          const expected = [...prefix, ...target];
          const touchedPrefix = observer.takeRecords().some(r => [...r.addedNodes, ...r.removedNodes].some(n => prefix.includes(n)));
          observer.disconnect();
          if (touchedPrefix || parent.children.length !== expected.length ||
              expected.some((node, i) => parent.children[i] !== node) ||
              initial.some(i => !desired.includes(i) && nodes[i].parentNode !== null)) {
            throw Error(JSON.stringify({ method, start, initial, desired }));
          }
          counts[method]++;
        }
      }
      return counts;
    });
    assert.deepEqual(counts, { moveBefore: 12675, insertBefore: 12675 });
  } finally { await harness.close(); }
});
