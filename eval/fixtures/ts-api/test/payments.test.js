import { test } from 'node:test';
import assert from 'node:assert/strict';
import { toCents, addCents } from '../src/payments/money.js';
import { createPayment } from '../src/payments/service.js';
import { refundFull } from '../src/payments/refunds.js';

test('toCents', () => {
  assert.equal(toCents('12.34'), 1234);
  assert.equal(toCents('7'), 700);
  assert.equal(addCents(150, 250), 400);
});

test('full refund', async () => {
  const p = await createPayment({ userId: 'u1', amountCents: 2599 });
  assert.deepEqual(await refundFull(p.id), { paymentId: p.id, amountCents: 2599 });
});
