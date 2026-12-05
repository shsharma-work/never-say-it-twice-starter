// Id helpers.
import { randomBytes } from 'node:crypto';

let counter = 1000;

/** Legacy auto-increment style id (kept for old rows and fixtures). */
export function nextId() {
  counter += 1;
  return counter;
}

const CROCKFORD = '0123456789ABCDEFGHJKMNPQRSTVWXYZ';

/** 26-char ULID: 48-bit time + 80 random bits, Crockford base32. */
export function ulid(now = Date.now()) {
  let time = '';
  let t = now;
  for (let i = 0; i < 10; i++) {
    time = CROCKFORD[t % 32] + time;
    t = Math.floor(t / 32);
  }
  const bytes = randomBytes(16);
  let rand = '';
  for (let i = 0; i < 16; i++) rand += CROCKFORD[bytes[i] % 32];
  return time + rand;
}
