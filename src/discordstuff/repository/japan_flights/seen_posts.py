from collections.abc import Sequence
from datetime import datetime

import asyncpg

from discordstuff.jobs.japan_flights.job import SiteReads
from discordstuff.jobs.japan_flights.models import DealPost, DealSite


class SeenPostRepository:
    """When each Deal site was seeded and last read, and which Japan flight
    deals have already been posted (or recorded silently while seeding)."""

    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def reads(self, site: DealSite) -> SiteReads | None:
        """None until the site has been seeded."""
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT seeded_at, last_read_at FROM japan_flight_sites WHERE site = $1",
                site.value,
            )
        return SiteReads(row["seeded_at"], row["last_read_at"]) if row else None

    async def seed(self, site: DealSite, deals: Sequence[DealPost], read_at: datetime) -> None:
        """Marks the site seeded and records its current deals, together, so a
        failure partway leaves it unseeded to retry."""
        async with self._pool.acquire() as conn, conn.transaction():
            await self._insert_seen(conn, deals)
            await conn.execute(
                "INSERT INTO japan_flight_sites (site, seeded_at, last_read_at) "
                "VALUES ($1, $2, $2) ON CONFLICT (site) DO NOTHING",
                site.value,
                read_at,
            )

    async def mark_read(self, site: DealSite, read_at: datetime) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                "UPDATE japan_flight_sites SET last_read_at = $2 WHERE site = $1",
                site.value,
                read_at,
            )

    async def list_seen(self, site: DealSite) -> set[str]:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT post_id FROM japan_flight_seen_posts WHERE site = $1", site.value
            )
            return {row["post_id"] for row in rows}

    async def record_seen(self, deals: Sequence[DealPost]) -> None:
        async with self._pool.acquire() as conn:
            await self._insert_seen(conn, deals)

    @staticmethod
    async def _insert_seen(conn: asyncpg.Connection, deals: Sequence[DealPost]) -> None:
        await conn.executemany(
            "INSERT INTO japan_flight_seen_posts (site, post_id) VALUES ($1, $2) "
            "ON CONFLICT (site, post_id) DO NOTHING",
            [(deal.site.value, deal.post_id) for deal in deals],
        )
