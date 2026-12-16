"""Session recaps (/recap) and the job / quest board (/job).

/recap  opens a form for your session notes. The bot turns them into a log entry in
        its own voice (needs ANTHROPIC_API_KEY; otherwise your notes are posted as
        written), shows you a private preview, and posts it to the recap channel when
        you press Post. Every recap is also saved to campaign/recaps/.

/job post <preset>       post a job / quest from campaign/jobs.yaml to the board channel
/job new                 write a one-off posting in a form
/job close <job> <how>   stamp a posting TAKEN, COMPLETE or EXPIRED
/job list                presets and what's been posted

Everything campaign-specific (the bot's personality, the log's name, what the board
is called) comes from campaign/settings.yaml, which setup.py writes for you.
"""

import asyncio
import datetime as dt
import json
import os
import re
import urllib.error
import urllib.request

import discord
from discord import app_commands

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"

# Filled in by register(): bot.py's helpers (importing bot.py here would run it twice).
_ctx = {}
DEFAULT_MODEL = "claude-sonnet-5-5"

STAMP_WORDS = {
    "taken": ("TAKEN", 0x3A6B35),
    "done": ("COMPLETE", 0x2B4F7A),
    "expired": ("EXPIRED", 0x555555),
}


def stamp(cfg, how):
    word, color = STAMP_WORDS[how]
    return f"{cfg.get('board_item', 'Job').upper()} {word}", color


def recap_prompt(cfg, system_name, header):
    """The system prompt for the AI write-up, built from settings.yaml."""
    name = cfg.get("bot_name", "BD-13")
    persona = (cfg.get("bot_persona") or "a helpful narrator who keeps the party's records").strip()
    campaign = cfg.get("campaign_name", "the campaign")
    lines = [
        f"You are {name}, {persona}. You are writing the {cfg.get('log_title', 'session log')} "
        f"after a session of {campaign}, a {system_name} tabletop roleplaying campaign.",
        "",
        "Write one log entry:",
        f"- Start with a header line exactly like: {header}",
        "- First person, past tense, 150 to 300 words, a few short paragraphs.",
        "- Use only the events in the GM's notes. Do not invent outcomes, names, places, loot or numbers. "
        f"You may add {name}'s opinions and small in-character asides.",
        "- Anything in the notes inside [square brackets] is GM-only. Leave it out completely and do not hint at it.",
    ]
    for rule in cfg.get("recap_rules") or []:
        lines.append(f"- {rule}")
    lines += [f"- End with one short line in {name}'s voice.",
              "- Plain text. No markdown headings, no bullet lists, no emoji."]
    return "\n".join(lines)


def header_line(cfg, session_no, title):
    parts = [cfg.get("log_title", "Session Log").upper()]
    if cfg.get("campaign_name"):
        parts.append(cfg["campaign_name"].upper())
    parts.append(f"SESSION {session_no}")
    if title:
        parts.append(title.upper())
    return " · ".join(parts)


# ---------------------------------------------------------------- storage --
def recaps_dir(campaign_dir):
    d = os.path.join(campaign_dir, "recaps")
    os.makedirs(d, exist_ok=True)
    return d


def save_recap(campaign_dir, session_no, title, text, notes):
    fp = os.path.join(recaps_dir(campaign_dir), f"session-{session_no:02d}.md")
    with open(fp, "w", encoding="utf-8") as f:
        f.write(f"# Session {session_no}{': ' + title if title else ''}\n\n")
        f.write(f"_Posted {dt.datetime.now():%Y-%m-%d %H:%M}_\n\n")
        f.write(text.strip() + "\n\n---\n\n## GM notes\n\n" + notes.strip() + "\n")
    return fp


# ---------------------------------------------------------------- drafting --
def _call_anthropic(api_key, model, system, user, max_tokens=900):
    body = json.dumps({
        "model": model,
        "max_tokens": max_tokens,
        "system": system,
        "messages": [{"role": "user", "content": user}],
    }).encode("utf-8")
    req = urllib.request.Request(ANTHROPIC_URL, data=body, method="POST", headers={
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    })
    with urllib.request.urlopen(req, timeout=60) as r:
        data = json.loads(r.read().decode("utf-8"))
    return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text").strip()


async def draft_recap(cfg, system_name, notes, session_no, title):
    """Return (text, error). Falls back to the notes when there's no key or the call fails."""
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        return None, "no ANTHROPIC_API_KEY set, so this is your notes as written"
    system = recap_prompt(cfg, system_name, header_line(cfg, session_no, title))
    notes = re.sub(r"\s*\[[^\]]*\]", "", notes)  # GM-only notes never leave your PC
    user = f"GM's notes for session {session_no}:\n\n{notes}"
    model = cfg.get("recap_model", DEFAULT_MODEL)
    try:
        text = await asyncio.to_thread(_call_anthropic, api_key, model, system, user)
        return (text or None), (None if text else "the draft came back empty")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        return None, f"Anthropic API error {e.code}: {detail}"
    except Exception as e:  # network, timeout
        return None, f"couldn't reach the Anthropic API ({e})"


def plain_recap(cfg, notes, session_no, title):
    stamp = header_line(cfg, session_no, title)
    cleaned = re.sub(r"\s*\[[^\]]*\]", "", notes).strip()  # drop GM-only [bracketed] notes
    return f"{stamp}\n\n{cleaned}"


# ---------------------------------------------------------------- posting --
async def post_as(bot, channel_name, npc_key, embeds, files=None):
    """Post embeds as an NPC (webhook) and return the message, or raise."""
    ch = bot.channel(channel_name)
    if ch is None:
        raise RuntimeError(f"channel #{channel_name} not found")
    if npc_key and npc_key in bot.npcs:
        wh = await bot.get_webhook(ch, npc_key)
        return await wh.send(username=bot.npcs[npc_key]["name"], embeds=embeds,
                             files=files or discord.utils.MISSING, wait=True)
    return await ch.send(embeds=embeds, files=files or None)


def recap_embeds(cfg, text, session_no, title):
    """One embed (Discord allows 4096 characters in a description; the forms cap at 4000)."""
    e = discord.Embed(description=text.strip()[:4096], color=0xC9A227)
    e.title = f"{cfg.get('log_title', 'Session Log')} · Session {session_no}" + (f" · {title}" if title else "")
    e.set_footer(text=f"Filed by {cfg.get('bot_name', 'BD-13')} · {dt.datetime.now():%Y-%m-%d}")
    return [e]


def job_embed(cfg, job, how=None):
    color = int(str(job.get("color", "#8E3B16")).lstrip("#"), 16)
    title = job.get("title", cfg.get("board_item", "Job"))
    e = discord.Embed(title=f"📜 {title}", description=(job.get("text") or "").strip()[:4000], color=color)
    for label, key in (("Reward", "pay"), ("Where", "where"), ("Objective", "cargo"), ("Deadline", "deadline"), ("Risk", "risk")):
        if job.get(key):
            e.add_field(name=label, value=str(job[key])[:1024], inline=key in ("pay", "where", "deadline", "risk"))
    terms = job.get("terms")
    if terms:
        if isinstance(terms, list):
            terms = "\n".join(f"• {t}" for t in terms)
        e.add_field(name="Terms", value=str(terms)[:1024], inline=False)
    if how:
        label, scolor = stamp(cfg, how)
        e.title = f"~~{title}~~ · {label}"
        e.color = scolor
        e.set_footer(text=f"{label.title()} · {dt.datetime.now():%Y-%m-%d}")
    else:
        e.set_footer(text=job.get("footer", cfg.get("board_footer", "React 📥 if your party wants this one.")))
    return e


# ---------------------------------------------------------------- UI --
class RecapModal(discord.ui.Modal, title="Session recap"):
    notes = discord.ui.TextInput(
        label="What happened? [brackets] = GM-only",
        style=discord.TextStyle.paragraph, max_length=4000,
        placeholder="Bullet points are fine. Who did what, what went wrong, what they got.")
    rtitle = discord.ui.TextInput(label="Title (optional)", required=False, max_length=60,
                                  placeholder="e.g. The Bridge at Dawn")
    number = discord.ui.TextInput(label="Session number", required=False, max_length=4)

    def __init__(self, bot, voice, default_no, notes_default=None, title_default=None):
        super().__init__()
        self.bot, self.voice = bot, voice
        self.number.default = str(default_no)
        if notes_default:
            self.notes.default = notes_default[:4000]
        if title_default:
            self.rtitle.default = title_default

    async def on_submit(self, inter: discord.Interaction):
        try:
            session_no = int(str(self.number.value).strip() or 0) or 1
        except ValueError:
            session_no = 1
        title = str(self.rtitle.value).strip()
        notes = str(self.notes.value)
        await inter.response.defer(ephemeral=True, thinking=True)
        text, err = (None, None)
        if self.voice == "persona":
            text, err = await draft_recap(self.bot.cfg, self.bot.system.name, notes, session_no, title)
        if not text:
            text = plain_recap(self.bot.cfg, notes, session_no, title)
        view = RecapPreview(self.bot, notes, text, session_no, title, self.voice)
        note = f"\n-# ⚠️ {err}" if err else ""
        await inter.followup.send(
            content=f"**Preview** (only you can see this). Post it to #{recap_channel(self.bot)}?{note}",
            embeds=recap_embeds(self.bot.cfg, text, session_no, title), view=view, ephemeral=True)


class EditRecapModal(discord.ui.Modal, title="Edit the log entry"):
    body = discord.ui.TextInput(label="Log entry", style=discord.TextStyle.paragraph, max_length=4000)

    def __init__(self, preview):
        super().__init__()
        self.preview = preview
        self.body.default = preview.text[:4000]

    async def on_submit(self, inter: discord.Interaction):
        self.preview.text = str(self.body.value)
        await inter.response.edit_message(
            embeds=recap_embeds(self.preview.bot.cfg, self.preview.text, self.preview.session_no, self.preview.title),
            view=self.preview)


def recap_channel(bot):
    return bot.cfg.get("recap_channel", "session-log")


class RecapPreview(discord.ui.View):
    def __init__(self, bot, notes, text, session_no, title, voice):
        super().__init__(timeout=1800)
        self.bot, self.notes, self.text = bot, notes, text
        self.session_no, self.title, self.voice = session_no, title, voice
        if voice != "persona" or not os.environ.get("ANTHROPIC_API_KEY"):
            self.remove_item(self.redraft)  # nothing to redraft without the API

    @discord.ui.button(label="Post", style=discord.ButtonStyle.success, emoji="📜")
    async def post(self, inter: discord.Interaction, _):
        await inter.response.defer(ephemeral=True)
        try:
            await post_as(self.bot, recap_channel(self.bot), self.bot.cfg.get("recap_npc"),
                          recap_embeds(self.bot.cfg, self.text, self.session_no, self.title))
        except Exception as e:
            return await inter.followup.send(f"⚠️ Couldn't post: {e}", ephemeral=True)
        fp = save_recap(_ctx["campaign"], self.session_no, self.title, self.text, self.notes)
        self.bot.state["session_number"] = max(self.bot.state.get("session_number", 0), self.session_no)
        _ctx["save_state"](self.bot.state)
        self.stop()
        await inter.edit_original_response(
            content=f"✅ Posted to #{recap_channel(self.bot)} and saved to `recaps/{os.path.basename(fp)}`.",
            view=None)

    @discord.ui.button(label="Redraft", style=discord.ButtonStyle.primary, emoji="🔁")
    async def redraft(self, inter: discord.Interaction, _):
        await inter.response.defer(ephemeral=True)
        text, err = await draft_recap(self.bot.cfg, self.bot.system.name, self.notes, self.session_no, self.title)
        if text:
            self.text = text
        note = f"\n-# ⚠️ {err}" if err else ""
        await inter.edit_original_response(
            content=f"**Preview** (only you can see this). Post it to #{recap_channel(self.bot)}?{note}",
            embeds=recap_embeds(self.bot.cfg, self.text, self.session_no, self.title), view=self)

    @discord.ui.button(label="Edit", style=discord.ButtonStyle.secondary, emoji="✏️")
    async def edit(self, inter: discord.Interaction, _):
        await inter.response.send_modal(EditRecapModal(self))

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.danger)
    async def cancel(self, inter: discord.Interaction, _):
        self.stop()
        await inter.response.edit_message(content="Recap discarded.", embeds=[], view=None)


class NewJobModal(discord.ui.Modal, title="New posting"):
    jtitle = discord.ui.TextInput(label="Title", max_length=80, placeholder="e.g. Escort the salt caravan")
    pay = discord.ui.TextInput(label="Reward", max_length=100, placeholder="e.g. 200 gold, half up front")
    where = discord.ui.TextInput(label="Where", max_length=100, required=False)
    text = discord.ui.TextInput(label="The pitch (in the NPC's voice)", style=discord.TextStyle.paragraph,
                                max_length=2000)
    terms = discord.ui.TextInput(label="Terms (one per line, optional)", style=discord.TextStyle.paragraph,
                                 required=False, max_length=800)

    def __init__(self, bot, fixer):
        super().__init__()
        self.bot, self.fixer = bot, fixer

    async def on_submit(self, inter: discord.Interaction):
        await inter.response.defer(ephemeral=True)
        key = re.sub(r"[^a-z0-9]+", "-", str(self.jtitle.value).lower()).strip("-")[:40] or "job"
        job = {
            "title": str(self.jtitle.value), "fixer": self.fixer, "pay": str(self.pay.value),
            "where": str(self.where.value) or None, "text": str(self.text.value),
            "terms": [t.strip() for t in str(self.terms.value).splitlines() if t.strip()] or None,
        }
        err = await post_job(self.bot, key, job)
        await inter.followup.send(err or f"📜 Posted **{job['title']}** to #{jobs_channel(self.bot)} (id `{key}`).",
                                  ephemeral=True)


def jobs_channel(bot):
    return bot.cfg.get("jobs_channel", "job-board")


async def post_job(bot, key, job):
    try:
        msg = await post_as(bot, job.get("channel") or jobs_channel(bot), job.get("fixer"), [job_embed(bot.cfg, job)])
    except Exception as e:
        return f"⚠️ Couldn't post: {e}"
    try:
        await msg.add_reaction("📥")
    except discord.HTTPException:
        pass
    bot.state.setdefault("jobs", {})[key] = {
        "status": "posted", "message_id": msg.id, "channel_id": msg.channel.id,
        "fixer": job.get("fixer"), "job": job, "posted": f"{dt.datetime.now():%Y-%m-%d %H:%M}",
    }
    _ctx["save_state"](bot.state)
    return None


# ---------------------------------------------------------------- commands --
def register(bot, tree, gm_only, ok, ac_npc, campaign_dir, load_yaml, save_state):
    _ctx.update(campaign=campaign_dir, save_state=save_state)

    def presets():
        return (load_yaml("jobs.yaml") or {}).get("jobs", {}) or {}

    @tree.command(name="recap", description="Write the session recap and post it to the log channel")
    @app_commands.describe(voice="Have the bot rewrite your notes in its voice, or post them as written")
    @app_commands.choices(voice=[app_commands.Choice(name=f"{bot.name}'s write-up (AI draft)"[:100], value="persona"),
                                 app_commands.Choice(name="My notes as written", value="plain")])
    @gm_only()
    async def recap(inter: discord.Interaction, voice: app_commands.Choice[str] = None):
        v = voice.value if voice else ("persona" if os.environ.get("ANTHROPIC_API_KEY") else "plain")
        lag = (discord.utils.utcnow() - inter.created_at).total_seconds()
        try:
            await inter.response.send_modal(RecapModal(bot, v, bot.state.get("session_number", 0) + 1))
            print(f"[recap] form opened ({lag:.1f}s after you pressed Enter)")
        except discord.NotFound:
            print(f"[recap] Discord had already given up: the command reached the bot {lag:.1f}s late "
                  f"(Discord allows 3s). Check the PC's clock and network, then try again.")

    job = app_commands.Group(name="job", description="Post and manage the job / quest board")

    async def ac_preset(inter, current):
        out = []
        for k, j in presets().items():
            status = (bot.state.get("jobs", {}).get(k) or {}).get("status")
            label = f"{k} · {j.get('title', '')}" + (f" [{status}]" if status else "")
            if current.lower() in label.lower():
                out.append(app_commands.Choice(name=label[:100], value=k))
        return out[:25]

    async def ac_posted(inter, current):
        out = []
        for k, rec in (bot.state.get("jobs") or {}).items():
            label = f"{k} · {rec['job'].get('title', '')} [{rec.get('status')}]"
            if current.lower() in label.lower():
                out.append(app_commands.Choice(name=label[:100], value=k))
        return out[-25:]

    @job.command(name="post", description="Post a prepared posting from jobs.yaml")
    @app_commands.autocomplete(name=ac_preset)
    @gm_only()
    async def job_post(inter: discord.Interaction, name: str):
        j = presets().get(name)
        if not j:
            return await ok(inter, f"No job called '{name}' in jobs.yaml.")
        await inter.response.defer(ephemeral=True)
        err = await post_job(bot, name, j)
        if err:
            return await ok(inter, err)
        gm = f"\n🔒 **GM note:** {j['gm_note'].strip()}" if j.get("gm_note") else ""
        await ok(inter, f"📜 Posted **{j.get('title')}** to #{j.get('channel') or jobs_channel(bot)}.{gm}")

    @job.command(name="new", description="Write a one-off posting in a form")
    @app_commands.describe(fixer="Which NPC is offering it")
    @app_commands.autocomplete(fixer=ac_npc)
    @gm_only()
    async def job_new(inter: discord.Interaction, fixer: str):
        if fixer not in bot.npcs:
            return await ok(inter, f"No NPC called '{fixer}'.")
        await inter.response.send_modal(NewJobModal(bot, fixer))

    @job.command(name="close", description="Stamp a posted job taken, done or expired")
    @app_commands.autocomplete(name=ac_posted)
    @app_commands.choices(how=[app_commands.Choice(name=v[0].title(), value=k) for k, v in STAMP_WORDS.items()])
    @gm_only()
    async def job_close(inter: discord.Interaction, name: str, how: app_commands.Choice[str]):
        rec = (bot.state.get("jobs") or {}).get(name)
        if not rec:
            return await ok(inter, f"No posted job '{name}'.")
        await inter.response.defer(ephemeral=True)
        embed = job_embed(bot.cfg, rec["job"], how=how.value)
        ch = bot.get_channel(rec["channel_id"])
        try:
            if rec.get("fixer") and rec["fixer"] in bot.npcs and ch is not None:
                wh = await bot.get_webhook(ch, rec["fixer"])
                await wh.edit_message(rec["message_id"], embed=embed)
            elif ch is not None:
                msg = await ch.fetch_message(rec["message_id"])
                await msg.edit(embed=embed)
        except discord.HTTPException as e:
            return await ok(inter, f"⚠️ Couldn't edit the post ({e}). Was it deleted?")
        rec["status"] = how.value
        save_state(bot.state)
        await ok(inter, f"🖋️ {rec['job'].get('title')} stamped **{stamp(bot.cfg, how.value)[0]}**.")

    @job.command(name="list", description="Job presets and posted jobs")
    @gm_only()
    async def job_list(inter: discord.Interaction):
        posted = bot.state.get("jobs") or {}
        lines = ["**Presets** (jobs.yaml)"]
        for k, j in presets().items():
            st = (posted.get(k) or {}).get("status", "not posted")
            lines.append(f"`{k}` · {j.get('title')} · {bot.npcs.get(j.get('fixer'), {}).get('name', j.get('fixer'))} · {st}")
        extra = [k for k in posted if k not in presets()]
        if extra:
            lines.append("\n**One-off jobs**")
            lines += [f"`{k}` · {posted[k]['job'].get('title')} · {posted[k].get('status')}" for k in extra]
        await ok(inter, "\n".join(lines)[:1900])

    tree.add_command(job)
