"""Builds the full command tree, both Jobs together, offline. Discord syncs every
command in one request, so one invalid Letterboxd command would also leave the
Cineplex commands stale: this catches that in tests instead."""

import re
from dataclasses import replace

import pytest

from discordstuff.jobs.letterboxd.discord.commands import (
    register_letterboxd_commands,
    register_letterboxd_test_command,
)
from discordstuff.jobs.letterboxd.discord.star_icons import StarIconSource
from discordstuff.notifications.discord.builder import build_discord_client
from tests.notifications.discord.test_commands import CONFIG

LETTERBOXD_COMMANDS = {
    "follow-letterboxd-member",
    "unfollow-letterboxd-member",
    "subscribe-letterboxd",
    "unsubscribe-letterboxd",
    "followed-letterboxd-members",
    "refresh-letterboxd",
    "letterboxd-user",
}
CINEPLEX_COMMANDS = {
    "subscribe-bookable-movies",
    "unsubscribe-bookable-movies",
    "my-bookable-movie-subscriptions",
    "get-bookable-movies",
}
# Discord's rules for a slash command or option name.
NAME_PATTERN = re.compile(r"^[-_\w]{1,32}$")
MAX_DESCRIPTION = 100


def _build_tree(is_dev: bool):
    config = replace(CONFIG, enabled_jobs=frozenset({"cineplex", "letterboxd"}), is_dev=is_dev)
    discord_client = build_discord_client(config, subscribers=None, cineplex_client=None)
    register_letterboxd_commands(
        discord_client.tree,
        discord_client.guild,
        job=None,
        letterboxd_subscribers=None,
        publisher=None,
        notifier=None,
    )
    if is_dev:
        register_letterboxd_test_command(
            discord_client.tree, discord_client.guild, StarIconSource(discord_client)
        )
    return discord_client


def test_both_jobs_commands_register_together_and_are_valid_for_discord():
    discord_client = _build_tree(is_dev=True)
    commands = discord_client.tree.get_commands(guild=discord_client.guild)
    names = {command.name for command in commands}

    assert LETTERBOXD_COMMANDS | CINEPLEX_COMMANDS | {"test-letterboxd"} <= names
    for command in commands:
        payload = command.to_dict(discord_client.tree)
        assert NAME_PATTERN.match(payload["name"]), payload["name"]
        assert payload["name"] == payload["name"].lower()
        assert 1 <= len(payload["description"]) <= MAX_DESCRIPTION, payload["name"]
        for option in payload.get("options", []):
            assert NAME_PATTERN.match(option["name"]), option["name"]
            assert 1 <= len(option["description"]) <= MAX_DESCRIPTION, option["name"]


def test_test_letterboxd_is_registered_only_in_dev():
    discord_client = _build_tree(is_dev=False)
    names = {
        command.name for command in discord_client.tree.get_commands(guild=discord_client.guild)
    }

    assert "test-letterboxd" not in names
    assert LETTERBOXD_COMMANDS <= names


def _only_option(discord_client, command_name: str) -> dict:
    command = discord_client.tree.get_command(command_name, guild=discord_client.guild)
    [option] = command.to_dict(discord_client.tree)["options"]
    return option


@pytest.mark.parametrize(
    "command_name", ["unfollow-letterboxd-member", "refresh-letterboxd", "letterboxd-user"]
)
def test_username_options_are_free_text(command_name):
    discord_client = _build_tree(is_dev=False)

    option = _only_option(discord_client, command_name)
    assert not option.get("autocomplete", False)
    assert option["type"] == 3  # Discord's STRING option type
    assert option["required"] is True
