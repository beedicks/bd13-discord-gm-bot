"""What every game system module provides.

A system teaches BD-13 three things:
  1. how to spot a dice roll posted by another bot, and what it meant
     (a critical, a fumble, a Triumph...), so the right sound plays;
  2. how to roll its dice itself, with /roll;
  3. any extra tools the system needs (initiative, Destiny Pool, clocks...).

To add a system: copy generic.py, change the parts that differ, and add it to
SYSTEMS in systems/__init__.py.
"""

import random
import re

import discord
from discord import app_commands

rng = random.SystemRandom()

DICE_EXPR = re.compile(r"^\s*(\d*)d(\d+|%)\s*(?:(kh|kl)(\d+))?\s*([+-]\s*\d+)?\s*$", re.I)


def has_word(text, word):
    """Whole-word match that also works for phrases like 'natural 20'."""
    pat = r"(?<![a-z0-9])" + re.escape(word.lower()) + r"(?![a-z0-9])"
    return re.search(pat, text.lower()) is not None


def roll_expression(expr):
    """Roll '2d6+1', 'd20', '4d6kh3', 'd%'.

    Returns (dice, kept_positions, total, sides, modifier), or raises ValueError.
    """
    m = DICE_EXPR.match(expr or "")
    if not m:
        raise ValueError(f"I can't read '{expr}'. Try something like 2d6+1, d20 or 4d6kh3.")
    count = int(m.group(1) or 1)
    sides = 100 if m.group(2) == "%" else int(m.group(2))
    if not (1 <= count <= 100 and 2 <= sides <= 1000):
        raise ValueError("Keep it to 100 dice or fewer, with 2 to 1000 sides.")
    dice = [rng.randint(1, sides) for _ in range(count)]
    kept = set(range(count))
    if m.group(3):
        n = max(1, min(count, int(m.group(4))))
        order = sorted(range(count), key=lambda i: dice[i], reverse=m.group(3).lower() == "kh")
        kept = set(order[:n])
    mod = int(m.group(5).replace(" ", "")) if m.group(5) else 0
    return dice, kept, sum(dice[i] for i in kept) + mod, sides, mod


def show_dice(dice, kept):
    return ", ".join(f"**{d}**" if i in kept else f"~~{d}~~" for i, d in enumerate(dice))


class GameSystem:
    key = "generic"
    name = "Generic / rules-agnostic"
    blurb = "Any game. Scenes, music, NPCs, handouts, trackers and recaps; /roll handles standard dice."

    # Words that mark a post as a dice roll (from Avrae, RPG Sessions, Dice Maiden...).
    dice_words = ("rolled", "roll", "result", "total")

    # result key -> (label, words that show it). Checked in this order; the first match wins.
    results = {}

    # Default sound for each result (sound file names in campaign/audio/sfx).
    result_sounds = {}

    def detect(self, text):
        """Return the result keys found in a roll's text, most important first."""
        found = []
        for key, (_, words) in self.results.items():
            if any(has_word(text, w) for w in words):
                found.append(key)
        return found

    def looks_like_roll(self, text):
        return any(has_word(text, w) for w in self.dice_words)

    # ------------------------------------------------------------- /roll --
    roll_help = "Dice like 2d6+1, d20, 4d6kh3 or d%"

    def roll(self, expr, **_):
        """Return (message, result_keys)."""
        dice, kept, total, sides, mod = roll_expression(expr)
        shown = show_dice(dice, kept)
        modtxt = f" {'+' if mod >= 0 else '-'} {abs(mod)}" if mod else ""
        return f"🎲 `{expr.strip()}` → [{shown}]{modtxt} = **{total}**", []

    def register_roll(self, bot, tree, ctx):
        """The /roll command. Systems with their own dice override this."""
        system = self

        @tree.command(name="roll", description="Roll dice in the table channel")
        @app_commands.describe(dice=self.roll_help, why="Optional: what the roll is for (also picks a sound)")
        async def roll(inter: discord.Interaction, dice: str, why: str = None):
            try:
                msg, keys = system.roll(dice)
            except ValueError as e:
                return await inter.response.send_message(str(e), ephemeral=True)
            await ctx.after_roll(inter, msg, keys, why)

    # ------------------------------------------------------------ extras --
    def register(self, bot, tree, ctx):
        """Add system-specific slash commands. ctx has gm_only, ok, save_state, campaign, load_yaml, is_gm."""
        return None
