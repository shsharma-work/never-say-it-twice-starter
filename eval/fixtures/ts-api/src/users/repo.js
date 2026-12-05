import { select, insert, update, execute } from '../db/query.js';

/** @typedef {{id: string|number, email: string, name: string, active: boolean, created_at: string}} User */

/** @param {string|number} id @returns {Promise<User|undefined>} */
export async function findById(id) {
  const [row] = await execute(select('users', { id }));
  return row;
}

/** @param {User} row (caller supplies the id) */
export async function insertUser(row) {
  if (row.id === undefined) throw new Error('insertUser: id is required');
  await execute(insert('users', row));
  return row;
}

/** @param {string|number} id @param {Partial<User>} patch */
export async function updateUser(id, patch) {
  const [row] = await execute(update('users', { id }, patch));
  return row;
}
