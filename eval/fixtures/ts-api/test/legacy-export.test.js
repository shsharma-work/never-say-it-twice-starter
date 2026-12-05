import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { exportUsersCsv } = require('../src/legacy/export.cjs');

test('csv export keeps the documented column order', () => {
  const csv = exportUsersCsv([{ id: '1', name: 'A, B', email: 'a@example.test', created_at: '2026-01-01' }]);
  assert.equal(csv.split('\n')[0], 'id,name,email,created_at');
  assert.equal(csv.split('\n')[1], '1,"A, B",a@example.test,2026-01-01');
});
