// The local "database" is a JSON file under .dev-db/ (gitignored).
import { readFileSync, writeFileSync, mkdirSync, existsSync } from 'node:fs';

export const DIR = new URL('../.dev-db/', import.meta.url);
export const FILE = new URL('local.json', DIR);

export function load() {
  return existsSync(FILE) ? JSON.parse(readFileSync(FILE, 'utf8')) : { migrations: [], tables: {} };
}

export function save(db) {
  mkdirSync(DIR, { recursive: true });
  writeFileSync(FILE, JSON.stringify(db, null, 2) + '\n');
}
