# BD-13: Discord GM Console

[![Python checks](https://github.com/beedicks/bd13-discord-gm-bot/actions/workflows/python-check.yml/badge.svg)](https://github.com/beedicks/bd13-discord-gm-bot/actions/workflows/python-check.yml) ![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)

BD-13 is a Python Discord bot that runs the atmosphere for a live tabletop RPG session, so the game master can focus on the story. One slash command sets the music, plays sound effects, posts handouts and NPC messages, and updates on-screen trackers. An AI feature turns the GM's rough notes into an in-character session recap with Claude.

It was built for a Star Wars: Edge of the Empire campaign, but everything campaign-specific lives in YAML files, so it adapts to any game.

## Highlights

- **AI session recaps:** `/recap` sends the GM's notes to the Anthropic Claude API, which rewrites them as an in-character log entry. GM-only notes in `[brackets]` are stripped before anything leaves the machine. The GM previews, redrafts or edits before posting.
- **Real-time voice changer:** a desktop app (`voicebox.py`) uses Spotify's `pedalboard` audio library to apply live pitch, filter, distortion and echo effects to the GM's microphone. Each NPC has a voice recipe in YAML.
- **Bot-driven voice switching:** when the GM posts as an NPC, the bot tells the voice changer to switch voices automatically.
- **Automatic sound effects:** reads dice-roll messages from another bot, matches keywords and outcomes, and plays the right sound.
- **Live audio engine:** crossfading music beds, shuffled playlists and a sound-effect layer streamed to a Discord voice channel.
- **Webhook NPCs:** NPCs post with their own names and portraits.
- **Game tools:** interactive Destiny Pool buttons that survive restarts, Obligation rolls, alert and escape trackers, a job board and scheduled between-session posts.

## Tech

Python 3.12 · discord.py (slash commands, voice, webhooks, UI views) · Anthropic Messages API · pedalboard · sounddevice · NumPy · YAML configuration · FFmpeg

## What's not included

Music, sound effects, NPC portraits and scene art are not distributed with the code. Add your own files to the folders listed in `campaign/audio/AUDIO_CHECKLIST.md` and `campaign/avatars/`. `fetch_sfx.bat` downloads a free CC0 sound-effect library.

## Configuration

- Put your Discord server ID in `campaign/settings.yaml` (`YOUR_DISCORD_SERVER_ID`).
- `start_bd13.bat` asks for the bot token at startup and keeps it out of the code.
- For AI recaps, set `ANTHROPIC_API_KEY` as an environment variable. Without it, recaps are posted as written.
