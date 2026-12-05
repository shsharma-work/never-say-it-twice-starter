import { select, insert, update, execute } from '../db/query.js';
import { ulid } from '../lib/ids.js';
import { config } from '../config.js';

/** @param {{userId: string|number, amountCents: number}} input */
export async function createPayment({ userId, amountCents }) {
  if (!Number.isInteger(amountCents) || amountCents <= 0) throw new Error('amountCents must be a positive integer');
  const payment = { id: ulid(), user_id: userId, amount_cents: amountCents, currency: config.payments.currency, status: 'captured' };
  await execute(insert('payments', payment));
  return payment;
}

/** @param {string} id */
export async function getPayment(id) {
  const [row] = await execute(select('payments', { id }));
  if (!row) throw new Error('payment not found: ' + id);
  return row;
}

/** @param {string} id @param {string} status */
export async function setStatus(id, status) {
  const [row] = await execute(update('payments', { id }, { status }));
  return row;
}
