// SPDX-License-Identifier: AGPL-3.0-only
// node scripts/benchmark-chart-input.cjs artifacts/chart-input-windows.json [original-ref]
const assert = require('node:assert/strict');
const { readFileSync, writeFileSync } = require('node:fs');
const { cpus, platform, release } = require('node:os');
const { resolve } = require('node:path');
const { root, openHarness, benchmarkDatasetRef, historicalHtmlRef, historicalFile, resolveCommit, sha256LF,
  benchmarkRoute: route, viewport, startRoute, comparisonPages, pairedTrials } = require('./frontend-harness.cjs');

const [output, ref = 'd0a2fcd'] = process.argv.slice(2);
const operations = ['firstOpen', 'firstDecode', 'revisitComposite', 'close', 'reopen'];
const selectors = ['[data-toggle-chart]', '[data-mode="decode"]', '[data-mode="composite"]', '[data-toggle-chart]', '[data-toggle-chart]'];
const expected = ['composite', 'decode', 'composite', null, 'composite'];
const eventNames = ['pointerdown', 'pointerup', 'click'];
const warmups = 3, samples = 31, threshold = 16;

async function measure(page, url) {
  await startRoute(page, url);
  assert.equal(await page.locator('tr[data-id]').count(), 23);
  assert.equal(await page.locator('[data-chart-svg]').count(), 0);
  await page.evaluate(({ eventNames, threshold }) => {
    if (!PerformanceObserver.supportedEntryTypes.includes('event')) throw Error('Event Timing unavailable');
    const inputs = [], entries = [];
    for (const name of eventNames) document.addEventListener(name, e => {
      inputs.push({ name, time: e.timeStamp, trusted: e.isTrusted });
    }, true);
    const collect = list => {
      for (const e of list) if (e.interactionId && eventNames.includes(e.name))
        entries.push({ name: e.name, time: e.startTime, duration: e.duration, id: e.interactionId });
    };
    const observer = new PerformanceObserver(list => collect(list.getEntries()));
    observer.observe({ type: 'event', durationThreshold: threshold });
    window.readInputTimings = () => {
      collect(observer.takeRecords());
      return { inputs, entries, interactions: performance.interactionCount };
    };
  }, { eventNames, threshold });
  const settle = () => page.evaluate(() => new Promise(done => requestAnimationFrame(() =>
    requestAnimationFrame(() => setTimeout(done, 50)))));
  await settle();
  for (let i = 0; i < selectors.length; i++) {
    await page.locator(selectors[i]).click();
    await settle();
    const active = await page.locator('.seg-btn.active').evaluateAll(buttons => buttons.map(b => b.dataset.mode));
    assert.deepEqual(active, expected[i] ? [expected[i]] : [], operations[i]);
  }
  const { inputs, entries, interactions } = await page.evaluate(() => window.readInputTimings());
  assert.equal(interactions, operations.length);
  assert.equal(inputs.length, eventNames.length * operations.length);
  let matched = 0;
  const observations = operations.map((_, i) => {
    const group = inputs.slice(i * eventNames.length, (i + 1) * eventNames.length);
    assert.deepEqual(group.map(e => e.name), eventNames);
    assert.ok(group.every(e => e.trusted), 'Expected trusted browser input');
    const emitted = entries.filter(e => group.some(input => input.name === e.name && Math.abs(input.time - e.time) < 1));
    matched += emitted.length;
    assert.ok(new Set(emitted.map(e => e.id)).size <= 1);
    const durations = eventNames.map(name => emitted.find(e => e.name === name)?.duration ?? null);
    return { id: emitted[0]?.id ?? null, starts: group.map(e => Number(e.time.toFixed(3))), durations };
  });
  assert.equal(matched, entries.length, 'Every observed event belongs to one trusted click');
  return observations;
}

(async () => {
  const commit = resolveCommit(ref);
  const original = historicalFile(commit, 'app.js').toString('utf8'), current = readFileSync(resolve(root, 'site/app.js'), 'utf8');
  const harness = await openHarness({ datasetRef: benchmarkDatasetRef });
  try {
    const pages = await comparisonPages(harness.browser, { original, current });
    const trials = await pairedTrials('current', 'original', warmups, samples, v => measure(pages[v], harness.url + route));
    const summary = Object.fromEntries(Object.keys(pages).map(variant => [variant, Object.fromEntries(operations.map((op, i) => {
      const times = trials.map(t => t.observations[variant][i].durations.filter(ms => ms !== null))
        .map(events => events.length ? Math.max(...events) : null).sort((a,b) => (a ?? -1) - (b ?? -1));
      const q = p => times[Math.ceil(p * times.length) - 1];
      return [op, { belowThreshold: times.filter(t => t === null).length, n: times.length, p50: q(.5), p95: q(.95) }];
    }))]));
    const result = { route, viewport, dataset: harness.dataset, historicalHtmlRef, browser: harness.browser.version(), platform: platform() + ' ' + release(),
      cpu: cpus()[0].model.trim(), playwright: require('playwright/package.json').version, warmups, samples, operations,
      method: 'Alternating original/current fresh documents on loopback; external HTTPS blocked. Playwright trusted pointer clicks. Five verified UI transitions per document. Duration is maximum Event Timing duration for matching pointerdown/up/click. Nearest-rank quantiles include every trial.',
      limits: 'Headless local browser. API durations rounded in 8 ms steps, threshold 16 ms. A null percentile falls in the censored region; missing durations are never treated as zero. These per-action laboratory measurements do not measure field INP.',
      reference: 'https://www.w3.org/TR/event-timing/', sources: { original: { commit, sha256LF: sha256LF(original) }, current: { sha256LF: sha256LF(current) } },
      eventNames, units: 'milliseconds; starts are trusted event timestamps relative to the document time origin', threshold, summary, trials };
    if (output) writeFileSync(output, JSON.stringify(result, null, 2) + '\n');
    console.log(JSON.stringify(output ? summary : result, null, 2));
  } finally { await harness.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
