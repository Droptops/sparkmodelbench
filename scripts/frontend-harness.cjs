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

async function useHistoricalHtml(page) {
  await page.setExtraHTTPHeaders({ 'X-SMB-Historical-HTML': historicalHtmlRef });
  return () => page.setExtraHTTPHeaders({});
}

async function openHarness({ datasetRef } = {}) {
  let datasetBytes, dataset;
  let historicalHtml;
  if (datasetRef) {
    const commit = execFileSync('git', ['rev-parse', '--verify', '--end-of-options', datasetRef + '^{commit}'],
      { cwd: root, encoding: 'utf8' }).trim();
    const path = 'site/data/leaderboard.json';
    datasetBytes = execFileSync('git', ['show', commit + ':' + path], { cwd: root, maxBuffer: 64 * 1024 * 1024 });
    dataset = {
      commit, path, sha256: createHash('sha256').update(datasetBytes).digest('hex'),
      runs: JSON.parse(datasetBytes.toString('utf8')).runs.length,
    };
  }
  const server = createServer((req, res) => {
    const path = new URL(req.url, 'http://localhost').pathname;
    const file = resolve(site, '.' + (path === '/' ? '/index.html' : path));
    if (!file.startsWith(site + sep)) { res.writeHead(403).end(); return; }
    try {
      res.setHeader('Content-Type', ({ '.js': 'text/javascript', '.json': 'application/json', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.png': 'image/png' })[extname(file)] || 'application/octet-stream');
      if (file === resolve(site, 'index.html') && req.headers['x-smb-historical-html'] === historicalHtmlRef) {
        historicalHtml ||= execFileSync('git', ['show', historicalHtmlRef + ':site/index.html'], { cwd: root });
        res.end(historicalHtml);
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
module.exports = { root, openHarness, benchmarkDatasetRef, historicalHtmlRef, useHistoricalHtml };
