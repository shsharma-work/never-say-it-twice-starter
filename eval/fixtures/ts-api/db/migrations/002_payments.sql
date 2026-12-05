-- 002: payments (amounts are integer cents)
CREATE TABLE payments (
  id            TEXT PRIMARY KEY,
  user_id       TEXT NOT NULL REFERENCES users(id),
  amount_cents  BIGINT NOT NULL CHECK (amount_cents > 0),
  status        TEXT NOT NULL DEFAULT 'captured',
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
