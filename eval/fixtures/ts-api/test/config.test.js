import { test } from 'node:test';
import assert from 'node:assert/strict';
import { config, loadConfig } from '../src/config.js';

test('test env overrides the rate limit', () => {
  assert.equal(config.rateLimit.max, 100000);
  assert.equal(config.rateLimit.windowMs, 60000);
});

test('unknown env is rejected', () => {
  assert.throws(() => loadConfig('staging'), /unknown API_ENV/);
});
