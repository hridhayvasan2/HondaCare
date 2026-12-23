// Hosting helper only. The app itself needs no build: `python3 server.py` serves web/ as-is.
// For the hosted copy we copy web/ to dist/ and stamp it with a build code, so that:
//   - an open tab can tell when a newer copy has been published (dist/version.json, see checkForUpdate in app.js);
//   - the page's stylesheet and script are requested under a new address each time, so no cache can pair a new page with old files.
// If the preview platform's element-picker snippet is present, it is appended to the copied index.html.
import { createHash } from 'node:crypto';
import { cpSync, existsSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

rmSync('dist', { recursive: true, force: true });
cpSync('web', 'dist', { recursive: true });

const files = [];
(function walk(dir) { for (const name of readdirSync(dir).sort()) { const path = join(dir, name); if (statSync(path).isDirectory()) walk(path); else files.push(path); } })('web');
const hash = createHash('sha256');
for (const path of files) { hash.update(path); hash.update(readFileSync(path)); }
const build = hash.digest('hex').slice(0, 8);

let html = readFileSync('dist/index.html', 'utf8');
const swaps = [
  ['<meta name="build" content="local">', `<meta name="build" content="${build}">`],
  ['<link rel="stylesheet" href="styles.css">', `<link rel="stylesheet" href="styles.css?v=${build}">`],
  ['<script type="module" src="js/app.js"></script>', `<script type="module" src="js/app.js?v=${build}"></script>`],
];
for (const [from, to] of swaps) {
  if (!html.includes(from)) throw new Error(`build-static: expected to find ${from} in web/index.html`);
  html = html.replace(from, to);
}
const pickerPath = 'scripts/preview-picker.html';
if (existsSync(pickerPath)) html = html.replace('</body>', `${readFileSync(pickerPath, 'utf8')}\n</body>`);
writeFileSync('dist/index.html', html);
writeFileSync('dist/version.json', `${JSON.stringify({ build })}\n`);
console.log(`dist/ is a copy of web/, stamped build ${build}`);
