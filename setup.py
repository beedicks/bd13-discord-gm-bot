#!/usr/bin/env python3
"""BD-13 setup wizard: one place to set up a campaign, from Discord to voices.

    py -3 setup.py              walk through everything (or pick one part from the menu)
    py -3 setup.py --defaults   write a ready-to-edit starter campaign without asking anything

It asks plain questions and writes the files in campaign/ for you. You can run it
again any time; it keeps what you already set up and only changes what you pick.
"""

import argparse
import asyncio
import os
import re
import shutil
import subprocess
import sys

import yaml

BASE = os.path.dirname(os.path.abspath(__file__))
CAMPAIGN = os.path.join(BASE, "campaign")
PRESETS = os.path.join(BASE, "presets")
ENV_FILE = os.path.join(BASE, ".env")
sys.path.insert(0, BASE)

import systems  # noqa: E402

# Permissions BD-13 asks for when you invite it (see invite_url).
PERMISSIONS = {
    "Manage Channels": 1 << 4, "Add Reactions": 1 << 6, "View Channels": 1 << 10,
    "Send Messages": 1 << 11, "Manage Messages": 1 << 13, "Embed Links": 1 << 14,
    "Attach Files": 1 << 15, "Read Message History": 1 << 16, "Connect": 1 << 20,
    "Speak": 1 << 21, "Manage Roles": 1 << 28, "Manage Webhooks": 1 << 29,
    "Create Expressions": 1 << 43,
}

INPUT = input  # tests swap this for scripted answers


# ===================================================================== console --
def _ansi():
    if os.name == "nt":
        os.system("")  # turns on colour codes in the Windows console
    return bool(getattr(sys.stdout, "isatty", lambda: False)())


COLOR = _ansi()


def c(text, code):
    return f"\033[{code}m{text}\033[0m" if COLOR else text


def title(text):
    print("\n" + c("━" * 64, "90"))
    print(c(f"  {text}", "1;36"))
    print(c("━" * 64, "90"))


def say(text=""):
    print(text)


def tip(text):
    print(c(f"  ▸ {text}", "90"))


def ask(prompt, default=None, required=False):
    hint = f" [{default}]" if default not in (None, "") else ""
    while True:
        ans = INPUT(c(f"? {prompt}{hint}: ", "1")).strip()
        if not ans and default is not None:
            return str(default)
        if ans or not required:
            return ans
        say("  Please type an answer.")


def ask_yes(prompt, default=True):
    d = "Y/n" if default else "y/N"
    while True:
        ans = INPUT(c(f"? {prompt} ({d}): ", "1")).strip().lower()
        if not ans:
            return default
        if ans in ("y", "yes"):
            return True
        if ans in ("n", "no"):
            return False


def ask_int(prompt, default, lo, hi):
    while True:
        ans = ask(prompt, default)
        try:
            n = int(ans)
            if lo <= n <= hi:
                return n
        except ValueError:
            pass
        say(f"  A number from {lo} to {hi}, please.")


def choose(prompt, options, default=None):
    """options: list of (key, label, description). Returns the chosen key."""
    say(c(f"? {prompt}", "1"))
    for i, (key, label, desc) in enumerate(options, 1):
        mark = c(" (default)", "90") if key == default else ""
        say(f"   {i}. {label}{mark}")
        if desc:
            say(c(f"      {desc}", "90"))
    keys = [o[0] for o in options]
    dnum = keys.index(default) + 1 if default in keys else None
    while True:
        ans = INPUT(c(f"  Pick 1-{len(options)}" + (f" [{dnum}]" if dnum else "") + ": ", "1")).strip()
        if not ans and dnum:
            return default
        if ans.isdigit() and 1 <= int(ans) <= len(options):
            return keys[int(ans) - 1]
        if ans in keys:
            return ans


def slug(text):
    s = re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")
    return s or "item"


def pause(text="Press Enter when you're done"):
    INPUT(c(f"  {text}...", "90"))


# ======================================================================= files --
HEADERS = {
    "settings.yaml": "BD-13 settings · written by setup.py, safe to edit. Restart the bot (or /reload) after editing.",
    "npcs.yaml": "NPCs · /npc <key> <message> posts as them. avatar: a square PNG/JPG in campaign/avatars/.",
    "voices.yaml": "Voice Box voices · one button per voice. See presets/voices.yaml for more recipes.",
    "scenes.yaml": "Scenes · /scene <key>. music: a folder under campaign/ (several files = shuffled playlist).",
    "trackers.yaml": "Trackers · pinned cards like danger clocks or chases. /track <name> up|down|set|reset|show",
    "autosfx.yaml": "Auto sound effects · sounds for other dice bots' rolls and for /roll. /reload after editing.",
    "handouts.yaml": "Handouts · /handout <key> posts one. file: an image or PDF under campaign/handouts/.",
    "schedule.yaml": "Scheduled posts · posted automatically between sessions while the bot is running.",
    "jobs.yaml": "Job / quest board · /job post <key>. fixer: the NPC key who offers it.",
}

VOICE_EFFECT_HELP = """#  Effects (all settings optional):
#    PitchShift: semitones (-12 deep ... +12 high; stay within ±7)
#    HighpassFilter / LowpassFilter: cutoff_frequency_hz
#    LowShelfFilter / HighShelfFilter: cutoff_frequency_hz, gain_db
#    PeakFilter: cutoff_frequency_hz, gain_db, q        (900-1500 Hz boost = nasal)
#    Distortion: drive_db       Bitcrush: bit_depth (16 clean ... 6 crunchy)
#    Chorus / Phaser: rate_hz, depth, mix               Reverb: room_size, wet_level, dry_level
#    Delay: delay_seconds, feedback, mix (5-10 ms with feedback = metallic)
#    Compressor: threshold_db, ratio                    Gain: gain_db
#    RingMod: freq_hz, mix (robot buzz)   Static: amount, crackle (radio)   Clipping: threshold_db
#  key: the number key that selects the voice in the Voice Box window.
#  npcs: [key, ...] makes /npc <key> use this voice (an NPC whose key matches a voice needs none).
"""


def cpath(name):
    return os.path.join(CAMPAIGN, name)


def load(name, default=None):
    fp = cpath(name)
    if not os.path.isfile(fp):
        return default if default is not None else {}
    with open(fp, encoding="utf-8") as f:
        return yaml.safe_load(f) or (default if default is not None else {})


def preset(name):
    with open(os.path.join(PRESETS, name), encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def write(name, data, extra_header=""):
    os.makedirs(CAMPAIGN, exist_ok=True)
    with open(cpath(name), "w", encoding="utf-8", newline="\n") as f:
        f.write("# " + "─" * 61 + "\n")
        f.write(f"#  {HEADERS.get(name, name)}\n")
        if extra_header:
            f.write(extra_header)
        f.write("# " + "─" * 61 + "\n")
        yaml.safe_dump(data, f, sort_keys=False, allow_unicode=True, width=100)


def read_env():
    out = {}
    if os.path.isfile(ENV_FILE):
        with open(ENV_FILE, encoding="utf-8") as f:
            for line in f:
                if "=" in line and not line.strip().startswith("#"):
                    k, v = line.strip().split("=", 1)
                    out[k] = v
    return out


def write_env(values):
    env = read_env()
    env.update({k: v for k, v in values.items() if v})
    with open(ENV_FILE, "w", encoding="utf-8", newline="\n") as f:
        f.write("# Secrets for BD-13. Never share this file or commit it to GitHub.\n")
        for k, v in env.items():
            f.write(f"{k}={v}\n")


def placeholder(folder, text):
    os.makedirs(folder, exist_ok=True)
    fp = os.path.join(folder, "WHAT_GOES_HERE.txt")
    if not os.path.isfile(fp):
        with open(fp, "w", encoding="utf-8") as f:
            f.write(text + "\n")


def copy_image(src, key):
    """Copy a picture into campaign/avatars/<key>.png (squared and resized if Pillow is installed)."""
    src = src.strip().strip('"')
    if not os.path.isfile(src):
        say(c(f"  Can't find {src}; skipping the picture (you can add it later).", "33"))
        return None
    dest_rel = f"avatars/{key}.png"
    dest = cpath(dest_rel)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    try:
        from PIL import Image
        im = Image.open(src).convert("RGBA")
        side = min(im.size)
        left, top = (im.width - side) // 2, (im.height - side) // 2
        im.crop((left, top, left + side, top + side)).resize((512, 512)).save(dest)
    except Exception:
        shutil.copy(src, dest)
    return dest_rel


# ================================================================ requirements --
def step_requirements():
    title("Step 0 · Checking what's installed")
    missing = []
    for mod, pkg in (("discord", "discord.py[voice]"), ("nacl", "PyNaCl"), ("yaml", "pyyaml")):
        try:
            __import__(mod)
        except ImportError:
            missing.append(pkg)
    if missing:
        say(f"Missing Python packages: {', '.join(missing)}")
        if ask_yes("Install everything in requirements.txt now?"):
            subprocess.call([sys.executable, "-m", "pip", "install", "-r", os.path.join(BASE, "requirements.txt")])
    else:
        say("✅ Python packages are installed.")
    if shutil.which("ffmpeg"):
        say("✅ FFmpeg found (needed for music and sounds).")
    else:
        say(c("⚠️  FFmpeg not found. Music and sounds need it.", "33"))
        tip("Windows: run install_bd13.bat, or in PowerShell: winget install Gyan.FFmpeg")
        tip("macOS: brew install ffmpeg     Linux: sudo apt install ffmpeg")


# ===================================================================== discord --
def invite_url(app_id):
    perms = sum(PERMISSIONS.values())
    return (f"https://discord.com/oauth2/authorize?client_id={app_id}"
            f"&permissions={perms}&scope=bot+applications.commands")


async def _with_client(token, fn):
    import discord
    client = discord.Client(intents=discord.Intents.none())
    try:
        await client.login(token)
        return await fn(client)
    finally:
        await client.close()


def run_discord(token, fn):
    try:
        return asyncio.run(_with_client(token, fn))
    except Exception as e:  # LoginFailure, HTTP errors
        say(c(f"  Discord said: {e}", "31"))
        return None


async def _app_and_guilds(client):
    app = await client.application_info()
    guilds = [g async for g in client.fetch_guilds(limit=100)]
    flags = getattr(app, "flags", None)
    content = bool(flags and (getattr(flags, "gateway_message_content", False)
                              or getattr(flags, "gateway_message_content_limited", False)))
    return app.id, app.name, [(g.id, g.name) for g in guilds], content


def step_discord(cfg):
    title("Step 2 · Your Discord bot")
    say("BD-13 runs as your own Discord bot, so first you make one. It takes about 3 minutes.")
    token = read_env().get("BD13_TOKEN", "")
    if token and ask_yes("A bot token is already saved. Keep using it?"):
        pass
    else:
        say("""
  1. Open https://discord.com/developers/applications and click **New Application**.
     Name it whatever your bot should be called (you can change it later).
  2. Left menu → **Bot**. Under *Privileged Gateway Intents*, turn ON
     **Message Content Intent** (lets the bot hear other dice bots) and press Save.
  3. On the same page press **Reset Token**, then **Copy**.""")
        tip("The token is a password for your bot. It's saved only in the .env file on this PC.")
        token = ask("Paste the bot token here", required=True)
    info = run_discord(token, _app_and_guilds)
    if not info:
        say("That token didn't work. Copy it again from the Bot page (Reset Token) and rerun this step.")
        return cfg
    app_id, app_name, guilds, content = info
    write_env({"BD13_TOKEN": token})
    say(f"✅ Connected as **{app_name}**.")
    if not content:
        say(c("⚠️  Message Content Intent looks off. Auto sound effects for other dice bots need it.", "33"))
        tip("Developer Portal → your app → Bot → Message Content Intent → Save.")
    if not guilds:
        say("\nNow invite the bot to your server. Open this link, pick your server and press Authorize:")
        say(c(f"  {invite_url(app_id)}", "4"))
        pause("Press Enter after you've invited it")
        info = run_discord(token, _app_and_guilds)
        guilds = info[2] if info else []
        if not guilds:
            say("The bot isn't in a server yet. Invite it with the link above, then rerun this step.")
            return cfg
    if len(guilds) == 1:
        gid, gname = guilds[0]
    else:
        gid = int(choose("Which server is this campaign for?", [(str(i), n, "") for i, n in guilds],
                         default=str(cfg.get("guild_id") or guilds[0][0])))
        gname = dict(guilds)[gid]
    cfg["guild_id"] = str(gid)
    say(f"✅ Server: **{gname}**")
    tip(f"Need to invite it to another server later? {invite_url(app_id)}")
    if ask_yes("Create the channels and Game Master role for you?"):
        step_channels(token, cfg)
    return cfg


async def _make_channels(client, cfg, plan):
    import discord
    guild = await client.fetch_guild(int(cfg["guild_id"]))
    existing = await guild.fetch_channels()
    by_name = {ch.name: ch for ch in existing}
    made = []
    cat = by_name.get(plan["category"])
    if cat is None or not isinstance(cat, discord.CategoryChannel):
        cat = await guild.create_category(plan["category"], reason="BD-13 setup")
        made.append(f"category {plan['category']}")
    for name, topic in plan["text"]:
        if name not in by_name:
            await guild.create_text_channel(name, category=cat, topic=topic, reason="BD-13 setup")
            made.append(f"#{name}")
    if plan["voice"] not in by_name:
        await guild.create_voice_channel(plan["voice"], category=cat, reason="BD-13 setup")
        made.append(f"🔊 {plan['voice']}")
    roles = await guild.fetch_roles()
    if not any(r.name == cfg["gm_role"] for r in roles):
        await guild.create_role(name=cfg["gm_role"], colour=discord.Colour.gold(), mentionable=True,
                                reason="BD-13 setup")
        made.append(f"role @{cfg['gm_role']}")
    return made


def step_channels(token, cfg):
    camp = cfg.get("campaign_name") or ask("Campaign name (used for the channel category)", "My Campaign")
    cfg["campaign_name"] = camp
    cfg["table_channel"] = slug(ask("Main table channel (scenes, dice, NPC chatter)", cfg.get("table_channel", "the-table")))
    cfg["recap_channel"] = slug(ask("Session recap channel", cfg.get("recap_channel", "session-log")))
    cfg["jobs_channel"] = slug(ask("Job / quest board channel", cfg.get("jobs_channel", "job-board")))
    cfg["voice_channel"] = ask("Voice channel for the game", cfg.get("voice_channel", "Game Night"))
    cfg["gm_role"] = ask("Name of the GM role", cfg.get("gm_role", "Game Master"))
    plan = {
        "category": camp,
        "text": [(cfg["table_channel"], "Scenes, dice and NPCs. BD-13 posts here."),
                 (cfg["recap_channel"], "Session recaps."),
                 (cfg["jobs_channel"], "Jobs and quests on offer. React 📥 to take one.")],
        "voice": cfg["voice_channel"],
    }
    made = run_discord(token, lambda client: _make_channels(client, cfg, plan))
    if made is None:
        say("Couldn't create them. Check that the bot has Manage Channels and Manage Roles, then rerun.")
    elif made:
        say("✅ Created: " + ", ".join(made))
    else:
        say("✅ Everything already existed.")
    tip(f"Give yourself the @{cfg['gm_role']} role (Server Settings → Members). Server admins can use BD-13 either way.")


# ======================================================================= system --
def step_system(cfg, autosfx):
    title("Step 3 · Game system and genre")
    opts = [(k, cls.name, cls.blurb) for k, cls in systems.SYSTEMS.items()]
    cfg["system"] = choose("Which rules do you play?", opts, default=cfg.get("system", "generic"))
    sysobj = systems.get(cfg["system"])
    genres = preset("genres.yaml")["genres"]
    gopts = [(k, g["label"], "") for k, g in genres.items()]
    genre = choose("What genre? (picks which words in a roll trigger action sounds)", gopts,
                   default=cfg.get("genre", "fantasy"))
    cfg["genre"] = genre
    autosfx.update({
        "enabled": True,
        "channels": [cfg.get("table_channel", "the-table")],
        "cooldown_seconds": 2,
        "log_rolls": False,
        "action_rules": genres[genre]["action_rules"],
        "result_sounds": dict(sysobj.result_sounds),
        "result_delay_ms": 700,
    })
    say(f"✅ {sysobj.name} · {genres[genre]['label']}")
    if sysobj.results:
        tip("Result stings: " + ", ".join(f"{lbl} → {sysobj.result_sounds.get(k, 'none')}"
                                          for k, (lbl, _) in sysobj.results.items()))
    tip("Players can roll with /roll, or keep using Avrae / RPG Sessions: BD-13 listens to those too.")
    return cfg, autosfx


# ====================================================================== persona --
def step_persona(cfg, npcs):
    title("Step 1 · Your campaign and the bot's personality")
    cfg["campaign_name"] = ask("Campaign name", cfg.get("campaign_name", "My Campaign"))
    cfg["bot_name"] = ask("What should the bot be called in-game?", cfg.get("bot_name", "BD-13"))
    say("Describe its personality in one sentence. It writes your recaps in this voice.")
    tip("e.g. 'a grumpy old droid who keeps the ship's records', 'the tavern's gossiping bard',"
        " 'a weary archivist of the Arcane College'")
    cfg["bot_persona"] = ask("Personality", cfg.get("bot_persona",
                                                     "a dry-witted old chronicler who has seen too many adventurers make bad decisions"))
    cfg["log_title"] = ask("What are the recaps called?", cfg.get("log_title", "Session Log"))
    cfg["board_item"] = ask("What's on the board: jobs, quests, contracts, bounties? (one, singular)",
                            cfg.get("board_item", "Quest"))
    pic = ask("Picture for the bot (path to an image, or Enter to skip)", "")
    avatar = copy_image(pic, "bot") if pic else None
    entry = npcs.setdefault("bot", {})
    entry["name"] = cfg["bot_name"]
    if avatar:
        entry["avatar"] = avatar
        cfg["bot_avatar"] = avatar
    entry.setdefault("avatar", "avatars/bot.png")
    cfg["recap_npc"] = "bot"
    secret = ask("Anything recaps must never reveal? (e.g. 'who the traitor is'; Enter to skip)", "")
    if secret:
        cfg["recap_rules"] = [f"Never mention or hint at {secret}, even if the notes do outside [brackets]."]
    say(f"✅ {cfg['bot_name']} is ready to run {cfg['campaign_name']}.")
    return cfg, npcs


def step_ai(cfg):
    title("Step 4 · AI recaps (optional)")
    say("With an Anthropic API key, /recap turns your rough notes into a write-up in the bot's voice.")
    say("Without one, /recap posts your notes as written. Either way works.")
    if ask_yes("Add an Anthropic API key now?", default=False):
        tip("Get one at https://console.anthropic.com → API Keys. It's saved only in .env on this PC.")
        key = ask("Paste the API key", required=True)
        write_env({"ANTHROPIC_API_KEY": key})
        cfg["recap_model"] = ask("Model", cfg.get("recap_model", "claude-sonnet-5-5"))
        say("✅ AI recaps on.")
    return cfg


# ========================================================================= npcs --
def step_npcs(npcs):
    title("Step 5 · NPCs")
    say("Each NPC can post in Discord under their own name and picture, and can get their own voice.")
    others = {k: v for k, v in npcs.items() if k != "bot"}
    if others:
        say("Already set up: " + ", ".join(v["name"] for v in others.values()))
    while ask_yes("Add an NPC?", default=not others):
        name = ask("NPC's name (as players see it)", required=True)
        key = slug(ask("Short key for commands, like /npc <key>", slug(name.split()[0])))
        entry = {"name": name, "avatar": f"avatars/{key}.png"}
        pic = ask("Picture (path to an image, or Enter to skip)", "")
        if pic:
            entry["avatar"] = copy_image(pic, key) or entry["avatar"]
        npcs[key] = entry
        others[key] = entry
        say(f"  ✅ {name} → /npc {key} Hello there.")
    placeholder(cpath("avatars"), "Square PNG/JPG portraits, one per NPC, named like the avatar: lines in npcs.yaml.")
    return npcs


# ======================================================================= voices --
def _preview(effects, pre, post):
    try:
        import numpy as np
        import sounddevice as sd
        from voicefx import make_chain
    except Exception as e:
        say(c(f"  Preview needs the Voice Box libraries ({e}). Run start_voicebox.bat once first.", "33"))
        return
    sr = 48000
    say(c("  🎙️  Recording 4 seconds. Say something in character now...", "1"))
    rec = sd.rec(int(4 * sr), samplerate=sr, channels=1, dtype="float32")
    sd.wait()
    x = np.ascontiguousarray(rec[:, 0])[None, :]
    chain = make_chain(list(pre) + list(effects) + list(post))
    out = np.concatenate([chain.process(x[:, i:i + 480], sr) for i in range(0, x.shape[1], 480)], axis=1)
    say("  🔊 Playing it back...")
    sd.play(np.clip(out[0], -1, 1), sr)
    sd.wait()


def _with_pitch(effects, semis):
    effects = [dict(e) for e in effects]
    for e in effects:
        if "PitchShift" in e:
            e["PitchShift"] = {"semitones": semis}
            return effects
    return [{"PitchShift": {"semitones": semis}}] + effects


def step_voices(npcs, voices):
    title("Step 6 · NPC voices (the Voice Box)")
    say("The Voice Box changes your mic live in Discord: click an NPC and you sound like them.")
    tip("Needs the free VB-Audio Virtual Cable: https://vb-audio.com/Cable/ (the README explains the Discord settings).")
    lib = preset("voices.yaml")["presets"]
    voices.setdefault("pre", [{"NoiseGate": {"threshold_db": -48, "ratio": 4, "release_ms": 150}}])
    voices.setdefault("post", [{"Limiter": {"threshold_db": -1.0}}])
    vs = voices.setdefault("voices", {})
    vs.setdefault("me", {"label": "My voice", "key": "0", "effects": []})
    can_preview = None
    opts = [(k, p["label"], p["about"]) for k, p in lib.items()] + [("none", "No voice", "Keep your own voice for this NPC")]
    for key, npc in npcs.items():
        current = vs.get(key, {}).get("preset")
        if key in vs and not ask_yes(f"{npc['name']} already has a voice. Change it?", default=False):
            continue
        pick = choose(f"Voice for {npc['name']}", opts, default=current or ("robot" if key == "bot" else "none"))
        if pick == "none":
            vs.pop(key, None)
            continue
        effects = lib[pick]["effects"]
        while True:
            if can_preview is None:
                can_preview = ask_yes("Hear it with your mic before saving? (records 4 seconds)", default=False)
            if can_preview:
                _preview(effects, voices["pre"], voices["post"])
                action = choose("How was it?", [("keep", "Keep it", ""), ("lower", "Deeper", ""),
                                                ("higher", "Higher", ""), ("other", "Try another preset", ""),
                                                ("again", "Play again", "")], default="keep")
                cur = next((e["PitchShift"].get("semitones", 0) for e in effects if "PitchShift" in e), 0)
                if action == "keep":
                    break
                if action == "lower":
                    effects = _with_pitch(effects, cur - 2)
                elif action == "higher":
                    effects = _with_pitch(effects, cur + 2)
                elif action == "other":
                    pick = choose(f"Voice for {npc['name']}", opts[:-1], default=pick)
                    effects = lib[pick]["effects"]
                continue
            break
        vs[key] = {"label": npc["name"], "preset": pick, "effects": effects}
        if npc.get("avatar"):
            vs[key]["avatar"] = npc["avatar"]
    # number keys 1-9 in order
    n = 1
    for k, v in vs.items():
        if k == "me":
            continue
        if n <= 9:
            v["key"] = str(n)
            n += 1
        else:
            v.pop("key", None)
    say(f"✅ {len(vs) - 1} voices. Open the Voice Box with start_voicebox.bat.")
    return voices


# ======================================================================= scenes --
def step_scenes(scenes, trackers, cfg):
    title("Step 7 · Scenes, music and trackers")
    say("A scene is one command that sets the mood: a title card, a music playlist, a sound, an NPC post.")
    if scenes:
        say("Already set up: " + ", ".join(scenes))
    while ask_yes("Add a scene?", default=not scenes):
        name = ask("Scene title (shown on the card)", required=True)
        key = slug(ask("Short key for /scene <key>", slug(name)))
        sc = {"title": name}
        sub = ask("Subtitle (optional)", "")
        if sub:
            sc["subtitle"] = sub
        music_key = slug(ask("Music folder name (several scenes can share one)", key))
        sc["music"] = f"audio/music/{music_key}"
        placeholder(cpath(sc["music"]), f"Music for the '{music_key}' mood. MP3/OGG/WAV/FLAC files; several = shuffled playlist.")
        sfx = ask("Sound to play when it starts (a name from campaign/audio/sfx, or Enter for none)", "")
        if sfx:
            sc["sfx"] = sfx
        note = ask("Private reminder for you when you run it (optional)", "")
        if note:
            sc["gm_note"] = note
        scenes[key] = sc
        say(f"  ✅ /scene {key}")
    if cfg.get("system") == "blades":
        tip("Blades uses /clock for progress clocks, so you may not need trackers.")
    if trackers:
        say("Trackers already set up: " + ", ".join(trackers))
    while ask_yes("Add a tracker (danger level, chase, countdown)?", default=not trackers):
        label = ask("Tracker name", "Danger", required=True)
        key = slug(label)
        top = ask_int("Highest value", 5, 1, 20)
        filled = choose("Look", [("🟥", "Red squares 🟥", ""), ("🟩", "Green squares 🟩", ""),
                                 ("🟦", "Blue squares 🟦", ""), ("🔥", "Flames 🔥", "")], default="🟥")
        levels = {}
        if ask_yes("Name the levels? (e.g. 3 = 'Alarm', with a sound)", default=False):
            for lvl in range(1, top + 1):
                nm = ask(f"  Level {lvl} name (Enter to skip)", "")
                if nm:
                    levels[lvl] = {"name": nm}
                    snd = ask(f"  Sound when it reaches {lvl} (Enter for none)", "")
                    if snd:
                        levels[lvl]["sfx"] = snd
        trackers[key] = {"label": label, "min": 0, "max": top, "start": 0, "filled": filled, "empty": "⬛",
                         "levels": levels}
        say(f"  ✅ /track {key} up")
    placeholder(cpath("audio/sfx"), "Sound effects. The file name (without .mp3) is the name you use: /sfx <name>.")
    placeholder(cpath("scenes"), "Optional title-card pictures for scenes (image: scenes/<file> in scenes.yaml).")
    return scenes, trackers


# ======================================================================== audio --
def step_audio():
    title("Step 8 · Sound effects and music")
    sfx = cpath("audio/sfx")
    have = [f for f in os.listdir(sfx) if f.lower().endswith((".mp3", ".ogg", ".wav"))] if os.path.isdir(sfx) else []
    say(f"You have {len(have)} sound effects.")
    say("fetch_sfx.py builds a free starter set (dice stings, swords, spells, blasters, doors...) from")
    say("Kenney's CC0 sound packs. Download these four zips into your Downloads folder first:")
    for slug_ in ("sci-fi-sounds", "digital-audio", "interface-sounds", "rpg-audio"):
        say(f"   https://kenney.nl/assets/{slug_}")
    if ask_yes("Build the sound effects now?", default=False):
        subprocess.call([sys.executable, os.path.join(BASE, "fetch_sfx.py")])
    say("\nMusic: drop files into the folders under campaign/audio/music/ (one folder per mood).")
    tip("Free, made for tabletop: https://tabletopaudio.com · https://www.youtube.com/@MichaelGhelfi (check each license)")


# ======================================================================= extras --
def ensure_examples(cfg):
    """Starter handouts, schedule and jobs, only if those files don't exist yet."""
    if not os.path.isfile(cpath("handouts.yaml")):
        write("handouts.yaml", {"handouts": {
            "welcome": {"title": f"Welcome to {cfg.get('campaign_name', 'the campaign')}",
                        "text": "Session zero notes, house rules, or a map. Edit campaign/handouts.yaml.",
                        "npc": "bot"}}})
    if not os.path.isfile(cpath("schedule.yaml")):
        write("schedule.yaml", {"posts": [
            {"id": "reminder", "enabled": False, "when": "2030-01-01 18:00", "channel": cfg.get("table_channel"),
             "npc": "bot", "text": "Game tonight! Bring snacks."}]})
    if not os.path.isfile(cpath("jobs.yaml")):
        write("jobs.yaml", {"jobs": {
            "first-job": {"title": "A Simple Delivery", "fixer": "bot", "pay": "Name your price",
                          "where": "Wherever the story starts", "text": "An easy job. What could go wrong?",
                          "terms": ["Half up front", "No questions asked"],
                          "gm_note": "Something goes wrong."}}})
    if cfg.get("system") == "swffg" and not os.path.isfile(cpath("obligation.yaml")):
        with open(cpath("obligation.yaml"), "w", encoding="utf-8") as f:
            f.write("# Party Obligation · /obligation set adds characters; /obligation roll checks it.\ncharacters: []\n")


DEFAULT_SETTINGS = {
    "guild_id": "YOUR_DISCORD_SERVER_ID",
    "system": "generic",
    "genre": "fantasy",
    "campaign_name": "My Campaign",
    "bot_name": "BD-13",
    "bot_persona": "a dry-witted old chronicler who has seen too many adventurers make bad decisions",
    "bot_avatar": "avatars/bot.png",
    "gm_role": "Game Master",
    "table_channel": "the-table",
    "recap_channel": "session-log",
    "jobs_channel": "job-board",
    "voice_channel": "Game Night",
    "log_title": "Session Log",
    "board_item": "Quest",
    "recap_npc": "bot",
    "recap_model": "claude-sonnet-5-5",
    "music_volume": 0.5,
    "sfx_volume": 0.85,
    "fade_seconds": 3,
    "sfx_folder": "audio/sfx",
    "voice_link": True,
    "scene_voice": "me",
}


def save_all(cfg, npcs, voices, scenes, trackers, autosfx):
    settings = {**DEFAULT_SETTINGS, **cfg}
    write("settings.yaml", settings)
    write("npcs.yaml", {"npcs": npcs})
    write("voices.yaml", voices, extra_header=VOICE_EFFECT_HELP)
    write("scenes.yaml", {"scenes": scenes})
    write("trackers.yaml", {"trackers": trackers})
    write("autosfx.yaml", autosfx)
    ensure_examples(settings)


def starter():
    """Everything --defaults writes: a small, generic campaign to edit."""
    cfg = dict(DEFAULT_SETTINGS)
    npcs = {"bot": {"name": "BD-13", "avatar": "avatars/bot.png"},
            "innkeeper": {"name": "The Innkeeper", "avatar": "avatars/innkeeper.png"},
            "villain": {"name": "The Masked Stranger", "avatar": "avatars/villain.png"}}
    lib = preset("voices.yaml")["presets"]
    voices = {"pre": [{"NoiseGate": {"threshold_db": -48, "ratio": 4, "release_ms": 150}}],
              "post": [{"Limiter": {"threshold_db": -1.0}}],
              "voices": {"me": {"label": "My voice", "key": "0", "effects": []},
                         "bot": {"label": "BD-13", "preset": "robot", "key": "1", "avatar": "avatars/bot.png",
                                 "effects": lib["robot"]["effects"]},
                         "innkeeper": {"label": "The Innkeeper", "preset": "elder", "key": "2",
                                       "avatar": "avatars/innkeeper.png", "effects": lib["elder"]["effects"]},
                         "villain": {"label": "The Masked Stranger", "preset": "sinister", "key": "3",
                                     "avatar": "avatars/villain.png", "effects": lib["sinister"]["effects"]}}}
    scenes = {
        "opening": {"title": "Session Start", "subtitle": "Previously, on our adventure...",
                    "music": "audio/music/opening", "gm_note": "Recap last session, then run /scene for the first location."},
        "tavern": {"title": "The Crooked Lantern", "subtitle": "Warm fire, cheap ale, loose lips.",
                   "music": "audio/music/tavern", "sfx": "wood-door",
                   "posts": [{"npc": "innkeeper", "text": "Sit anywhere. Mind the stain."}]},
        "travel": {"title": "On the Road", "music": "audio/music/travel"},
        "combat": {"title": "Ambush!", "music": "audio/music/combat", "sfx": "sword",
                   "trackers": {"danger": "show"}},
        "finale": {"title": "The Reckoning", "music": "audio/music/finale",
                   "posts": [{"npc": "villain", "text": "You're too late."}]},
    }
    trackers = {"danger": {"label": "Danger", "min": 0, "max": 5, "start": 0, "filled": "🟥", "empty": "⬛",
                           "levels": {3: {"name": "Alarm", "sfx": "alarm-short",
                                          "effect": "Reinforcements are on their way."},
                                      5: {"name": "Overrun", "flavor": "There are too many of them."}}}}
    genres = preset("genres.yaml")["genres"]
    autosfx = {"enabled": True, "channels": ["the-table"], "cooldown_seconds": 2, "log_rolls": False,
               "action_rules": genres["fantasy"]["action_rules"], "result_sounds": {}, "result_delay_ms": 700}
    for folder in {s["music"] for s in scenes.values()}:
        placeholder(cpath(folder), "Music files for this mood (MP3/OGG/WAV/FLAC). Several = shuffled playlist.")
    for d, txt in (("audio/sfx", "Sound effects; the file name is the /sfx name. Run fetch_sfx.py for a starter set."),
                   ("avatars", "Square PNG/JPG portraits named like the avatar: lines in npcs.yaml."),
                   ("scenes", "Optional title-card pictures (image: scenes/<file> in scenes.yaml)."),
                   ("handouts", "Pictures or PDFs for /handout.")):
        placeholder(cpath(d), txt)
    return cfg, npcs, voices, scenes, trackers, autosfx


# ========================================================================= main --
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--defaults", action="store_true", help="write the starter campaign without asking")
    args = ap.parse_args(argv)

    if args.defaults:
        save_all(*starter())
        say("Starter campaign written to campaign/. Run setup.py (no flags) to connect Discord.")
        return

    title("BD-13 setup")
    say("This walks you through everything: your Discord bot, channels, game system, NPCs,")
    say("voices, scenes and sounds. Press Enter to accept the [default] answer.")
    fresh = not os.path.isfile(cpath("settings.yaml"))
    base = starter() if fresh else None
    cfg = load("settings.yaml") or (base[0] if base else {})
    npcs = load("npcs.yaml").get("npcs") or (base[1] if base else {})
    if fresh:
        npcs = {"bot": npcs["bot"]}  # start a new campaign with just the bot
    voices = load("voices.yaml") or {}
    scenes = load("scenes.yaml").get("scenes") or {}
    trackers = load("trackers.yaml").get("trackers") or {}
    autosfx = load("autosfx.yaml") or {}

    steps = [("all", "Everything, start to finish", ""), ("discord", "Discord bot, server and channels", ""),
             ("system", "Game system and genre", ""), ("persona", "Campaign name and the bot's personality", ""),
             ("npcs", "NPCs", ""), ("voices", "NPC voices", ""), ("scenes", "Scenes, music and trackers", ""),
             ("audio", "Sound effects", ""), ("ai", "AI recaps (Anthropic API key)", "")]
    pick = "all" if fresh else choose("What do you want to set up?", steps, default="all")
    run = {k for k, *_ in steps} if pick == "all" else {pick}

    def persist():
        save_all(cfg, npcs, voices, scenes, trackers, autosfx or starter()[5])

    if pick == "all":
        step_requirements()
    if "persona" in run:  # first, so the channels can use the campaign name
        cfg, npcs = step_persona(cfg, npcs)
        persist()
    if "discord" in run:
        cfg = step_discord(cfg)
        persist()
    if "system" in run:
        cfg, autosfx = step_system(cfg, autosfx)
        persist()
    if "ai" in run:
        cfg = step_ai(cfg)
        persist()
    if "npcs" in run:
        npcs = step_npcs(npcs)
        persist()
    if "voices" in run:
        voices = step_voices(npcs, voices)
        persist()
    if "scenes" in run:
        scenes, trackers = step_scenes(scenes, trackers, cfg)
        persist()
    if "audio" in run:
        step_audio()

    title("All set")
    say("Your campaign is saved in campaign/. Everything there is plain text you can edit.")
    say("Next:")
    say("  1. Start the bot:        start_bd13.bat   (or: py -3 bot.py)")
    say("  2. In Discord:           /join, then /scene opening")
    say("  3. NPC voices:           start_voicebox.bat")
    say("Rerun setup.py any time to change one part.")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nSetup stopped. Finished steps are saved; run setup.py again and pick up where you left off.")
