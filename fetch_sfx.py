"""Builds BD-13's sound-effect library (sci-fi, fantasy and modern sounds).

Uses four free CC0 sound packs from Kenney (kenney.nl) that you download
with your browser into your Downloads folder. It picks the right
sounds, trims and levels them with FFmpeg, and saves them into
campaign/audio/sfx/ with the names BD-13 uses. The klaxon and alarm sounds are
generated from scratch with FFmpeg.

Kenney's packs are CC0 (public domain): free for any use, no credit required.
If you enjoy them, consider donating at kenney.nl.

Run with fetch_sfx.bat. Safe to run again: existing files are skipped
(delete a file to rebuild it).
"""

import glob
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

BASE = os.path.dirname(os.path.abspath(__file__))
SFX = os.path.join(BASE, "campaign", "audio", "sfx")
UA = {"User-Agent": "BD-13 sfx fetch (personal tabletop use)"}

PACKS = ["sci-fi-sounds", "digital-audio", "interface-sounds", "rpg-audio"]

# output name -> recipe
#   ("file", pack, path_in_zip, extra_filter)
#   ("mix",  [(pack, path, delay_ms), ...], extra_filter)
#   ("synth", lavfi_expression, seconds[, audio_filter])
RECIPES = {
    # weapons and combat
    "blaster":         ("file", "sci-fi-sounds", "Audio/laserSmall_000.ogg", ""),
    "blaster-heavy":   ("file", "sci-fi-sounds", "Audio/laserLarge_000.ogg", ""),
    "blaster-volley":  ("mix", [("sci-fi-sounds", "Audio/laserSmall_000.ogg", 0),
                                ("sci-fi-sounds", "Audio/laserSmall_002.ogg", 170),
                                ("sci-fi-sounds", "Audio/laserLarge_001.ogg", 330),
                                ("sci-fi-sounds", "Audio/laserSmall_003.ogg", 520),
                                ("sci-fi-sounds", "Audio/laserSmall_001.ogg", 700)], ""),
    "gunshot":         ("synth", "0.9*(2*random(0)-1)*exp(-t*32)+0.8*sin(2*PI*(95-45*t)*t)*exp(-t*12)", 0.9,
                        "lowpass=f=5000,afade=t=out:st=0.55:d=0.35"),
    "melee":           ("file", "sci-fi-sounds", "Audio/impactMetal_000.ogg", ""),
    "explosion":       ("file", "sci-fi-sounds", "Audio/explosionCrunch_000.ogg", ""),
    # ships
    "engine-start":    ("file", "sci-fi-sounds", "Audio/spaceEngineLarge_000.ogg", "afade=t=in:d=0.6"),
    "ship-flyby":      ("file", "sci-fi-sounds", "Audio/spaceEngine_001.ogg", "afade=t=in:d=1.2,afade=t=out:st=2.6:d=1.4"),
    "fighter-flyby":   ("file", "sci-fi-sounds", "Audio/spaceEngineSmall_002.ogg", "asetrate=48000*1.35,aresample=48000,afade=t=in:d=0.5,afade=t=out:st=1.8:d=1.0"),
    "hyperspace-jump": ("mix", [("digital-audio", "Audio/phaserUp5.ogg", 0),
                                ("sci-fi-sounds", "Audio/lowFrequency_explosion_000.ogg", 450)], ""),
    # tech
    "door":            ("file", "sci-fi-sounds", "Audio/doorOpen_000.ogg", ""),
    "comm-beep":       ("file", "digital-audio", "Audio/twoTone1.ogg", ""),
    "computer":        ("file", "sci-fi-sounds", "Audio/computerNoise_000.ogg", ""),
    "force":           ("file", "sci-fi-sounds", "Audio/forceField_000.ogg", ""),
    # dice results (every game system uses these two)
    "success-sting":   ("file", "digital-audio", "Audio/zapThreeToneUp.ogg", ""),
    "fail-sting":      ("file", "digital-audio", "Audio/zapThreeToneDown.ogg", ""),
    # money
    "credits":         ("file", "rpg-audio", "Audio/handleCoins.ogg", ""),
    "coins":           ("file", "rpg-audio", "Audio/handleCoins2.ogg", ""),
    # fantasy
    "sword":           ("mix", [("rpg-audio", "Audio/drawKnife1.ogg", 0),
                                ("rpg-audio", "Audio/knifeSlice.ogg", 260)], ""),
    "bow":             ("file", "rpg-audio", "Audio/knifeSlice2.ogg", "asetrate=48000*0.8,aresample=48000"),
    "spell":           ("mix", [("digital-audio", "Audio/phaserUp3.ogg", 0),
                                ("sci-fi-sounds", "Audio/forceField_000.ogg", 150)], "aecho=0.8:0.6:60:0.3"),
    "wood-door":       ("file", "rpg-audio", "Audio/doorOpen_1.ogg", ""),
    "page-turn":       ("file", "rpg-audio", "Audio/bookFlip1.ogg", ""),
    "chest-open":      ("mix", [("rpg-audio", "Audio/metalLatch.ogg", 0),
                                ("rpg-audio", "Audio/creak1.ogg", 180)], ""),
    # generated alarms (original sounds made by FFmpeg)
    "klaxon":          ("synth", "0.35*sgn(sin(2*PI*(520+180*gte(mod(t\\,1.2)\\,0.6))*t))", 5.0),
    "alarm-short":     ("synth", "0.35*sgn(sin(2*PI*(420+520*mod(t\\,0.6)/0.6)*t))", 1.8),
}


def find_ffmpeg():
    ff = shutil.which("ffmpeg")
    if ff:
        return ff
    pattern = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages",
                           "Gyan.FFmpeg*", "*", "bin", "ffmpeg.exe")
    hits = glob.glob(pattern)
    return hits[0] if hits else None


def kenney_zip(slug):
    """Find a Kenney pack zip you downloaded (Downloads folder or BD-13\\kenney)."""
    home = os.path.expanduser("~")
    folders = [os.path.join(BASE, "kenney"), os.path.join(home, "Downloads"), BASE]
    key = slug.replace("-", "").lower()
    for folder in folders:
        for fp in sorted(glob.glob(os.path.join(folder, "*.zip")), key=os.path.getmtime, reverse=True):
            name = os.path.basename(fp).lower().replace("-", "").replace("_", "").replace(" ", "")
            if key in name:
                print(f"       using {fp}")
                return zipfile.ZipFile(fp)
    raise FileNotFoundError(
        f"Couldn't find the '{slug}' zip. Download it from https://kenney.nl/assets/{slug} "
        f"(Download button) into your Downloads folder, then run this again.")


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.strip().splitlines()[-1] if p.stderr.strip() else "ffmpeg failed")


LEVEL = "loudnorm=I=-16:TP=-1.5:LRA=11"
OUT_ARGS = ["-ar", "48000", "-ac", "2", "-c:a", "libmp3lame", "-b:a", "128k", "-t", "5"]


def build(ff, name, recipe, extracted, dest):
    kind = recipe[0]
    if kind == "file":
        _, pack, path, extra = recipe
        src = extracted[(pack, path)]
        af = ",".join(x for x in (extra, LEVEL) if x)
        run([ff, "-y", "-loglevel", "error", "-i", src, "-af", af, *OUT_ARGS, dest])
    elif kind == "mix":
        _, parts, extra = recipe
        cmd = [ff, "-y", "-loglevel", "error"]
        for pack, path, _ in parts:
            cmd += ["-i", extracted[(pack, path)]]
        chains = [f"[{i}:a]adelay={d}|{d}[a{i}]" for i, (_, _, d) in enumerate(parts)]
        mix_in = "".join(f"[a{i}]" for i in range(len(parts)))
        post = ",".join(x for x in (extra, LEVEL) if x)
        fc = ";".join(chains) + f";{mix_in}amix=inputs={len(parts)}:normalize=0,{post}[out]"
        cmd += ["-filter_complex", fc, "-map", "[out]", *OUT_ARGS, dest]
        run(cmd)
    elif kind == "synth":
        _, expr, secs, *custom = recipe
        shape = custom[0] if custom else f"lowpass=f=3500,afade=t=in:d=0.05,afade=t=out:st={secs-0.3}:d=0.3"
        run([ff, "-y", "-loglevel", "error", "-f", "lavfi",
             "-i", f"aevalsrc={expr}:s=48000:d={secs}",
             "-af", f"{shape},{LEVEL}",
             *OUT_ARGS, dest])


def main():
    print("=== BD-13 sound effects: building library ===\n")
    ff = find_ffmpeg()
    if not ff:
        print("FFmpeg not found. Run install_bd13.bat first (or restart the PC).")
        return
    os.makedirs(SFX, exist_ok=True)

    todo = {n: r for n, r in RECIPES.items() if not os.path.isfile(os.path.join(SFX, n + ".mp3"))}
    if not todo:
        print("All sound effects already exist. Delete a file to rebuild it.")
        return

    needed = set()
    for r in todo.values():
        if r[0] == "file":
            needed.add((r[1], r[2]))
        elif r[0] == "mix":
            needed.update((p, path) for p, path, _ in r[1])

    tmp = tempfile.mkdtemp(prefix="bd13sfx_")
    extracted = {}
    try:
        local = os.environ.get("BD13_KENNEY_DIR")  # optional: folder of already-unzipped packs
        for pack in sorted({p for p, _ in needed}):
            if local:
                for p, path in needed:
                    if p == pack:
                        extracted[(p, path)] = os.path.join(local, pack, path)
                continue
            print(f"[pack] {pack}")
            z = kenney_zip(pack)
            for p, path in needed:
                if p != pack:
                    continue
                member = next((n for n in z.namelist()
                               if n == path or n.endswith("/" + path)
                               or n.lower().endswith("/" + path.split("/")[-1].lower())), None)
                if member is None:
                    print(f"       (not in this pack: {path})")
                    continue
                out = os.path.join(tmp, pack, path.replace("/", os.sep))
                os.makedirs(os.path.dirname(out), exist_ok=True)
                with open(out, "wb") as f:
                    f.write(z.read(member))
                extracted[(p, path)] = out

        ok = failed = 0
        for name, recipe in todo.items():
            dest = os.path.join(SFX, name + ".mp3")
            try:
                build(ff, name, recipe, extracted, dest)
                kb = os.path.getsize(dest) // 1024
                print(f"[ ok ] {name:16} {kb} KB")
                ok += 1
            except KeyError as e:
                print(f"[skip] {name:16} source sound missing from the pack: {e}")
                failed += 1
            except Exception as e:
                print(f"[FAIL] {name:16} {e}")
                failed += 1
        print(f"\nDone. Built {ok}, failed {failed}.")
        print("In Discord: /reload, then try /sfx success-sting. Optional: /soundboard-sync.")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class _Tee:
    """Show output on screen and save it to fetch_sfx.log."""
    def __init__(self, stream, path):
        self.stream, self.file = stream, open(path, "w", encoding="utf-8")

    def write(self, data):
        try:
            self.stream.write(data)
        except Exception:
            pass
        self.file.write(data)
        self.file.flush()

    def flush(self):
        self.file.flush()


if __name__ == "__main__":
    log = os.path.join(BASE, "fetch_sfx.log")
    sys.stdout = sys.stderr = _Tee(sys.__stdout__, log)
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        print("\nSomething went wrong. The details above are saved in fetch_sfx.log.")
    try:
        input("\nPress Enter to close...")
    except Exception:
        pass
