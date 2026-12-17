# BD-13: a Discord toolkit for running tabletop campaigns

[![Python checks](https://github.com/beedicks/bd13-discord-gm-bot/actions/workflows/python-check.yml/badge.svg)](https://github.com/beedicks/bd13-discord-gm-bot/actions/workflows/python-check.yml) ![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)

BD-13 handles the stagecraft of a live tabletop session so the game master can keep their attention on the players. From one slash command it can set the music, play a sound, post a handout or an NPC line, and update a tracker on screen. Its Voice Box changes the GM's voice live in Discord to match each NPC. When the session ends, it can take your rough notes and write the recap in your bot's voice using Claude.

A setup wizard asks plain questions and handles the rest: it creates the Discord bot and channels, picks the game system, sets up NPCs and their voices, and builds a starter sound library. There's no need to touch YAML unless you want to.

## Game systems

| System | `/roll` | Extras |
|---|---|---|
| **Generic** | Any dice expression: `2d6+1`, `4d6kh3`, `d%` | |
| **d20** (D&D 5e, Pathfinder) | `d20+5 mode:advantage` with crits and fumbles | `/initiative`, a pinned turn-order card |
| **Star Wars FFG** (Edge of the Empire, Age of Rebellion, Force and Destiny) | Narrative dice pool: ability, proficiency, boost, difficulty, challenge, setback | `/destiny` pool with buttons, `/obligation` |
| **Call of Cthulhu** (7e) | `skill:60 bonus:1`, with Regular, Hard and Extreme successes and fumbles | |
| **Powered by the Apocalypse** | `modifier:+2 move:Go Aggro` gives 10+, 7–9 or a miss | |
| **Blades in the Dark** (Forged in the Dark) | `dice:3` gives a critical, success, partial or bad outcome | `/clock`, progress clocks |

Players can also keep using Avrae or RPG Sessions. BD-13 reads those bots' rolls and plays the matching sound (a natural 20, a Triumph, a Despair).

Adding a system means writing one file in `systems/` that subclasses `GameSystem`.

## Features

- **Setup wizard:** `setup.py` walks you through everything, from the Discord Developer Portal to choosing each NPC's voice. You can preview voices through your own mic before saving. Rerun it to change any one part.
- **Any campaign, any persona:** you name the bot and describe its personality, and recaps, job posts and NPC messages all use it. A gruff droid, a gossiping bard and a weary archivist all work.
- **AI session recaps:** `/recap` sends your notes to the Anthropic Claude API, which rewrites them in character. Anything in `[brackets]` is GM-only and gets stripped before it leaves your machine. You can preview, redraft or edit before posting.
- **Live voice changer:** the Voice Box (`voicebox.py`) runs your mic through Spotify's `pedalboard` effects, with one button per NPC. It comes with 12 preset voices (robot, giant, ghost, radio, helmet and more).
- **Automatic voice switching:** when you post as an NPC, the Voice Box changes to that NPC's voice.
- **Automatic sound effects:** words in a roll ("fireball", "longsword", "blaster") and its result (a crit or a fumble) trigger sounds. Word lists come in fantasy, sci-fi and modern flavors.
- **Music engine:** crossfading music, shuffled playlists and a sound-effect layer in your voice channel.
- **NPCs with faces:** NPCs post under their own names and portraits through webhooks.
- **GM tools:** scene cards with private GM notes, trackers (danger, alarms, chases), handouts, a job or quest board, and scheduled posts between sessions.

## Tech

Python 3.12 · discord.py (slash commands, voice, webhooks, persistent UI views) · Anthropic Messages API · pedalboard · sounddevice · NumPy · YAML · FFmpeg · pytest

---

## Quick start (Windows)

1. **Install Python 3.12 and FFmpeg** in PowerShell:
   ```powershell
   winget install Python.Python.3.12
   winget install Gyan.FFmpeg
   ```
2. **Download this repo** (Code → Download ZIP) and unzip it anywhere.
3. **Double-click `install_bd13.bat`.** It installs the Python packages and then starts the setup wizard.
4. **Double-click `start_bd13.bat`** before each session.

On macOS or Linux, run `pip install -r requirements.txt`, then `python3 setup.py`, then `python3 bot.py`.

### What the wizard asks

```
Step 0 · Checking what's installed     Python packages and FFmpeg
Step 1 · Campaign and personality       campaign name, the bot's name and personality, what recaps are called
Step 2 · Your Discord bot               shows you how to create it, checks the token, gives you the invite link,
                                        picks your server, and creates the channels and GM role
Step 3 · Game system and genre          sets /roll, the result sounds and the action word lists
Step 4 · AI recaps (optional)           your Anthropic API key
Step 5 · NPCs                           names, short command keys and portraits
Step 6 · NPC voices                     pick a preset for each NPC, then hear it through your mic and adjust
Step 7 · Scenes, music and trackers     title cards, music folders, opening sounds, GM reminders
Step 8 · Sound effects                  builds a free starter set from Kenney's CC0 packs
```

Your bot token and API key go in a `.env` file on your PC, which is gitignored and never committed. All your other choices are saved as plain YAML in `campaign/`, where you can edit them later.

A small generic starter campaign is included: an innkeeper, a masked villain, five scenes and a danger tracker. Running `python setup.py --defaults` restores it.

---

## Running a session

| When | Type |
|---|---|
| Start of the night | `/join` (BD-13 joins your voice channel) |
| Opening title card and music | `/scene opening` |
| Each new scene | `/scene <name>` (autocomplete lists them) |
| A die roll | `/roll` (the options depend on your system) |
| An NPC speaks | `/npc innkeeper Sit anywhere. Mind the stain.` |
| A sound | `/sfx sword` |
| Things heat up | `/track danger up` |
| Drop a document | `/handout welcome` |
| Offer a quest | `/job post first-job` |
| Music too loud | `/music volume 20` |
| End of the night | `/recap`, then `/reset-session` and `/leave` |

Each time you run a scene, BD-13 sends **only you** a private note with your reminder for that scene.

### Recaps: `/recap`

A form opens where you jot down what happened, and bullets are fine. You get a private preview first; press **Post** to send it to your recap channel. A copy is also saved in `campaign/recaps/`.

- Anything in **[square brackets]** is removed before it's posted or sent anywhere, so `[the innkeeper is the spy]` stays secret.
- With an Anthropic API key (set it in the wizard), the bot rewrites your notes in its own voice, and you can **Redraft** or **Edit** the result. Without a key, your notes are posted as written.
- If you gave the wizard a "never reveal" rule, the AI follows that too.

### Job or quest board: `/job`

`/job post` puts a job from `campaign/jobs.yaml` on the board, posted as the NPC who offers it. Players react 📥 to take it, and your private copy includes the twist. `/job new` makes a one-off job, `/job close` stamps one as Taken, Complete or Expired, and `/job list` shows them all. The wizard sets what the board calls each post (Quest, Contract, Bounty).

### Between sessions: scheduled posts

Add posts to `campaign/schedule.yaml` with a `when:` time (`YYYY-MM-DD HH:MM`, your PC's local time) and `enabled: true`, then run `/reload`. BD-13 posts them on time while it's running. If it was off at the scheduled time, it posts them as soon as it starts. `/schedule` shows the queue.

### System extras

- **d20:** `/initiative add name:Goblin bonus:2`, `/initiative next`, `/initiative show`, `/initiative clear`.
- **Star Wars FFG:** `/destiny roll players:5` pins a Destiny Pool card. Players spend Light, the GM spends Dark, and the buttons keep working after a restart. `/obligation set` and `/obligation roll` handle Obligation, and only the GM sees the result.
- **Blades in the Dark:** `/clock new name:Alarm segments:6`, `/clock tick`, `/clock show`. A sound plays when a clock fills.

---

## Voice Box: sound like your NPCs

`start_voicebox.bat` opens a small window with a portrait button for each voice. Click one, or press its number key, and your mic in Discord sounds like that NPC. **Esc** or "My voice" switches back.

**One-time setup**
1. Install **VB-Audio Virtual Cable** (free) from https://vb-audio.com/Cable/. Run the installer as administrator, then restart.
2. In the Voice Box, set **Mic** to your microphone and **Send to** to "CABLE Input (VB-Audio Virtual Cable)", then press **Start**.
3. In Discord, open User Settings → Voice & Video and set **Input Device** to "CABLE Output (VB-Audio Virtual Cable)". Set Noise Suppression to None or Standard, because Krisp fights the effects, and turn off Echo Cancellation and Automatic Gain Control.
4. Use Discord's **Let's Check** mic test to hear each voice.

**Follow the bot:** with **Follow BD-13** ticked, `/npc villain ...` changes your voice to the villain's, and `/scene` changes you back to your own voice for narration. `/voice` shows or changes the current voice by hand. You can turn this off with `voice_link: false` in `settings.yaml`.

**Making your own voices:** each voice in `campaign/voices.yaml` is a list of effects (pitch, filters, distortion, chorus, reverb, ring modulator, radio static). A comment at the top of the file lists every effect and its settings, and `presets/voices.yaml` has 12 recipes to copy from. Press **Reload voices** after editing.

These are audio effects, not AI voice cloning. They make you sound different, not like a particular person.

---

## Audio

- **Music:** put MP3, OGG, WAV or FLAC files in `campaign/audio/music/<folder>/`. One file loops, and several make a shuffled playlist. Free tabletop music is available from sites like Tabletop Audio; check each license.
- **Sound effects:** `fetch_sfx.bat` builds a starter library of dice stings, swords, spells, doors, coins, gunshots, blasters and alarms from Kenney's free CC0 packs. You can also add your own to `campaign/audio/sfx/`, where the file name becomes the command (`thunder.mp3` gives `/sfx thunder`).
- **Auto sounds:** edit the word lists in `campaign/autosfx.yaml`, then `/reload`. `/autosfx test text: fireball` lets you try one.
- If audio is missing, nothing breaks; that scene just stays quiet.

Music, portraits and scene art are not included. Add your own files to the folders in `campaign/`; each folder has a `WHAT_GOES_HERE.txt` describing what belongs there.

## Editing the files by hand

- Everything is in `campaign/*.yaml`, and every file starts with a comment explaining it. Any text editor works.
- **Indentation matters.** Use spaces, never tabs.
- Run `/reload` in Discord after saving. Changes to `settings.yaml` need a restart.

## Project layout

```
bot.py            Discord bot: scenes, NPCs, trackers, handouts, schedule, core commands
setup.py          setup wizard (also: --defaults for the starter campaign)
systems/          one module per game system: dice, result detection, extra commands
mixer.py          music and sound-effect mixer for the voice channel
logbook.py        AI recaps and the job board
autosfx.py        picks sounds from roll text and results
voicefx.py        voice effects (pedalboard chains), shared by the Voice Box and the wizard
voicebox.py       the Voice Box desktop app
voicelink.py      lets the bot tell the Voice Box which voice to use
presets/          voice recipes and genre word lists
campaign/         your campaign: settings, NPCs, voices, scenes, audio
tests/            pytest suite (dice math, systems, auto sounds, wizard, command tree)
```

Run the tests with `pip install pytest` and then `pytest`.

## Troubleshooting

| Problem | Fix |
|---|---|
| Commands don't appear | Check `guild_id` in `campaign/settings.yaml` (the wizard fills it in), restart the bot, then press Ctrl+R in Discord |
| "Only the Game Master can use this" | Give yourself the GM role the wizard created |
| Bot joins voice but is silent | Check that `ffmpeg -version` works and that the scene's music folder has files, then try `/music volume 40` |
| Green ring but nobody hears it | Run `fix_voice.bat` (voice-encryption library mismatch), then restart |
| Dice rolls make no sound | Turn on **Message Content Intent** (Developer Portal → Bot), restart, `/join`, then check `/autosfx status` |
| NPC posts fail | The bot needs **Manage Webhooks** |
| Tracker card won't pin | The bot needs **Manage Messages** |
| Something else | Run `/status`. Everything is logged to `bd13.log` |
| Token leaked | Reset it in the Developer Portal, then rerun `setup.py` → Discord |
| Fresh start | Stop the bot and delete `state.json` |

## License

MIT. Sound effects fetched by `fetch_sfx.py` are Kenney's CC0 assets; any music and art you add are covered by their own licenses.
