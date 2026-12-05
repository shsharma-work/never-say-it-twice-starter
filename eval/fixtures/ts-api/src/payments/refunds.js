import { getPayment, setStatus } from './service.js';

/** Refund the whole payment. @param {string} paymentId */
export async function refundFull(paymentId) {
  const p = await getPayment(paymentId);
  if (p.status !== 'captured') throw new Error('only captured payments can be refunded');
  await setStatus(paymentId, 'refunded');
  return { paymentId, amountCents: p.amount_cents };
}
