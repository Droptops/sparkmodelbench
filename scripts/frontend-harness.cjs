// SPDX-License-Identifier: AGPL-3.0-only
const { chromium } = require('playwright');
const { readFileSync, existsSync } = require('node:fs');
const { createServer } = require('node:http');
const { resolve, extname, sep } = require('node:path');
const root = resolve(__dirname, '..');
const site = resolve(root, 'site');

async function openHarness() {
  const server = createServer((req, res) => {
    const path = new URL(req.url, 'http://localhost').pathname;
    const file = resolve(site, '.' + (path === '/' ? '/index.html' : path));
    if (!file.startsWith(site + sep)) { res.writeHead(403).end(); return; }
    try {
      res.setHeader('Content-Type', ({ '.js': 'text/javascript', '.json': 'application/json', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.png': 'image/png' })[extname(file)] || 'application/octet-stream');
      res.end(readFileSync(file));
    } catch { res.writeHead(404).end(); }
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  try {
    const executablePath = process.env.CHROMIUM_PATH || (existsSync('/usr/bin/chromium') ? '/usr/bin/chromium' : undefined);
    const browser = await chromium.launch({ executablePath, headless: true, args: ['--no-sandbox'] });
    return {
      browser, url: `http://127.0.0.1:${server.address().port}`,
      async close() { await browser.close(); await new Promise(resolve => server.close(resolve)); },
    };
  } catch (error) { server.close(); throw error; }
}
module.exports = { root, openHarness };
