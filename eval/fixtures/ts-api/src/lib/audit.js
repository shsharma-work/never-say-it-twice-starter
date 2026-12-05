// Append-only audit trail (in memory here; shipped to the audit store in production).
const trail = [];

/**
 * @param {string} event e.g. "payment.created"
 * @param {Record<string, unknown>} data
 */
export function auditLog(event, data = {}) {
  trail.push({ event, data, at: new Date().toISOString() });
}

export function getAuditTrail() {
  return trail.slice();
}
