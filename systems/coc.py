"""Call of Cthulhu 7th edition (and other d100 roll-under games).

/roll skill:60 bonus:1   rolls d100 with bonus/penalty dice and names the success level
"""

import discord
from discord import app_commands

from .base import GameSystem, rng


def d100(bonus=0, penalty=0):
    """Roll d100 with bonus or penalty tens dice (they cancel each other out)."""
    net = bonus - penalty
    ones = rng.randint(0, 9)
    tens = [rng.randint(0, 9) for _ in range(1 + abs(net))]
    vals = [(10 * t + ones) or 100 for t in tens]
    pick = min(vals) if net > 0 else max(vals) if net < 0 else vals[0]
    return pick, vals


def level(roll, skill):
    if roll == 1:
        return "critical", "Critical Success"
    fumble_from = 100 if skill >= 50 else 96
    if roll >= fumble_from:
        return "fumble", "Fumble"
    if roll <= skill // 5:
        return "extreme", "Extreme Success"
    if roll <= skill // 2:
        return "hard", "Hard Success"
    if roll <= skill:
        return "regular", "Regular Success"
    return "failure", "Failure"


class CallOfCthulhu(GameSystem):
    key = "coc"
    name = "Call of Cthulhu / d100"
    blurb = "d100 skill checks with bonus and penalty dice, success levels, critical and fumble stings."
    dice_words = ("rolled", "roll", "d100", "success", "failure", "fumble", "critical")
    results = {
        "critical": ("Critical", ["critical success", "critical"]),
        "fumble": ("Fumble", ["fumble", "fumbled"]),
        "extreme": ("Extreme success", ["extreme success", "extreme"]),
    }
    result_sounds = {"critical": "success-sting", "fumble": "fail-sting"}

    def register_roll(self, bot, tree, ctx):
        @tree.command(name="roll", description="Roll a d100 skill check in the table channel")
        @app_commands.describe(skill="Skill or characteristic value", bonus="Bonus dice", penalty="Penalty dice",
                               why="Optional: what the roll is for (also picks a sound)")
        async def roll(inter: discord.Interaction, skill: app_commands.Range[int, 1, 100],
                       bonus: app_commands.Range[int, 0, 2] = 0, penalty: app_commands.Range[int, 0, 2] = 0,
                       why: str = None):
            r, vals = d100(bonus, penalty)
            key, label = level(r, skill)
            extra = f" (rolled {', '.join(map(str, vals))})" if len(vals) > 1 else ""
            msg = f"🎲 d100 vs **{skill}** → **{r}**{extra}\n**{label}**"
            await ctx.after_roll(inter, msg, [key], why)
