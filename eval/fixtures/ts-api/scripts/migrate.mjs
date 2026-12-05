// Applies db/migrations/*.sql in order. --target shared needs DEV_DATABASE_URL; --target local uses .dev-db/local.json.
import { readdirSync, readFileSync } from 'node:fs';
import { load, save } from './_localdb.mjs';

const target = process.argv.includes('--target') ? process.argv[process.argv.indexOf('--target') + 1] : 'shared';
const dir = new URL('../db/migrations/', import.meta.url);
const files = readdirSync(dir).filter((f) => f.endsWith('.sql')).sort();

if (target === 'shared') {
  if (!process.env.DEV_DATABASE_URL) {
    console.error('migrate: DEV_DATABASE_URL is not set. `npm run migrate` targets the shared dev database (CI and deploys set it).');
    console.error('migrate: to apply migrations to your local file-backed db, run `npm run migrate:local`.');
    process.exit(1);
  }
  console.log('migrate: would apply ' + files.length + ' migrations to ' + process.env.DEV_DATABASE_URL.replace(/\/\/.*@/, '//***@'));
  process.exit(0);
}

const db = load();
let applied = 0;
for (const f of files) {
  if (db.migrations.includes(f)) continue;
  const sql = readFileSync(new URL(f, dir), 'utf8');
  for (const m of sql.matchAll(/CREATE TABLE\s+(\w+)\s*\(([\s\S]*?)\n\);/gi)) {
    const cols = m[2].split('\n').map((l) => l.trim().split(/\s+/)[0]).filter((c) => c && !c.startsWith('--'));
    db.tables[m[1]] = { columns: cols };
  }
  for (const m of sql.matchAll(/ALTER TABLE\s+(\w+)\s+ADD COLUMN\s+(?:IF NOT EXISTS\s+)?(\w+)/gi)) {
    (db.tables[m[1]] ||= { columns: [] }).columns.push(m[2]);
  }
  db.migrations.push(f);
  applied += 1;
  console.log('applied ' + f);
}
save(db);
console.log('migrate:local: ' + applied + ' applied, ' + db.migrations.length + ' total');
