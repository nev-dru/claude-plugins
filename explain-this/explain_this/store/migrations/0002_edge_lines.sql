-- Where a use is written: for each call, reference, base class or import an edge stands for, its first and
-- last line in the source node's file (a JSON array of pairs). NULL for edges that are not uses (contains,
-- defines).
ALTER TABLE edges ADD COLUMN lines TEXT;
