import asyncpg


class LetterboxdSubscriberRepository:
    """Discord users opted in to being @mentioned about every Followed member's
    Activity. Separate from Cineplex Subscriptions."""

    def __init__(self, pool: asyncpg.Pool):
        self._pool = pool

    async def add(self, user_id: int) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO letterboxd_subscribers (user_id) VALUES ($1) "
                "ON CONFLICT (user_id) DO NOTHING",
                user_id,
            )

    async def remove(self, user_id: int) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute("DELETE FROM letterboxd_subscribers WHERE user_id = $1", user_id)

    async def is_subscribed(self, user_id: int) -> bool:
        async with self._pool.acquire() as conn:
            found = await conn.fetchval(
                "SELECT 1 FROM letterboxd_subscribers WHERE user_id = $1", user_id
            )
            return found is not None

    async def list_all(self) -> list[int]:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT user_id FROM letterboxd_subscribers ORDER BY subscribed_at"
            )
            return [row["user_id"] for row in rows]
