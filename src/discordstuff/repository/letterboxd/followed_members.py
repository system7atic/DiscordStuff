from collections.abc import Sequence
from datetime import datetime

import asyncpg

from discordstuff.jobs.letterboxd.models import FollowedMember, SeenEntry

_MEMBER_COLUMNS = (
    "username, discord_user_id, seeded_at, checked_at, flagged_at, consecutive_failures, "
    "failure_alerted"
)


def _to_member(row: asyncpg.Record) -> FollowedMember:
    return FollowedMember(
        username=row["username"],
        discord_user_id=row["discord_user_id"],
        seeded_at=row["seeded_at"],
        checked_at=row["checked_at"],
        flagged_at=row["flagged_at"],
        consecutive_failures=row["consecutive_failures"],
        failure_alerted=row["failure_alerted"],
    )


_UPSERT_SEEN_ENTRY = """
    INSERT INTO letterboxd_seen_entries (username, entry_id, reviewed)
    VALUES ($1, $2, $3)
    ON CONFLICT (username, entry_id) DO UPDATE SET reviewed = EXCLUDED.reviewed
"""


def _seen_rows(username: str, entries: Sequence[SeenEntry]) -> list[tuple[str, int, bool]]:
    return [(username, entry.entry_id, entry.reviewed) for entry in entries]


class FollowedMemberRepository:
    """Followed members, the Discord user each is linked to, their failure
    state, and the Diary entries already seen for each. Usernames are stored
    lowercase."""

    def __init__(self, pool: asyncpg.Pool):
        self._pool = pool

    async def list_all(self) -> list[FollowedMember]:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                f"SELECT {_MEMBER_COLUMNS} FROM letterboxd_followed_members ORDER BY username"
            )
            return [_to_member(row) for row in rows]

    async def get(self, username: str) -> FollowedMember | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                f"SELECT {_MEMBER_COLUMNS} FROM letterboxd_followed_members WHERE username = $1",
                username,
            )
            return _to_member(row) if row else None

    async def get_by_discord_user(self, discord_user_id: int) -> FollowedMember | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                f"SELECT {_MEMBER_COLUMNS} FROM letterboxd_followed_members "
                "WHERE discord_user_id = $1",
                discord_user_id,
            )
            return _to_member(row) if row else None

    async def add_seeded(self, member: FollowedMember, entries: Sequence[SeenEntry]) -> bool:
        """Stores the member and every current Diary entry as seen, in one
        transaction. Returns False, storing nothing, if the username is already
        followed or the Discord user already linked."""
        async with self._pool.acquire() as conn, conn.transaction():
            inserted = await conn.fetchval(
                """
                INSERT INTO letterboxd_followed_members
                    (username, discord_user_id, seeded_at, checked_at)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT DO NOTHING
                RETURNING username
                """,
                member.username,
                member.discord_user_id,
                member.seeded_at,
                member.checked_at,
            )
            if inserted is None:
                return False
            await conn.executemany(_UPSERT_SEEN_ENTRY, _seen_rows(member.username, entries))
            return True

    async def remove(self, discord_user_id: int) -> str | None:
        """Deletes the member linked to the Discord user and, by cascade, their
        seen entries. Returns their username, or None if nobody was linked."""
        async with self._pool.acquire() as conn:
            return await conn.fetchval(
                "DELETE FROM letterboxd_followed_members WHERE discord_user_id = $1 "
                "RETURNING username",
                discord_user_id,
            )

    async def save_health(self, member: FollowedMember) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE letterboxd_followed_members
                SET flagged_at = $2, consecutive_failures = $3, failure_alerted = $4
                WHERE username = $1
                """,
                member.username,
                member.flagged_at,
                member.consecutive_failures,
                member.failure_alerted,
            )

    async def save_checked(self, username: str, checked_at: datetime) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                "UPDATE letterboxd_followed_members SET checked_at = $2 WHERE username = $1",
                username,
                checked_at,
            )

    async def list_seen(self, username: str) -> dict[int, bool]:
        """Entry ID to `reviewed`, for every Diary entry seen for the member."""
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT entry_id, reviewed FROM letterboxd_seen_entries WHERE username = $1",
                username,
            )
            return {row["entry_id"]: row["reviewed"] for row in rows}

    async def record_seen(self, username: str, entries: Sequence[SeenEntry]) -> None:
        if not entries:
            return
        async with self._pool.acquire() as conn:
            await conn.executemany(_UPSERT_SEEN_ENTRY, _seen_rows(username, entries))
