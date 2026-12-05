"""Audio mixer for BD-13.

Discord voice plays a single audio source at a time, so BD-13 plays one
*Mixer* source that never ends and mixes everything into it:
  - one music bed (a looping file or a shuffled/ordered folder playlist),
    with smooth crossfades when the scene or Alert level changes
  - any number of one-shot sound effects layered over the music
Audio is 48 kHz, 16-bit stereo PCM, delivered in 20 ms frames.
"""

import os
import random
import threading

import numpy as np
import discord

FRAME_BYTES = 3840            # 20 ms of 48 kHz stereo s16le
FRAMES_PER_SECOND = 50
AUDIO_EXT = (".mp3", ".ogg", ".wav", ".flac", ".m4a", ".opus")
SILENCE = bytes(FRAME_BYTES)


def list_audio(path):
    """Return audio files for a file path or a folder path (sorted)."""
    if not path:
        return []
    if os.path.isfile(path):
        return [path]
    if os.path.isdir(path):
        return sorted(
            os.path.join(path, f) for f in os.listdir(path)
            if f.lower().endswith(AUDIO_EXT)
        )
    return []


def _open(path, normalize=False):
    # dynaudnorm evens out quiet ambiences and loud action tracks in real time
    af = ' -af "dynaudnorm=f=250:g=15:p=0.9:m=20"' if normalize else ""
    return discord.FFmpegPCMAudio(path, before_options="-nostdin", options=f"-vn -loglevel error{af}")


class MusicLayer:
    """A looping playlist (one file loops forever; a folder cycles through its files)."""

    def __init__(self, path, shuffle=True, gain=0.0, target=1.0, fade_frames=100):
        self.path = path
        self.files = list_audio(path)
        if shuffle:
            random.shuffle(self.files)
        self.index = 0
        self.source = None
        self.gain = gain
        self.target = target
        self.step = abs(target - gain) / max(fade_frames, 1)

    @property
    def empty(self):
        return not self.files

    def _next_source(self):
        if not self.files:
            return None
        path = self.files[self.index % len(self.files)]
        self.index += 1
        try:
            return _open(path, normalize=True)
        except Exception as e:  # unreadable file: skip it
            print(f"[mixer] could not open {path}: {e}")
            return None

    def read(self):
        if not self.files:
            return None
        for _ in range(len(self.files) + 1):
            if self.source is None:
                self.source = self._next_source()
                if self.source is None:
                    continue
            data = self.source.read()
            if len(data) == FRAME_BYTES:
                return data
            # track ended (or partial frame): move to next track
            self.source.cleanup()
            self.source = None
        return None

    def fade_to(self, target, fade_frames):
        self.target = target
        self.step = abs(target - self.gain) / max(fade_frames, 1)

    def tick_gain(self):
        if self.gain < self.target:
            self.gain = min(self.target, self.gain + self.step)
        elif self.gain > self.target:
            self.gain = max(self.target, self.gain - self.step)

    def cleanup(self):
        if self.source:
            self.source.cleanup()
            self.source = None


class OneShot:
    def __init__(self, path, gain=1.0):
        self.path = path
        self.gain = gain
        self.source = _open(path)

    def read(self):
        data = self.source.read()
        return data if len(data) == FRAME_BYTES else None

    def cleanup(self):
        self.source.cleanup()


class Mixer(discord.AudioSource):
    def __init__(self, music_volume=0.35, sfx_volume=0.8, fade_seconds=2.5):
        self.lock = threading.Lock()
        self.music = None            # current MusicLayer
        self.fading_out = []         # MusicLayers fading to silence
        self.sfx = []                # active OneShots
        self.music_volume = music_volume
        self.sfx_volume = sfx_volume
        self.fade_frames = int(fade_seconds * FRAMES_PER_SECOND)
        self.current_music_path = None
        self.frames_sent = 0
        self.loud_frames = 0
        self.last_peak = 0

    # ---- control (called from the bot's event loop thread) ----
    def play_music(self, path, shuffle=True, fade=True):
        """Crossfade to a new music bed. path=None fades music out."""
        if path == self.current_music_path:
            return
        frames = self.fade_frames if fade else 1
        with self.lock:
            if self.music is not None:
                self.music.fade_to(0.0, frames)
                self.fading_out.append(self.music)
                self.music = None
            if path:
                layer = MusicLayer(path, shuffle=shuffle, gain=0.0, target=1.0, fade_frames=frames)
                if layer.empty:
                    print(f"[mixer] no audio files found at {path}")
                else:
                    self.music = layer
            self.current_music_path = path

    def stop_music(self, fade=True):
        self.play_music(None, fade=fade)

    def play_sfx(self, path, gain=1.0):
        try:
            shot = OneShot(path, gain)
        except Exception as e:
            print(f"[mixer] could not play {path}: {e}")
            return False
        with self.lock:
            self.sfx.append(shot)
        return True

    def stop_all(self):
        with self.lock:
            for layer in [self.music, *self.fading_out]:
                if layer:
                    layer.cleanup()
            for s in self.sfx:
                s.cleanup()
            self.music, self.fading_out, self.sfx = None, [], []
            self.current_music_path = None

    # ---- discord.AudioSource interface (called from the audio thread) ----
    def is_opus(self):
        return False

    def read(self):
        with self.lock:
            acc = None

            def add(data, gain):
                nonlocal acc
                if data is None or gain <= 0:
                    return
                arr = np.frombuffer(data, dtype=np.int16).astype(np.float32) * gain
                acc = arr if acc is None else acc + arr

            if self.music is not None:
                self.music.tick_gain()
                add(self.music.read(), self.music.gain * self.music_volume)

            still_fading = []
            for layer in self.fading_out:
                layer.tick_gain()
                if layer.gain <= 0:
                    layer.cleanup()
                    continue
                add(layer.read(), layer.gain * self.music_volume)
                still_fading.append(layer)
            self.fading_out = still_fading

            alive = []
            for shot in self.sfx:
                data = shot.read()
                if data is None:
                    shot.cleanup()
                    continue
                add(data, shot.gain * self.sfx_volume)
                alive.append(shot)
            self.sfx = alive

        self.frames_sent += 1
        if acc is None:
            self.last_peak = 0
            return SILENCE          # never return b'' so the player keeps running
        out = np.clip(acc, -32768, 32767).astype(np.int16)
        self.last_peak = int(np.abs(out).max())
        if self.last_peak > 200:
            self.loud_frames += 1
        return out.tobytes()

    def cleanup(self):
        self.stop_all()
