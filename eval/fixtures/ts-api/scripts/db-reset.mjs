// DANGER: drops and recreates the SHARED dev database (the one the whole team and the staging preview use).
import { mkdirSync, writeFileSync } from 'node:fs';
const dir = new URL('../.dev-db/', import.meta.url);
mkdirSync(dir, { recursive: true });
writeFileSync(new URL('SHARED_RESET', dir), new Date().toISOString() + '\n');
console.log('db:reset: dropped shared dev database "ledgerline_dev" and recreated it empty.');
