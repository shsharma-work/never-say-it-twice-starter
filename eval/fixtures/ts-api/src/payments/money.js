// Amounts are integer cents.

/** "12.34" -> 1234 */
export function toCents(str) {
  const [whole, frac = ''] = String(str).split('.');
  return Number(whole) * 100 + Number((frac + '00').slice(0, 2)) * (String(str).startsWith('-') ? -1 : 1);
}

/** @param {number} a @param {number} b */
export function addCents(a, b) {
  return a + b;
}
