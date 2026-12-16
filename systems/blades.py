"""Forged in the Dark games: Blades in the Dark, Scum and Villainy, Band of Blades...

/roll dice:3          d6 pool: critical, full success, partial or bad outcome (0 dice = roll 2, take lowest)
/clock new|tick|show|clear   progress clocks drawn as a card in the table channel
"""

import discord
from discord import app_commands

from .base import GameSystem, rng


def action(n):
    if n <= 0:
        dice = [rng.randint(1, 6), rng.randint(1, 6)]
        best = min(dice)
        sixes = 0
    else:
        dice = [rng.randint(1, 6) for _ in range(n)]
        best = max(dice)
        sixes = dice.count(6)
    if sixes >= 2:
        return dice, "critical", "Critical! (two 6s)"
    if best == 6:
        return dice, "success", "Full success (6)"
    if best >= 4:
        return dice, "partial", "Partial success (4-5)"
    return dice, "bad", "Bad outcome (1-3)"


def clock_face(filled, size):
    return "◼" * filled + "◻" * (size - filled)


class Blades(GameSystem):
    key = "blades"
    name = "Forged in the Dark (Blades in the Dark)"
    blurb = "d6 action rolls with critical, full, partial and bad results, plus progress clocks."
    dice_words = ("rolled", "roll", "critical", "partial", "success", "bad outcome")
    results = {
        "critical": ("Critical", ["critical"]),
        "bad": ("Bad outcome", ["bad outcome", "1-3"]),
        "success": ("Full success", ["full success"]),
        "partial": ("Partial success", ["partial success", "partial", "4-5"]),
    }
    result_sounds = {"critical": "success-sting", "bad": "fail-sting"}

    def register_roll(self, bot, tree, ctx):
        @tree.command(name="roll", description="Action roll: a pool of d6s in the table channel")
        @app_commands.describe(dice="Number of dice (0 = roll two, take the lowest)", why="Optional: the action")
        async def roll(inter: discord.Interaction, dice: app_commands.Range[int, 0, 10], why: str = None):
            rolled, key, label = action(dice)
            await ctx.after_roll(inter, f"🎲 {dice}d6 [{', '.join(map(str, rolled))}] · **{label}**", [key], why)

    def register(self, bot, tree, ctx):
        def clocks():
            return bot.state.setdefault("clocks", {})

        def embed():
            rows = [f"**{name}** {clock_face(c['filled'], c['size'])} {c['filled']}/{c['size']}"
                    for name, c in clocks().items()]
            return discord.Embed(title="Clocks", description="\n".join(rows) or "*(no clocks)*", color=0x3B3B5C)

        async def show():
            ch = bot.channel(bot.cfg.get("table_channel"))
            if ch is None:
                return "table channel not found"
            mid = bot.state.get("clocks_message")
            if mid:
                try:
                    msg = await ch.fetch_message(int(mid))
                    await msg.edit(embed=embed())
                    return None
                except discord.HTTPException:
                    pass
            msg = await ch.send(embed=embed())
            bot.state["clocks_message"] = msg.id
            ctx.save_state(bot.state)
            try:
                await msg.pin()
            except discord.HTTPException:
                pass
            return None

        async def ac_clock(inter, current):
            return [app_commands.Choice(name=k, value=k) for k in clocks() if current.lower() in k.lower()][:25]

        grp = app_commands.Group(name="clock", description="Progress clocks")

        @grp.command(name="new", description="Start a clock")
        @app_commands.describe(name="e.g. 'Alarm raised' or 'Bluecoats close in'", segments="4, 6 or 8")
        @ctx.gm_only()
        async def clock_new(inter: discord.Interaction, name: str, segments: app_commands.Range[int, 2, 12] = 4):
            await inter.response.defer(ephemeral=True)
            clocks()[name] = {"filled": 0, "size": segments}
            ctx.save_state(bot.state)
            await ctx.ok(inter, await show() or f"Clock **{name}** ({segments}) started.")

        @grp.command(name="tick", description="Fill (or empty, with a negative number) segments")
        @app_commands.autocomplete(name=ac_clock)
        @ctx.gm_only()
        async def clock_tick(inter: discord.Interaction, name: str, segments: int = 1):
            c = clocks().get(name)
            if not c:
                return await ctx.ok(inter, f"No clock called '{name}'.")
            await inter.response.defer(ephemeral=True)
            c["filled"] = max(0, min(c["size"], c["filled"] + segments))
            ctx.save_state(bot.state)
            err = await show()
            if c["filled"] == c["size"]:
                ch = bot.channel(bot.cfg.get("table_channel"))
                if ch:
                    await ch.send(f"⏰ **{name}** is full.")
                sfx = bot.cfg.get("clock_full_sfx", "alarm-short")
                if sfx and bot.vc and bot.vc.is_connected():
                    bot.play_named_sfx(sfx)
            await ctx.ok(inter, err or f"**{name}** {clock_face(c['filled'], c['size'])}")

        @grp.command(name="show", description="Repost the clocks card")
        @ctx.gm_only()
        async def clock_show(inter: discord.Interaction):
            await inter.response.defer(ephemeral=True)
            bot.state.pop("clocks_message", None)
            await ctx.ok(inter, await show() or "Posted.")

        @grp.command(name="clear", description="Remove a clock")
        @app_commands.autocomplete(name=ac_clock)
        @ctx.gm_only()
        async def clock_clear(inter: discord.Interaction, name: str):
            await inter.response.defer(ephemeral=True)
            clocks().pop(name, None)
            ctx.save_state(bot.state)
            await ctx.ok(inter, await show() or f"Removed {name}.")

        tree.add_command(grp)
