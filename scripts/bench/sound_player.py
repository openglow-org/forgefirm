#!/usr/bin/env python3
# Copyright 2026 514 LLC d/b/a OpenGlow
# Written by Scott Wiederhold
# https://community.openglow.org
# SPDX-License-Identifier:    MIT
"""Sound player: put a sound on the speaker to judge it by ear.

    sound_player.py names
    sound_player.py status
    sound_player.py play --sound rising [--volume 60] [--times 2]
    sound_player.py walk [--volume 60]
    sound_player.py tone --hz 880 --ms 400 [--wave sine] [--volume 60]

names    lists the sounds this tool makes.
status   the driver's numbers: samples a second, whether a sound plays, how
         many sounds a run start silenced, and how many times the PWM ran
         dry with more queued.
play     one sound, by name.
walk     every sound in turn, its name printed as it starts.
tone     one tone of a chosen pitch, length and wave.

--volume is 0 to 100, the swing around the middle level. --prescale (1 to
4), --lead-ms (0 to 500) and --settle-ms (0 to 500) set the driver's clock
divider, the silent lead ahead of the amplifier's enable and the silence
after it for this run; each is put back as found.

Runs on the board. The driver plays a sound only while no run plays: under
a run the tool says so and plays nothing, and a run that starts silences
the sound at once.
"""
import argparse
import errno
import math
import os
import sys
import time

import gfbench

SYSFS = gfbench.BOARD_SYSFS + "/sound/"
DEVICE = "/dev/glowforge_sound"
MID = 128


def rd(name):
    with open(SYSFS + name) as f:
        return f.read().strip()


def wr(name, value):
    with open(SYSFS + name, "w") as f:
        f.write(str(value))


def tone(rate, hz, ms, wave="sine", level=1.0, hz_end=None, decay=0.0):
    """One tone as floats in -1..1: @hz to @hz_end over @ms (a sweep when
    they differ), a 4 ms fade at each end so it starts and stops without a
    click, and with @decay a bell's fall (1 = to nothing by the end)."""
    n = max(1, int(rate * ms / 1000.0))
    fade = max(1, int(rate * 0.004))
    hz_end = hz if hz_end is None else hz_end
    out = []
    phase = 0.0
    for i in range(n):
        f = hz + (hz_end - hz) * i / n
        phase += 2.0 * math.pi * f / rate
        if wave == "square":
            v = 1.0 if math.sin(phase) >= 0 else -1.0
        elif wave == "saw":
            v = (phase / math.pi) % 2.0 - 1.0
        else:
            v = math.sin(phase)
        env = min(1.0, i / fade, (n - 1 - i) / fade)
        if decay:
            env *= math.exp(-5.0 * decay * i / n)
        out.append(v * env * level)
    return out


def rest(rate, ms):
    return [0.0] * int(rate * ms / 1000.0)


def bell(rate, hz, ms):
    """A struck tone: the note and a quieter octave, falling away."""
    a = tone(rate, hz, ms, decay=1.0, level=0.75)
    b = tone(rate, hz * 2.0, ms, decay=1.6, level=0.25)
    return [x + y for x, y in zip(a, b)]


def seq(*parts):
    out = []
    for p in parts:
        out.extend(p)
    return out


# name: (what it is, a function of the rate that makes it)
SOUNDS = [
    ("tick", "one short click", lambda r: tone(r, 2000, 12)),
    ("beep", "one beep", lambda r: tone(r, 880, 160)),
    ("beep-low", "one low beep", lambda r: tone(r, 330, 300)),
    ("beep-high", "one high beep", lambda r: tone(r, 1760, 120)),
    ("double", "two beeps", lambda r: seq(tone(r, 880, 110), rest(r, 90), tone(r, 880, 110))),
    ("triple", "three quick beeps",
     lambda r: seq(tone(r, 1047, 80), rest(r, 70), tone(r, 1047, 80), rest(r, 70), tone(r, 1047, 80))),
    ("rising", "two tones, the second higher", lambda r: seq(tone(r, 660, 140), tone(r, 880, 200))),
    ("falling", "two tones, the second lower", lambda r: seq(tone(r, 880, 140), tone(r, 660, 220))),
    ("arpeggio", "three rising notes",
     lambda r: seq(tone(r, 523, 110), tone(r, 659, 110), tone(r, 784, 220))),
    ("descend", "three falling notes",
     lambda r: seq(tone(r, 784, 110), tone(r, 659, 110), tone(r, 523, 260))),
    ("chirp-up", "a quick sweep up", lambda r: tone(r, 600, 220, hz_end=1800)),
    ("chirp-down", "a quick sweep down", lambda r: tone(r, 1800, 260, hz_end=500)),
    ("chime", "one struck note, falling away", lambda r: bell(r, 1047, 700)),
    ("chime-two", "two struck notes", lambda r: seq(bell(r, 1319, 350), bell(r, 1047, 700))),
    ("buzz", "a low square buzz, twice",
     lambda r: seq(tone(r, 220, 200, wave="square", level=0.7), rest(r, 120),
                   tone(r, 220, 200, wave="square", level=0.7))),
    ("alarm", "two tones in turn, four times",
     lambda r: seq(*([tone(r, 950, 140), tone(r, 650, 140)] * 4))),
    ("siren", "a slow sweep up and down, twice",
     lambda r: seq(*([tone(r, 500, 450, hz_end=1200), tone(r, 1200, 450, hz_end=500)] * 2))),
    ("urgent", "fast high beeps, six",
     lambda r: seq(*([tone(r, 1568, 70), rest(r, 60)] * 6))),
]


def pcm(samples, volume):
    """Unsigned 8-bit, the middle level at rest, ending on it."""
    swing = 127.0 * volume / 100.0
    out = bytearray(len(samples) + 1)
    for i, v in enumerate(samples):
        out[i] = max(0, min(255, int(round(MID + max(-1.0, min(1.0, v)) * swing))))
    out[-1] = MID
    return bytes(out)


def play(label, data, rate):
    """Writes the sound and waits for its end. False when a run refused or
    silenced it."""
    print("%-12s %5.2f s" % (label, len(data) / float(rate)), flush=True)
    fd = os.open(DEVICE, os.O_WRONLY)
    try:
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
        os.fsync(fd)
    except OSError as e:
        if e.errno == errno.EBUSY:
            print("  not played: a run plays or started (the driver refuses a sound under a run)")
            return False
        if e.errno == errno.ENODEV:
            sys.exit("the sound driver has no engine to ask: the stepper driver did not load")
        raise
    finally:
        os.close(fd)
    return True


def status():
    for name, what in (("rate", "samples a second"), ("playing", "a sound plays"),
                       ("cuts", "sounds a run start silenced"),
                       ("starved", "times the PWM ran dry with more queued"),
                       ("prescale", "clock divider"), ("lead_ms", "silent lead, ms"),
                       ("settle_ms", "silence after the amplifier's enable, ms")):
        print("%-9s %-8s %s" % (name, rd(name), what))


def main():
    ap = argparse.ArgumentParser(description="Put a sound on the speaker.")
    ap.add_argument("mode", choices=["names", "status", "play", "walk", "tone"])
    ap.add_argument("--sound", default="beep", help="play: a name from `names`")
    ap.add_argument("--volume", type=float, default=60.0, help="0 to 100")
    ap.add_argument("--times", type=int, default=1, help="play: how many times, half a second apart")
    ap.add_argument("--hz", type=float, default=880.0, help="tone: pitch, 50 to 6000")
    ap.add_argument("--ms", type=float, default=400.0, help="tone: length, 10 to 5000")
    ap.add_argument("--wave", default="sine", choices=["sine", "square", "saw"])
    ap.add_argument("--prescale", type=int, default=None, help="the driver's clock divider for this run, 1 to 4")
    ap.add_argument("--lead-ms", type=int, default=None, help="the silent lead for this run, 0 to 500")
    ap.add_argument("--settle-ms", type=int, default=None,
                    help="the silence after the amplifier's enable for this run, 0 to 500")
    args = ap.parse_args()

    if args.mode == "names":
        for name, what, _ in SOUNDS:
            print("%-12s %s" % (name, what))
        return 0
    if not gfbench.LOCAL:
        sys.exit("run this on the board: it writes the sound device")
    if not os.path.exists(DEVICE):
        sys.exit("no %s: this image's module has no sound driver, or it did not load" % DEVICE)
    if args.mode == "status":
        status()
        return 0
    if not 0 <= args.volume <= 100:
        sys.exit("--volume takes 0 to 100")
    if not 1 <= args.times <= 20:
        sys.exit("--times takes 1 to 20")
    if not (50 <= args.hz <= 6000 and 10 <= args.ms <= 5000):
        sys.exit("--hz takes 50 to 6000, --ms 10 to 5000")
    names = [n for n, _, _ in SOUNDS]
    if args.mode == "play" and args.sound not in names:
        sys.exit("no sound %r: one of %s" % (args.sound, ", ".join(names)))

    gfbench.exit_on_signal()
    found = {"prescale": rd("prescale"), "lead_ms": rd("lead_ms"), "settle_ms": rd("settle_ms")}

    def stop_sound():
        wr("stop", 1)

    def settings_back():
        # A setting is taken only while no sound plays, and forgectrl's
        # player can start one at any moment: each write follows a stop,
        # and is made again when a sound got in between.
        for name, value in found.items():
            for _ in range(50):
                if rd(name) == value:
                    break
                try:
                    wr("stop", 1)
                    wr(name, value)
                except OSError as e:
                    if e.errno != errno.EBUSY:
                        raise
                    time.sleep(0.1)
            if rd(name) != value:
                raise OSError(errno.EBUSY, "%s stays %s, found %s" % (name, rd(name), value))

    try:
        if args.prescale is not None:
            wr("prescale", args.prescale)
        if args.lead_ms is not None:
            wr("lead_ms", args.lead_ms)
        if args.settle_ms is not None:
            wr("settle_ms", args.settle_ms)
        rate = int(rd("rate"))
        print("%d samples a second, volume %g" % (rate, args.volume), flush=True)
        if args.mode == "tone":
            play("%g Hz %s" % (args.hz, args.wave), pcm(tone(rate, args.hz, args.ms, args.wave), args.volume), rate)
        elif args.mode == "play":
            make = dict((n, m) for n, _, m in SOUNDS)[args.sound]
            data = pcm(make(rate), args.volume)
            for i in range(args.times):
                if not play(args.sound, data, rate):
                    break
                if i + 1 < args.times:
                    time.sleep(0.5)
        else:
            for name, _, make in SOUNDS:
                if not play(name, pcm(make(rate), args.volume), rate):
                    break
                time.sleep(0.9)
    finally:
        failed = gfbench.put_back(("stop the sound", stop_sound),
                                  ("put the driver's settings back", settings_back))
    if failed:
        return 1
    print("after: cuts %s, starved %s" % (rd("cuts"), rd("starved")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
