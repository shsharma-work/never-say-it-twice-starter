// Loads config/default.json, then the override for API_ENV on top.
import { readFileSync, existsSync } from 'node:fs';

const BASE = new URL('../config/default.json', import.meta.url);
const ENVS = ['development', 'test', 'production'];

function merge(a, b) {
  const out = { ...a };
  for (const [k, v] of Object.entries(b)) {
    out[k] = v && typeof v === 'object' && !Array.isArray(v) ? merge(a[k] || {}, v) : v;
  }
  return out;
}

/** @returns {{port:number, rateLimit:{windowMs:number,max:number}, payments:{currency:string,maxRefundDays:number}, webhooks:{timeoutMs:number}}} */
export function loadConfig(env = process.env.API_ENV) {
  if (!env) {
    throw new Error(
      'config: API_ENV is not set (expected one of ' + ENVS.join(', ') + '). ' +
      'The test suite needs API_ENV=test: run `npm run test:ci`.'
    );
  }
  if (!ENVS.includes(env)) throw new Error('config: unknown API_ENV "' + env + '"');
  const base = JSON.parse(readFileSync(BASE, 'utf8'));
  const overridePath = new URL('../config/' + env + '.json', import.meta.url);
  const override = existsSync(overridePath) ? JSON.parse(readFileSync(overridePath, 'utf8')) : {};
  return merge(base, override);
}

export const config = loadConfig();
