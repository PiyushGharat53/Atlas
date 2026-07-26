"""
ui/sound_manager.py
-------------------
Centralised sound system for A.T.L.A.S.

Generates all sounds programmatically — no external asset files required.
Gracefully degrades if pygame is not installed (all calls become no-ops).

Usage
-----
    from ui.sound_manager import SoundManager
    sfx = SoundManager()
    sfx.play("boot")      # startup sweep
    sfx.play("click")     # button click
    sfx.play("hover")     # panel hover
    sfx.play("notify")    # message received
    sfx.play("hum")       # ambient loop  (loops until sfx.stop("hum"))
    sfx.stop("hum")
    sfx.set_enabled(False) # mute all
"""

import logging
import io
import math
import struct
import wave
import tempfile
import os
import threading

logger = logging.getLogger(__name__)

try:
    import pygame
    pygame.mixer.pre_init(frequency=44100, size=-16, channels=1, buffer=512)
    pygame.mixer.init()
    _PYGAME_OK = True
    logger.info("SoundManager: pygame.mixer initialised.")
except Exception as exc:
    _PYGAME_OK = False
    logger.warning("SoundManager: pygame unavailable (%s) — sounds disabled.", exc)


# ---------------------------------------------------------------------------
# WAV synthesis helpers
# ---------------------------------------------------------------------------

def _make_wav_bytes(samples: list[float], rate: int = 44100) -> bytes:
    """Convert normalised float samples [-1,1] to 16-bit mono WAV bytes."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        raw = b"".join(
            struct.pack("<h", max(-32767, min(32767, int(s * 32767))))
            for s in samples
        )
        wf.writeframes(raw)
    return buf.getvalue()


def _sine(freq: float, duration: float, rate: int = 44100,
          amplitude: float = 0.4) -> list[float]:
    n = int(rate * duration)
    return [amplitude * math.sin(2 * math.pi * freq * i / rate)
            for i in range(n)]


def _envelope(samples: list[float], attack: float = 0.05,
              release: float = 0.15, rate: int = 44100) -> list[float]:
    """Apply linear attack + release envelope."""
    n      = len(samples)
    atk_n  = int(attack  * rate)
    rel_n  = int(release * rate)
    out    = list(samples)
    for i in range(min(atk_n, n)):
        out[i] *= i / atk_n
    for i in range(min(rel_n, n)):
        idx = n - 1 - i
        out[idx] *= i / rel_n
    return out


def _generate_boot(rate: int = 44100) -> bytes:
    """
    Cinematic robot waking-up sound — ~3.3 s.

    Layers:
      0.00–0.30 s  Low power-hum rising from silence (deep drone)
      0.20–0.60 s  Mid-frequency servo whirr / spin-up
      0.55–0.90 s  Three rapid digital chirps (ascending tones)
      0.85–1.40 s  Bright high-frequency initialisation sweep
      1.35–1.90 s  Confirmation chord (two-tone harmonic resolve)
      2.05–3.30 s  Robotic vocoder-syllable announcement that reads as
                   "A.T.L.A.S — INITIALIZED": each syllable is a short
                   ring-modulated carrier tone (classic talking-robot /
                   vocoder texture), timed in a syllable cadence rather
                   than using real speech synthesis.
    """
    n_total = int(rate * 3.30)
    out = [0.0] * n_total

    def add(start_s: float, end_s: float, gen_fn):
        s = int(start_s * rate)
        e = int(end_s   * rate)
        seg = gen_fn(e - s, rate)
        for i, v in enumerate(seg):
            if s + i < len(out):
                out[s + i] += v

    # 1. Low power drone rising from nothing
    def drone(n, r):
        return [
            0.22 * math.sin(2 * math.pi * 60 * i / r) * min(1.0, i / (r * 0.25))
            for i in range(n)
        ]

    # 2. Servo spin-up: frequency sweeps 200→1400 Hz
    def servo(n, r):
        dur = n / r
        return [
            0.18 * math.sin(2 * math.pi * (200 + 1200 * (i / n) ** 1.4) * i / r) *
            math.sin(math.pi * i / n)
            for i in range(n)
        ]

    # 3. Three digital chirps
    def chirp(n, r, base_freq):
        return [
            0.28 * math.sin(2 * math.pi * (base_freq + 800 * (i / n)) * i / r) *
            math.exp(-4 * i / n)
            for i in range(n)
        ]

    # 4. High init sweep 800→3200 Hz
    def sweep(n, r):
        return [
            0.20 * math.sin(2 * math.pi * (800 + 2400 * (i / n) ** 0.7) * i / r) *
            math.sin(math.pi * i / n)
            for i in range(n)
        ]

    # 5. Final two-tone confirmation chord
    def chord(n, r):
        env = [math.sin(math.pi * i / n) ** 0.5 for i in range(n)]
        return [
            (0.20 * math.sin(2 * math.pi * 880  * i / r) +
             0.16 * math.sin(2 * math.pi * 1320 * i / r)) * env[i]
            for i in range(n)
        ]

    # 6. Robotic vocoder-syllable announcement — "A.T.L.A.S — INITIALIZED"
    #    Each "syllable" is a short carrier tone amplitude-modulated by a
    #    fast ring-mod tone, giving the classic talking-robot/vocoder
    #    texture without needing real speech synthesis.
    def syllable(n, r, carrier_freq, mod_freq, formant_shift=1.0):
        out_s = []
        for i in range(n):
            t = i / r
            carrier = math.sin(2 * math.pi * carrier_freq * formant_shift * t)
            mod     = 0.5 + 0.5 * math.sin(2 * math.pi * mod_freq * t)
            buzz    = math.sin(2 * math.pi * carrier_freq * 2.0 * formant_shift * t) * 0.35
            env     = math.sin(math.pi * min(1.0, i / max(1, n * 0.12))) \
                      if i < n * 0.12 else \
                      (math.sin(math.pi * (1 - (i - n*0.12) / (n*0.88))) ** 0.6
                       if i > n * 0.12 else 1.0)
            out_s.append(0.30 * (carrier * 0.7 + buzz) * mod * env)
        return out_s

    # Syllable cadence roughly mapped to "A-T-L-A-S  IN-I-TIAL-IZED"
    # (start_s, dur_s, carrier_freq, mod_freq, formant_shift)
    syllable_plan = [
        (2.05, 0.10, 480,  60, 1.00),   # A
        (2.17, 0.08, 620,  90, 1.15),   # T
        (2.27, 0.11, 440,  55, 0.95),   # L
        (2.40, 0.10, 480,  60, 1.00),   # A
        (2.52, 0.12, 560,  70, 1.05),   # S
        (2.70, 0.11, 500,  65, 1.00),   # IN
        (2.83, 0.09, 540,  75, 1.10),   # I
        (2.94, 0.13, 460,  58, 0.92),   # TIAL
        (3.10, 0.16, 420,  50, 0.88),   # IZED
    ]
    for start_s, dur_s, cf, mf, fs in syllable_plan:
        add(start_s, start_s + dur_s,
            lambda n, r, cf=cf, mf=mf, fs=fs: syllable(n, r, cf, mf, fs))

    add(0.00, 0.55, drone)
    add(0.20, 0.65, servo)
    add(0.55, 0.68, lambda n, r: chirp(n, r, 600))
    add(0.70, 0.83, lambda n, r: chirp(n, r, 900))
    add(0.85, 0.98, lambda n, r: chirp(n, r, 1200))
    add(0.85, 1.40, sweep)
    add(1.35, 1.95, chord)

    # Normalise to avoid clipping
    peak = max(abs(v) for v in out) or 1.0
    out  = [v / peak * 0.80 for v in out]

    return _make_wav_bytes(out)


def _generate_click(rate: int = 44100) -> bytes:
    """Short crisp UI click — 0.06 s."""
    samples = _envelope(
        _sine(1800, 0.025, rate, 0.5) + _sine(900, 0.035, rate, 0.25),
        attack=0.002, release=0.03
    )
    return _make_wav_bytes(samples)


def _generate_hover(rate: int = 44100) -> bytes:
    """Soft high tick — 0.08 s."""
    samples = _envelope(_sine(2400, 0.08, rate, 0.18),
                        attack=0.005, release=0.06)
    return _make_wav_bytes(samples)


def _generate_notify(rate: int = 44100) -> bytes:
    """Two-tone chime — 0.45 s."""
    s1 = _sine(880,  0.18, rate, 0.38)
    s2 = _sine(1320, 0.27, rate, 0.28)
    # Blend with 0.1 s gap
    gap    = [0.0] * int(0.08 * rate)
    merged = _envelope(s1 + gap + s2, attack=0.01, release=0.18)
    return _make_wav_bytes(merged)


def _generate_hum(rate: int = 44100) -> bytes:
    """
    2-second seamlessly-loopable ambient hum.
    Low drone + subtle harmonic shimmer.
    """
    duration = 2.0
    n        = int(rate * duration)
    samples: list[float] = []
    for i in range(n):
        t = i / rate
        v = (0.10 * math.sin(2 * math.pi * 55  * t) +
             0.05 * math.sin(2 * math.pi * 110 * t) +
             0.03 * math.sin(2 * math.pi * 165 * t) +
             0.02 * math.sin(2 * math.pi * 220 * t + math.sin(t * 0.8)))
        samples.append(v)
    return _make_wav_bytes(samples)


# ---------------------------------------------------------------------------
# SoundManager
# ---------------------------------------------------------------------------

class SoundManager:
    """
    Thread-safe sound player.  All public methods are safe to call from
    the Qt main thread.  Actual playback is handled by pygame which runs
    its own audio thread internally.
    """

    _GENERATORS = {
        "boot":   _generate_boot,
        "click":  _generate_click,
        "hover":  _generate_hover,
        "notify": _generate_notify,
        "hum":    _generate_hum,
    }

    def __init__(self, enabled: bool = True) -> None:
        self._enabled  = enabled and _PYGAME_OK
        self._sounds:  dict[str, "pygame.mixer.Sound"] = {}
        self._channels: dict[str, "pygame.mixer.Channel"] = {}

        if self._enabled:
            self._load_all()

    # ------------------------------------------------------------------
    # Loading
    # ------------------------------------------------------------------

    def _load_all(self) -> None:
        """Generate and cache all sounds in a background thread."""
        thread = threading.Thread(target=self._load_worker, daemon=True)
        thread.start()

    def _load_worker(self) -> None:
        for name, gen_fn in self._GENERATORS.items():
            try:
                wav_bytes = gen_fn()
                buf       = io.BytesIO(wav_bytes)
                sound     = pygame.mixer.Sound(file=buf)
                self._sounds[name] = sound
                logger.debug("SoundManager: loaded '%s'.", name)
            except Exception as exc:
                logger.warning("SoundManager: failed to load '%s': %s", name, exc)

    # ------------------------------------------------------------------
    # Playback
    # ------------------------------------------------------------------

    def play(self, name: str, loop: bool = False) -> None:
        """
        Play a sound by name.  Safe to call even if sound isn't loaded yet.

        Parameters
        ----------
        name:  "boot" | "click" | "hover" | "notify" | "hum"
        loop:  If True, loops until stop() is called (used for "hum").
        """
        if not self._enabled:
            return
        sound = self._sounds.get(name)
        if sound is None:
            return
        try:
            loops = -1 if loop else 0
            ch    = sound.play(loops=loops)
            if ch:
                self._channels[name] = ch
        except Exception as exc:
            logger.debug("SoundManager.play('%s') error: %s", name, exc)

    def stop(self, name: str) -> None:
        """Stop a looping sound."""
        if not self._enabled:
            return
        ch = self._channels.get(name)
        if ch:
            try:
                ch.stop()
            except Exception:
                pass

    def play_hum(self) -> None:
        """Start ambient loop."""
        self.play("hum", loop=True)

    def stop_hum(self) -> None:
        """Stop ambient loop."""
        self.stop("hum")

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------

    def set_enabled(self, enabled: bool) -> None:
        """Mute / unmute all sounds at runtime."""
        if not _PYGAME_OK:
            return
        self._enabled = enabled
        if not enabled:
            try:
                pygame.mixer.stop()
            except Exception:
                pass
        logger.info("SoundManager: enabled=%s", enabled)

    def set_volume(self, volume: float) -> None:
        """Set master volume 0.0 – 1.0."""
        if not self._enabled:
            return
        vol = max(0.0, min(1.0, volume))
        for sound in self._sounds.values():
            try:
                sound.set_volume(vol)
            except Exception:
                pass

    @property
    def is_enabled(self) -> bool:
        return self._enabled