#!/usr/bin/env python3
# Copyright 2026 514 LLC d/b/a OpenGlow
# Written by Scott Wiederhold
# https://community.openglow.org
# SPDX-License-Identifier:    MIT
"""Button color viewer: put a color and a pattern on the button to judge it
by eye.

    button_colors.py names
    button_colors.py show  --color orange [--pattern breathe] [--seconds 10]
    button_colors.py walk  [--pattern solid] [--seconds 3]
    button_colors.py states [--seconds 6]

names    lists the color names (the factory firmware's fourteen) with their
         red, green and blue levels.
show     one color, named or as R,G,B (0 to 255 each).
walk     every named color in turn, its name printed as it comes up.
states   every light the firmware writes, each exactly as its owner
         writes it.

Patterns: solid, breathe (0.8 s up, 0.8 s down, a slow fade), blink (0.35 s
on, 0.35 s off), flash (1 s on, 1 s off) and fast (0.24 s on, 0.24 s off).

A pattern that is not solid is the LED trigger's own pulse on every lit
channel, written once and left to the kernel, as the firmware's writers
leave theirs: each channel swings between dark and its own level, so an
orange breathes as orange.

Runs on the board. forgectrl writes the button whenever the light it shows
changes, so the tool stops the controller through forgectrl for the time it
shows a light (an idle machine only) and starts it again at the end; the
LEDs are put back as they were found on every exit. It starts from a dark
button only: a light forgectrl shows (a fault's red flash, the smoke
clear's sky blue) can end while the tool runs, and forgectrl would not
write over the copy the tool put back.
"""
import argparse
import sys
import time

import gfbench

LEDS = "/sys/class/leds/button_led_%d/%s"   # 1 red, 2 green, 3 blue

COLORS = [
    ("black", (0, 0, 0)),
    ("white", (200, 255, 255)),
    ("red", (255, 0, 0)),
    ("orange", (255, 128, 0)),
    ("yellow", (255, 255, 0)),
    ("lime", (128, 255, 0)),
    ("green", (0, 255, 0)),
    ("teal", (0, 255, 128)),
    ("cyan", (0, 255, 255)),
    ("skyblue", (0, 128, 255)),
    ("blue", (0, 0, 255)),
    ("purple", (128, 0, 255)),
    ("magenta", (255, 0, 255)),
    ("pink", (255, 0, 128)),
]

# pattern: (on_ms, off_ms, speed)
PATTERNS = {
    "solid": (0, 0, 160),
    "breathe": (800, 800, 40),
    "blink": (350, 350, 160),
    "flash": (1000, 1000, 160),
    "fast": (240, 240, 160),
}

# The lights the firmware writes, as their owners write them: (what it
# says, (r, g, b) targets, on_ms, off_ms, speed). Each is the trigger's
# own pulse, written once.
STATES = [
    ("a press arms the laser and starts or continues the job: breathing green", (0, 255, 0), 800, 800, 40),
    ("the laser is armed and the job runs: solid green", (0, 255, 0), 0, 0, 160),
    ("armed and paused, a press resumes the job: blinking green", (0, 255, 0), 240, 240, 160),
    ("the head moves with the laser not armed: solid white", (200, 255, 255), 0, 0, 160),
    ("the job waits on the machine and goes on by itself: solid amber", (255, 110, 0), 0, 0, 160),
    ("something away from the button is wanted: blinking amber", (255, 110, 0), 350, 350, 160),
    ("a fault, named on the control panel: red, flashing slowly", (255, 0, 0), 1000, 1000, 160),
    ("a fault that is a danger while it lasts: red, flashing fast", (255, 0, 0), 240, 240, 160),
    ("the controller's alarm: solid red", (255, 0, 0), 0, 0, 160),
    ("a job has ended and the fans clear its smoke: solid sky blue", (0, 128, 255), 0, 0, 160),
    ("the X and Y motors are released, and the lid closing or a press energizes them: blinking magenta",
     (255, 0, 255), 240, 240, 160),
    ("setup waits for the press that accepts: breathing teal", (0, 180, 200), 1400, 1400, 16),
    ("setup ended with nothing recommended: solid green", (0, 255, 40), 0, 0, 160),
    ("nothing is asked of the operator: dark", (0, 0, 0), 0, 0, 160),
]


def led_rd(ch, attr):
    with open(LEDS % (ch, attr)) as f:
        return f.read().strip()


def led_wr(ch, attr, val):
    with open(LEDS % (ch, attr), "w") as f:
        f.write(str(val))


def targets(rgb, speed):
    """The three targets, any pulse stopped first (the trigger keeps a
    pulse going under a new target)."""
    for ch in (1, 2, 3):
        led_wr(ch, "pulse_on", 0)
        led_wr(ch, "pulse_off", 0)
        led_wr(ch, "speed", speed)
        led_wr(ch, "target", rgb[ch - 1])


def show(label, rgb, on_ms, off_ms, speed, seconds):
    """The pattern written once, the kernel keeping it up: the pulse on
    every lit channel."""
    print("%-72s R %3d  G %3d  B %3d" % (label, rgb[0], rgb[1], rgb[2]), flush=True)
    targets(rgb, speed)
    if on_ms and off_ms:
        for ch in (1, 2, 3):
            if rgb[ch - 1]:
                led_wr(ch, "pulse_on", on_ms)
                led_wr(ch, "pulse_off", off_ms)
    time.sleep(seconds)


def parse_color(text):
    names = dict(COLORS)
    key = text.strip().lower()
    if key in names:
        return key, names[key]
    parts = key.replace(",", " ").split()
    try:
        rgb = tuple(int(p) for p in parts)
    except ValueError:
        rgb = ()
    if len(rgb) != 3 or any(v < 0 or v > 255 for v in rgb):
        sys.exit("no color %r: a name from `names`, or R,G,B with each 0 to 255" % text)
    return "%d,%d,%d" % rgb, rgb


def controller_running():
    status, mode = gfbench.forgectrl_get("/mode")
    if status != 200 or not isinstance(mode, dict):
        sys.exit("forgectrl does not answer /mode (%s): start it, or stop the controller yourself" % status)
    return mode.get("controller") == "running"


def machine_idle():
    status, st = gfbench.forgectrl_get("/status")
    return status == 200 and isinstance(st, dict) and st.get("state") == "idle"


def main():
    ap = argparse.ArgumentParser(description="Put a color and a pattern on the button.")
    ap.add_argument("mode", choices=["names", "show", "walk", "states"])
    ap.add_argument("--color", default="white", help="show: a name from `names`, or R,G,B")
    ap.add_argument("--pattern", default="solid", choices=sorted(PATTERNS))
    ap.add_argument("--seconds", type=float, default=None,
                    help="how long each light stays (show 10, walk 3, states 6)")
    args = ap.parse_args()

    if args.mode == "names":
        for name, rgb in COLORS:
            print("%-8s R %3d  G %3d  B %3d" % (name, rgb[0], rgb[1], rgb[2]))
        return 0
    if not gfbench.LOCAL:
        sys.exit("run this on the board: it writes the LEDs and stops the controller through forgectrl")
    seconds = args.seconds if args.seconds is not None else {"show": 10.0, "walk": 3.0, "states": 6.0}[args.mode]
    if not 0.5 <= seconds <= 600:
        sys.exit("--seconds takes 0.5 to 600")
    color = parse_color(args.color)     # before anything is stopped

    gfbench.exit_on_signal()
    found = {ch: {a: led_rd(ch, a) for a in ("target", "speed", "pulse_on", "pulse_off")} for ch in (1, 2, 3)}
    if any(int(attrs["target"]) or int(attrs["pulse_on"]) for attrs in found.values()):
        sys.exit("the button is lit: wait until it is dark (a fault acknowledged, the smoke clear over); "
                 "nothing was written")
    stopped = False

    def leds_back():
        for ch, attrs in found.items():
            led_wr(ch, "pulse_on", 0)
            led_wr(ch, "pulse_off", 0)
            led_wr(ch, "speed", attrs["speed"])
            led_wr(ch, "target", attrs["target"])
            if int(attrs["pulse_on"]) and int(attrs["pulse_off"]):
                led_wr(ch, "pulse_on", attrs["pulse_on"])
                led_wr(ch, "pulse_off", attrs["pulse_off"])

    def controller_back():
        if stopped:
            print("starting the controller:", gfbench.forgectrl_post("/controller/start")[1], flush=True)

    try:
        if controller_running():
            if not machine_idle():
                sys.exit("the machine is not idle: the controller stays as it is, and nothing was written")
            print("stopping the controller:", gfbench.forgectrl_post("/controller/stop")[1], flush=True)
            stopped = True
            time.sleep(1.5)             # its last write of its own light is behind us
        on_ms, off_ms, speed = PATTERNS[args.pattern]
        if args.mode == "show":
            show("%s, %s" % (color[0], args.pattern), color[1], on_ms, off_ms, speed, seconds)
        elif args.mode == "walk":
            for name, rgb in COLORS:
                show("%s, %s" % (name, args.pattern), rgb, on_ms, off_ms, speed, seconds)
        else:
            for label, rgb, s_on, s_off, s_speed in STATES:
                show(label, rgb, s_on, s_off, s_speed, seconds)
    finally:
        failed = gfbench.put_back(("put the button LEDs back", leds_back),
                                  ("start the controller", controller_back))
    if failed:
        return 1
    print("done: the LEDs are as they were found%s" % (", the controller started" if stopped else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
