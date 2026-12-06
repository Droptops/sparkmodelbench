// SPDX-License-Identifier: AGPL-3.0-only
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { resolve } = require('node:path');
const { root, openHarness, historicalFile } = require('../scripts/frontend-harness.cjs');

test('placeChildren preserves protected headers and orders each subset with the fewest placements', async () => {
  const harness = await openHarness();
  try {
    const page = await harness.browser.newPage();
    const ref = process.env.FRONTEND_APP_REF;
    const source = ref ? historicalFile(ref, 'app.js').toString('utf8') : readFileSync(resolve(root, 'site/app.js'), 'utf8');
    const exposed = source.replace(/\n  boot\(\);/, '\n  globalThis.reconcile = placeChildren;');
    assert.notEqual(source, exposed);
    await page.addScriptTag({ content: exposed });
    const counts = await page.evaluate(() => {
      const subsets = ids => [[], ...ids.flatMap(id => subsets(ids.filter(i => i !== id)).map(tail => [id, ...tail]))];
      const cases = subsets([0, 1, 2, 3]);
      const element = () => document.createElement('i');
      const counts = { moveBefore: 0, insertBefore: 0 };
      // Enumerate every subset of rows that could stay stationary, independently
      // of the renderer's subsequence algorithm. Every remaining target must move.
      function minimumPlacements(initial, desired) {
        let longest = 0;
        for (let mask = 0; mask < 2 ** initial.length; mask++) {
          const kept = initial.filter((_, i) => mask & (1 << i));
          const matched = desired.filter(id => kept.includes(id));
          if (kept.length === matched.length && kept.every((id, i) => id === matched[i]))
            longest = Math.max(longest, kept.length);
        }
        return desired.length - longest;
      }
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
          const edits = observer.takeRecords();
          const placements = edits.reduce((sum, r) => sum + r.addedNodes.length, 0);
          const touchedPrefix = edits.some(r => [...r.addedNodes, ...r.removedNodes].some(n => prefix.includes(n)));
          observer.disconnect();
          if (placements !== minimumPlacements(initial, desired) || touchedPrefix || parent.children.length !== expected.length ||
              expected.some((node, i) => parent.children[i] !== node) ||
              initial.some(i => !desired.includes(i) && nodes[i].parentNode !== null)) {
            throw Error(JSON.stringify({ method, start, initial, desired, placements, minimum: minimumPlacements(initial, desired) }));
          }
          counts[method]++;
        }
      }
      return counts;
    });
    assert.deepEqual(counts, { moveBefore: 12675, insertBefore: 12675 });
  } finally { await harness.close(); }
});
