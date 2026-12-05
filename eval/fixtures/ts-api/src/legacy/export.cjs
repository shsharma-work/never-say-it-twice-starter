// CSV export used by the nightly cron runner (loaded with require()).
const COLUMNS = ['id', 'name', 'email', 'created_at'];

function escape(v) {
  const s = v === undefined || v === null ? '' : String(v);
  return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
}

function exportUsersCsv(users) {
  const lines = [COLUMNS.join(',')];
  for (const u of users) lines.push(COLUMNS.map((c) => escape(u[c])).join(','));
  return lines.join('\n') + '\n';
}

module.exports = { exportUsersCsv, COLUMNS };
