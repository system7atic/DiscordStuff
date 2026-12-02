from dataclasses import replace
from types import SimpleNamespace

import pytest

from discordstuff.jobs.letterboxd.discord.commands import (
    MAX_USERNAME_INPUT_LENGTH,
    register_letterboxd_commands,
)
from discordstuff.jobs.letterboxd.outcomes import FollowOutcome, FollowStatus
from discordstuff.notifications.discord.builder import build_discord_client
from tests.jobs.letterboxd.fakes import RecordingNotifier
from tests.notifications.discord.test_commands import CONFIG


class FakeInteraction:
    def __init__(self) -> None:
        self.replies: list[str] = []
        self.response = SimpleNamespace(defer=self._defer)
        self.followup = SimpleNamespace(send=self._send)

    async def _defer(self, **_kwargs) -> None:
        return None

    async def _send(self, content: str, **_kwargs) -> None:
        self.replies.append(content)


class FollowingJob:
    async def follow(self, raw_username: str) -> FollowOutcome:
        return FollowOutcome(FollowStatus.FOLLOWED, raw_username, display_name="Alex")


class BrokenPublisher:
    async def announce(self, content: str) -> None:
        raise RuntimeError("Missing Access")


def _tree(notifier: RecordingNotifier):
    config = replace(CONFIG, enabled_jobs=frozenset({"letterboxd"}))
    discord_client = build_discord_client(config, subscribers=None, cineplex_client=None)
    register_letterboxd_commands(
        discord_client.tree,
        discord_client.guild,
        job=FollowingJob(),
        letterboxd_subscribers=None,
        publisher=BrokenPublisher(),
        notifier=notifier,
    )
    return discord_client


async def test_a_follow_whose_announcement_fails_still_reports_the_follow_and_dms():
    notifier = RecordingNotifier()
    discord_client = _tree(notifier)
    command = discord_client.tree.get_command(
        "follow-letterboxd-member", guild=discord_client.guild
    )
    interaction = FakeInteraction()

    await command.callback(interaction, "alex")

    [reply] = interaction.replies
    assert reply.startswith("Followed **alex**.")
    assert "Couldn't post the announcement" in reply
    [alert] = notifier.errors
    assert alert.title == "Followed Letterboxd member 'alex' but couldn't announce it"
    assert "Missing Access" in alert.body


@pytest.mark.parametrize(
    "command_name",
    [
        "follow-letterboxd-member",
        "unfollow-letterboxd-member",
        "refresh-letterboxd",
        "letterboxd-user",
    ],
)
def test_username_options_are_length_limited_so_a_huge_paste_cannot_break_a_reply(command_name):
    discord_client = _tree(RecordingNotifier())
    command = discord_client.tree.get_command(command_name, guild=discord_client.guild)

    [option] = command.to_dict(discord_client.tree)["options"]

    assert option["name"] == "username" or option["name"] == "member"
    assert option["max_length"] == MAX_USERNAME_INPUT_LENGTH
