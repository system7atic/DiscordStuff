from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from discord import app_commands

from discordstuff.jobs.letterboxd.discord.commands import (
    MAX_USERNAME_INPUT_LENGTH,
    register_letterboxd_commands,
)
from discordstuff.jobs.letterboxd.discord.replies import BOT_USER_REPLY, NOT_ADMIN_REPLY
from discordstuff.jobs.letterboxd.models import FollowedMember
from discordstuff.jobs.letterboxd.outcomes import FollowOutcome, FollowStatus
from discordstuff.notifications.discord.builder import build_discord_client
from discordstuff.notifications.discord.client import DiscordClient
from tests.jobs.letterboxd.fakes import T0, RecordingNotifier
from tests.notifications.discord.test_commands import CONFIG

ADMIN_ID = 1
NON_ADMIN_ID = 2
ALEX_ID = 333
UNLINKED_ID = 444


class FakeInteraction:
    """Records every reply, whether sent at once or after deferring."""

    def __init__(self, user_id: int = ADMIN_ID) -> None:
        self.user = SimpleNamespace(id=user_id)
        self.command = None
        self.replies: list[str] = []
        self.reply_kwargs: list[dict[str, Any]] = []
        self.deferred: list[dict[str, Any]] = []
        self.response = SimpleNamespace(defer=self._defer, send_message=self._send)
        self.followup = SimpleNamespace(send=self._send)

    async def _defer(self, **kwargs: Any) -> None:
        self.deferred.append(kwargs)

    async def _send(self, content: str, **kwargs: Any) -> None:
        self.replies.append(content)
        self.reply_kwargs.append(kwargs)


def _discord_user(user_id: int = ALEX_ID, *, bot: bool = False) -> SimpleNamespace:
    return SimpleNamespace(id=user_id, bot=bot)


class FakeJob:
    """Follows anyone; Alex is the only member already linked."""

    def __init__(self) -> None:
        self.followed: list[tuple[str, int]] = []
        self.unfollowed: list[int] = []

    async def follow(self, raw_username: str, discord_user_id: int) -> FollowOutcome:
        self.followed.append((raw_username, discord_user_id))
        return FollowOutcome(
            FollowStatus.FOLLOWED, raw_username, discord_user_id, display_name="Alex"
        )

    async def member_for(self, discord_user_id: int) -> FollowedMember | None:
        if discord_user_id != ALEX_ID:
            return None
        return FollowedMember(username="alex", discord_user_id=ALEX_ID, seeded_at=T0, checked_at=T0)

    async def unfollow(self, discord_user_id: int) -> str | None:
        self.unfollowed.append(discord_user_id)
        return "alex" if discord_user_id == ALEX_ID else None


class RecordingPublisher:
    def __init__(self) -> None:
        self.announced: list[str] = []

    async def announce(self, content: str) -> None:
        self.announced.append(content)


class BrokenPublisher:
    async def announce(self, content: str) -> None:
        raise RuntimeError("Missing Access")


def _client(
    job: FakeJob | None = None,
    publisher: RecordingPublisher | BrokenPublisher | None = None,
    notifier: RecordingNotifier | None = None,
) -> DiscordClient:
    config = replace(CONFIG, enabled_jobs=frozenset({"letterboxd"}))
    discord_client = build_discord_client(config, subscribers=None, cineplex_client=None)
    register_letterboxd_commands(
        discord_client.tree,
        discord_client.guild,
        job=job or FakeJob(),
        letterboxd_subscribers=None,
        publisher=publisher or RecordingPublisher(),
        notifier=notifier or RecordingNotifier(),
        admin_ids=frozenset({ADMIN_ID}),
    )
    return discord_client


def _command(discord_client: DiscordClient, name: str) -> app_commands.Command:
    return discord_client.tree.get_command(name, guild=discord_client.guild)


def _is_private(interaction: FakeInteraction) -> bool:
    """Whether the reply is only visible to whoever ran the command: sent
    ephemeral, or as the follow-up to an ephemeral defer."""
    deferred_privately = bool(interaction.deferred) and interaction.deferred[0].get("ephemeral")
    return all(kwargs.get("ephemeral") for kwargs in interaction.reply_kwargs) or bool(
        deferred_privately
    )


async def test_an_admin_follow_links_the_discord_user_and_announces_without_pinging():
    job, publisher = FakeJob(), RecordingPublisher()
    interaction = FakeInteraction()

    await _command(_client(job, publisher), "follow-letterboxd-member").callback(
        interaction, "alex", _discord_user()
    )

    assert job.followed == [("alex", ALEX_ID)]
    [reply] = interaction.replies
    assert reply == (
        f"Followed **alex** for <@{ALEX_ID}>. Their new Letterboxd activity will be posted "
        "in the channel."
    )
    assert interaction.reply_kwargs[0]["allowed_mentions"].users is False
    [announcement] = publisher.announced
    assert f"<@{ALEX_ID}>" in announcement


@pytest.mark.parametrize(
    ("command_name", "args"),
    [
        ("follow-letterboxd-member", ("alex", _discord_user())),
        ("unfollow-letterboxd-member", (_discord_user(),)),
    ],
)
async def test_only_admins_can_follow_and_unfollow(command_name, args):
    job = FakeJob()
    interaction = FakeInteraction(user_id=NON_ADMIN_ID)

    await _command(_client(job), command_name).callback(interaction, *args)

    assert interaction.replies == [NOT_ADMIN_REPLY]
    assert interaction.reply_kwargs[0]["ephemeral"] is True
    assert job.followed == [] and job.unfollowed == []


async def test_a_bot_cannot_be_linked_to_a_letterboxd_member():
    job = FakeJob()
    interaction = FakeInteraction()

    await _command(_client(job), "follow-letterboxd-member").callback(
        interaction, "alex", _discord_user(bot=True)
    )

    assert interaction.replies == [BOT_USER_REPLY]
    assert job.followed == []


async def test_unfollow_is_by_discord_user_replies_privately_and_announces_publicly():
    job, publisher = FakeJob(), RecordingPublisher()
    interaction = FakeInteraction()

    await _command(_client(job, publisher), "unfollow-letterboxd-member").callback(
        interaction, _discord_user()
    )

    assert job.unfollowed == [ALEX_ID]
    assert interaction.replies == [f"Unfollowed **alex** (<@{ALEX_ID}>) on Letterboxd."]
    assert _is_private(interaction)
    assert interaction.reply_kwargs[0]["allowed_mentions"].users is False
    [announcement] = publisher.announced
    assert announcement.startswith(f"Stopped following <@{ALEX_ID}> (`alex`)")


async def test_unfollowing_an_unlinked_discord_user_replies_privately_and_announces_nothing():
    publisher = RecordingPublisher()
    interaction = FakeInteraction()

    await _command(_client(publisher=publisher), "unfollow-letterboxd-member").callback(
        interaction, _discord_user(UNLINKED_ID)
    )

    assert interaction.replies == [
        f"<@{UNLINKED_ID}> isn't linked to a followed Letterboxd member."
    ]
    assert _is_private(interaction)
    assert publisher.announced == []


@pytest.mark.parametrize(
    ("command_name", "args", "action", "alert_title"),
    [
        (
            "follow-letterboxd-member",
            ("alex", _discord_user()),
            "follow",
            "Followed Letterboxd member 'alex' but couldn't announce it",
        ),
        (
            "unfollow-letterboxd-member",
            (_discord_user(),),
            "unfollow",
            "Unfollowed Letterboxd member 'alex' but couldn't announce it",
        ),
    ],
)
async def test_a_change_whose_announcement_fails_still_reports_it_and_dms(
    command_name, args, action, alert_title
):
    notifier = RecordingNotifier()
    interaction = FakeInteraction()

    await _command(_client(publisher=BrokenPublisher(), notifier=notifier), command_name).callback(
        interaction, *args
    )

    [reply] = interaction.replies
    assert f"Couldn't post the announcement in the channel, but the {action} worked" in reply
    [alert] = notifier.errors
    assert alert.title == alert_title
    assert "Missing Access" in alert.body


async def test_letterboxd_user_links_the_profile_of_the_discord_users_followed_member():
    interaction = FakeInteraction(user_id=NON_ADMIN_ID)

    await _command(_client(), "letterboxd-user").callback(interaction, _discord_user())

    assert interaction.replies == ["https://letterboxd.com/alex/"]
    assert not interaction.reply_kwargs[0].get("ephemeral")


async def test_letterboxd_user_for_an_unlinked_discord_user_replies_privately():
    interaction = FakeInteraction()

    await _command(_client(), "letterboxd-user").callback(interaction, _discord_user(UNLINKED_ID))

    assert interaction.replies == [
        f"<@{UNLINKED_ID}> isn't linked to a followed Letterboxd member."
    ]
    assert interaction.reply_kwargs[0]["ephemeral"] is True
    assert interaction.reply_kwargs[0]["allowed_mentions"].users is False


def test_the_username_option_is_length_limited_so_a_huge_paste_cannot_break_a_reply():
    discord_client = _client()
    command = _command(discord_client, "follow-letterboxd-member")
    options = command.to_dict(discord_client.tree)["options"]

    [option] = [option for option in options if option["name"] == "username"]

    assert option["max_length"] == MAX_USERNAME_INPUT_LENGTH


async def test_a_blank_film_title_is_refused_privately_without_a_lookup():
    from discordstuff.jobs.letterboxd.discord.commands import register_film_command
    from discordstuff.jobs.letterboxd.discord.replies import BLANK_FILM_TITLE_REPLY
    from discordstuff.jobs.letterboxd.film_search import FilmOutcome, FilmQuery

    class NoLookups:
        async def find(self, query: FilmQuery) -> FilmOutcome:
            raise AssertionError("a blank title mustn't be looked up")

    discord_client = _client()
    register_film_command(discord_client.tree, discord_client.guild, NoLookups())
    interaction = FakeInteraction()

    await _command(discord_client, "film").callback(interaction, "   ", None)

    assert interaction.replies == [BLANK_FILM_TITLE_REPLY]
    assert interaction.reply_kwargs[0]["ephemeral"] is True
