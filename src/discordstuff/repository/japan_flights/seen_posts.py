from collections.abc import Sequence

import asyncpg

from discordstuff.jobs.japan_flights.models import DealPost, DealSite


class SeenPostRepository:
    """Which Deal sites have been seeded, and which Japan flight deals have
    already been posted (or recorded silently while seeding)."""

    def __init__(self, pool: asyncpg.Pool):
        self._pool = pool

    async def is_seeded(self, site: DealSite) -> bool:
        async with self._pool.acquire() as conn:
            return bool(
                await conn.fetchval(
                    "SELECT EXISTS (SELECT 1 FROM japan_flight_seeded_sites WHERE site = $1)",
                    site.value,
                )
            )

    async def seed(self, site: DealSite, posts: Sequence[DealPost]) -> None:
        """Marks the site seeded and records its current deals, together, so a
        failure partway leaves it unseeded to retry."""
        async with self._pool.acquire() as conn, conn.transaction():
            await self._insert_seen(conn, posts)
            await conn.execute(
                "INSERT INTO japan_flight_seeded_sites (site) VALUES ($1) "
                "ON CONFLICT (site) DO NOTHING",
                site.value,
            )

    async def list_seen(self, site: DealSite) -> set[str]:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT post_id FROM japan_flight_seen_posts WHERE site = $1", site.value
            )
            return {row["post_id"] for row in rows}

    async def record_seen(self, posts: Sequence[DealPost]) -> None:
        async with self._pool.acquire() as conn:
            await self._insert_seen(conn, posts)

    @staticmethod
    async def _insert_seen(conn: asyncpg.Connection, posts: Sequence[DealPost]) -> None:
        await conn.executemany(
            "INSERT INTO japan_flight_seen_posts (site, post_id) VALUES ($1, $2) "
            "ON CONFLICT (site, post_id) DO NOTHING",
            [(post.site.value, post.post_id) for post in posts],
        )
