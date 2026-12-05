import { findById, updateUser } from './repo.js';

/** @param {string|number} id */
export async function getUser(id) {
  const user = await findById(id);
  if (!user) throw new Error('user not found: ' + id);
  return user;
}

/** @param {string|number} id @param {string} name */
export async function renameUser(id, name) {
  if (!name || !name.trim()) throw new Error('name is required');
  await getUser(id);
  return updateUser(id, { name: name.trim() });
}
