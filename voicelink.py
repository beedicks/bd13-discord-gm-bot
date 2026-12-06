"""Voice link: BD-13 tells the Voice Box which voice to use.

/npc innkeeper ...   -> your mic switches to the innkeeper's voice (if the Voice Box has "Follow BD-13" on)
/scene <name>        -> switches to the scene's `voice:` (default: your own voice, for narrating)
/voice [name]        -> switch by hand, or with no name, show what you sound like right now

Both programs run on your PC and talk over 127.0.0.1:47815 (nothing leaves the computer).
If the Voice Box isn't open, BD-13 carries on as normal.
"""

import asyncio
import json
import socket

import discord
from discord import app_commands

LINK_PORT = 47815
_ctx = {}


def _send(line, timeout=0.5):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(timeout)
    try:
        sock.sendto(line.encode("utf-8"), ("127.0.0.1", LINK_PORT))
        data, _ = sock.recvfrom(4096)
        return json.loads(data.decode("utf-8"))
    except (OSError, ValueError):
        return None  # Voice Box not open (or not answering)
    finally:
        sock.close()


async def send(cmd, arg=""):
    return await asyncio.to_thread(_send, f"{cmd} {arg}".strip())


def _enabled(bot):
    return bool(bot.cfg.get("voice_link", True))


def _note(r):
    """One short line for the GM's private reply, or '' to say nothing."""
    if not r or not r.get("ok"):
        return ""
    air = "" if r.get("on_air") else " (Voice Box is off air: press Start)"
    return f"\n🎙️ Voice: **{r.get('label', r.get('voice'))}**{air}"


async def on_npc(bot, npc_key):
    if not _enabled(bot):
        return ""
    return _note(await send("npc", npc_key))


async def on_scene(bot, scene_key):
    if not _enabled(bot):
        return ""
    voice = bot.scenes.get(scene_key, {}).get("voice", bot.cfg.get("scene_voice", "me"))
    if not voice or str(voice).lower() == "keep":
        return ""
    return _note(await send("scene", str(voice)))


def _voice_choices():
    data = _ctx["load_yaml"]("voices.yaml", {}) or {}
    return [(k, str(v.get("label", k))) for k, v in (data.get("voices") or {}).items()]


async def ac_voice(inter: discord.Interaction, current: str):
    cur = current.lower()
    return [app_commands.Choice(name=label, value=key)
            for key, label in _voice_choices()
            if cur in key.lower() or cur in label.lower()][:25]


def register(bot, tree, gm_only, ok, load_yaml):
    _ctx.update(load_yaml=load_yaml)

    @tree.command(name="voice", description="Switch your Voice Box voice, or see which one is on")
    @app_commands.describe(name="Voice to switch to (leave empty to check the current one)")
    @app_commands.autocomplete(name=ac_voice)
    @gm_only()
    async def voice(inter: discord.Interaction, name: str = None):
        await inter.response.defer(ephemeral=True)
        r = await send("voice", name) if name else await send("ping")
        if r is None:
            return await ok(inter, "🎙️ The Voice Box isn't open. Double-click `start_voicebox.bat`.")
        if not r.get("ok"):
            return await ok(inter, f"🎙️ No voice called '{name}'. Check `campaign/voices.yaml`.")
        follow = "on" if r.get("follow") else "off"
        air = "on air" if r.get("on_air") else "off air (press Start)"
        await ok(inter, f"🎙️ Voice: **{r.get('label')}** · {air} · Follow BD-13: {follow}")
