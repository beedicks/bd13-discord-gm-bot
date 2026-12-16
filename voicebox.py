"""BD-13 Voice Box: click an NPC and your mic sounds like them in Discord.

How the sound gets to Discord:
    your mic  ->  Voice Box (effects)  ->  "CABLE Input"  ==VB-Cable==>  "CABLE Output"  ->  Discord

Setup once: install VB-Audio Virtual Cable (free), then in Discord set
Voice & Video -> Input Device to "CABLE Output (VB-Audio Virtual Cable)".
Voices live in campaign/voices.yaml.
"""

import json
import os
import queue
import socket
import sys
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import numpy as np
import pedalboard as pb
import sounddevice as sd
import yaml

BASE = os.path.dirname(os.path.abspath(__file__))
CAMPAIGN = os.path.join(BASE, "campaign")
VOICES_FILE = os.path.join(CAMPAIGN, "voices.yaml")
STATE_FILE = os.path.join(BASE, "voicebox_state.json")
CABLE_HINT = "CABLE Input"
VBCABLE_URL = "https://vb-audio.com/Cable/"

LINK_PORT = 47815        # BD-13 sends voice changes here (this PC only)
SAMPLE_RATE = 48000
HOST_PREFERENCE = ("Windows DirectSound", "MME")   # full device names, and Windows resamples for us

BG, PANEL, ACCENT, TEXT, DIM = "#14161b", "#1f232b", "#E0782A", "#e8e6e1", "#8a8f98"


from voicefx import VoiceChain, make_chain, make_plugin, make_stages  # noqa: E402,F401


def load_voices():
    with open(VOICES_FILE, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    voices = data.get("voices") or {}
    # validate now so a typo shows up as a message, not a crash mid-session
    for key, v in voices.items():
        make_chain(v.get("effects"))
    return data.get("pre") or [], data.get("post") or [], voices


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(state):
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
    except OSError:
        pass


# ------------------------------------------------------------------ devices --
def host_api():
    apis = sd.query_hostapis()
    for want in HOST_PREFERENCE:
        for i, a in enumerate(apis):
            if a["name"] == want:
                return i
    return sd.default.hostapi if hasattr(sd.default, "hostapi") else 0


def devices(kind):
    """{name: index} for input or output devices on the chosen host API."""
    api = host_api()
    key = "max_input_channels" if kind == "input" else "max_output_channels"
    out = {}
    for i, d in enumerate(sd.query_devices()):
        if d["hostapi"] == api and d[key] > 0 and d["name"] not in out:
            out[d["name"]] = i
    return out


def default_device(kind, names):
    api = sd.query_hostapis(host_api())
    idx = api.get("default_input_device" if kind == "input" else "default_output_device", -1)
    by_index = {v: k for k, v in names.items()}
    name = by_index.get(idx)
    skip = ("cable", "primary sound", "steam streaming", "droidcam", "sound mapper")
    if kind == "input" and (not name or any(w in name.lower() for w in skip)):
        name = next((n for n in names if not any(w in n.lower() for w in skip)), name)
    return name


# ------------------------------------------------------------------ app --
class VoiceBox:
    def __init__(self, root):
        self.root = root
        self.state = load_state()
        self.stream = None
        self.board = None         # effects the audio thread runs; swapped whole on each voice change
        self.mic_gain = pb.Gain(gain_db=float(self.state.get("mic_gain_db", 0)))
        self.active = self.state.get("voice", "me")
        self.buttons, self.images = {}, []
        self.voices = {}
        self.link_q = queue.Queue()

        root.title("BD-13 Voice Box")
        root.configure(bg=BG)
        root.attributes("-topmost", bool(self.state.get("on_top", True)))
        self.build_controls()
        self.reload_voices(first=True)
        root.protocol("WM_DELETE_WINDOW", self.quit)
        root.bind("<Escape>", lambda e: self.select("me"))
        root.bind("<Key>", self.on_key)
        threading.Thread(target=self.link_listener, daemon=True).start()
        root.after(100, self.poll_link)

    # ---------------------------------------------------------------- ui --
    def build_controls(self):
        top = tk.Frame(self.root, bg=BG)
        top.pack(fill="x", padx=10, pady=(10, 4))

        self.status = tk.Label(top, text="Off air", font=("Segoe UI", 13, "bold"), fg=DIM, bg=BG, anchor="w")
        self.status.pack(side="left", fill="x", expand=True)
        self.power = tk.Button(top, text="▶ Start", width=9, command=self.toggle, bg=ACCENT, fg="black",
                               activebackground="#f39a52", relief="flat", font=("Segoe UI", 10, "bold"))
        self.power.pack(side="right")

        dev = tk.Frame(self.root, bg=BG)
        dev.pack(fill="x", padx=10, pady=2)
        self.in_devs, self.out_devs = devices("input"), devices("output")
        ins, outs = list(self.in_devs), list(self.out_devs)
        self.in_var = tk.StringVar(value=self.state.get("input") if self.state.get("input") in ins
                                   else default_device("input", self.in_devs) or "")
        cable = next((o for o in outs if CABLE_HINT.lower() in o.lower()), None)
        self.out_var = tk.StringVar(value=self.state.get("output") if self.state.get("output") in outs
                                    else (cable or ""))
        for row, (label, var, names) in enumerate((("Mic", self.in_var, ins), ("Send to", self.out_var, outs))):
            tk.Label(dev, text=label, fg=DIM, bg=BG, width=8, anchor="w").grid(row=row, column=0, sticky="w")
            cb = ttk.Combobox(dev, textvariable=var, values=names, state="readonly", width=48)
            cb.grid(row=row, column=1, sticky="we", pady=1)
            cb.bind("<<ComboboxSelected>>", lambda e: self.restart_if_running())
        dev.columnconfigure(1, weight=1)

        opts = tk.Frame(self.root, bg=BG)
        opts.pack(fill="x", padx=10, pady=(2, 6))
        tk.Label(opts, text="Mic boost", fg=DIM, bg=BG).pack(side="left")
        self.gain = tk.Scale(opts, from_=-12, to=12, orient="horizontal", length=140, showvalue=True,
                             bg=BG, fg=TEXT, troughcolor=PANEL, highlightthickness=0,
                             command=self.set_gain)
        self.gain.set(self.mic_gain.gain_db)
        self.gain.pack(side="left", padx=(4, 12))
        self.on_top = tk.BooleanVar(value=bool(self.state.get("on_top", True)))
        tk.Checkbutton(opts, text="Always on top", variable=self.on_top, command=self.set_on_top,
                       fg=TEXT, bg=BG, selectcolor=PANEL, activebackground=BG).pack(side="left")
        self.follow = tk.BooleanVar(value=bool(self.state.get("follow_bd13", True)))
        tk.Checkbutton(opts, text="Follow BD-13", variable=self.follow, command=self.set_follow,
                       fg=TEXT, bg=BG, selectcolor=PANEL, activebackground=BG).pack(side="left", padx=(8, 0))
        tk.Button(opts, text="Reload voices", command=self.reload_voices, bg=PANEL, fg=TEXT,
                  relief="flat").pack(side="right")

        self.grid = tk.Frame(self.root, bg=BG)
        self.grid.pack(fill="both", expand=True, padx=8, pady=(0, 10))

        if not self.out_var.get():
            self.root.after(300, self.warn_no_cable)

    def warn_no_cable(self):
        messagebox.showwarning(
            "VB-Cable not found",
            "To send your voice to Discord, install VB-Audio Virtual Cable (free):\n"
            f"{VBCABLE_URL}\n\nRestart your PC after installing, then reopen the Voice Box. "
            "Until then you can pick your speakers under 'Send to' to hear yourself.")

    def draw_buttons(self):
        for w in self.grid.winfo_children():
            w.destroy()
        self.buttons.clear()
        self.images.clear()
        try:
            from PIL import Image, ImageTk
        except ImportError:
            Image = ImageTk = None
        cols = 5
        for i, (key, v) in enumerate(self.voices.items()):
            img = self.portrait(v, Image, ImageTk)
            self.images.append(img)
            hot = f"  [{v['key']}]" if v.get("key") else ""
            # Tk measures a button with an image in pixels; every button gets one so they're all the same size
            b = tk.Button(self.grid, text=v.get("label", key) + hot, image=img, compound="top",
                          width=96, height=112, wraplength=94, font=("Segoe UI", 8), fg=TEXT, bg=PANEL,
                          activebackground="#2b3039", activeforeground=TEXT, relief="flat",
                          highlightthickness=3, highlightbackground=BG, bd=0,
                          command=lambda k=key: self.select(k))
            b.grid(row=i // cols, column=i % cols, padx=4, pady=4)
            self.buttons[key] = b
        self.highlight()

    def portrait(self, v, Image, ImageTk):
        """84x84 portrait, or a lettered tile when there's no avatar (or no Pillow)."""
        fp = os.path.join(CAMPAIGN, v["avatar"]) if v.get("avatar") else None
        if Image is None:
            return tk.PhotoImage(width=84, height=84)
        if fp and os.path.isfile(fp):
            im = Image.open(fp).convert("RGB")
            side = min(im.size)
            im = im.crop(((im.width - side) // 2, 0, (im.width + side) // 2, side)).resize((84, 84), Image.LANCZOS)
        else:
            from PIL import ImageDraw, ImageFont
            im = Image.new("RGB", (84, 84), "#2b3039")
            d = ImageDraw.Draw(im)
            words = (v.get("label") or "?").split()
            initials = "".join(w[0] for w in words[:2]).upper()
            try:
                font = ImageFont.truetype("segoeuib.ttf", 34)
            except OSError:
                try:
                    font = ImageFont.load_default(size=34)
                except TypeError:
                    font = ImageFont.load_default()
            box = d.textbbox((0, 0), initials, font=font)
            d.text(((84 - box[2] - box[0]) / 2, (84 - box[3] - box[1]) / 2), initials, fill=ACCENT, font=font)
        return ImageTk.PhotoImage(im)

    def highlight(self):
        for key, b in self.buttons.items():
            on = key == self.active
            b.configure(bg=ACCENT if on else PANEL, fg="black" if on else TEXT,
                        highlightbackground=ACCENT if on else BG)
        label = self.voices.get(self.active, {}).get("label", self.active)
        if self.stream is None:
            self.status.configure(text=f"Off air · {label} ready", fg=DIM)
        elif self.active == "me":
            self.status.configure(text="● On air · your own voice", fg=TEXT)
        else:
            self.status.configure(text=f"● On air as {label}", fg=ACCENT)

    # ---------------------------------------------------------------- voices --
    def reload_voices(self, first=False):
        try:
            self.pre, self.post, self.voices = load_voices()
        except Exception as e:  # bad YAML or an effect typo
            messagebox.showerror("voices.yaml problem", str(e))
            if first:
                self.pre, self.post, self.voices = [], [], {"me": {"label": "My voice", "effects": []}}
            else:
                return
        if self.active not in self.voices:
            self.active = "me"
        self.draw_buttons()
        if self.stream is not None:
            self.restart()

    def on_key(self, e):
        for key, v in self.voices.items():
            if str(v.get("key", "")) == e.char and e.char:
                self.select(key)
                return

    def select(self, key):
        if key not in self.voices:
            return
        self.active = key
        if self.stream is not None:
            self.board = self.build_board(key)   # the audio thread picks this up on its next block
        self.state["voice"] = key
        save_state(self.state)
        self.highlight()

    # ---------------------------------------------------------------- audio --
    def build_board(self, key):
        return VoiceChain([pb.Pedalboard([self.mic_gain] + [make_plugin(x) for x in self.pre])]
                          + make_stages(self.voices[key].get("effects"))
                          + [pb.Pedalboard([make_plugin(x) for x in self.post])])

    def _callback(self, indata, outdata, frames, time_info, status):
        board = self.board
        x = np.ascontiguousarray(indata[:, 0], dtype=np.float32)[None, :]
        y = board.process(x, SAMPLE_RATE)[0]
        if y.shape[0] < frames:
            y = np.pad(y, (0, frames - y.shape[0]))
        outdata[:] = y[:frames, None]

    def start(self):
        if not self.out_var.get():
            return self.warn_no_cable()
        if self.out_var.get() == self.in_var.get():
            return messagebox.showerror("Pick two devices", "Mic and 'Send to' can't be the same device.")
        try:
            dev = (self.in_devs[self.in_var.get()], self.out_devs[self.out_var.get()])
        except KeyError:
            return messagebox.showerror("Pick your devices", "Choose a mic and a 'Send to' device first.")
        self.board = self.build_board(self.active)
        try:
            self.stream = sd.Stream(device=dev, samplerate=SAMPLE_RATE, channels=(1, 2), dtype="float32",
                                    blocksize=int(self.state.get("block_size", 512)), latency="low",
                                    callback=self._callback)
            self.stream.start()
        except Exception as e:
            self.stream = None
            return messagebox.showerror("Couldn't open the audio devices", str(e))
        self.state.update(input=self.in_var.get(), output=self.out_var.get())
        save_state(self.state)
        self.power.configure(text="■ Stop", bg="#7a2a1c", fg=TEXT)
        self.highlight()

    def stop(self):
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.stream = None
        self.power.configure(text="▶ Start", bg=ACCENT, fg="black")
        self.highlight()

    def restart(self):
        self.stop()
        self.start()

    def restart_if_running(self):
        if self.stream is not None:
            self.restart()

    def toggle(self):
        self.stop() if self.stream is not None else self.start()

    def set_gain(self, value):
        self.mic_gain.gain_db = float(value)
        self.state["mic_gain_db"] = float(value)
        save_state(self.state)

    def set_on_top(self):
        self.root.attributes("-topmost", self.on_top.get())
        self.state["on_top"] = self.on_top.get()
        save_state(self.state)

    def set_follow(self):
        self.state["follow_bd13"] = self.follow.get()
        save_state(self.state)

    # ---------------------------------------------------------------- BD-13 link --
    # BD-13 sends one line per UDP packet to 127.0.0.1:LINK_PORT and gets a JSON reply:
    #   ping            -> current voice
    #   voice <key>     -> switch (always; this is /voice)
    #   npc <key>       -> switch to the voice for that NPC (only with "Follow BD-13" on)
    #   scene <key>     -> switch for a scene              (only with "Follow BD-13" on)
    def resolve(self, cmd, arg):
        voices = self.voices
        if cmd == "npc":
            for key, v in voices.items():
                if arg in (v.get("npcs") or []):
                    return key
        if arg in voices:
            return arg
        low = arg.lower()
        return next((k for k, v in voices.items() if str(v.get("label", "")).lower() == low), None)

    def link_reply(self, extra=None):
        key = self.active
        out = {"ok": True, "voice": key, "label": self.voices.get(key, {}).get("label", key),
               "on_air": self.stream is not None, "follow": bool(self.state.get("follow_bd13", True))}
        out.update(extra or {})
        return out

    def link_listener(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.bind(("127.0.0.1", LINK_PORT))
        except OSError:
            return  # port busy: the link is off, everything else still works
        while True:
            try:
                data, addr = sock.recvfrom(1024)
                cmd, _, arg = data.decode("utf-8", "ignore").strip().partition(" ")
                arg = arg.strip()
                if cmd == "ping":
                    reply = self.link_reply()
                elif cmd in ("voice", "npc", "scene"):
                    key = self.resolve(cmd, arg)
                    if key is None:
                        reply = self.link_reply({"ok": False, "reason": "no voice for " + arg})
                    elif cmd != "voice" and not self.state.get("follow_bd13", True):
                        reply = self.link_reply({"ok": False, "reason": "follow off"})
                    else:
                        self.link_q.put(key)
                        reply = self.link_reply({"voice": key, "label": self.voices[key].get("label", key)})
                else:
                    reply = {"ok": False, "reason": "unknown command"}
                sock.sendto(json.dumps(reply).encode(), addr)
            except Exception:
                continue

    def poll_link(self):
        try:
            while True:
                self.select(self.link_q.get_nowait())
        except queue.Empty:
            pass
        self.root.after(100, self.poll_link)

    def quit(self):
        self.stop()
        self.root.destroy()


def main():
    lock = socket.socket()
    try:
        lock.bind(("127.0.0.1", 47814))
    except OSError:
        sys.exit("The Voice Box is already open.")
    root = tk.Tk()
    VoiceBox(root)
    root.mainloop()


if __name__ == "__main__":
    main()
