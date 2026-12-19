#!/usr/bin/env python3
"""Small sound effects for shorts, synthesised (no downloads, no licence worries).

  sfx.py OUTDIR            writes whoosh.wav whoosh_short.wav riser.wav chime.wav ching.wav pop.wav bell.wav click.wav

Use them as audio_tracks in a plan, at a cut or on a key word, volume 0.3-0.6. Keep it light:
4-8 effects in a 60 s short is plenty; one on every cut gets tiring.
"""
import os, sys
import numpy as np
import soundfile as sf

SR = 48000
rng = np.random.default_rng(7)

def env(n, attack, release, shape=2.0):
    a = int(attack * SR); r = max(n - a, 1)
    e = np.ones(n)
    e[:a] = np.linspace(0, 1, a) ** shape if a else 1
    e[a:] = np.linspace(1, 0, r) ** shape
    return e

def bandsweep(noise, f0, f1, q=2.5):
    """Noise through a band-pass whose centre glides f0 -> f1 (state-variable filter)."""
    n = len(noise); out = np.zeros(n)
    low = band = 0.0
    fc = np.geomspace(f0, f1, n)
    for i in range(n):
        f = 2 * np.sin(np.pi * fc[i] / SR)
        low += f * band
        high = noise[i] - low - band / q
        band += f * high
        out[i] = band
    return out

def stereo(x, width=0.0):
    x = x / (np.max(np.abs(x)) + 1e-9) * 0.9
    if width:
        d = int(width * SR)
        return np.stack([x, np.concatenate([np.zeros(d), x[:-d]])], 1)
    return np.stack([x, x], 1)

def whoosh(dur=0.6, f0=300, f1=4000):
    n = int(dur * SR)
    x = bandsweep(rng.standard_normal(n), f0, f1) * env(n, dur * 0.6, dur * 0.4, 1.5)
    return stereo(x, 0.004)

def riser(dur=1.2):
    n = int(dur * SR)
    x = bandsweep(rng.standard_normal(n), 200, 6000, q=4) * env(n, dur * 0.95, dur * 0.05, 2.5)
    return stereo(x, 0.006)

def bell_tone(f, dur, partials=((1, 1.0), (2.76, 0.5), (5.40, 0.25), (8.93, 0.12)), decay=1.2):
    t = np.arange(int(dur * SR)) / SR
    x = sum(a * np.sin(2 * np.pi * f * k * t) * np.exp(-t * decay * k ** 0.7) for k, a in partials)
    return x * np.minimum(t / 0.004, 1)

def chime():
    a = bell_tone(1318.5, 1.6, decay=2.2)
    b = np.concatenate([np.zeros(int(0.09 * SR)), bell_tone(1760, 1.5, decay=2.4)])
    n = max(len(a), len(b))
    a, b = np.pad(a, (0, n - len(a))), np.pad(b, (0, n - len(b)))
    return stereo(a + 0.8 * b, 0.003)

def ching():
    t = np.arange(int(0.9 * SR)) / SR
    x = sum(np.sin(2 * np.pi * f * t) * np.exp(-t * d) for f, d in [(2637, 6), (3951, 8), (5274, 11), (3136, 7)])
    x += 0.3 * rng.standard_normal(len(t)) * np.exp(-t * 60)
    return stereo(x, 0.002)

def pop():
    t = np.arange(int(0.09 * SR)) / SR
    f = 900 * np.exp(-t * 25) + 250
    return stereo(np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 40))

def temple_bell():
    return stereo(bell_tone(196, 4.0, partials=((1, 1.0), (2.0, 0.45), (2.76, 0.35), (4.07, 0.2), (5.40, 0.1)),
                            decay=0.55), 0.005)

def click():
    t = np.arange(int(0.03 * SR)) / SR
    return stereo(rng.standard_normal(len(t)) * np.exp(-t * 300) + np.sin(2 * np.pi * 2000 * t) * np.exp(-t * 200))

MAKERS = {"whoosh": whoosh, "whoosh_short": lambda: whoosh(0.35, 500, 5000), "riser": riser, "chime": chime,
          "ching": ching, "pop": pop, "bell": temple_bell, "click": click}

if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "sfx"
    os.makedirs(out, exist_ok=True)
    for name, make in MAKERS.items():
        sf.write(os.path.join(out, f"{name}.wav"), make().astype(np.float32), SR, subtype="PCM_16")
        print(f"{out}/{name}.wav")
