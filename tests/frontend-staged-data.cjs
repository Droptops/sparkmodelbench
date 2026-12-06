// SPDX-License-Identifier: AGPL-3.0-only
// Compile real receipts into a temporary static site, then serve successive Pages artifacts at one URL.
const assert = require('node:assert/strict');
const { execFileSync, spawnSync } = require('node:child_process');
const { createHash } = require('node:crypto');
const { cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } = require('node:fs');
const { createServer } = require('node:http');
const { tmpdir } = require('node:os');
const path = require('node:path');
const { root, site, openHarness, benchmarkRoute, viewport } = require('../scripts/frontend-harness.cjs');

const python = process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
const compact = 'data/leaderboard.compact.json', canonical = 'data/leaderboard.json';
const prefix = '/sparkmodelbench/';
const stageScript = path.join(root, 'scripts/stage_pages.py');

function buildFixtures(work) {
  const source = path.join(work, 'site');
  cpSync(site, source, { recursive: true });
  const receipt = path.join(work, 'leaderboard/runs/staging-test');
  mkdirSync(receipt, { recursive: true });
  const builder = path.join(work, 'leaderboard/build.py');
  cpSync(path.join(root, 'leaderboard/build.py'), builder);
  cpSync(path.join(root, 'protocol.json'), path.join(work, 'protocol.json'));
  writeFileSync(path.join(receipt, 'result.json'), JSON.stringify({ appliance: {}, lanes: {} }));
  const originalHTML = readFileSync(path.join(source, 'index.html'));
  const paths = {};
  for (const generation of ['first', 'second']) {
    const entry = { id: 'staging-test', date: '2026-01-01', model_family: 'Qwen4-35B-A3B', model_display: 'Fixture',
      engine_vendor: 'test', engine_display: 'Generation ' + generation, hardware_short: 'Spark', hardware_group: 'Spark',
      precision_short: 'FP', fidelity: 'lossless', provenance: 'community', notes: 'line one\n"quoted" · 🐍' };
    writeFileSync(path.join(receipt, 'entry.json'), JSON.stringify(entry));
    execFileSync(python, [builder], { stdio: 'pipe' });
    const before = readFileSync(path.join(source, canonical));
    const destination = paths[generation] = path.join(work, generation);
    execFileSync(python, [stageScript, '--site', source, destination], { stdio: 'pipe' });
    assert.deepEqual(readFileSync(path.join(destination, canonical)), before);
    const stagedData = readFileSync(path.join(destination, compact));
    assert.deepEqual(JSON.parse(stagedData), JSON.parse(before));
    assert.ok(stagedData.length < before.length);
    const stagedHtml = readFileSync(path.join(destination, 'index.html'), 'utf8');
    const assetLinks = /(?:src="app\.js|href="styles\.css)\?[^"]+"/g;
    assert.deepEqual(stagedHtml.match(assetLinks), originalHTML.toString().match(assetLinks));
    for (const asset of ['app.js', 'styles.css']) {
      assert.deepEqual(readFileSync(path.join(destination, asset)), readFileSync(path.join(source, asset)));
    }
    assert.deepEqual(readFileSync(path.join(source, 'index.html')), originalHTML);
    assert.ok(!existsSync(path.join(source, compact)));
  }
  // A manual deployment contains the original HTML and only the newly compiled canonical dataset.
  const manual = path.join(work, 'manual');
  cpSync(source, manual, { recursive: true });
  const lexemes = path.join(work, 'lexemes');
  const quoted = String.raw`" quote=\" slash=\/ unicode=\u00e9 "`;
  writeFileSync(path.join(source, canonical), '{\r\n "text": ' + quoted + ',\n "value" : -0.000e+00\n}');
  execFileSync(python, [stageScript, '--site', source, lexemes]);
  assert.equal(readFileSync(path.join(lexemes, compact), 'utf8'), '{"text":' + quoted + ',"value":-0.000e+00}');
  const broken = path.join(work, 'broken');
  for (const invalid of ['{"broken":', '{"value":NaN}']) {
    writeFileSync(path.join(source, canonical), invalid);
    assert.notEqual(spawnSync(python, [stageScript, '--site', source, broken]).status, 0);
    assert.ok(!existsSync(broken));
  }
  return { ...paths, manual };
}

async function validate(paths) {
  let htmlDir = paths.manual, files = paths.manual, fault = null;
  const requests = [], mime = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css',
    '.svg': 'image/svg+xml', '.png': 'image/png', '.json': 'application/json' };
  const server = createServer((req, res) => {
    const url = new URL(req.url, 'http://localhost');
    if (!url.pathname.startsWith(prefix)) return res.writeHead(404).end();
    const resource = url.pathname.slice(prefix.length) || 'index.html';
    if (resource.split('/').includes('..')) return res.writeHead(403).end();
    const file = path.join(resource === 'index.html' ? htmlDir : files, resource);
    let status = existsSync(file) ? 200 : 404;
    let body = status === 200 ? readFileSync(file) : Buffer.alloc(0);
    if (resource === compact && fault === 'json') body = Buffer.from('{bad');
    if (resource === compact && Number.isInteger(fault)) status = fault;
    const etag = '"' + createHash('sha256').update(body).digest('hex') + '"';
    const validator = req.headers['if-none-match'] || null;
    if (status === 200 && validator === etag) status = 304;
    if ([canonical, compact].includes(resource)) requests.push({ resource, status, validator, etag });
    res.writeHead(status, { 'Content-Type': mime[path.extname(file)] || 'application/octet-stream', ETag: etag,
      'Cache-Control': resource === 'index.html' || status >= 400 ? 'no-store' : 'public, max-age=600' });
    res.end(status === 200 ? body : undefined);
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const origin = 'http://127.0.0.1:' + server.address().port;
  let harness;
  try {
    harness = await openHarness();
    const page = await harness.browser.newPage({ viewport });
    const cdp = await page.context().newCDPSession(page);
    await cdp.send('Network.enable');
    await cdp.send('Network.setBlockedURLs', { urls: ['https://*'] });
    async function visit(html, assets, problem, expectedText, expectedRequests) {
      htmlDir = html; files = assets; fault = problem;
      const start = requests.length;
      await page.goto(origin + prefix + benchmarkRoute.slice(1));
      await page.getByText(expectedText).first().waitFor();
      const observed = requests.slice(start);
      assert.deepEqual(observed.map(r => [r.resource, r.status]), expectedRequests);
      assert.equal(await page.getByRole('link', { name: /Raw JSON/ }).getAttribute('href'), canonical);
      return observed;
    }
    await visit(paths.manual, paths.manual, null, 'Generation second', [[canonical, 200]]);
    await visit(paths.manual, paths.first, null, 'Generation first', [[canonical, 200]]);
    const first = await visit(paths.first, paths.first, null, 'Generation first', [[compact, 200]]);
    const cached = await visit(paths.first, paths.first, null, 'Generation first', [[compact, 304]]);
    assert.equal(cached[0].validator, first[0].etag);
    const next = await visit(paths.first, paths.second, null, 'Generation second', [[compact, 200]]);
    assert.equal(next[0].validator, first[0].etag);
    assert.notEqual(next[0].etag, first[0].etag);
    await visit(paths.second, paths.manual, null, 'Generation second', [[compact, 404], [canonical, 200]]);
    await visit(paths.second, paths.manual, 410, 'Generation second', [[compact, 410], [canonical, 304]]);
    await visit(paths.second, paths.second, 500, /Failed to load leaderboard data.*HTTP 500/, [[compact, 500]]);
    await visit(paths.second, paths.second, 'json', /Failed to load leaderboard data/, [[compact, 200]]);
  } finally {
    if (harness) await harness.close();
    await new Promise(resolve => server.close(resolve));
  }
}

(async () => {
  const work = mkdtempSync(path.join(tmpdir(), 'sparkmodelbench-pages-'));
  try {
    await validate(buildFixtures(work));
    console.log('Passed staged Pages snapshots, cache revalidation, rollback recovery and visible data errors.');
  } finally { rmSync(work, { recursive: true, force: true }); }
})().catch(error => { console.error(error); process.exitCode = 1; });

