"""Star Wars roleplaying (FFG / Edge of the Empire, Age of Rebellion, Force and Destiny)
and Genesys, which uses the same narrative dice.

/roll ability:2 proficiency:1 difficulty:2 ...   the full narrative dice pool, net results
/destiny roll|set|show                           the Destiny Pool card
/obligation roll|list|set|remove                 the session Obligation check
"""

import discord
from discord import app_commands

from . import swffg_tables
from .base import GameSystem, rng

# Faces as (success, failure, advantage, threat, triumph, despair)
_ = (0, 0, 0, 0, 0, 0)
S, F, A, T = (1, 0, 0, 0, 0, 0), (0, 1, 0, 0, 0, 0), (0, 0, 1, 0, 0, 0), (0, 0, 0, 1, 0, 0)


def add(*faces):
    return tuple(sum(x) for x in zip(*faces)) if faces else _


DICE = {
    "boost":       [_, _, S, add(S, A), add(A, A), A],
    "setback":     [_, _, F, F, T, T],
    "ability":     [_, S, S, add(S, S), A, A, add(S, A), add(A, A)],
    "difficulty":  [_, F, add(F, F), T, T, T, add(T, T), add(F, T)],
    "proficiency": [_, S, S, add(S, S), add(S, S), A, add(S, A), add(S, A), add(S, A), add(A, A), add(A, A),
                    (1, 0, 0, 0, 1, 0)],
    "challenge":   [_, F, F, add(F, F), add(F, F), T, T, add(F, T), add(F, T), add(T, T), add(T, T),
                    (0, 1, 0, 0, 0, 1)],
}
EMOJI = {"boost": "🟦", "setback": "⬛", "ability": "🟩", "difficulty": "🟪", "proficiency": "🟨", "challenge": "🟥"}


def roll_pool(pool):
    total = _
    for die, n in pool.items():
        for _i in range(n):
            total = add(total, rng.choice(DICE[die]))
    s, f, a, t, tri, des = total
    return {"success": s - f, "advantage": a - t, "triumph": tri, "despair": des}


def describe(net):
    parts = []
    if net["success"] > 0:
        parts.append(f"**{net['success']} Success**")
    elif net["success"] < 0:
        parts.append(f"**{-net['success']} Failure**")
    else:
        parts.append("**Failure** (no net successes)")
    if net["advantage"] > 0:
        parts.append(f"{net['advantage']} Advantage")
    elif net["advantage"] < 0:
        parts.append(f"{-net['advantage']} Threat")
    if net["triumph"]:
        parts.append(f"✨ {net['triumph']} Triumph")
    if net["despair"]:
        parts.append(f"💀 {net['despair']} Despair")
    return ", ".join(parts)


class StarWarsFFG(GameSystem):
    key = "swffg"
    name = "Star Wars FFG / Genesys (narrative dice)"
    blurb = "Narrative dice roller, Triumph and Despair stings, the Destiny Pool and Obligation."
    dice_words = ("success", "failure", "advantage", "threat", "triumph", "despair", "rolled")
    results = {
        "triumph": ("Triumph", ["triumph", "triumphs"]),
        "despair": ("Despair", ["despair", "despairs"]),
    }
    result_sounds = {"triumph": "success-sting", "despair": "fail-sting"}

    def register_roll(self, bot, tree, ctx):
        @tree.command(name="roll", description="Roll a narrative dice pool in the table channel")
        @app_commands.describe(ability="Green d8", proficiency="Yellow d12", boost="Blue d6",
                               difficulty="Purple d8", challenge="Red d12", setback="Black d6",
                               why="Optional: what the roll is for (also picks a sound)")
        async def roll(inter: discord.Interaction,
                       ability: app_commands.Range[int, 0, 10] = 0, proficiency: app_commands.Range[int, 0, 10] = 0,
                       boost: app_commands.Range[int, 0, 10] = 0, difficulty: app_commands.Range[int, 0, 10] = 0,
                       challenge: app_commands.Range[int, 0, 10] = 0, setback: app_commands.Range[int, 0, 10] = 0,
                       why: str = None):
            pool = {"ability": ability, "proficiency": proficiency, "boost": boost,
                    "difficulty": difficulty, "challenge": challenge, "setback": setback}
            if not any(pool.values()):
                return await inter.response.send_message("Add at least one die.", ephemeral=True)
            net = roll_pool(pool)
            dice = " ".join(EMOJI[d] * n for d, n in pool.items() if n)
            keys = ["triumph"] * bool(net["triumph"]) + ["despair"] * bool(net["despair"])
            await ctx.after_roll(inter, f"🎲 {dice}\n{describe(net)}", keys, why)

    def register(self, bot, tree, ctx):
        swffg_tables.register(bot, tree, ctx.gm_only, ctx.ok, ctx.campaign, ctx.save_state)
