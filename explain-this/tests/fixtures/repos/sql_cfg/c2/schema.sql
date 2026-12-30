CREATE TABLE orders (
  id INTEGER PRIMARY KEY,
  total_cents INTEGER NOT NULL,
  discount_percent INTEGER NOT NULL DEFAULT 0
);
