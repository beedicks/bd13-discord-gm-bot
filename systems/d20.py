"""d20 games: D&D 5e, Pathfinder, and friends.

/roll d20+5 adv:true     advantage / disadvantage, crit and fumble stings
/initiative add|next|show|remove|clear   a pinned turn-order card
"""

import re

import discord
from discord import app_commands

from .base import GameSystem, has_word, roll_expression, rng

NAT20 = re.compile(r"d20\s*\(\s*(?:\*\*)?20(?:\*\*)?\s*\)", re.I)   # Avrae: 1d20 (**20**) + 5
NAT1 = re.compile(r"d20\s*\(\s*(?:\*\*)?1(?:\*\*)?\s*\)", re.I)


class D20(GameSystem):
    key = "d20"
    name = "d20 (D&D 5e, Pathfinder)"
    blurb = "Crit and fumble stings, advantage/disadvantage rolls, and a pinned initiative tracker."
    dice_words = ("rolled", "roll", "result", "total", "d20", "attack", "save", "check", "damage")
    results = {
        "crit": ("Natural 20", ["natural 20", "nat 20", "nat20", "critical hit", "crit"]),
        "fumble": ("Natural 1", ["natural 1", "nat 1", "nat1", "critical miss", "critical fail", "fumble"]),
    }
    result_sounds = {"crit": "success-sting", "fumble": "fail-sting"}

    def detect(self, text):
        found = super().detect(text)
        if NAT20.search(text) and "crit" not in found:
            found.insert(0, "crit")
        if NAT1.search(text) and "fumble" not in found:
            found.append("fumble")
        return found

    roll_help = "Dice like d20+5 or 2d6+3. Add adv or dis for advantage/disadvantage."

    def roll(self, expr, advantage=None, **_):
        expr = (expr or "d20").strip()
        m = re.match(r"^\s*1?d20\s*([+-]\s*\d+)?\s*$", expr, re.I)
        if m and advantage in ("adv", "dis"):
            a, b = rng.randint(1, 20), rng.randint(1, 20)
            pick = max(a, b) if advantage == "adv" else min(a, b)
            mod = int(m.group(1).replace(" ", "")) if m.group(1) else 0
            total = pick + mod
            other = b if pick == a else a
            label = "advantage" if advantage == "adv" else "disadvantage"
            msg = f"🎲 `{expr}` with {label} → [**{pick}**, ~~{other}~~]" + (f" {mod:+d}" if mod else "") + f" = **{total}**"
            nat = pick
        else:
            dice, kept, total, sides, mod = roll_expression(expr)
            shown = ", ".join(f"**{d}**" if d in kept else f"~~{d}~~" for d in dice)
            msg = f"🎲 `{expr}` → [{shown}]" + (f" {mod:+d}" if mod else "") + f" = **{total}**"
            nat = dice[0] if sides == 20 and len(dice) == 1 else None
        keys = []
        if nat == 20:
            msg += "\n✨ **Natural 20!**"
            keys = ["crit"]
        elif nat == 1:
            msg += "\n💀 **Natural 1.**"
            keys = ["fumble"]
        return msg, keys

    def register_roll(self, bot, tree, ctx):
        system = self

        @tree.command(name="roll", description="Roll dice in the table channel")
        @app_commands.describe(dice=self.roll_help, mode="Advantage or disadvantage (d20 rolls only)",
                               why="Optional: what the roll is for (also picks a sound)")
        @app_commands.choices(mode=[app_commands.Choice(name="Advantage", value="adv"),
                                    app_commands.Choice(name="Disadvantage", value="dis")])
        async def roll(inter: discord.Interaction, dice: str = "d20", mode: app_commands.Choice[str] = None,
                       why: str = None):
            try:
                msg, keys = system.roll(dice, advantage=mode.value if mode else None)
            except ValueError as e:
                return await inter.response.send_message(str(e), ephemeral=True)
            await ctx.after_roll(inter, msg, keys, why)

    # ---------------------------------------------------------- initiative --
    def register(self, bot, tree, ctx):
        def order():
            return bot.state.setdefault("initiative", {"entries": [], "turn": 0, "round": 1})

        def card():
            ini = order()
            rows = []
            for i, e in enumerate(ini["entries"]):
                arrow = "▶️" if i == ini["turn"] else "▫️"
                rows.append(f"{arrow} **{e['score']}** · {e['name']}")
            emb = discord.Embed(title=f"Initiative · Round {ini['round']}",
                                description="\n".join(rows) or "*(empty: /initiative add)*", color=0x7A2E2E)
            return emb

        async def show(keep_message=True):
            ini = order()
            ch = bot.channel(bot.cfg.get("table_channel"))
            if ch is None:
                return "table channel not found"
            if keep_message and ini.get("message_id"):
                try:
                    msg = await ch.fetch_message(int(ini["message_id"]))
                    await msg.edit(embed=card())
                    ctx.save_state(bot.state)
                    return None
                except discord.HTTPException:
                    pass
            msg = await ch.send(embed=card())
            ini["message_id"] = msg.id
            ctx.save_state(bot.state)
            try:
                await msg.pin()
            except discord.HTTPException:
                pass
            return None

        grp = app_commands.Group(name="initiative", description="Turn order for combat")

        @grp.command(name="add", description="Add a combatant (roll d20+bonus, or give a score)")
        @app_commands.describe(name="Who", bonus="Initiative bonus (rolls d20 + bonus)", score="Skip the roll and use this score")
        @ctx.gm_only()
        async def ini_add(inter: discord.Interaction, name: str, bonus: int = 0, score: int = None):
            await inter.response.defer(ephemeral=True)
            ini = order()
            val = score if score is not None else rng.randint(1, 20) + bonus
            ini["entries"] = [e for e in ini["entries"] if e["name"].lower() != name.lower()]
            ini["entries"].append({"name": name, "score": val})
            ini["entries"].sort(key=lambda e: -e["score"])
            err = await show()
            await ctx.ok(inter, err or f"Added **{name}** at {val}.")

        @grp.command(name="next", description="Move to the next turn")
        @ctx.gm_only()
        async def ini_next(inter: discord.Interaction):
            await inter.response.defer(ephemeral=True)
            ini = order()
            if not ini["entries"]:
                return await ctx.ok(inter, "Nobody's in the order yet.")
            ini["turn"] += 1
            if ini["turn"] >= len(ini["entries"]):
                ini["turn"], ini["round"] = 0, ini["round"] + 1
            err = await show()
            who = ini["entries"][ini["turn"]]["name"]
            ch = bot.channel(bot.cfg.get("table_channel"))
            if ch and not err:
                await ch.send(f"⚔️ **{who}**, you're up.")
            await ctx.ok(inter, err or f"Turn: {who}.")

        @grp.command(name="remove", description="Take a combatant out of the order")
        @ctx.gm_only()
        async def ini_remove(inter: discord.Interaction, name: str):
            await inter.response.defer(ephemeral=True)
            ini = order()
            before = len(ini["entries"])
            ini["entries"] = [e for e in ini["entries"] if e["name"].lower() != name.lower()]
            ini["turn"] = min(ini["turn"], max(0, len(ini["entries"]) - 1))
            err = await show()
            await ctx.ok(inter, err or ("Removed." if len(ini["entries"]) < before else f"No one called {name}."))

        @grp.command(name="show", description="Repost the initiative card")
        @ctx.gm_only()
        async def ini_show(inter: discord.Interaction):
            await inter.response.defer(ephemeral=True)
            await ctx.ok(inter, await show(keep_message=False) or "Posted.")

        @grp.command(name="clear", description="End combat and clear the order")
        @ctx.gm_only()
        async def ini_clear(inter: discord.Interaction):
            bot.state["initiative"] = {"entries": [], "turn": 0, "round": 1}
            ctx.save_state(bot.state)
            await ctx.ok(inter, "Combat over. Initiative cleared.")

        tree.add_command(grp)
