-- Letterboxd job tables. Only creates new tables, so it can't affect Cineplex.

CREATE TABLE IF NOT EXISTS letterboxd_followed_members (
    username TEXT PRIMARY KEY,
    seeded_at TIMESTAMPTZ NOT NULL,
    flagged_at TIMESTAMPTZ,
    consecutive_failures INT NOT NULL DEFAULT 0,
    failure_alerted BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS letterboxd_seen_entries (
    username TEXT NOT NULL REFERENCES letterboxd_followed_members ON DELETE CASCADE,
    entry_id BIGINT NOT NULL,
    reviewed BOOLEAN NOT NULL,
    seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (username, entry_id)
);

CREATE TABLE IF NOT EXISTS letterboxd_subscribers (
    user_id BIGINT PRIMARY KEY,
    subscribed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
