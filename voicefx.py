"""Voice effects shared by the Voice Box and the setup wizard.

Each voice in campaign/voices.yaml is a list of effects. Most are Spotify's
pedalboard plugins; PitchShift, RingMod and Static are our own real-time
versions (pedalboard's PitchShift needs the whole clip, so it can't run live).
"""

import numpy as np
import pedalboard as pb

# ------------------------------------------------------------------ effects --
class LivePitch:
    """Real-time pitch shifter: two read heads sweep a short delay line and crossfade.

    Pedalboard's own PitchShift needs the whole clip up front and outputs silence when
    fed live blocks, so this one does the job for the mic. Works well within about
    +/-7 semitones; past that it starts to warble.
    """

    def __init__(self, semitones=0.0, window_ms=40.0):
        self.semitones = float(semitones)
        self.window_ms = float(window_ms)
        self.buf = None

    def process(self, x, sr):
        x = x[0]
        n = x.shape[0]
        win = max(64, int(sr * self.window_ms / 1000))
        if self.buf is None or self.buf.shape[0] < 2 * win + 2 * n:
            self.size = 1 << int(np.ceil(np.log2(2 * win + 4 * n + 8)))
            self.buf = np.zeros(self.size, np.float32)
            self.w = 0
            self.phase = 0.0
        size = self.size
        idx = (self.w + np.arange(n)) % size
        self.buf[idx] = x
        ratio = 2.0 ** (self.semitones / 12.0)
        inc = (1.0 - ratio) / win                     # how fast the delay sweeps
        p1 = (self.phase + inc * np.arange(1, n + 1)) % 1.0
        p2 = (p1 + 0.5) % 1.0
        out = np.zeros(n, np.float32)
        for p in (p1, p2):
            delay = 1.0 + p * win
            pos = (self.w + np.arange(n)) - delay
            i0 = np.floor(pos).astype(np.int64)
            frac = (pos - i0).astype(np.float32)
            a = self.buf[i0 % size]
            b = self.buf[(i0 + 1) % size]
            out += (a + (b - a) * frac) * np.sin(np.pi * p).astype(np.float32) ** 2
        self.phase = float(p1[-1])
        self.w = (self.w + n) % size
        return out[None, :]


class RingMod:
    """Ring modulator: multiplies the voice by a low tone. The classic robot/droid buzz."""

    def __init__(self, freq_hz=50.0, mix=0.5):
        self.freq_hz = float(freq_hz)
        self.mix = float(mix)
        self.phase = 0.0

    def process(self, x, sr):
        n = x.shape[1]
        t = self.phase + 2 * np.pi * self.freq_hz * np.arange(n) / sr
        self.phase = float((t[-1] + 2 * np.pi * self.freq_hz / sr) % (2 * np.pi))
        carrier = np.sin(t).astype(np.float32)
        return x * ((1 - self.mix) + self.mix * carrier)


class Static:
    """Radio hiss and crackle that ride on your voice (silent when you are), so it never holds Discord's mic open."""

    def __init__(self, amount=0.15, crackle=0.3):
        self.amount = float(amount)
        self.crackle = float(crackle)
        self.env = 0.0
        self.rng = np.random.default_rng()

    def process(self, x, sr):
        n = x.shape[1]
        rms = float(np.sqrt(np.mean(x[0] ** 2)))
        self.env = 0.6 * self.env + 0.4 * rms
        noise = self.rng.standard_normal(n).astype(np.float32) * self.env * self.amount * 3.0
        if self.crackle > 0:
            pops = self.rng.random(n) < self.crackle * 0.0015
            noise += pops * self.rng.choice((-1.0, 1.0), n).astype(np.float32) * self.env * 6.0 * self.crackle
        return x + noise[None, :]


CUSTOM_STAGES = {"PitchShift": LivePitch, "RingMod": RingMod, "Static": Static}


class VoiceChain:
    """A voice: native Pedalboard effects plus our LivePitch, run block by block."""

    def __init__(self, stages):
        self.stages = stages

    def process(self, x, sr):
        for st in self.stages:
            x = st.process(x, sr, reset=False) if isinstance(st, pb.Pedalboard) else st.process(x, sr)
        return x


def make_plugin(spec):
    """{'Distortion': {'drive_db': 6}} -> pedalboard.Distortion(drive_db=6)"""
    (name, kwargs), = spec.items()
    cls = getattr(pb, name, None)
    if cls is None:
        raise ValueError(f"unknown effect '{name}'")
    return cls(**(kwargs or {}))


def make_stages(specs):
    """Group consecutive native effects into one Pedalboard; PitchShift becomes LivePitch."""
    stages, run = [], []
    for spec in specs or []:
        (name, kwargs), = spec.items()
        if name in CUSTOM_STAGES:
            if run:
                stages.append(pb.Pedalboard(run))
                run = []
            stages.append(CUSTOM_STAGES[name](**(kwargs or {})))
        else:
            run.append(make_plugin(spec))
    if run:
        stages.append(pb.Pedalboard(run))
    return stages


def make_chain(specs):
    return VoiceChain(make_stages(specs))
