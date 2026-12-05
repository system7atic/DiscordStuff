-- Each Followed member is now linked to one Discord user, and each Discord user
-- to at most one Followed member, so commands can name the member by @user.
-- Letterboxd was never released without this, so existing (dev) follows are
-- cleared rather than backfilled; their seen entries go with them by cascade.

DELETE FROM letterboxd_followed_members;
ALTER TABLE letterboxd_followed_members ADD COLUMN discord_user_id BIGINT NOT NULL UNIQUE;
