// Thin wrapper for outbound HTTP calls.
import { config } from '../config.js';

/**
 * @param {string} url
 * @param {unknown} body
 */
export async function postJson(url, body) {
  const { default: axios } = await import('axios');
  const res = await axios.post(url, body, { timeout: config.webhooks.timeoutMs });
  return res.data;
}
