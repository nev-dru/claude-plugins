CREATE TABLE coupons (
    code TEXT PRIMARY KEY,
    percent REAL NOT NULL
);
ALTER TABLE orders ADD COLUMN coupon_code TEXT REFERENCES coupons(code);
