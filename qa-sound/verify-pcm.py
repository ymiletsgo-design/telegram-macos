#!/usr/bin/env python3
import argparse
import array
import math
from pathlib import Path
import statistics
import sys

p = argparse.ArgumentParser()
p.add_argument("pcm", type=Path)
p.add_argument("--frequency", type=int, default=997)
p.add_argument("--mode", choices=["playing", "quiet"], required=True)
a = p.parse_args()
raw = a.pcm.read_bytes()
assert len(raw) >= 48000*2, "fewer than one second of PCM; capture invalid"
samples = array.array("h")
samples.frombytes(raw[:len(raw)//2*2])
if sys.byteorder != "little":
    samples.byteswap()
window = 4800
tones = 0
loud = 0
for place in range(0, len(samples)-window+1, window):
    values = samples[place:place+window]
    rms = math.sqrt(sum(x*x for x in values)/window)
    if rms < 100:
        continue
    loud += 1
    # Compare the known analyzer tone to other frequencies (non-song fixture).
    def power(f):
        t = 2*math.pi*f/48000
        return sum(x*math.sin(i*t) for i,x in enumerate(values))**2 + sum(x*math.cos(i*t) for i,x in enumerate(values))**2
    expected = power(a.frequency)
    if expected > 10 * max(power(a.frequency-50),power(a.frequency+50),1):
        tones += 1
print(f"duration={len(samples)/48000:.3f}s loud_windows={loud} target_tone_windows={tones}")
if a.mode == "playing":
    assert tones >= 8, "fewer than 0.8 seconds of expected video sound reached the real sink"
else:
    assert loud <= 1, "unexpected audible PCM while paused/after playback"
