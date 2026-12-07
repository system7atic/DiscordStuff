"""Slash commands for the Japan flights job. Registered only when
`japan-flights` is an Enabled job."""

from typing import Protocol

import discord
from discord import app_commands

from discordstuff.jobs.japan_flights.discord.messages import DealMessage, mentions
from discordstuff.jobs.japan_flights.discord.samples import sample_deals
from discordstuff.jobs.japan_flights.sites import SITES


class JapanFlightSubscriberStore(Protocol):
    async def add(self, user_id: int) -> None: ...
    async def remove(self, user_id: int) -> None: ...


def _site_names() -> str:
    """Every Deal site's name: "RedFlagDeals or YVR Deals"."""
    *others, last = [site.display_name for site in SITES.values()]
    return f"{', '.join(others)} or {last}" if others else last


def register_japan_flights_commands(
    tree: app_commands.CommandTree,
    guild: discord.Object,
    japan_flight_subscribers: JapanFlightSubscriberStore,
) -> None:
    @tree.command(
        name="subscribe-japan-flights",
        description="Get @mentioned when a Vancouver to Japan flight deal is posted",
        guild=guild,
    )
    async def subscribe(interaction: discord.Interaction) -> None:
        await japan_flight_subscribers.add(interaction.user.id)
        await interaction.response.send_message(
            "You'll be @mentioned when a Vancouver to Japan flight deal turns up on "
            f"{_site_names()}.",
            ephemeral=True,
        )

    @tree.command(
        name="unsubscribe-japan-flights",
        description="Stop being @mentioned about Vancouver to Japan flight deals",
        guild=guild,
    )
    async def unsubscribe(interaction: discord.Interaction) -> None:
        await japan_flight_subscribers.remove(interaction.user.id)
        await interaction.response.send_message(
            "You won't be @mentioned about Japan flight deals any more.", ephemeral=True
        )


def register_japan_flights_test_command(
    tree: app_commands.CommandTree, guild: discord.Object
) -> None:
    @tree.command(
        name="test-japan-flights",
        description="Preview the Japan flight deal card layout with sample deals",
        guild=guild,
    )
    async def test_japan_flights(interaction: discord.Interaction) -> None:
        message = DealMessage(tuple(sample_deals()), mentions([interaction.user.id]))
        await interaction.response.send_message(**message.to_send_kwargs(), ephemeral=True)
