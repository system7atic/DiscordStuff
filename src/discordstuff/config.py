import os
from dataclasses import dataclass

DEFAULT_LETTERBOXD_INTERVAL_SECONDS = 1800
# RFD's feed holds about 8 hours of new posts, so this leaves a wide margin.
DEFAULT_JAPAN_FLIGHTS_INTERVAL_SECONDS = 1800


@dataclass(frozen=True)
class Config:
    discord_bot_token: str
    discord_channel_id: int
    discord_guild_id: int
    database_url: str
    enabled_jobs: frozenset[str]
    job_interval_seconds: int
    alert_list: frozenset[int]
    is_dev: bool
    # Discord users allowed to follow and unfollow Letterboxd members.
    admin_list: frozenset[int] = frozenset()
    letterboxd_interval_seconds: int = DEFAULT_LETTERBOXD_INTERVAL_SECONDS
    japan_flights_interval_seconds: int = DEFAULT_JAPAN_FLIGHTS_INTERVAL_SECONDS
    # Optional: adds IMDb, Rotten Tomatoes and Metacritic to Letterboxd second
    # opinions. Without it they show Letterboxd's average only.
    omdb_api_key: str | None = None

    @classmethod
    def from_env(cls) -> "Config":
        return cls(
            discord_bot_token=_require_env("DISCORD_BOT_TOKEN"),
            discord_channel_id=_parse_int("DISCORD_CHANNEL_ID", _require_env("DISCORD_CHANNEL_ID")),
            discord_guild_id=_parse_int("DISCORD_GUILD_ID", _require_env("DISCORD_GUILD_ID")),
            database_url=_require_env("DATABASE_URL"),
            enabled_jobs=_parse_enabled_jobs(os.environ.get("ENABLED_JOBS", "")),
            job_interval_seconds=_parse_int(
                "JOB_INTERVAL_SECONDS", os.environ.get("JOB_INTERVAL_SECONDS", "3600")
            ),
            alert_list=_parse_user_ids("ALERT_LIST", os.environ.get("ALERT_LIST", "")),
            admin_list=_parse_user_ids("ADMIN_LIST", os.environ.get("ADMIN_LIST", "")),
            # Defaults to prod so a missing APP_ENV never accidentally exposes
            # dev-only commands (like /test-bookable-movies) on the real bot.
            is_dev=os.environ.get("APP_ENV", "prod").strip().lower() == "dev",
            letterboxd_interval_seconds=_parse_int(
                "LETTERBOXD_INTERVAL_SECONDS",
                os.environ.get(
                    "LETTERBOXD_INTERVAL_SECONDS", str(DEFAULT_LETTERBOXD_INTERVAL_SECONDS)
                ),
            ),
            japan_flights_interval_seconds=_parse_int(
                "JAPAN_FLIGHTS_INTERVAL_SECONDS",
                os.environ.get(
                    "JAPAN_FLIGHTS_INTERVAL_SECONDS", str(DEFAULT_JAPAN_FLIGHTS_INTERVAL_SECONDS)
                ),
            ),
            omdb_api_key=os.environ.get("OMDB_API_KEY", "").strip() or None,
        )


def _require_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise ValueError(f"Missing required environment variable: {name}")
    return value


def _parse_int(name: str, raw: str) -> int:
    try:
        return int(raw.strip())
    except ValueError:
        raise ValueError(
            f"Environment variable {name} must be a whole number, got {raw!r}"
        ) from None


def _parse_enabled_jobs(raw: str) -> frozenset[str]:
    """Names only: job_registry checks them against the Jobs it knows."""
    return frozenset(name.strip() for name in raw.split(",") if name.strip())


def _parse_user_ids(name: str, raw: str) -> frozenset[int]:
    """A comma-separated list of Discord user IDs."""
    return frozenset(_parse_int(name, user_id) for user_id in raw.split(",") if user_id.strip())
