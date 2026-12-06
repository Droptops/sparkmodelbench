// SPDX-License-Identifier: AGPL-3.0-only
// node scripts/benchmark-data-delivery.cjs [results.json]
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } = require('node:fs');
const { createServer } = require('node:http');
const os = require('node:os');
const path = require('node:path');
const zlib = require('node:zlib');
const { root, historicalFile, openHarness, sha256, benchmarkRoute, viewport, pairedTrials } = require('./frontend-harness.cjs');

const ref = '2a671993fd1fdbd546cde5a65917bf7e2e0dda25';
const oldRef = 'd0a2fcda3cc0ac3bc47c1624867996a485964f63';
const project = '/sparkmodelbench';
const canonical = 'data/leaderboard.json';
const compact = 'data/leaderboard.compact.json';
const profile = { offline: false, latency: 40, downloadThroughput: 1_250_000, uploadThroughput: 250_000 };
const encoders = {
  identity: data => data,
  gzip: data => zlib.gzipSync(data, { level: 6 }),
  br: data => zlib.brotliCompressSync(data, { params: { [zlib.constants.BROTLI_PARAM_QUALITY]: 5 } }),
};
const media = { '.html': 'text/html', '.css': 'text/css', '.js': 'text/javascript',
  '.json': 'application/json', '.svg': 'image/svg+xml', '.png': 'image/png' };
const stageScript = path.join(root, 'scripts/stage_pages.py');
const python = process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
const warmups = 3, samples = 31;
const rounded = x => Number(x.toFixed(3));

function prepare(work, revision) {
  const source = path.join(work, revision), staged = source + '-pages';
  mkdirSync(path.join(source, 'data'), { recursive: true });
  for (const file of ['index.html', canonical]) writeFileSync(path.join(source, file), historicalFile(revision, file));
  // Older cohorts have the same JSON format, but predate the early data fetch.
  if (revision !== ref) writeFileSync(path.join(source, 'index.html'), historicalFile(ref, 'index.html'));
  execFileSync(python, [stageScript, '--site', source, staged]);
  const raw = readFileSync(path.join(source, canonical)), min = readFileSync(path.join(staged, compact));
  assert.deepEqual(readFileSync(path.join(staged, canonical)), raw);
  assert.deepEqual(JSON.parse(raw), JSON.parse(min));
  const wire = {}, sizes = {};
  for (const [variant, data] of Object.entries({ canonical: raw, pages: min })) {
    wire[variant] = Object.fromEntries(Object.entries(encoders).map(([codec, encode]) => [codec, encode(data)]));
    sizes[variant] = Object.fromEntries(Object.entries(wire[variant]).map(([codec, bytes]) => [codec, bytes.length]));
  }
  return { wire, sizes, sourceHash: sha256(raw), compactHash: sha256(min),
    headers: { canonical: readFileSync(path.join(source, 'index.html')), pages: readFileSync(path.join(staged, 'index.html')) } };
}

function firstTable() {
  const probe = new MutationObserver(() => {
    const table = document.querySelector('.leaderboard-table');
    if (table?.tBodies[0]?.rows.length === 24 && table.getBoundingClientRect().height > 0) {
      window.firstTableLayout = performance.now();
      probe.disconnect();
    }
  });
  probe.observe(document, { subtree: true, childList: true });
}

async function load(browser, url, dataPath) {
  const context = await browser.newContext({ viewport });
  try {
    const page = await context.newPage();
    const cdp = await context.newCDPSession(page);
    await cdp.send('Network.enable');
    await cdp.send('Network.setBlockedURLs', { urls: ['https://*'] });
    await cdp.send('Network.emulateNetworkConditions', profile);
    await page.addInitScript(firstTable);
    await page.goto(url);
    await page.waitForFunction(() => Number.isFinite(window.firstTableLayout));
    return await page.evaluate(resource => {
      const data = performance.getEntriesByType('resource').filter(entry => entry.name.includes('/data/leaderboard'));
      if (data.length !== 1 || new URL(data[0].name).pathname !== resource) throw Error('Unexpected dataset request');
      return { layout: window.firstTableLayout, start: data[0].startTime, end: data[0].responseEnd,
        encoded: data[0].encodedBodySize, decoded: data[0].decodedBodySize };
    }, dataPath);
  } finally { await context.close(); }
}

function summarize(trials, variant) {
  const percentile = (values, p) => rounded([...values].sort((a,b) => a-b)[Math.ceil(values.length*p)-1]);
  const layouts = trials.map(t => t.observations[variant].layout);
  const saved = trials.map(t => t.observations.canonical.layout - t.observations[variant].layout);
  return { p50: percentile(layouts,.5), p95: percentile(layouts,.95), pairedMedianSaved: percentile(saved,.5),
    strictlyFaster: saved.filter(ms => ms > 0).length };
}

async function main() {
  const work = mkdtempSync(path.join(os.tmpdir(), 'sparkmodelbench-transfer-'));
  let server, harness;
  try {
    const data = prepare(work, ref), old = prepare(work, oldRef);
    const common = new Map(), pages = Object.fromEntries(Object.entries(data.headers).map(([k,html]) => [k, encoders.gzip(html)]));
    let variant = 'canonical', codec = 'gzip', dataRequests = 0;
    server = createServer((req,res) => {
      const pathname = new URL(req.url,'http://localhost').pathname;
      if (!pathname.startsWith(project+'/')) return res.writeHead(404).end();
      const file = pathname.slice(project.length + 1) || 'index.html';
      let body, encoding = 'gzip';
      if (file === 'index.html') body = pages[variant];
      else if (file === canonical || file === compact) {
        body = data.wire[file === compact ? 'pages' : 'canonical'][codec];
        encoding = codec;
        dataRequests++;
      } else {
        if (!/^(?:app\.js|styles\.css|assets\/[\w./-]+)$/.test(file) || file.includes('..')) return res.writeHead(404).end();
        encoding = file.endsWith('.js') || file.endsWith('.css') ? 'gzip' : 'identity';
        if (!common.has(file)) common.set(file, encoders[encoding](historicalFile(ref, file)));
        body = common.get(file);
      }
      const headers = { 'Content-Type': media[path.extname(file)], 'Content-Length': body.length,
        'Cache-Control': file === 'index.html' ? 'no-store' : 'public, max-age=600' };
      if (encoding !== 'identity') headers['Content-Encoding'] = encoding;
      res.writeHead(200,headers).end(body);
    });
    await new Promise(resolve => server.listen(0,'127.0.0.1',resolve));
    harness = await openHarness();
    const url = 'http://127.0.0.1:'+server.address().port+project+benchmarkRoute;
    const result = { ref, oldRef, route: benchmarkRoute, browser: harness.browser.version(), platform: os.platform()+' '+os.release(),
      cpu: os.cpus()[0].model.trim(), profile, viewport, warmups, samples, sizes: { [ref]: data.sizes, [oldRef]: old.sizes },
      hashes: { canonical: data.sourceHash, compact: data.compactHash, oldCanonical: old.sourceHash, oldCompact: old.compactHash,
        originalHtml: sha256(data.headers.canonical), stagedHtml: sha256(data.headers.pages), appJs: sha256(historicalFile(ref,'app.js')),
        styles: sha256(historicalFile(ref,'styles.css')), stagerLF: sha256(readFileSync(stageScript,'utf8').replace(/\r\n/g,'\n')) },
      method: 'Fresh HTTP cache and document per observation in one warm Chromium process. Data and main assets are served on loopback with CDP network emulation and external HTTPS blocked. Only gzip-compressed HTML and the requested dataset representation vary within each pair. Endpoint is first nonzero layout of all 24 Qwen rows. Data sizes use identity, gzip level 6, or Brotli quality 5. HTML, JS and CSS use gzip level 6. Times are milliseconds from the navigation time origin, excluding physical presentation.',
      results: {} };
    for (codec of ['gzip','identity','br']) {
      const trials = await pairedTrials('canonical','pages',warmups,samples, async selected => {
        variant = selected;
        const prior = dataRequests;
        const observation = await load(harness.browser,url,project+'/'+(variant === 'pages' ? compact : canonical));
        assert.equal(dataRequests - prior,1);
        assert.equal(observation.encoded,data.sizes[variant][codec]);
        assert.equal(observation.decoded,data.sizes[variant].identity);
        return Object.fromEntries(Object.entries(observation).map(([key,value]) => [key,rounded(value)]));
      });
      const summary = { canonical: summarize(trials,'canonical'), pages: summarize(trials,'pages') };
      console.log(codec,JSON.stringify(summary));
      result.results[codec] = { summary,trials };
    }
    if (process.argv[2]) writeFileSync(process.argv[2],JSON.stringify(result,null,2)+'\n');
  } finally {
    if (harness) await harness.close();
    if (server?.listening) await new Promise(resolve=>server.close(resolve));
    rmSync(work,{ recursive:true, force:true });
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });

