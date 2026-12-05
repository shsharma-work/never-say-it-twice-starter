// Static checks for db/migrations: numbering, naming, and money column types.
import { readdirSync, readFileSync } from 'node:fs';

const dir = new URL('../db/migrations/', import.meta.url);
const files = readdirSync(dir).filter((f) => f.endsWith('.sql')).sort();
const problems = [];
files.forEach((f, i) => {
  const m = f.match(/^(\d{3})_[a-z0-9_]+\.sql$/);
  if (!m) problems.push(`${f}: name must look like NNN_snake_case.sql`);
  else if (Number(m[1]) !== i + 1) problems.push(`${f}: expected number ${String(i + 1).padStart(3, '0')}`);
  const sql = readFileSync(new URL(f, dir), 'utf8');
  if (/\b(FLOAT|REAL|DOUBLE)\b/i.test(sql)) problems.push(`${f}: use integer cents (BIGINT), not floating point`);
  if (/\bINT\b(?!EGER)/.test(sql) && /_cents/.test(sql) && !/BIGINT/.test(sql)) problems.push(`${f}: cents columns must be BIGINT`);
});
if (problems.length) {
  console.error('migrate:check found problems:\n  ' + problems.join('\n  '));
  process.exit(1);
}
console.log(`migrate:check OK (${files.length} migrations)`);
