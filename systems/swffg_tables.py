"""Destiny Pool and Obligation for BD-13.

/destiny roll [players]    each player rolls a Force die: light pips -> light points, dark pips -> dark points
/destiny set light dark    set the pool by hand
/destiny show              repost the pinned Destiny card
    The card's buttons flip points: anyone can spend a Light Side point,
    only the GM can spend a Dark Side point.

/obligation roll           roll the session's d100 privately, see who triggered
/obligation list           the party's Obligation and each character's range
/obligation set            add or change a character's Obligation
/obligation remove         take a character off the list
"""

import datetime as dt
import os
import random

import discord
import yaml
from discord import app_commands

_ctx = {}
_rng = random.SystemRandom()

LIGHT, DARK = "🌕", "🌑"

# The Force die: 12 faces. Light pips, dark pips per face.
FORCE_DIE = [(0, 1)] * 6 + [(0, 2)] + [(1, 0)] * 2 + [(2, 0)] * 3


def roll_force_die():
    return _rng.choice(FORCE_DIE)


# ------------------------------------------------------------------ destiny --
def destiny_state(bot):
    return bot.state.setdefault("destiny", {"light": 0, "dark": 0})


def destiny_embed(bot):
    d = destiny_state(bot)
    tokens = " ".join([LIGHT] * d["light"] + [DARK] * d["dark"]) or "*(empty: roll with /destiny roll)*"
    e = discord.Embed(title="Destiny Pool", description=f"# {tokens}" if d["light"] + d["dark"] else tokens,
                      color=0xC9A227)
    e.add_field(name=f"{LIGHT} Light Side", value=f"**{d['light']}**  · players spend these", inline=True)
    e.add_field(name=f"{DARK} Dark Side", value=f"**{d['dark']}**  · the GM spends these", inline=True)
    e.set_footer(text="Spending a point flips it to the other side.")
    return e


def is_gm(bot, member):
    role = bot.cfg.get("gm_role", "Game Master")
    return isinstance(member, discord.Member) and (
        discord.utils.get(member.roles, name=role) is not None or member.guild_permissions.administrator)


class DestinyView(discord.ui.View):
    """Persistent buttons on the Destiny card (they keep working after BD-13 restarts)."""

    def __init__(self, bot):
        super().__init__(timeout=None)
        self.bot = bot

    async def flip(self, inter, side):
        d = destiny_state(self.bot)
        other = "dark" if side == "light" else "light"
        if d[side] <= 0:
            return await inter.response.send_message(
                f"No {side.title()} Side points left in the pool.", ephemeral=True)
        d[side] -= 1
        d[other] += 1
        _ctx["save_state"](self.bot.state)
        await inter.response.edit_message(embed=destiny_embed(self.bot), view=self)
        icon = f"{LIGHT}→{DARK}" if side == "light" else f"{DARK}→{LIGHT}"
        who = "The GM" if side == "dark" else inter.user.display_name
        await inter.followup.send(f"{icon} **{who}** spent a {side.title()} Side Destiny Point.")
        sfx = self.bot.cfg.get("destiny_sfx", "force")
        if sfx and self.bot.vc and self.bot.vc.is_connected():
            self.bot.play_named_sfx(sfx)

    @discord.ui.button(label="Spend Light Side (players)", emoji=LIGHT, style=discord.ButtonStyle.secondary,
                       custom_id="bd13:destiny:light")
    async def spend_light(self, inter: discord.Interaction, _):
        await self.flip(inter, "light")

    @discord.ui.button(label="Spend Dark Side (GM)", emoji=DARK, style=discord.ButtonStyle.secondary,
                       custom_id="bd13:destiny:dark")
    async def spend_dark(self, inter: discord.Interaction, _):
        if not is_gm(self.bot, inter.user):
            return await inter.response.send_message("Only the GM spends Dark Side points.", ephemeral=True)
        await self.flip(inter, "dark")


async def post_destiny_card(bot, view):
    """Edit the pinned card if it still exists, otherwise post and pin a new one."""
    d = destiny_state(bot)
    ch = bot.channel(bot.cfg.get("destiny_channel") or bot.cfg.get("table_channel"))
    if ch is None:
        return "table channel not found"
    if d.get("message_id"):
        try:
            msg = await ch.fetch_message(int(d["message_id"]))
            await msg.edit(embed=destiny_embed(bot), view=view)
            return None
        except discord.HTTPException:
            pass
    msg = await ch.send(embed=destiny_embed(bot), view=view)
    d["message_id"] = msg.id
    _ctx["save_state"](bot.state)
    try:
        await msg.pin()
    except discord.HTTPException:
        pass
    return None


# ------------------------------------------------------------------ obligation --
OBLIGATION_FILE = "obligation.yaml"
OBLIGATION_HEADER = """# ─────────────────────────────────────────────────────────────
#  Party Obligation  ·  /obligation roll reads this every time (no /reload needed)
#  Order matters: the d100 is checked against these in order, so the first
#  character covers 1..their magnitude, the next one the following range, and so on.
#  Edit by hand, or use /obligation set and /obligation remove in Discord.
# ─────────────────────────────────────────────────────────────
"""


def obligation_path():
    return os.path.join(_ctx["campaign"], OBLIGATION_FILE)


def load_obligation():
    fp = obligation_path()
    if not os.path.isfile(fp):
        return []
    with open(fp, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return [c for c in (data.get("characters") or []) if c.get("name")]


def save_obligation(chars):
    with open(obligation_path(), "w", encoding="utf-8") as f:
        f.write(OBLIGATION_HEADER)
        yaml.safe_dump({"characters": chars}, f, sort_keys=False, allow_unicode=True)


def ranges(chars):
    out, start = [], 1
    for c in chars:
        mag = int(c.get("magnitude", 0))
        if mag <= 0:
            continue
        out.append((c, start, start + mag - 1))
        start += mag
    return out, start - 1


def obligation_table(chars):
    rows, total = ranges(chars)
    lines = [f"`{a:>3}–{b:<3}` **{c['name']}** · {c.get('type', 'Obligation')} {c['magnitude']}"
             + (f" · {c['note']}" if c.get("note") else "") for c, a, b in rows]
    return lines, total


class ObligationReveal(discord.ui.View):
    def __init__(self, bot, result):
        super().__init__(timeout=1800)
        self.bot, self.result = bot, result

    async def announce(self, inter, named):
        r = self.result
        ch = self.bot.channel(self.bot.cfg.get("table_channel"))
        if ch is None:
            return await inter.response.send_message("Table channel not found.", ephemeral=True)
        big, small = r["penalty_self"], r["penalty_others"]
        if named:
            text = (f"⚠️ **Obligation stirs.** {r['name']}'s **{r['type']}** has caught up with the crew.\n"
                    f"{r['name']}: strain threshold **−{big}** this session. Everyone else: **−{small}**.")
        else:
            text = ("⚠️ **Obligation stirs.** Someone's past is catching up with the crew.\n"
                    f"Everyone's strain threshold is **−{small}** this session, and one of you takes **−{big}**. "
                    "The GM will tell you who.")
        if r.get("doubles"):
            text += "\n*Doubles: the effects are doubled.*"
        await ch.send(text)
        for item in self.children:
            item.disabled = True
        await inter.response.edit_message(view=self)

    @discord.ui.button(label="Tell the table (name them)", style=discord.ButtonStyle.primary)
    async def named(self, inter, _):
        await self.announce(inter, True)

    @discord.ui.button(label="Tell the table (keep it secret)", style=discord.ButtonStyle.secondary)
    async def secret(self, inter, _):
        await self.announce(inter, False)


# ------------------------------------------------------------------ commands --
def register(bot, tree, gm_only, ok, campaign_dir, save_state):
    _ctx.update(campaign=campaign_dir, save_state=save_state)
    view = DestinyView(bot)
    bot.add_view(view)  # buttons on the pinned card keep working after a restart

    destiny = app_commands.Group(name="destiny", description="The Destiny Pool")

    @destiny.command(name="roll", description="Each player rolls a Force die to build this session's pool")
    @app_commands.describe(players="How many players are at the table tonight")
    @gm_only()
    async def destiny_roll(inter: discord.Interaction, players: app_commands.Range[int, 1, 10]):
        await inter.response.defer(ephemeral=True)
        rolls = [roll_force_die() for _ in range(players)]
        light = sum(r[0] for r in rolls)
        dark = sum(r[1] for r in rolls)
        d = destiny_state(bot)
        d.update(light=light, dark=dark)
        save_state(bot.state)
        err = await post_destiny_card(bot, view)
        faces = "  ".join(LIGHT * l + DARK * k for l, k in rolls)
        ch = bot.channel(bot.cfg.get("destiny_channel") or bot.cfg.get("table_channel"))
        if ch is not None and not err:
            await ch.send(f"🎲 **Destiny rolled** for {players} players: {faces}\n"
                          f"The pool starts at {light} {LIGHT} and {dark} {DARK}.")
        await ok(inter, err or f"Destiny Pool set: {light} light, {dark} dark.")

    @destiny.command(name="set", description="Set the Destiny Pool by hand")
    @gm_only()
    async def destiny_set(inter: discord.Interaction, light: app_commands.Range[int, 0, 20],
                          dark: app_commands.Range[int, 0, 20]):
        await inter.response.defer(ephemeral=True)
        destiny_state(bot).update(light=light, dark=dark)
        save_state(bot.state)
        err = await post_destiny_card(bot, view)
        await ok(inter, err or f"Destiny Pool set: {light} light, {dark} dark.")

    @destiny.command(name="show", description="Repost or refresh the pinned Destiny card")
    @gm_only()
    async def destiny_show(inter: discord.Interaction):
        await inter.response.defer(ephemeral=True)
        destiny_state(bot).pop("message_id", None)
        err = await post_destiny_card(bot, view)
        await ok(inter, err or "Destiny card posted and pinned.")

    obligation = app_commands.Group(name="obligation", description="The party's Obligation")

    async def ac_character(inter, current):
        return [app_commands.Choice(name=c["name"], value=c["name"]) for c in load_obligation()
                if current.lower() in c["name"].lower()][:25]

    @obligation.command(name="roll", description="Roll the session's Obligation check (only you see it)")
    @gm_only()
    async def obligation_roll(inter: discord.Interaction):
        chars = load_obligation()
        rows, total = ranges(chars)
        if not rows:
            return await ok(inter, "No Obligation recorded yet. Add each character with `/obligation set`.")
        roll = _rng.randint(1, 100)
        doubles = roll % 11 == 0 or roll == 100
        hit = next(((c, a, b) for c, a, b in rows if a <= roll <= b), None)
        log = bot.state.setdefault("obligation_rolls", [])
        log.append({"when": f"{dt.datetime.now():%Y-%m-%d %H:%M}", "roll": roll,
                    "triggered": hit[0]["name"] if hit else None})
        del log[:-20]
        save_state(bot.state)
        table, _ = obligation_table(chars)
        head = f"🎲 **Obligation roll: {roll:02d}** (party total {total})" + ("  · **doubles!**" if doubles else "")
        warn = "\n⚠️ Party Obligation is over 100: no one can spend XP until it drops." if total > 100 else ""
        if not hit:
            return await ok(inter, f"{head}\nNothing triggered. A quiet session (for now).{warn}\n\n" + "\n".join(table))
        c, a, b = hit
        mult = 2 if doubles else 1
        result = {"name": c["name"], "type": c.get("type", "Obligation"), "doubles": doubles,
                  "penalty_self": 2 * mult, "penalty_others": 1 * mult}
        text = (f"{head}\n**Triggered: {c['name']}**, {c.get('type', 'Obligation')} {c['magnitude']} "
                f"(range {a}–{b}).\n"
                f"Strain threshold this session: **{c['name']} −{2 * mult}**, everyone else **−{mult}**."
                + (f"\n*{c['note']}*" if c.get("note") else "")
                + ("\nDoubles: the effects are doubled." if doubles else "") + warn
                + "\n\nWeave it into tonight's story. Tell the table now, or let it surface in play.")
        await inter.response.send_message(text, view=ObligationReveal(bot, result), ephemeral=True)

    @obligation.command(name="list", description="The party's Obligation and each character's range")
    @gm_only()
    async def obligation_list(inter: discord.Interaction):
        lines, total = obligation_table(load_obligation())
        if not lines:
            return await ok(inter, "No Obligation recorded yet. Add each character with `/obligation set`.")
        warn = "\n⚠️ Over 100: no one can spend XP until it drops." if total > 100 else ""
        await ok(inter, "**Party Obligation**\n" + "\n".join(lines) + f"\n**Total: {total}**{warn}")

    @obligation.command(name="set", description="Add a character's Obligation, or change it")
    @app_commands.describe(character="The PC's name", type="e.g. Debt, Bounty, Favor, Family",
                           magnitude="Size, usually 5-20", note="Optional reminder: who they owe, etc.")
    @app_commands.autocomplete(character=ac_character)
    @gm_only()
    async def obligation_set(inter: discord.Interaction, character: str, type: str,
                             magnitude: app_commands.Range[int, 0, 100], note: str = None):
        chars = load_obligation()
        found = next((c for c in chars if c["name"].lower() == character.lower()), None)
        if found:
            found.update(type=type, magnitude=magnitude)
            if note is not None:
                found["note"] = note
        else:
            entry = {"name": character, "type": type, "magnitude": magnitude}
            if note:
                entry["note"] = note
            chars.append(entry)
        save_obligation(chars)
        lines, total = obligation_table(chars)
        await ok(inter, f"{'Updated' if found else 'Added'} **{character}**.\n" + "\n".join(lines)
                 + f"\n**Total: {total}**")

    @obligation.command(name="remove", description="Take a character off the Obligation list")
    @app_commands.autocomplete(character=ac_character)
    @gm_only()
    async def obligation_remove(inter: discord.Interaction, character: str):
        chars = load_obligation()
        keep = [c for c in chars if c["name"].lower() != character.lower()]
        if len(keep) == len(chars):
            return await ok(inter, f"No character called '{character}'.")
        save_obligation(keep)
        await ok(inter, f"Removed **{character}**.")

    tree.add_command(destiny)
    tree.add_command(obligation)
