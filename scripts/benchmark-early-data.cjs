// SPDX-License-Identifier: AGPL-3.0-only
// node scripts/benchmark-early-data.cjs [--verify-only] [results.json]
const assert = require('node:assert/strict');
const { readFileSync, writeFileSync } = require('node:fs');
const { createServer } = require('node:http');
const os = require('node:os');
const path = require('node:path');
const { site, openHarness, benchmarkDatasetRef, historicalHtmlRef, useHistoricalHtml, historicalFile, sha256: hash,
  benchmarkRoute, viewport, observeFirstView, pairedTrials } = require('./frontend-harness.cjs');

const args = process.argv.slice(2);
const onlyVerify = args.includes('--verify-only');
const output = args.find(arg => arg !== '--verify-only');
const route = benchmarkRoute.slice(1);
const samples = 31;
const warmups = 4;

const readCurrent = file => readFileSync(path.join(site, file), 'utf8').replace(/\r\n/g, '\n');
const round = time => Number(time.toFixed(3));
const charset = '  <meta charset="UTF-8" />\n';
const preload = '  <link rel="preload" as="fetch" href="data/leaderboard.json" crossorigin="anonymous" />\n';
const previousHtml = historicalFile(historicalHtmlRef, 'index.html').toString('utf8');
const html = {
  late: previousHtml,
  early: readCurrent('index.html'),
  preload: previousHtml.replace(charset, charset + preload),
};
const scripts = { original: historicalFile(historicalHtmlRef, 'app.js').toString('utf8'), matched: readCurrent('app.js') };
const styles = { original: historicalFile(historicalHtmlRef, 'styles.css'), matched: readFileSync(path.join(site, 'styles.css')) };
assert.notEqual(html.preload, previousHtml);
assert.notEqual(html.early, previousHtml);

const originalData = historicalFile(benchmarkDatasetRef, 'data/leaderboard.json');
const updatedData = JSON.parse(originalData);
const marker = 'EARLY-DATA-FRESHNESS-PROBE';
const visibleRun = updatedData.runs.find(run => run.model_family === 'Qwen4-35B-A3B' && run.is_current_best !== false);
visibleRun.engine_display += ' ' + marker;
const payloads = [originalData, Buffer.from(JSON.stringify(updatedData))];
const fixtures = Object.fromEntries(Object.keys(html).map(variant => [variant, { revision: 0, requests: [], fault: null }]));
const profiles = {
  loopback: null,
  emulated: { offline: false, latency: 40, downloadThroughput: 1250000, uploadThroughput: 250000 },
};
const contentTypes = { '.html': 'text/html', '.css': 'text/css', '.js': 'text/javascript', '.svg': 'image/svg+xml', '.png': 'image/png' };
let projectVariant = 'early';
let previousDeployment = false;
const projectScriptRequests = [];
const projectStyleRequests = [];

function serveDataset(request, response, fixture) {
  const etag = '"fixture-' + fixture.revision + '"';
  const validator = request.headers['if-none-match'] || null;
  let status = 200;
  let body = payloads[fixture.revision];
  if (fixture.fault === 'http') {
    status = 503;
    body = 'unavailable';
  } else if (validator === etag) {
    status = 304;
    body = undefined;
  } else if (fixture.fault === 'json') {
    body = 'broken JSON';
  }
  fixture.requests.push({ status, validator, requestCacheControl: request.headers['cache-control'] || null });
  response.writeHead(status, { 'Content-Type': 'application/json', 'Cache-Control': 'public, max-age=600', ETag: etag });
  response.end(body);
}

function requestPaths(page, matches) {
  const paths = [];
  page.on('request', request => {
    const pathname = new URL(request.url()).pathname;
    if (matches(pathname)) paths.push(pathname);
  });
  return paths;
}

const server = createServer((request, response) => {
  const [, prefix, ...segments] = new URL(request.url, 'http://localhost').pathname.split('/');
  const projectPath = prefix === 'sparkmodelbench';
  const variant = projectPath ? projectVariant : prefix;
  if (!Object.hasOwn(html, variant)) return response.writeHead(404).end();
  const relative = segments.join('/') || 'index.html';
  const file = path.resolve(site, relative);
  if (!file.startsWith(site + path.sep)) return response.writeHead(403).end();
  if (relative === 'data/leaderboard.json') return serveDataset(request, response, fixtures[variant]);

  let content;
  if (relative === 'index.html') content = html[variant];
  else if (relative === 'app.js') {
    content = variant === 'preload' || (projectPath && previousDeployment) ? scripts.original : scripts.matched;
    if (projectPath) projectScriptRequests.push(request.url);
  } else if (projectPath && relative === 'styles.css') {
    content = previousDeployment ? styles.original : styles.matched;
    projectStyleRequests.push(request.url);
  }
  else {
    try { content = readFileSync(file); }
    catch { return response.writeHead(404).end(); }
  }
  response.writeHead(200, {
    'Content-Type': contentTypes[path.extname(file)] || 'application/octet-stream',
    'Cache-Control': relative === 'index.html' ? 'no-store' : 'public, max-age=600',
  });
  // Exercise failures that arrive before the application attaches its await.
  if (projectPath && relative === 'app.js') setTimeout(() => response.end(content), 60);
  else response.end(content);
});

async function withPage(browser, profile, visit) {
  const context = await browser.newContext({ viewport });
  try {
    const page = await context.newPage();
    const devtools = await context.newCDPSession(page);
    // CDP URL blocking leaves the HTTP cache enabled for the freshness experiment.
    await devtools.send('Network.enable');
    await devtools.send('Network.setBlockedURLs', { urls: ['https://*'] });
    if (profile) await devtools.send('Network.emulateNetworkConditions', profile);
    await page.addInitScript(observeFirstView);
    return await visit(page);
  } finally {
    await context.close();
  }
}

async function navigate(page, url, variant) {
  const requests = fixtures[variant].requests;
  const start = requests.length;
  await page.goto(url);
  await page.waitForFunction(() => Number.isFinite(window.firstTableLayout));
  assert.equal(await page.locator('th[data-sort="engine"].desc').count(), 1);
  const observation = await page.evaluate(() => {
    const entries = performance.getEntriesByType('resource').filter(entry => entry.name.endsWith('/data/leaderboard.json'));
    return {
      layoutMs: window.firstTableLayout,
      resources: entries.map(entry => ({
        init: entry.initiatorType, startMs: entry.startTime, endMs: entry.responseEnd, transferBytes: entry.transferSize,
      })),
    };
  });
  return {
    layoutMs: round(observation.layoutMs),
    resources: observation.resources.map(entry => ({ ...entry, startMs: round(entry.startMs), endMs: round(entry.endMs) })),
    requests: requests.slice(start),
  };
}

async function checkFreshness(browser, origin) {
  const freshness = {};
  for (const variant of ['late', 'preload', 'early']) {
    const observations = [];
    await withPage(browser, null, async page => {
      for (const [step, revision] of [0, 1, 1].entries()) {
        fixtures[variant].revision = revision;
        const url = origin + '/' + variant + '/' + route + '&probe=' + step;
        const { requests, resources } = await navigate(page, url, variant);
        const markerVisible = (await page.locator('.leaderboard-table').innerText()).includes(marker);
        observations.push({ requests, markerVisible, resources });
      }
    }).finally(() => { fixtures[variant].revision = 0; });
    // Preload is an experimental control. A browser may improve its revalidation behavior.
    if (variant !== 'preload') {
      assert.deepEqual(observations.map(step => step.requests.map(request => request.status)), [[200], [200], [304]]);
      assert.deepEqual(observations.map(step => step.markerVisible), [false, true, true]);
    }
    freshness[variant] = observations;
  }
  return freshness;
}

async function checkDelivery(harness, origin) {
  const result = {};
  for (const mode of ['shipping', 'legacy', 'http', 'json', 'reject']) {
    projectVariant = mode === 'legacy' ? 'late' : 'early';
    const fixture = fixtures[projectVariant];
    fixture.fault = mode;
    const start = fixture.requests.length;
    await withPage(harness.browser, null, async page => {
      const requests = requestPaths(page, path => path.endsWith('/leaderboard.json'));
      const errors = [];
      page.on('pageerror', error => errors.push(error.message));
      await page.addInitScript(() => {
        window.earlyRejections = [];
        window.addEventListener('unhandledrejection', event => window.earlyRejections.push(String(event.reason)));
      });
      if (mode === 'reject') await page.route('**/data/leaderboard.json', route => route.abort('connectionrefused'));
      await page.goto(origin + '/sparkmodelbench/' + route);

      let visibleError = null;
      if (mode === 'shipping' || mode === 'legacy') {
        await page.waitForSelector('tr[data-id]');
        assert.equal(await page.locator('tr[data-id]').count(), 23);
      } else {
        await page.getByText(/Failed to load leaderboard data/).waitFor();
        visibleError = await page.locator('#leaderboardRoot').innerText();
        if (mode === 'http') assert.match(visibleError, /HTTP 503/);
      }
      const serverRequests = fixture.requests.length - start;
      assert.deepEqual(requests, ['/sparkmodelbench/data/leaderboard.json']);
      assert.equal(serverRequests, mode === 'reject' ? 0 : 1);
      assert.deepEqual(errors, []);
      assert.deepEqual(await page.evaluate(() => window.earlyRejections), []);
      result[mode] = { requests: requests.length, path: requests[0], serverRequests, unhandledRejections: 0, visibleError };
    }).finally(() => { fixture.fault = null; });
  }

  const historicalHarness = {};
  for (const [label, revision] of [['public', benchmarkDatasetRef], ['prior', 'd31407b'], ['shipping', null]]) {
    const page = await harness.browser.newPage({ viewport });
    try {
      const requests = requestPaths(page, path => path.endsWith('/data/leaderboard.json'));
      await page.route('https://**', route => route.abort());
      if (revision) {
        await useHistoricalHtml(page);
        const body = historicalFile(revision, 'app.js');
        await page.route('**/app.js', route => route.fulfill({ contentType: 'text/javascript', body }));
      }
      await page.goto(harness.url + '/' + route);
      await page.waitForSelector('tr[data-id]');
      const early = await page.evaluate(() => Boolean(window.sparkModelBenchData));
      assert.equal(requests.length, 1);
      assert.equal(early, !revision);
      historicalHarness[label] = { dataRequests: requests.length, early };
    } finally {
      await page.close();
    }
  }
  const mixedDeployment = await checkMixedDeployment(harness.browser, origin);
  return { ...result, historicalHarness, mixedDeployment };
}

async function checkMixedDeployment(browser, origin) {
  return withPage(browser, null, async page => {
    const devtools = await page.context().newCDPSession(page);
    const parsed = [];
    devtools.on('Debugger.scriptParsed', script => {
      if (script.url.startsWith(origin + '/sparkmodelbench/app.js')) parsed.push(script);
    });
    await devtools.send('Debugger.enable');
    const dataPath = '/sparkmodelbench/data/leaderboard.json';
    const requests = requestPaths(page, path => path === dataPath);
    const result = {};
    for (const phase of ['previous', 'shipping']) {
      previousDeployment = phase === 'previous';
      projectVariant = previousDeployment ? 'late' : 'early';
      const fixture = fixtures[projectVariant];
      fixture.revision = previousDeployment ? 0 : 1;
      const priorData = requests.length;
      const priorTransfers = fixture.requests.length;
      const priorScripts = parsed.length;
      const priorStyles = projectStyleRequests.length;
      await page.goto(origin + '/sparkmodelbench/' + route + '&deployment=' + phase);
      await page.waitForSelector('tr[data-id]');
      const markerVisible = (await page.locator('.leaderboard-table').innerText()).includes(marker);
      assert.equal(markerVisible, !previousDeployment);
      assert.equal(requests.length - priorData, 1);
      assert.equal(fixture.requests.length - priorTransfers, 1);
      assert.equal(parsed.length - priorScripts, 1);
      const { scriptId, url } = parsed.at(-1);
      const { scriptSource } = await devtools.send('Debugger.getScriptSource', { scriptId });
      const parsedHash = hash(scriptSource.replace(/\r\n/g, '\n'));
      assert.equal(parsedHash, hash(previousDeployment ? scripts.original : scripts.matched));
      result[phase] = { script: new URL(url).pathname + new URL(url).search, parsedHash, dataRequests: 1, markerVisible };

      const transfers = projectStyleRequests.slice(priorStyles);
      const style = await page.evaluate(async () => {
        const sheet = [...document.styleSheets].find(sheet => sheet.href && new URL(sheet.href).pathname.endsWith('/styles.css'));
        if (!sheet || sheet.disabled || !sheet.cssRules.length) throw Error('Project stylesheet is inactive');
        const response = await fetch(sheet.href, { cache: 'only-if-cached', mode: 'same-origin' });
        if (!response.ok) throw Error('Active stylesheet is missing from the HTTP cache');
        const bytes = await crypto.subtle.digest('SHA-256', await response.arrayBuffer());
        const url = new URL(sheet.href);
        return { url: url.pathname + url.search, cacheControl: response.headers.get('cache-control'),
          sha256: Array.from(new Uint8Array(bytes), byte => byte.toString(16).padStart(2, '0')).join('') };
      });
      assert.equal(projectStyleRequests.length, priorStyles + transfers.length, 'Reading the cache made a network request');
      assert.equal(style.cacheControl, 'public, max-age=600');
      result[phase].style = { ...style, transfers };
      if (previousDeployment) {
        assert.equal(style.url, '/sparkmodelbench/styles.css');
        const transferred = projectScriptRequests.length;
        const cached = await page.evaluate(async () => {
          const response = await fetch('app.js', { cache: 'only-if-cached', mode: 'same-origin' });
          if (!response.ok) throw Error('Previous script is missing from the HTTP cache');
          return response.text();
        });
        assert.equal(hash(cached.replace(/\r\n/g, '\n')), parsedHash);
        assert.equal(projectScriptRequests.length, transferred);
        result.previous.warmCacheConfirmed = true;
      } else {
        await page.locator('[data-toggle-chart]').first().click();
        const mark = page.locator('.chart-hit').first();
        await mark.evaluate(mark => mark.addEventListener('mousemove', event => { window.upgradeHoverTrusted = event.isTrusted; }, { once: true }));
        await mark.hover();
        const tooltip = await page.locator('#tooltip').evaluate(tip => {
          const { x, y, right, bottom, width, height } = tip.getBoundingClientRect();
          const style = getComputedStyle(tip);
          return { x, y, width, height, viewport: { width: innerWidth, height: innerHeight }, trusted: window.upgradeHoverTrusted === true,
            visible: !tip.hidden && Boolean(tip.textContent) && width > 0 && height > 0 && style.visibility === 'visible' && Number(style.opacity) > 0,
            inBounds: x >= 0 && y >= 0 && right <= innerWidth && bottom <= innerHeight };
        });
        assert.ok(tooltip.trusted && tooltip.visible && tooltip.inBounds, JSON.stringify({ tooltip, style, transfers }));
        result.shipping.tooltip = tooltip;
      }
      assert.equal(style.sha256, hash(previousDeployment ? styles.original : styles.matched));
      assert.deepEqual(transfers, [style.url]);
    }
    assert.notEqual(result.shipping.script, result.previous.script);
    assert.notEqual(result.shipping.style.url, result.previous.style.url);
    return result;
  }).finally(() => {
    previousDeployment = false;
    for (const fixture of Object.values(fixtures)) fixture.revision = 0;
  });
}

function percentile(values, fraction) {
  const sorted = [...values].sort((left, right) => left - right);
  return round(sorted[Math.ceil(fraction * sorted.length) - 1]);
}

async function measureProfile(browser, origin, profile) {
  const trials = await pairedTrials('early', 'late', warmups, samples, variant =>
    withPage(browser, profile, async page => {
      await page.bringToFront();
      const observation = await navigate(page, origin + '/' + variant + '/' + route, variant);
      assert.deepEqual(observation.requests.map(request => request.status), [200]);
      assert.equal(observation.resources.length, 1);
      assert.ok(observation.resources[0].transferBytes >= originalData.length);
      return observation;
    }));

  const summary = {};
  for (const variant of ['late', 'early']) {
    const observations = trials.map(trial => trial.observations[variant]);
    const layouts = observations.map(observation => observation.layoutMs);
    const resources = observations.map(observation => observation.resources[0]);
    summary[variant] = {
      layoutP50: percentile(layouts, .5),
      layoutP95: percentile(layouts, .95),
      fetchStartP50: percentile(resources.map(resource => resource.startMs), .5),
      fetchEndP50: percentile(resources.map(resource => resource.endMs), .5),
      requests: observations.reduce((count, observation) => count + observation.requests.length, 0),
    };
  }
  const saved = trials.map(({ observations }) => observations.late.layoutMs - observations.early.layoutMs);
  return { summary, pairedMedianSavedMs: percentile(saved, .5), earlyFaster: saved.filter(ms => ms > 0).length, trials };
}

async function main() {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const origin = 'http://127.0.0.1:' + server.address().port;
  let harness;
  try {
    harness = await openHarness({ datasetRef: benchmarkDatasetRef });
    const freshness = await checkFreshness(harness.browser, origin);
    const deliveryChecks = await checkDelivery(harness, origin);
    const result = {
      browser: harness.browser.version(),
      platform: os.platform() + ' ' + os.release(),
      cpu: os.cpus()[0].model.trim(),
      dataset: harness.dataset, route, viewport, samples, warmups,
      htmlHashes: Object.fromEntries(Object.entries(html).map(([variant, source]) => [variant, hash(source)])),
      appHashes: { original: hash(scripts.original), matched: hash(scripts.matched) },
      freshness, deliveryChecks, profiles,
      method: 'First 23-row table with nonzero height, by MutationObserver and forced layout, from navigation time origin. A fresh context with normal HTTP cache per timed load. Same JS fallback in both matched variants; only the early HTML starts the data fetch. Foreground headless process reused, external HTTPS blocked by CDP. Paired orders alternate. Server counts actual conditional and unconditional data requests. Emulated profile uses Chrome network throttling on loopback; no hosted traffic.',
      results: {},
    };
    if (onlyVerify) {
      console.log('Passed data freshness, project-path delivery, error handling, warm-cache upgrade and single-request checks.');
    } else {
      for (const [name, config] of Object.entries(profiles)) {
        const measurement = await measureProfile(harness.browser, origin, config);
        result.results[name] = measurement;
        console.log(name, measurement.summary, measurement.pairedMedianSavedMs, measurement.earlyFaster);
      }
    }
    if (output) writeFileSync(output, JSON.stringify(result, null, 2) + '\n');
  } finally {
    if (harness) await harness.close();
    await new Promise(resolve => server.close(resolve));
  }
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
