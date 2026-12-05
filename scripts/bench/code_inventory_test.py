#!/usr/bin/env python3
# Copyright 2026 514 LLC d/b/a OpenGlow
# Written by Scott Wiederhold
# https://community.openglow.org
# SPDX-License-Identifier:    MIT
"""Host-side check of the controller's code inventory.

The G-code reference on the documentation site lists every G-code, M-code,
$ command, $ setting and realtime byte the GRBL-mode controller takes.
tests/codes.json in the grblHAL-glowforge repository is that inventory, and
the site's interface lint holds the page to it. This harness holds the file
to the controller: it runs the native grblHAL_glowforge binary in null-sink
mode and asks it, then compares what it learned with the file:

  1. every G form from G0 to G199 and every M form from M0 to M199, each
     with no decimal and with .1 to .9 (an M with a decimal only above 99,
     the only place the parser takes one), sent bare in check mode ($C),
     each followed by an empty line, which clears the error a refused line
     holds against the next: a form is accepted unless it is answered
     error:20 (unsupported) or error:23 (no such decimal form). A form
     that answers another error bare (a word it needs is missing) is asked
     again with a full set of words, X1 Y1 Z1 R2 F100, because the parser
     refuses some only once the line is complete (G84, which needs a
     spindle that reports its speed): error:20 there is a refusal too.
     Check mode moves nothing and arms nothing, and answers these forms
     as Idle does. The lens is referenced, so that Z1 and R2 lie inside
     its envelope: a target outside it is a soft-limit alarm, in check
     mode too, and the reset that follows drops the lines in flight;
  2. every $ command named in a command table in any source file of the
     core or the driver beside the file, every one the controller's $HELP
     COMMANDS lists, $ alone, and the four $RST forms, sent bare at Idle:
     each one's answer, ok or error:N, and a command that changes a state
     is put back before the next;
  3. every setting $$ reports, with its default, and each one takes a write
     of its own value;
  4. every realtime byte the core's realtime handler has a case for (read
     from the core's protocol.c and grbl.h), and the ones the driver drops
     before it (serial.c), each sent to the controller and judged by what
     it did there: the lines it brought, and the state, pins (Pn), overrides
     (Ov) and accessories (A) of a full report before and after it. The
     hold and cycle-start bytes are sent in a travel move and in a settled
     hold, the jog cancel in a jog; every other byte at Idle. A byte that
     reaches nothing reads "none".

Usage: code_inventory_test.py <grblHAL_glowforge> <codes.json> [--write]
       --write writes the inventory the controller gives to the file
       instead of checking the file against it.
"""
import json
import os
import re
import sys
import time

BIN = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "build/grblHAL_glowforge")
CODES = os.path.abspath(sys.argv[2] if len(sys.argv) > 2 else "tests/codes.json")
WRITE = "--write" in sys.argv[3:]
ROOT = os.path.dirname(os.path.dirname(CODES))      # the driver repository
sys.argv = [sys.argv[0], BIN]                       # ctlport_test reads argv[1]
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ctlport_test as ct  # noqa: E402

REFUSED = {"error:20", "error:23"}
# The words a form that needs words is asked again with, inside the
# envelope of the lens the session references (EDGE, LENS_HOME).
FULL_WORDS = " X1 Y1 Z1 R2 F100"
EDGE = 3.35                         # the lens edge, on its grid step 10
LENS_HOME = "edge 0 3 3\n"
# The receive ring holds 1024 bytes; a batch stays well under it.
BATCH_BYTES = 600
# Commands whose bare form changes a state, and the line that puts it back.
PUT_BACK = {"B": "$B", "S": "$S", "O": "$O", "DWNGRD": "$DWNGRD", "MD": "$ME"}
# Commands a reset puts back (check mode, a sleep, an alarm).
RESET_AFTER = {"C", "SLP", "MD", "H"}


def fail(msg):
    ct.fail(msg)


def ask(s, line, timeout=10.0):
    """One line's response and the other lines that came before it."""
    snd = s.sender
    with snd.lock:
        n, m = len(snd.responses), len(snd.other)
    snd.sock.sendall((line + "\n").encode())
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        ct.watch_check()
        with snd.lock:
            if len(snd.responses) > n:
                r = snd.responses[n]
                break
        if snd.closed:
            fail("the controller closed the session on %r" % line)
        time.sleep(0.005)
    else:
        fail("no response to %r" % line)
    time.sleep(0.05)                    # the lines that trail an ok
    with snd.lock:
        return r, [o for o in snd.other[m:] if not o.startswith("<")]


def reset(s):
    s.sender.realtime(b"\x18")
    time.sleep(0.4)
    ask(s, "")
    if s.sender.state() == "Alarm":
        ask(s, "$X")
    s.sender.wait_state("Idle")


def stream_bare(s, lines):
    """Each line followed by an empty line, in batches the receive ring
    holds: {line: its response}. The empty line's own answer is ok."""
    snd = s.sender
    out = {}
    i = 0
    while i < len(lines):
        batch, size = [], 0
        while i < len(lines) and size + len(lines[i]) + 2 <= BATCH_BYTES:
            batch.append(lines[i])
            size += len(lines[i]) + 2
            i += 1
        with snd.lock:
            n = len(snd.responses)
        snd.sock.sendall("".join(ln + "\n\n" for ln in batch).encode())
        end = time.monotonic() + 20.0
        while True:
            ct.watch_check()
            with snd.lock:
                got = snd.responses[n:n + 2 * len(batch)]
            if len(got) == 2 * len(batch):
                break
            if time.monotonic() > end:
                fail("%d of %d responses to a batch from %s" % (len(got), 2 * len(batch), batch[0]))
            time.sleep(0.005)
        for k, ln in enumerate(batch):
            if got[2 * k + 1] != "ok":
                fail("the empty line after %s was answered %s" % (ln, got[2 * k + 1]))
            out[ln] = got[2 * k]
    return out


def forms():
    g = ["G%d%s" % (n, m) for n in range(200) for m in [""] + [".%d" % d for d in range(1, 10)]]
    m = ["M%d%s" % (n, d) for n in range(200)
         for d in [""] + ([".%d" % k for k in range(1, 10)] if n > 99 else [])]
    return g, m


def read(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def command_names(s):
    """The names in every $ command table of the core's and the driver's
    sources, and the ones the controller's $HELP COMMANDS lists."""
    names = set()
    for top, _, files in os.walk(os.path.join(ROOT, "src")):
        for p in sorted(files):
            if p.endswith(".c"):
                names |= set(re.findall(r'^\s*\{\s*"([A-Z0-9$#+*]+)"\s*,\s*[a-z_0-9]+\s*[,}]',
                                        read(os.path.join(top, p)), re.M))
    if not {"G", "J", "X", "MD"} <= names:
        fail("the command tables did not read: %s" % sorted(names))
    r, other = ask(s, "$HELP COMMANDS")
    listed = {m.group(1) for m in (re.match(r"\$([^=<\s]+)", line) for line in other) if m}
    if r != "ok" or not {"G", "X", "MD"} <= listed:
        fail("$HELP COMMANDS answered %s, listing %s" % (r, sorted(listed)))
    return sorted(names | listed)


# The bytes judged in motion: the hold bytes in a travel move, the cycle
# starts in a settled hold, the jog cancel in a jog.
HOLD_BYTES, START_BYTES, JOG_CANCEL = ("0x21", "0x82"), ("0x7E", "0x81"), "0x85"
# Set before a byte whose effect needs a value off its default (an
# override's reset), and sent after a byte to put back what it changed.
BEFORE = {"0x90": b"\x91", "0x95": b"\x96", "0x99": b"\x9a"}
AFTER = {"0x88": b"\x88", "0x89": b"\x89", "0xA0": b"\xa0", "0x8C": b"\x8c"}
SETTLE_S = 0.25


def full_report(s):
    """The fields of a fresh full report (0x87): {state, Pn, Ov, A}."""
    snd = s.sender
    end = time.monotonic() + 5.0
    while time.monotonic() < end:
        with snd.lock:
            n = len(snd.other)
        snd.sock.sendall(b"\x87")
        t = time.monotonic() + 1.0
        while time.monotonic() < t:
            with snd.lock:
                new = [o for o in snd.other[n:] if o.startswith("<") and "FW:" in o]
            if new:
                parts = new[-1].strip("<>").split("|")
                f = {"state": parts[0].split(":")[0], "Pn": "", "Ov": "", "A": ""}
                for p in parts[1:]:
                    k, _, v = p.partition(":")
                    if k in f:
                        f[k] = v
                return f
            time.sleep(0.005)
    fail("no full report")


def effect(s, byte, before=None):
    """What one realtime byte did: the lines it brought (a report, the
    banner of a reset, a message, an alarm, a parser state) and the full
    report's fields it changed."""
    snd = s.sender
    if before:
        snd.sock.sendall(before)
        time.sleep(0.05)
    f0 = full_report(s)
    with snd.lock:
        n = len(snd.other)
    snd.sock.sendall(bytes([int(byte, 16)]))
    time.sleep(SETTLE_S)
    with snd.lock:
        lines = list(snd.other[n:])
    f1 = full_report(s)
    out = []
    for line in lines:
        if line.startswith("<"):
            out.append("report (full)" if "FW:" in line else "report")
        elif line.startswith("GrblHAL "):
            out.append("banner")
        elif line.startswith("[GC:"):
            out.append("[GC:...]")
        else:
            out.append(line)
    for k in ("state", "Pn", "Ov", "A"):
        if f0[k] != f1[k]:
            out.append("%s %s->%s" % (k, f0[k], f1[k]))
    return "; ".join(out) or "none"


def realtime_effects(rt, drops):
    """{byte: what it did on the controller} for every byte of the core's
    handler and the driver's drops, in a session with the cooling verdict's
    stand-in (a travel move runs only under a verdict)."""
    s = ct.Session(name="codes-rt", laser=True)
    try:
        ask(s, "")
        s.sender.wait_state("Idle")
        out = {}
        motion = set(HOLD_BYTES) | set(START_BYTES) | {JOG_CANCEL}
        for byte in sorted(set(rt) | set(drops)):
            if byte in motion:
                continue
            out[byte] = effect(s, byte, BEFORE.get(byte))
            if byte in AFTER:
                s.sender.sock.sendall(AFTER[byte])
            elif "Ov " in out[byte]:
                s.sender.sock.sendall(b"\x90\x95\x99")
            elif "Alarm" in out[byte]:
                s.sender.realtime(b"\x18")
                time.sleep(0.3)
                ask(s, "$X")
                s.sender.wait_state("Idle")
            time.sleep(0.05)
        for hold, start in zip(HOLD_BYTES, START_BYTES):
            ask(s, "G91 G1 X5 F300")
            s.sender.wait_state("Run", timeout=3)
            out[hold] = effect(s, hold)
            s.sender.wait_state("Hold", timeout=3)
            time.sleep(0.5)                 # the hold settles: a start in its deceleration waits
            out[start] = effect(s, start)
            s.sender.wait_state("Idle", timeout=10)
        ask(s, "$J=G91 X50 F300")
        s.sender.wait_state("Jog", timeout=3)
        out[JOG_CANCEL] = effect(s, JOG_CANCEL)
        s.sender.wait_state("Idle")
        return out
    finally:
        s.close()


def realtime_bytes():
    """{byte: name} for the core's realtime handler's case labels, and the
    driver's drops."""
    core = os.path.join(ROOT, "src", "grbl")
    defs = dict(re.findall(r"^#define\s+(CMD_[A-Z0-9_]+)\s+(0x[0-9A-Fa-f]+|'.')", read(os.path.join(core, "grbl.h")), re.M))
    proto = read(os.path.join(core, "protocol.c"))
    m = re.search(r"protocol_enqueue_realtime_command\)\(uint8_t c\)\s*\{(.*?)\n\}", proto, re.S)
    if not m:
        fail("cannot find the realtime handler in protocol.c")
    body = m.group(1)
    out = {}
    for label in re.findall(r"case\s+(CMD_[A-Z0-9_]+|0x[0-9A-Fa-f]+|ASCII_[A-Z]+)\s*:", body):
        if label.startswith("ASCII_"):
            continue                    # line editing, not a command
        v = defs.get(label, label)
        key = "0x%02X" % (ord(v[1]) if v.startswith("'") else int(v, 16))
        out[key] = label
    serial = read(os.path.join(ROOT, "src", "serial.c"))
    drops = {}
    if re.search(r"if\(data == CMD_SAFETY_DOOR\)\s*\n\s*return;", serial):
        drops["0x84"] = "CMD_SAFETY_DOOR"
    if re.search(r"if\(data == 0x06\)", serial):
        drops["0x06"] = "exit (stdio only)"
    return out, drops


def inventory():
    s = ct.Session(name="codes", conf_extra="lens_hall_edge_z_mm = %.2f\n" % EDGE,
                   state_files={"lens.home": LENS_HOME})
    try:
        ask(s, "")
        s.sender.wait_state("Idle")
        # 1. G and M forms, in check mode.
        r, _ = ask(s, "$C")
        if r != "ok" or s.sender.state() != "Check":
            fail("$C did not enter check mode (%s)" % r)
        g, m = forms()
        answers = stream_bare(s, g + m)
        retry = [f for f in g + m if answers[f] not in REFUSED and answers[f] != "ok"]
        full = stream_bare(s, [f + FULL_WORDS for f in retry])
        for f in retry:
            if full[f + FULL_WORDS] == "error:20":
                answers[f] = "error:20"
        if s.sender.state() != "Check":
            fail("the sweep left check mode")
        reset(s)
        accepted_g = [f for f in g if answers[f] not in REFUSED]
        accepted_m = [f for f in m if answers[f] not in REFUSED]
        print("PASS [forms]: %d G forms and %d M forms asked in check mode, %d and %d accepted"
              % (len(g), len(m), len(accepted_g), len(accepted_m)))
        # 3. Settings and their defaults, first: the $ commands below
        # include $RST, which would restore them anyway.
        r, other = ask(s, "$$")
        settings = {}
        for line in other:
            mm = re.match(r"^\$(\d+)=(.*)$", line)
            if mm:
                settings[mm.group(1)] = mm.group(2)
        if r != "ok" or len(settings) < 50:
            fail("$$ answered %s with %d settings" % (r, len(settings)))
        refused = {}
        for n, v in settings.items():
            r, _ = ask(s, "$%s=%s" % (n, v))
            if r != "ok":
                refused[n] = r
        if refused:
            fail("settings that refused a write of their own value: %s" % refused)
        print("PASS [settings]: %d settings, each took a write of its own value" % len(settings))
        # 2. $ commands, bare, at Idle.
        dollar = {}
        for name in [""] + command_names(s) + ["RST=&", "RST=#", "RST=$", "RST=*"]:
            r, _ = ask(s, "$" + name)
            dollar["$" + name] = r
            if r == "ok" and name in PUT_BACK:
                ask(s, PUT_BACK[name])
            if name in RESET_AFTER or s.sender.state() not in ("Idle",):
                reset(s)
        print("PASS [commands]: %d $ commands asked bare" % len(dollar))
    finally:
        s.close()
    rt, drops = realtime_bytes()
    realtime = realtime_effects(rt, drops)
    print("PASS [realtime]: %d realtime bytes sent, %d with an effect"
          % (len(realtime), sum(1 for v in realtime.values() if v != "none")))
    return {
        "_about": "The codes the GRBL-mode controller takes, as forgefirm's "
                  "scripts/bench/code_inventory_test.py reads them from the null-sink build: "
                  "each realtime byte with what it did there. "
                  "The documentation site's G-code reference is held to this file.",
        "g": accepted_g,
        "m": accepted_m,
        "dollar": dollar,
        "settings": settings,
        "realtime": realtime,
    }


def main():
    if not os.path.exists(BIN):
        fail("no controller binary at %s" % BIN)
    inv = ct.run_case(inventory)
    if WRITE:
        with open(CODES, "w") as f:
            json.dump(inv, f, indent=1, sort_keys=True)
            f.write("\n")
        print("wrote %s" % CODES)
        return
    try:
        with open(CODES) as f:
            want = json.load(f)
    except (OSError, ValueError) as e:
        fail("cannot read %s: %s" % (CODES, e))
    diffs = []
    for key in ("g", "m"):
        have, need = set(inv[key]), set(want.get(key, []))
        if have - need:
            diffs.append("%s accepted, not in the file: %s" % (key, " ".join(sorted(have - need))))
        if need - have:
            diffs.append("%s in the file, refused: %s" % (key, " ".join(sorted(need - have))))
    for key in ("dollar", "settings", "realtime"):
        have, need = inv[key], want.get(key, {})
        for k in sorted(set(have) | set(need)):
            if have.get(k) != need.get(k):
                diffs.append("%s %s: the controller %r, the file %r" % (key, k, have.get(k), need.get(k)))
    if diffs:
        fail("%s does not match the controller (rerun with --write, then update the "
             "G-code reference on the documentation site):\n  %s" % (CODES, "\n  ".join(diffs)))
    print("PASS [inventory]: %s matches the controller" % CODES)
    print("ALL PASS")


if __name__ == "__main__":
    main()
