// Tiny query builder + in-memory executor. Every query is parameterised.
const tables = new Map();

function table(name) {
  if (!tables.has(name)) tables.set(name, []);
  return tables.get(name);
}

/** @param {string} name @param {Record<string, unknown>} where */
export function select(name, where = {}) {
  const keys = Object.keys(where);
  const clause = keys.length ? ' WHERE ' + keys.map((k, i) => `${k} = $${i + 1}`).join(' AND ') : '';
  return { op: 'select', table: name, where, text: `SELECT * FROM ${name}${clause}`, values: keys.map((k) => where[k]) };
}

/** @param {string} name @param {Record<string, unknown>} row */
export function insert(name, row) {
  const keys = Object.keys(row);
  return {
    op: 'insert', table: name, row,
    text: `INSERT INTO ${name} (${keys.join(', ')}) VALUES (${keys.map((_, i) => '$' + (i + 1)).join(', ')})`,
    values: keys.map((k) => row[k]),
  };
}

/** @param {string} name @param {Record<string, unknown>} where @param {Record<string, unknown>} patch */
export function update(name, where, patch) {
  return { op: 'update', table: name, where, patch, text: `UPDATE ${name} SET ...`, values: [] };
}

export async function execute(q) {
  const rows = table(q.table);
  const match = (r) => Object.entries(q.where || {}).every(([k, v]) => r[k] === v);
  if (q.op === 'select') return rows.filter(match);
  if (q.op === 'insert') { rows.push({ ...q.row }); return [q.row]; }
  if (q.op === 'update') { const hit = rows.filter(match); hit.forEach((r) => Object.assign(r, q.patch)); return hit; }
  throw new Error('unknown op ' + q.op);
}

export function _reset() { tables.clear(); }
