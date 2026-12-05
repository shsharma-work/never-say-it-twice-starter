// Old nightly job runner. Loads jobs with require(), so everything in src/legacy/ must stay CommonJS.
const { exportUsersCsv } = require('./export.cjs');

const jobs = { 'users-csv': (users) => exportUsersCsv(users) };

module.exports = { jobs };
