// Wipes only YOUR local file-backed db (.dev-db/local.json). Safe.
import { save } from './_localdb.mjs';
save({ migrations: [], tables: {}, rows: {} });
console.log('db:fresh: local db emptied. Next: npm run migrate:local');
