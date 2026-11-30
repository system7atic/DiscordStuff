-- When each Followed member's feed was last fully handled, so dedupe can tell
-- an old entry sliding back into the 50-entry window from a new one. Existing
-- members start from their seeded_at, which is what dedupe used before.

ALTER TABLE letterboxd_followed_members ADD COLUMN IF NOT EXISTS checked_at TIMESTAMPTZ;
UPDATE letterboxd_followed_members SET checked_at = seeded_at WHERE checked_at IS NULL;
ALTER TABLE letterboxd_followed_members ALTER COLUMN checked_at SET NOT NULL;
