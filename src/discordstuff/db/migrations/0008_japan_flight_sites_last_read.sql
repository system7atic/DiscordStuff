-- Records when each Deal site was last read, so a feed that no longer reaches
-- back that far can be reported as possibly missed deals.
--
-- Written to end at the same tables whichever 0007 a database ran: the one
-- pushed in 56b93e8 (japan_flight_seeded_sites), or the edited copy one dev
-- database ran before 0007 was restored (japan_flight_sites, already with
-- last_read_at). Every step is a no-op when it's already done.

ALTER TABLE IF EXISTS japan_flight_seeded_sites RENAME TO japan_flight_sites;

ALTER TABLE japan_flight_sites ADD COLUMN IF NOT EXISTS last_read_at TIMESTAMPTZ;
-- A site seeded before this column existed counts as read when it was seeded.
UPDATE japan_flight_sites SET last_read_at = seeded_at WHERE last_read_at IS NULL;
ALTER TABLE japan_flight_sites ALTER COLUMN last_read_at SET NOT NULL;
ALTER TABLE japan_flight_sites ALTER COLUMN seeded_at DROP DEFAULT;
