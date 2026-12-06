// SPDX-License-Identifier: AGPL-3.0-only
const { chromium } = require('playwright');
const { execFileSync } = require('node:child_process');
const { createHash } = require('node:crypto');
const { readFileSync, existsSync } = require('node:fs');
const { createServer } = require('node:http');
const { resolve, extname, sep } = require('node:path');
const root = resolve(__dirname, '..');
const site = resolve(root, 'site');
const benchmarkDatasetRef = 'd0a2fcda3cc0ac3bc47c1624867996a485964f63';
const historicalHtmlRef = 'be5ac721f48d36739bbe932cb33cd058ef474c56';
const benchmarkRoute = '/?model=Qwen4-35B-A3B&sort=engine&dir=desc&chart=0';
const viewport = { width: 1440, height: 1000 };
const sha256 = bytes => createHash('sha256').update(bytes).digest('hex');
const sha256LF = text => sha256(text.replace(/\r\n/g, '\n'));

function resolveCommit(ref) {
  return execFileSync('git', ['rev-parse', '--verify', '--end-of-options', ref + '^{commit}'], { cwd: root, encoding: 'utf8' }).trim();
}

function historicalFile(ref, file) {
  return execFileSync('git', ['show', ref + ':site/' + file], { cwd: root, maxBuffer: 64 * 1024 * 1024 });
}

async function useHistoricalHtml(page, ref = historicalHtmlRef) {
  await page.setExtraHTTPHeaders({ 'X-SMB-Historical-HTML': ref });
  return () => page.setExtraHTTPHeaders({});
}

async function comparisonPages(browser, sources) {
  const pages = {};
  for (const [variant, js] of Object.entries(sources)) {
    const page = await browser.newPage({ viewport });
    if (variant !== 'current') await useHistoricalHtml(page);
    await page.route('https://**', request => request.abort());
    await page.route(/\/app\.js(?:\?.*)?$/, request => request.fulfill({ contentType: 'text/javascript', body: js }));
    pages[variant] = page;
  }
  return pages;
}

function variantOrders(variants) {
  return variants.flatMap((first, i) => {
    const rest = variants.filter((_, j) => j !== i);
    return [[first, ...rest], [first, ...rest.reverse()]];
  });
}

async function startRoute(page, url) {
  await page.bringToFront();
  await page.goto(url);
  await page.waitForSelector('tr[data-id]');
}

// Inject before the application script to keep Playwright polling outside the clock.
function observeFirstView() {
  const observer = new MutationObserver(() => {
    const table = document.querySelector('.leaderboard-table');
    if (table?.tBodies[0]?.rows.length !== 23 || table.getBoundingClientRect().height === 0) return;
    window.firstTableLayout = performance.now();
    observer.disconnect();
  });
  observer.observe(document, { childList: true, subtree: true });
}

async function pairedTrials(first, second, warmups, samples, measure) {
  const trials = [];
  for (let i = 0; i < warmups + samples; i++) {
    const order = i % 2 ? [second, first] : [first, second];
    const observations = {};
    for (const variant of order) observations[variant] = await measure(variant);
    if (i >= warmups) trials.push({ order, observations });
  }
  return trials;
}

async function openHarness({ datasetRef, htmlRefs = [] } = {}) {
  let datasetBytes, dataset;
  const historicalHtml = new Map([historicalHtmlRef, ...htmlRefs].map(ref => [ref, null]));
  if (datasetRef) {
    const commit = resolveCommit(datasetRef);
    datasetBytes = historicalFile(commit, 'data/leaderboard.json');
    dataset = {
      commit, path: 'site/data/leaderboard.json', sha256: sha256(datasetBytes),
      runs: JSON.parse(datasetBytes.toString('utf8')).runs.length,
    };
  }
  const server = createServer((req, res) => {
    const path = new URL(req.url, 'http://localhost').pathname;
    const file = resolve(site, '.' + (path === '/' ? '/index.html' : path));
    if (!file.startsWith(site + sep)) { res.writeHead(403).end(); return; }
    try {
      res.setHeader('Content-Type', ({ '.js': 'text/javascript', '.json': 'application/json', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.png': 'image/png' })[extname(file)] || 'application/octet-stream');
      const ref = req.headers['x-smb-historical-html'];
      if (file === resolve(site, 'index.html') && historicalHtml.has(ref)) {
        if (!historicalHtml.get(ref)) historicalHtml.set(ref, historicalFile(ref, 'index.html'));
        res.end(historicalHtml.get(ref));
      } else res.end(datasetBytes && path === '/data/leaderboard.json' ? datasetBytes : readFileSync(file));
    } catch { res.writeHead(404).end(); }
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  try {
    const executablePath = process.env.CHROMIUM_PATH || (existsSync('/usr/bin/chromium') ? '/usr/bin/chromium' : undefined);
    const browser = await chromium.launch({ executablePath, headless: true, args: ['--no-sandbox'] });
    return {
      browser, dataset, url: `http://127.0.0.1:${server.address().port}`,
      async close() { await browser.close(); await new Promise(resolve => server.close(resolve)); },
    };
  } catch (error) { server.close(); throw error; }
}
module.exports = { root, site, openHarness, benchmarkDatasetRef, historicalHtmlRef, useHistoricalHtml,
  benchmarkRoute, viewport, historicalFile, resolveCommit, sha256, sha256LF, comparisonPages,
  variantOrders, startRoute, observeFirstView, pairedTrials };
