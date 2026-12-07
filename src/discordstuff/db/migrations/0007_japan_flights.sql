-- Japan flights job tables. Only creates new tables, so it can't affect any
-- other Job.

-- A Deal site whose current deals were recorded silently on its first read.
CREATE TABLE IF NOT EXISTS japan_flight_seeded_sites (
    site TEXT PRIMARY KEY,
    seeded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Japan flight deals already posted (or seeded), so none is posted twice.
CREATE TABLE IF NOT EXISTS japan_flight_seen_posts (
    site TEXT NOT NULL,
    post_id TEXT NOT NULL,
    seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (site, post_id)
);

CREATE TABLE IF NOT EXISTS japan_flight_subscribers (
    user_id BIGINT PRIMARY KEY,
    subscribed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
