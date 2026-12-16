"""Powered by the Apocalypse games: Dungeon World, Monster of the Week, Masks...

/roll modifier:2 move:"Defy Danger"   2d6 + modifier: strong hit, weak hit or miss
"""

import discord
from discord import app_commands

from .base import GameSystem, rng


def roll_move(mod):
    a, b = rng.randint(1, 6), rng.randint(1, 6)
    total = a + b + mod
    if total >= 10:
        return a, b, total, "strong", "Strong hit (10+)"
    if total >= 7:
        return a, b, total, "weak", "Weak hit (7-9)"
    return a, b, total, "miss", "Miss (6-)"


class PbtA(GameSystem):
    key = "pbta"
    name = "Powered by the Apocalypse (2d6 moves)"
    blurb = "2d6 + stat moves with strong hit, weak hit and miss, each with its own sound."
    dice_words = ("rolled", "roll", "2d6", "hit", "miss")
    results = {
        "strong": ("Strong hit", ["strong hit", "full success", "10+"]),
        "miss": ("Miss", ["miss", "6-"]),
        "weak": ("Weak hit", ["weak hit", "partial success", "7-9"]),
    }
    result_sounds = {"strong": "success-sting", "miss": "fail-sting"}

    def register_roll(self, bot, tree, ctx):
        @tree.command(name="roll", description="Make a move: 2d6 + modifier in the table channel")
        @app_commands.describe(modifier="Your stat or bonus, e.g. +2 or -1", move="Optional: the move's name")
        async def roll(inter: discord.Interaction, modifier: app_commands.Range[int, -3, 5] = 0, move: str = None):
            a, b, total, key, label = roll_move(modifier)
            msg = f"🎲 2d6 [{a}, {b}] {modifier:+d} = **{total}** · **{label}**"
            await ctx.after_roll(inter, msg, [key], move)
