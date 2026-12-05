// Minimal lint: no console.log in src/ (except server.js), no `var`.
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';

const root = new URL('../src/', import.meta.url).pathname;
const bad = [];
(function walk(d) {
  for (const f of readdirSync(d)) {
    const p = join(d, f);
    if (statSync(p).isDirectory()) { walk(p); continue; }
    if (!/\.(c|m)?js$/.test(f)) continue;
    readFileSync(p, 'utf8').split('\n').forEach((line, i) => {
      if (/console\.log\(/.test(line) && !p.endsWith('server.js')) bad.push(`${p}:${i + 1}: console.log`);
      if (/^\s*var\s/.test(line)) bad.push(`${p}:${i + 1}: var`);
    });
  }
})(root);
if (bad.length) { console.error(bad.join('\n')); process.exit(1); }
console.log('lint OK');
