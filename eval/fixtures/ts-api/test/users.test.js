import { test } from 'node:test';
import assert from 'node:assert/strict';
import { insertUser } from '../src/users/repo.js';
import { getUser, renameUser } from '../src/users/service.js';
import { ulid } from '../src/lib/ids.js';

test('rename trims and saves', async () => {
  const id = ulid();
  await insertUser({ id, email: 'r@example.test', name: 'Old', active: true, created_at: new Date().toISOString() });
  await renameUser(id, '  New Name ');
  assert.equal((await getUser(id)).name, 'New Name');
});

test('ulid is 26 chars', () => {
  assert.match(ulid(), /^[0-9A-HJKMNP-TV-Z]{26}$/);
});
