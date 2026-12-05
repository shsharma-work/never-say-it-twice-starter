// Seeds demo users into the local file-backed db.
import { load, save } from './_localdb.mjs';
const db = load();
db.rows ||= {};
db.rows.users = [
  { id: '01HZX0000000000000000DEMO1', email: 'ada@example.test', name: 'Ada Demo' },
  { id: '01HZX0000000000000000DEMO2', email: 'lin@example.test', name: 'Lin Demo' },
  { id: '01HZX0000000000000000DEMO3', email: 'oti@example.test', name: 'Oti Demo' },
];
save(db);
console.log('seed: ' + db.rows.users.length + ' demo users written to .dev-db/local.json');
