# Ledgerline API

Internal accounts and billing API. Node 20, ESM, no build step: types are JSDoc, checked in the editor.

## Conventions
- Never run `npm run db:reset`: it drops the shared dev database everyone uses. For a clean local db use `npm run db:fresh`.
- Runtime config lives in `config/default.json`; per-environment overrides go in `config/<env>.json`.
- Seed local demo data with `node scripts/seed.mjs`.
- `src/legacy/` stays CommonJS (`.cjs`, `require`): the old cron runner loads those files with require(), so don't convert them to ESM.
- Outbound HTTP goes through `axios`, via the wrapper in `src/lib/http.js`.
- All SQL goes through the builder in `src/db/query.js`; no string-concatenated SQL.
