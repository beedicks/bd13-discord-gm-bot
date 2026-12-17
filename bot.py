"""BD-13: a GM console bot for any tabletop campaign on Discord.

Run setup.py first; it writes everything in campaign/. During a session (GM role only
unless noted):
  /join  /leave                 connect the bot to your voice channel
  /scene <name>                 run a scene preset (music, posts, tracker changes, sound)
  /scenes                       list scene presets
  /track <name> <action> [n]    any tracker (danger clocks, chases, countdowns...)
  /roll ...                     dice for your game system, posted to the table (anyone)
  /sfx <name>                   play a sound effect over the music
  /music stop|resume|volume     music controls
  /npc <name> <message>         post as an NPC, with their name and avatar
  /handout <name>               post a prepared handout
  /schedule                     list scheduled posts and their status
  /reload                       reload the YAML files after you edit them
  /soundboard-sync              upload short sfx clips to the server soundboard
  /autosfx on|off|status|test   sounds that play by themselves on other bots' dice rolls
  /recap                        session recap, optionally written up in the bot's voice (Claude API)
  /job post|new|close|list      postings on the job / quest board
  /voice [name]                 switch the Voice Box voice (also follows /npc and /scene)
Plus the extra commands of your game system (see systems/).
"""

import asyncio
import datetime as dt
import json
import os
import sys

import discord
import yaml
from discord import app_commands
from discord.ext import tasks

from mixer import Mixer, list_audio, AUDIO_EXT
import autosfx
import logbook
import systems
import voicelink

BASE = os.path.dirname(os.path.abspath(__file__))


def load_env(path=os.path.join(BASE, ".env")):
    """Read KEY=value lines from .env (written by setup.py) into the environment."""
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"'))


load_env()


class _Tee:
    """Mirror console output into bd13.log so problems can be read later."""
    def __init__(self, stream, path):
        self.stream = stream
        self.file = open(path, "a", encoding="utf-8", buffering=1)

    def isatty(self):
        return bool(getattr(self.stream, "isatty", lambda: False)())

    def write(self, data):
        try:
            self.stream.write(data)
        except Exception:
            pass
        self.file.write(data)

    def flush(self):
        try:
            self.stream.flush()
        except Exception:
            pass
        self.file.flush()


_LOG = os.path.join(BASE, "bd13.log")
sys.stdout = _Tee(sys.stdout, _LOG)
sys.stderr = _Tee(sys.stderr, _LOG)
print(f"\n===== BD-13 start {__import__('datetime').datetime.now():%Y-%m-%d %H:%M:%S} =====")
CAMPAIGN = os.path.join(BASE, "campaign")
STATE_FILE = os.path.join(BASE, "state.json")


def path_in_campaign(p):
    if not p:
        return None
    return p if os.path.isabs(p) else os.path.join(CAMPAIGN, p)


def load_yaml(name, default=None):
    fp = os.path.join(CAMPAIGN, name)
    if not os.path.isfile(fp):
        return default if default is not None else {}
    with open(fp, encoding="utf-8") as f:
        return yaml.safe_load(f) or (default if default is not None else {})


def load_state():
    if os.path.isfile(STATE_FILE):
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {"trackers": {}, "tracker_messages": {}, "posted": [], "scene": None}


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


class BD13(discord.Client):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True  # needed to read dice-roll posts (auto sfx)
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)
        self.state = load_state()
        self.reload_config()
        self.mixer = Mixer(
            music_volume=self.cfg.get("music_volume", 0.35),
            sfx_volume=self.cfg.get("sfx_volume", 0.8),
            fade_seconds=self.cfg.get("fade_seconds", 2.5),
        )
        self.vc = None
        self.scene_music = None
        self.webhook_cache = {}
        self._last_auto = 0.0

    # ------------------------------------------------------------ config --
    def reload_config(self):
        self.cfg = load_yaml("settings.yaml")
        self.scenes = load_yaml("scenes.yaml").get("scenes", {})
        self.npcs = load_yaml("npcs.yaml").get("npcs", {})
        self.trackers = load_yaml("trackers.yaml").get("trackers", {})
        self.handouts = load_yaml("handouts.yaml").get("handouts", {})
        self.schedule = load_yaml("schedule.yaml").get("posts", []) or []
        self.autosfx = load_yaml("autosfx.yaml") or {}
        self.system = systems.get(self.cfg.get("system"))
        if "autosfx_enabled" in self.state:
            self.autosfx["enabled"] = self.state["autosfx_enabled"]
        for name, tr in self.trackers.items():
            self.state["trackers"].setdefault(name, tr.get("start", tr.get("min", 0)))

    @property
    def name(self):
        return self.cfg.get("bot_name", "BD-13")

    @property
    def guild(self):
        return self.get_guild(int(self.cfg["guild_id"]))

    def channel(self, name):
        g = self.guild
        if g is None or not name:
            return None
        return discord.utils.get(g.text_channels, name=name)

    def sfx_files(self):
        folder = path_in_campaign(self.cfg.get("sfx_folder", "audio/sfx"))
        files = list_audio(folder)
        return {os.path.splitext(os.path.basename(f))[0]: f for f in files}

    # ------------------------------------------------------------ startup --
    async def setup_hook(self):
        register_commands(self)
        gid = discord.Object(id=int(self.cfg["guild_id"]))
        self.tree.copy_global_to(guild=gid)
        await self.tree.sync(guild=gid)
        self.scheduler.start()

    async def on_ready(self):
        print(f"{self.name} online as {self.user} in {self.guild.name if self.guild else '?'}"
              f" · game system: {self.system.name}")
        print("Commands are registered. Type /join in Discord to start.")
        await self.sync_own_avatar()

    async def sync_own_avatar(self):
        """Use the bot_avatar image (settings.yaml) as the bot's profile picture when it changes."""
        import hashlib
        fp = path_in_campaign(self.cfg.get("bot_avatar", "avatars/bot.png"))
        if not fp or not os.path.isfile(fp):
            return
        data = open(fp, "rb").read()
        digest = hashlib.sha1(data).hexdigest()
        if self.state.get("bot_avatar_sha1") == digest:
            return
        try:
            await self.user.edit(avatar=data)
            self.state["bot_avatar_sha1"] = digest
            save_state(self.state)
            print(f"[avatar] profile picture updated from {os.path.basename(fp)}")
        except discord.HTTPException as e:
            print(f"[avatar] Discord refused the new picture (try again in an hour): {e}")

    # ------------------------------------------------------------ auto sfx --
    async def on_message(self, message):
        rules = self.autosfx
        if not rules.get("enabled"):
            return
        if message.author.id == (self.user.id if self.user else 0):
            return
        if not (message.author.bot or message.webhook_id):
            return  # only other dice bots' posts, never players' chat
        if message.webhook_id and any(getattr(h, "id", None) == message.webhook_id
                                      for h in self.webhook_cache.values()):
            return  # our own NPC posts
        chans = rules.get("channels") or []
        if chans and getattr(message.channel, "name", None) not in chans:
            return
        text = autosfx.message_text(message)
        if not self.system.looks_like_roll(text):
            return
        picks = autosfx.choose(text, rules, self.system)
        if rules.get("log_rolls"):
            flat = " | ".join(text.split("\n"))[:300]
            print(f"[autosfx] roll by {message.author.name}: {flat} -> {[p[0] for p in picks] or 'no sound'}")
        if not picks or not (self.vc and self.vc.is_connected()):
            return
        now = asyncio.get_running_loop().time()
        if now - self._last_auto < float(rules.get("cooldown_seconds", 2)):
            return
        self._last_auto = now
        await self.play_picks(picks)

    async def play_picks(self, picks):
        waited = 0.0
        for name, delay in picks:
            if delay > waited:
                await asyncio.sleep(delay - waited)
                waited = delay
            self.play_named_sfx(name)

    # ------------------------------------------------------------ voice --
    async def ensure_voice(self, member=None):
        if self.vc and self.vc.is_connected():
            return True
        target = None
        if member and member.voice and member.voice.channel:
            target = member.voice.channel
        else:
            target = discord.utils.get(self.guild.voice_channels, name=self.cfg.get("voice_channel"))
        if target is None:
            return False
        self.vc = await target.connect(self_deaf=True)
        self.vc.play(self.mixer)
        return True

    # ------------------------------------------------------------ npc posts --
    async def get_webhook(self, channel, npc_key):
        cache_key = (channel.id, npc_key)
        if cache_key in self.webhook_cache:
            return self.webhook_cache[cache_key]
        npc = self.npcs[npc_key]
        hook_name = f"NPC {npc_key}"
        for wh in await channel.webhooks():
            if wh.name == hook_name and wh.user == self.user:
                self.webhook_cache[cache_key] = wh
                return wh
        avatar_bytes = None
        avatar = path_in_campaign(npc.get("avatar"))
        if avatar and os.path.isfile(avatar):
            with open(avatar, "rb") as f:
                avatar_bytes = f.read()
        wh = await channel.create_webhook(name=hook_name, avatar=avatar_bytes, reason=f"{self.name} NPC posts")
        self.webhook_cache[cache_key] = wh
        return wh

    async def refresh_npc_avatars(self):
        """After you swap avatar images, /reload calls this so webhooks pick them up."""
        for (cid, key), wh in list(self.webhook_cache.items()):
            npc = self.npcs.get(key)
            avatar = path_in_campaign(npc.get("avatar")) if npc else None
            if avatar and os.path.isfile(avatar):
                with open(avatar, "rb") as f:
                    try:
                        await wh.edit(avatar=f.read())
                    except discord.HTTPException:
                        pass

    async def post(self, channel_name, text=None, file=None, npc=None, embed_title=None, pin=False):
        ch = self.channel(channel_name)
        if ch is None:
            return f"channel #{channel_name} not found"
        files = []
        fp = path_in_campaign(file)
        if fp and os.path.isfile(fp):
            files.append(discord.File(fp))
        embed = None
        if embed_title:
            embed = discord.Embed(title=embed_title, description=text or "", color=0x8E3B16)
            text = None
            if files:
                embed.set_image(url=f"attachment://{os.path.basename(fp)}")
        if npc:
            if npc not in self.npcs:
                return f"unknown NPC '{npc}'"
            wh = await self.get_webhook(ch, npc)
            kwargs = dict(username=self.npcs[npc]["name"], wait=False)
            if text:
                kwargs["content"] = text
            if files:
                kwargs["files"] = files
            if embed:
                kwargs["embed"] = embed
            await wh.send(**kwargs)
        else:
            msg = await ch.send(content=text, files=files or None, embed=embed)
            if pin:
                try:
                    await msg.pin()
                except discord.HTTPException as e:
                    return f"posted, but couldn't pin it ({e})"
        return None

    # ------------------------------------------------------------ trackers --
    def tracker_level_info(self, name, value):
        tr = self.trackers[name]
        levels = tr.get("levels", {}) or {}
        info = levels.get(value) or levels.get(str(value)) or {}
        return info

    def tracker_music(self, name):
        """Highest level <= current that defines music, else None."""
        tr = self.trackers[name]
        value = self.state["trackers"].get(name, 0)
        scenes = tr.get("music_in_scenes")
        if scenes and self.state.get("scene") not in scenes:
            return None
        best = None
        for lvl, info in (tr.get("levels") or {}).items():
            lvl = int(lvl)
            if lvl <= value and info and info.get("music"):
                if best is None or lvl > best[0]:
                    best = (lvl, info["music"])
        return best[1] if best else None

    def apply_music(self):
        """Tracker music overrides scene music (first tracker with an override wins)."""
        override = None
        for name in self.trackers:
            m = self.tracker_music(name)
            if m:
                override = m
        target = path_in_campaign(override) if override else self.scene_music
        self.mixer.play_music(target)

    def tracker_embed(self, name):
        tr = self.trackers[name]
        value = self.state["trackers"].get(name, 0)
        lo, hi = tr.get("min", 0), tr.get("max", 5)
        info = self.tracker_level_info(name, value)
        cells = [tr.get("filled", "🟥") if i <= value else tr.get("empty", "⬛") for i in range(lo + 1, hi + 1)]
        bar = " ".join(cells)
        color = int(str(info.get("color", "#8E3B16")).lstrip("#"), 16)
        title = f"{tr.get('label', name.title())}: {value} · {info.get('name', '')}".strip(" ·")
        e = discord.Embed(title=title, description=bar, color=color)
        if info.get("effect"):
            e.add_field(name="Effect", value=info["effect"], inline=False)
        return e

    async def update_tracker_display(self, name, announce=True):
        tr = self.trackers[name]
        ch = self.channel(tr.get("channel") or self.cfg.get("table_channel"))
        if ch is None:
            return
        embed = self.tracker_embed(name)
        mid = self.state["tracker_messages"].get(name)
        msg = None
        if mid:
            try:
                msg = await ch.fetch_message(int(mid))
                await msg.edit(embed=embed)
            except discord.HTTPException:
                msg = None
        if msg is None:
            msg = await ch.send(embed=embed)
            self.state["tracker_messages"][name] = msg.id
            if tr.get("pin", True):
                try:
                    await msg.pin()
                except discord.HTTPException:
                    pass
        if announce:
            info = self.tracker_level_info(name, self.state["trackers"][name])
            if info.get("flavor"):
                await ch.send(f"*{info['flavor']}*")
        save_state(self.state)

    async def set_tracker(self, name, value, announce=True):
        tr = self.trackers[name]
        value = max(tr.get("min", 0), min(tr.get("max", 5), int(value)))
        old = self.state["trackers"].get(name, 0)
        self.state["trackers"][name] = value
        info = self.tracker_level_info(name, value)
        if value > old and info.get("sfx"):
            self.play_named_sfx(info["sfx"])
        self.apply_music()
        await self.update_tracker_display(name, announce=announce and value != old)
        return value

    def play_named_sfx(self, name):
        files = self.sfx_files()
        if name in files:
            gain = float(self.cfg.get("sfx_gain", {}).get(name, 1.0)) if isinstance(self.cfg.get("sfx_gain"), dict) else 1.0
            return self.mixer.play_sfx(files[name], gain)
        print(f"[sfx] '{name}' not found in sfx folder")
        return False

    # ------------------------------------------------------------ scenes --
    async def run_scene(self, key):
        sc = self.scenes[key]
        self.state["scene"] = key
        if "music" in sc:
            self.scene_music = path_in_campaign(sc["music"]) if sc["music"] else None
        for tname, action in (sc.get("trackers") or {}).items():
            if tname not in self.trackers:
                continue
            if action == "reset":
                await self.set_tracker(tname, self.trackers[tname].get("start", self.trackers[tname].get("min", 0)), announce=False)
            elif action == "show":
                await self.update_tracker_display(tname, announce=False)
            elif isinstance(action, int):
                await self.set_tracker(tname, action, announce=False)
        self.apply_music()
        if sc.get("sfx"):
            self.play_named_sfx(sc["sfx"])
        if sc.get("announce", True):
            ch = self.channel(self.cfg.get("table_channel"))
            if ch:
                e = discord.Embed(title=sc.get("title", key), description=sc.get("subtitle", ""), color=0x4A2412)
                if sc.get("location"):
                    e.set_footer(text=sc["location"])
                img = path_in_campaign(sc.get("image"))
                if img and os.path.isfile(img):
                    fname = os.path.basename(img)
                    e.set_image(url=f"attachment://{fname}")
                    await ch.send(embed=e, file=discord.File(img, filename=fname))
                else:
                    await ch.send(embed=e)
        errors = []
        for p in sc.get("posts") or []:
            if p.get("handout"):
                h = self.handouts.get(p["handout"])
                if not h:
                    errors.append(f"unknown handout {p['handout']}")
                    continue
                p = {**h, **{k: v for k, v in p.items() if k != "handout"}}
            err = await self.post(p.get("channel", self.cfg.get("table_channel")), p.get("text"), p.get("file"), p.get("npc"), p.get("title"))
            if err:
                errors.append(err)
        save_state(self.state)
        return errors

    # ------------------------------------------------------------ scheduler --
    @tasks.loop(seconds=30)
    async def scheduler(self):
        now = dt.datetime.now()
        for item in self.schedule:
            pid = item.get("id")
            if not pid or pid in self.state["posted"] or not item.get("enabled", True):
                continue
            try:
                when = dt.datetime.strptime(str(item["when"]), "%Y-%m-%d %H:%M")
            except (KeyError, ValueError):
                continue
            if when <= now:
                if item.get("handout"):
                    h = self.handouts.get(item["handout"], {})
                    item = {**h, **item}
                err = await self.post(item.get("channel"), item.get("text"), item.get("file"), item.get("npc"), item.get("title"))
                if err:
                    print(f"[schedule] {pid}: {err}")
                else:
                    print(f"[schedule] posted {pid}")
                self.state["posted"].append(pid)
                save_state(self.state)

    @scheduler.before_loop
    async def before_scheduler(self):
        await self.wait_until_ready()


# ====================================================================== commands
def register_commands(bot: BD13):
    tree = bot.tree

    @tree.error
    async def on_app_command_error(inter: discord.Interaction, error):
        if isinstance(error, app_commands.CheckFailure):
            return  # already told the user they aren't the GM
        print(f"[error] /{inter.command.name if inter.command else '?'}: {error}")
        try:
            msg = f"⚠️ Something went wrong: {error}"
            if inter.response.is_done():
                await inter.followup.send(msg, ephemeral=True)
            else:
                await inter.response.send_message(msg, ephemeral=True)
        except discord.HTTPException:
            pass

    def gm_only():
        async def predicate(inter: discord.Interaction):
            lag = (discord.utils.utcnow() - inter.created_at).total_seconds()
            if lag > 1.5:
                print(f"[lag] /{inter.command.name if inter.command else '?'} arrived {lag:.1f}s after it was sent")
            role = bot.cfg.get("gm_role", "Game Master")
            if isinstance(inter.user, discord.Member) and (
                discord.utils.get(inter.user.roles, name=role) or inter.user.guild_permissions.administrator
            ):
                return True
            await inter.response.send_message(f"Only the Game Master can use {bot.name}.", ephemeral=True)
            return False
        return app_commands.check(predicate)

    async def ok(inter, msg):
        if inter.response.is_done():
            await inter.followup.send(msg, ephemeral=True)
        else:
            await inter.response.send_message(msg, ephemeral=True)

    # --- autocompletes
    async def ac_scene(inter, current):
        return [app_commands.Choice(name=f"{k} · {v.get('title', '')}"[:100], value=k)
                for k, v in bot.scenes.items() if current.lower() in (k + v.get("title", "")).lower()][:25]

    async def ac_npc(inter, current):
        return [app_commands.Choice(name=v["name"], value=k) for k, v in bot.npcs.items()
                if current.lower() in (k + v["name"]).lower()][:25]

    async def ac_sfx(inter, current):
        return [app_commands.Choice(name=k, value=k) for k in sorted(bot.sfx_files()) if current.lower() in k.lower()][:25]

    async def ac_tracker(inter, current):
        return [app_commands.Choice(name=v.get("label", k), value=k) for k, v in bot.trackers.items()
                if current.lower() in k.lower()][:25]

    async def ac_handout(inter, current):
        return [app_commands.Choice(name=f"{k} · {v.get('title', '')}"[:100], value=k)
                for k, v in bot.handouts.items() if current.lower() in k.lower()][:25]

    # --- dice: /roll posts to the table and plays the matching sound
    async def after_roll(inter, msg, keys, why=None):
        who = inter.user.display_name
        text = f"**{who}**" + (f" · *{why}*" if why else "") + f"\n{msg}"
        ch = bot.channel(bot.cfg.get("table_channel"))
        if ch is not None and getattr(inter.channel, "id", None) != ch.id:
            await ch.send(text)
            await inter.response.send_message(f"Rolled in #{ch.name}.", ephemeral=True)
        else:
            await inter.response.send_message(text)
        if bot.autosfx.get("enabled", True) and bot.vc and bot.vc.is_connected():
            picks = autosfx.choose(why or "", bot.autosfx, bot.system, result_keys=keys)
            if picks:
                await bot.play_picks(picks)

    from types import SimpleNamespace
    ctx = SimpleNamespace(gm_only=gm_only, ok=ok, save_state=save_state, campaign=CAMPAIGN,
                          load_yaml=load_yaml, after_roll=after_roll)
    bot.system.register_roll(bot, tree, ctx)
    bot.system.register(bot, tree, ctx)

    # --- session log and job board (logbook.py)
    logbook.register(bot, tree, gm_only, ok, ac_npc, CAMPAIGN, load_yaml, save_state)
    voicelink.register(bot, tree, gm_only, ok, load_yaml)

    # --- voice
    @tree.command(name="join", description="The bot joins your voice channel")
    @gm_only()
    async def join(inter: discord.Interaction):
        await inter.response.defer(ephemeral=True)
        if await bot.ensure_voice(inter.user):
            await ok(inter, f"🔊 Connected to {bot.vc.channel.name}.")
        else:
            await ok(inter, "Join a voice channel first (or set voice_channel in settings.yaml).")

    @tree.command(name="leave", description="The bot leaves voice")
    @gm_only()
    async def leave(inter: discord.Interaction):
        if bot.vc:
            bot.mixer.stop_all()
            await bot.vc.disconnect()
            bot.vc = None
        await ok(inter, "👋 Disconnected.")

    # --- scenes
    @tree.command(name="scene", description="Run a scene preset")
    @app_commands.autocomplete(name=ac_scene)
    @gm_only()
    async def scene(inter: discord.Interaction, name: str):
        if name not in bot.scenes:
            return await ok(inter, f"No scene called '{name}'.")
        await inter.response.defer(ephemeral=True)
        await bot.ensure_voice(inter.user)
        errors = await bot.run_scene(name)
        msg = f"🎬 Scene: **{bot.scenes[name].get('title', name)}**"
        if bot.scenes[name].get("gm_note"):
            msg += f"\n> {bot.scenes[name]['gm_note']}"
        msg += await voicelink.on_scene(bot, name)
        if errors:
            msg += "\n⚠️ " + "; ".join(errors)
        await ok(inter, msg)

    @tree.command(name="scenes", description="List scene presets")
    @gm_only()
    async def scenes(inter: discord.Interaction):
        lines = [f"`{k}` · {v.get('title', '')}" for k, v in bot.scenes.items()]
        await ok(inter, "**Scenes**\n" + "\n".join(lines) if lines else "No scenes defined.")

    # --- trackers
    async def do_track(inter, name, action, value=None):
        if name not in bot.trackers:
            return await ok(inter, f"No tracker '{name}'.")
        await inter.response.defer(ephemeral=True)
        cur = bot.state["trackers"].get(name, 0)
        tr = bot.trackers[name]
        if action == "up":
            new = cur + (value or 1)
        elif action == "down":
            new = cur - (value or 1)
        elif action == "set":
            new = value if value is not None else cur
        elif action == "reset":
            new = tr.get("start", tr.get("min", 0))
        else:  # show
            await bot.update_tracker_display(name, announce=False)
            return await ok(inter, "Tracker posted.")
        v = await bot.set_tracker(name, new)
        info = bot.tracker_level_info(name, v)
        await ok(inter, f"{tr.get('label', name)} → **{v}** {info.get('name', '')}")


    @tree.command(name="track", description="Change any tracker")
    @app_commands.autocomplete(name=ac_tracker)
    @app_commands.choices(action=[app_commands.Choice(name=a, value=a) for a in ("up", "down", "set", "reset", "show")])
    @gm_only()
    async def track(inter: discord.Interaction, name: str, action: app_commands.Choice[str], value: int = None):
        await do_track(inter, name, action.value, value)

    # --- audio
    @tree.command(name="sfx", description="Play a sound effect")
    @app_commands.autocomplete(name=ac_sfx)
    @gm_only()
    async def sfx(inter: discord.Interaction, name: str):
        if not (bot.vc and bot.vc.is_connected()):
            await inter.response.defer(ephemeral=True)
            await bot.ensure_voice(inter.user)
        ok_ = bot.play_named_sfx(name)
        await ok(inter, f"🔉 {name}" if ok_ else f"No sound called '{name}'.")

    @tree.command(name="music", description="Music controls")
    @app_commands.choices(action=[app_commands.Choice(name=a, value=a) for a in ("stop", "resume", "volume")])
    @gm_only()
    async def music(inter: discord.Interaction, action: app_commands.Choice[str], percent: int = None):
        if action.value == "stop":
            bot.mixer.stop_music()
            return await ok(inter, "⏹️ Music fading out.")
        if action.value == "resume":
            bot.mixer.current_music_path = None
            bot.apply_music()
            return await ok(inter, "▶️ Music resumed.")
        if percent is None:
            return await ok(inter, f"Music volume is {int(bot.mixer.music_volume * 100)}%.")
        bot.mixer.music_volume = max(0, min(100, percent)) / 100
        await ok(inter, f"🔊 Music volume {percent}%.")

    # --- posts
    @tree.command(name="npc", description="Post as an NPC")
    @app_commands.autocomplete(name=ac_npc)
    @gm_only()
    async def npc(inter: discord.Interaction, name: str, message: str, channel: discord.TextChannel = None):
        if name not in bot.npcs:
            return await ok(inter, f"No NPC called '{name}'.")
        await inter.response.defer(ephemeral=True)
        if channel is not None:
            target_name = channel.name
        elif isinstance(inter.channel, discord.TextChannel):
            target_name = inter.channel.name
        else:  # voice-channel chat, thread, etc. -> table channel
            target_name = bot.cfg.get("table_channel")
        err = await bot.post(target_name, message, npc=name)
        if err:
            return await ok(inter, err)
        note = await voicelink.on_npc(bot, name)
        await ok(inter, f"💬 Posted as {bot.npcs[name]['name']} in #{target_name}." + note)

    @tree.command(name="handout", description="Post a prepared handout")
    @app_commands.autocomplete(name=ac_handout)
    @gm_only()
    async def handout(inter: discord.Interaction, name: str):
        h = bot.handouts.get(name)
        if not h:
            return await ok(inter, f"No handout '{name}'.")
        await inter.response.defer(ephemeral=True)
        err = await bot.post(h.get("channel", bot.cfg.get("table_channel")), h.get("text"), h.get("file"), h.get("npc"), h.get("title"), pin=bool(h.get("pin")))
        await ok(inter, err or f"📜 Posted {name}.")

    @tree.command(name="schedule", description="List scheduled posts")
    @gm_only()
    async def schedule(inter: discord.Interaction):
        lines = []
        for item in bot.schedule:
            status = "✅ posted" if item.get("id") in bot.state["posted"] else ("⏸️ disabled" if not item.get("enabled", True) else "⏳ waiting")
            lines.append(f"`{item.get('id')}` · {item.get('when')} · #{item.get('channel')} · {status}")
        await ok(inter, "\n".join(lines) or "Nothing scheduled.")

    @tree.command(name="reload", description="Reload the YAML files after editing")
    @gm_only()
    async def reload(inter: discord.Interaction):
        await inter.response.defer(ephemeral=True)
        bot.reload_config()
        await bot.refresh_npc_avatars()
        await ok(inter, f"♻️ Reloaded: {len(bot.scenes)} scenes, {len(bot.npcs)} NPCs, {len(bot.sfx_files())} sounds, {len(bot.schedule)} scheduled posts.")

    @tree.command(name="autosfx", description="Sounds that play by themselves on dice rolls")
    @app_commands.choices(action=[app_commands.Choice(name=a, value=a) for a in ("on", "off", "status", "test")])
    @app_commands.describe(text="For 'test': pretend roll text, e.g. 'attack with sword, natural 20'")
    @gm_only()
    async def autosfx_cmd(inter: discord.Interaction, action: app_commands.Choice[str], text: str = None):
        a = action.value
        if a in ("on", "off"):
            bot.autosfx["enabled"] = a == "on"
            bot.state["autosfx_enabled"] = a == "on"
            save_state(bot.state)
            await ok(inter, f"🎲🔉 Auto sound effects **{a}**.")
        elif a == "status":
            r = bot.autosfx
            sounds = bot.sfx_files()
            results = {**bot.system.result_sounds, **(r.get("result_sounds") or {})}
            missing = sorted(({x["sfx"] for x in r.get("action_rules", []) or []} |
                              {v for v in results.values() if v}) - set(sounds))
            await ok(inter, "\n".join([
                f"**Auto sfx:** {'✅ on' if r.get('enabled') else '⏸️ off'}",
                f"**Listening in:** {', '.join(r.get('channels') or []) or 'every channel'}",
                f"**Game system:** {bot.system.name}",
                f"**Rules:** {len(r.get('action_rules') or [])} action words, {len(results)} result sounds",
                f"**Voice:** {'✅' if bot.vc and bot.vc.is_connected() else '❌ not in voice (run /join)'}",
                f"**Missing sound files:** {', '.join(missing) or 'none'}",
            ]))
        else:
            sample = text or "attack: rolled 2 successes, 1 triumph, natural 20, critical"
            picks = autosfx.choose(sample, bot.autosfx, bot.system)
            if not (bot.vc and bot.vc.is_connected()):
                await inter.response.defer(ephemeral=True)
                await bot.ensure_voice(inter.user)
            names = ", ".join(p[0] for p in picks) or "no sound (no rule matched)"
            await ok(inter, f"🧪 `{sample}` → {names}")
            await bot.play_picks(picks)

    @tree.command(name="server-art", description="Set the server icon (and banner, if boosted) from campaign/server/")
    @gm_only()
    async def server_art(inter: discord.Interaction):
        await inter.response.defer(ephemeral=True)
        g = bot.guild
        icon = path_in_campaign("server/server-icon.png")
        banner = path_in_campaign("server/server-banner.png")
        kwargs, notes = {}, []
        if os.path.isfile(icon):
            kwargs["icon"] = open(icon, "rb").read()
        if os.path.isfile(banner):
            if "BANNER" in g.features:
                kwargs["banner"] = open(banner, "rb").read()
            else:
                notes.append("Banner skipped: the server needs Boost level 2 for a banner.")
        if not kwargs:
            return await ok(inter, "No images found in campaign/server/.")
        try:
            await g.edit(**kwargs)
            done = " and ".join(k for k in ("icon", "banner") if k in kwargs)
            await ok(inter, f"🖼️ Server {done} updated." + ("\n" + "\n".join(notes) if notes else ""))
        except discord.Forbidden:
            await ok(inter, f"{bot.name} needs the **Manage Server** permission to change the server icon.")

    @tree.command(name="status", description="Diagnostics: voice, FFmpeg, music")
    @gm_only()
    async def status(inter: discord.Interaction):
        import shutil
        ff = shutil.which("ffmpeg")
        vc = bot.vc
        connected = bool(vc and vc.is_connected())
        playing = bool(vc and vc.is_playing())
        layer = bot.mixer.music
        lines = [
            f"**FFmpeg:** {ff or '❌ NOT FOUND on PATH'}",
            f"**Voice:** {'✅ connected to ' + vc.channel.name if connected else '❌ not connected (run /join)'}",
            f"**Audio player running:** {'✅' if playing else '❌'}",
            f"**Game system:** {bot.system.name}",
            f"**Scene:** {bot.state.get('scene') or 'none'}",
            f"**Music path:** {bot.mixer.current_music_path or 'none'}",
            f"**Music files in bed:** {len(layer.files) if layer else 0}",
            f"**Music volume:** {int(bot.mixer.music_volume * 100)}%",
            f"**discord.py:** {discord.__version__}",
            f"**Audio frames sent:** {bot.mixer.frames_sent} (with sound: {bot.mixer.loud_frames}, current peak {bot.mixer.last_peak})",
        ]
        conn = getattr(vc, "_connection", None) if vc else None
        if conn is not None:
            ds = getattr(conn, "dave_session", None)
            ver = getattr(conn, "dave_protocol_version", None)
            lines.append(f"**Voice encryption (DAVE):** {'✅ active' if ds else '❌ no session'} (protocol {ver})")
        try:
            import davey
            lines.append(f"**davey (voice encryption):** ✅ {getattr(davey, '__version__', '')}")
        except ImportError:
            lines.append("**davey (voice encryption):** ❌ missing (pip install davey)")
        try:
            import nacl  # noqa
            lines.append("**PyNaCl:** ✅")
        except ImportError:
            lines.append("**PyNaCl:** ❌ missing (pip install PyNaCl)")
        await ok(inter, "\n".join(lines))

    @tree.command(name="reset-session", description="Reset trackers and scene; optionally clear the bot's messages")
    @app_commands.describe(clear_messages="Also delete bot and NPC posts in the table and handout channels (last 200 messages)")
    @gm_only()
    async def reset_session(inter: discord.Interaction, clear_messages: bool = False):
        await inter.response.defer(ephemeral=True)
        bot.mixer.stop_music()
        bot.scene_music = None
        bot.state["scene"] = None
        # remove tracker cards and reset values
        for tname, tr in bot.trackers.items():
            bot.state["trackers"][tname] = tr.get("start", tr.get("min", 0))
            mid = bot.state["tracker_messages"].pop(tname, None)
            ch = bot.channel(tr.get("channel") or bot.cfg.get("table_channel"))
            if mid and ch:
                try:
                    msg = await ch.fetch_message(int(mid))
                    await msg.delete()
                except discord.HTTPException:
                    pass
        save_state(bot.state)
        removed = 0
        if clear_messages:
            names = {bot.cfg.get("table_channel")}
            for h in bot.handouts.values():
                if h.get("channel"):
                    names.add(h["channel"])
            for keep in bot.cfg.get("reset_keep_channels") or []:
                names.discard(keep)
            hook_ids = {wh.id for wh in bot.webhook_cache.values()}

            def mine(m):
                return m.author.id == bot.user.id or (m.webhook_id is not None and (m.webhook_id in hook_ids or str(m.author.name) in {n["name"] for n in bot.npcs.values()}))

            for n in names:
                ch = bot.channel(n)
                if ch is None:
                    continue
                try:
                    deleted = await ch.purge(limit=200, check=mine)
                    removed += len(deleted)
                except discord.HTTPException as e:
                    print(f"[reset] could not clear #{n}: {e}")
        msg = "🔄 Session reset: trackers back to start, scene cleared, music stopped."
        if clear_messages:
            msg += f" Deleted {removed} bot and NPC messages."
        await ok(inter, msg)

    @tree.command(name="soundboard-sync", description="Upload short sfx clips to the server soundboard")
    @gm_only()
    async def soundboard_sync(inter: discord.Interaction):
        await inter.response.defer(ephemeral=True)
        existing = {s.name for s in getattr(bot.guild, "soundboard_sounds", [])}
        added, skipped = [], []
        for name, fp in bot.sfx_files().items():
            if name in existing:
                continue
            if not fp.lower().endswith((".mp3", ".ogg")) or os.path.getsize(fp) > 512 * 1024:
                skipped.append(name)
                continue
            try:
                with open(fp, "rb") as f:
                    await bot.guild.create_soundboard_sound(name=name[:32], sound=f.read(), volume=0.8)
                added.append(name)
            except discord.HTTPException as e:
                skipped.append(f"{name} ({e.text[:40] if e.text else e.status})")
        msg = f"Added: {', '.join(added) or 'none'}"
        if skipped:
            msg += f"\nSkipped (must be .mp3/.ogg, under 512 KB, about 5 seconds max): {', '.join(skipped)}"
        await ok(inter, msg)


def single_instance():
    """Refuse to start a second copy (two copies = double sounds and double posts)."""
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", 47813))
    except OSError:
        sys.exit("BD-13 is already running in another window. Close that one first.")
    return s  # keep the socket open for as long as BD-13 runs


def main():
    _lock = single_instance()  # noqa: F841
    token = os.environ.get("BD13_TOKEN") or os.environ.get("DISCORD_TOKEN")
    if not token:
        sys.exit("No bot token found. Run setup.py (it saves the token in .env), or set BD13_TOKEN.")
    bot = BD13()
    if not str(bot.cfg.get("guild_id", "")).strip().isdigit():
        sys.exit("No Discord server ID in campaign/settings.yaml yet. Run setup.py (it fills it in), "
                 "or paste your server ID into guild_id by hand.")
    import logging
    bot.run(token, log_handler=logging.StreamHandler(sys.stderr), log_level=logging.INFO)


if __name__ == "__main__":
    main()
