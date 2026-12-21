#!/usr/bin/env python3
# Copyright 2026 514 LLC d/b/a OpenGlow
# Written by Scott Wiederhold
# https://community.openglow.org
# SPDX-License-Identifier:    MIT
"""Host-side verification of the manual homing provider and the motor release.

Runs the native grblHAL_glowforge binary in null-sink mode with GFSINK_DUMP
capturing the shipped byte stream and GFSINK_ATTR_LOG capturing the sysfs
writes the hardware would get (the release is the X and Y step currents at 0). An operator's hands are on a released gantry,
so the rule these cases pin is that nothing moves it and nothing but the
operator's own $ME or a manual $H energizes it:

  1. $H with homing_mode = manual ships no step, declares X0 Y0 where the
     head stands, marks X and Y homed and turns their soft limits on, leaves
     Z where it was, and tells the sender the home was set by hand
  2. $H is refused while a program runs
  3. $MD writes the release, drops the X and Y reference at once, and locks
     the machine in the alarm state; it is refused under an open armed window
  4. while released, every motion source is refused and ships nothing: a
     sender jog, a sender G0, a program line, a port jog, and a homing runner;
     $X cannot unlock it and a soft reset does not either
  5. only $ME and a manual $H write the energize, each exactly once; after
     $ME the position is still unknown, and after the $H it is homed. A
     move's own writes, the run currents at its start and the hold currents
     once it has played out, are no energize, and a jog makes them. The
     release is saved when its marker exists: one whose marker cannot be
     made still releases, the sender is told it is not saved, and a
     restart energizes X and Y; one whose marker is made over a failing
     write is not reported to the sender but logged, and a restart keeps
     it; so does one whose marker path exists but cannot be opened (a
     directory), and the $ME that cannot remove that marker energizes,
     logs it and tells the sender a restart releases X and Y again; an $ME
     whose marker is already gone reports nothing
  6. the port's panel operations (release, energize, home) do the same with
     a sender connected, and the sender's response count stays exact; home
     is refused unless homing_mode = manual
  7. manual_home_x and manual_home_y: how far in front of the gantry stops
     the origin lies, never negative. With an offset the head at the stops
     is declared at minus it and jogs to the origin, dark, before $H
     answers, through the sender and through the port; the envelope starts
     at the origin (an out-of-range offset clamped is lens_home_test.c's,
     gfhome_clamp_home_mm); a jog cancel ends the move short of the origin
     and $H says where it stopped
  9. a controller that starts over a released gantry (the marker in the
     state directory) comes up locked and writes no current until $ME
  8. each provider reads its own offsets and no other's: with both pairs set,
     a manual home declares minus manual_home_* and a camera home declares
     gfcloud_home_*, which may be negative, with the envelope reaching back
     to it
 10. with manual_home_release on (the default; the cases above run with it
     off) a manual $H that finds the motors energized releases them for the
     home, and the release's end, by $ME, by a second $H, or by the port's
     energize, energizes once and declares home. A release $MD made ends
     in no home
 11. the operator at the machine ends a release as $ME does: a press of the
     button, or the lid going from open to closed. A home's release then
     declares home; one $MD made only energizes

The cases stand on a home: a check that fails after a starve dropped the
homing reference runs them once more from a new controller (ctlport_test's
rule).

Usage: manual_home_test.py [path/to/grblHAL_glowforge]
"""
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time

import ctlport_test as ct
from ctlport_test import BIN, PortClient, Sender, fail, free_port, publish_verdicts

PORT = free_port()
NOTICE = "Manual home: position set where the head was placed"
RELEASED = "Motors released"
RUNNER_MARK = "runner-ran"
RUN, HOLD = ("135", "22"), ("33", "5")     # the X and Y run and hold currents
# How long a line that must be refused waits for its answer (refused()): a
# shared host can keep the controller off the CPU for seconds (ctlport_test's
# REPORT_WAIT_S), past the sender's 5 s.
REFUSAL_WAIT_S = 20.0


LID_CLOSED, BUTTON = 1 << 3, 1 << 2     # the switch word's bits (glowforge_switch_map.h)


class Session:
    def __init__(self, switches=False):
        self.workdir = tempfile.mkdtemp(prefix="manual-home-")
        self.conf = os.path.join(self.workdir, "forgefirm.conf")
        self.dump = os.path.join(self.workdir, "stream.bin")
        self.attr_log = os.path.join(self.workdir, "attr.log")
        self.set_mode("manual")
        verdict = os.path.join(self.workdir, "cooling.state")
        self.stop = threading.Event()
        self.pub = threading.Thread(target=publish_verdicts, args=(verdict, self.stop), daemon=True)
        self.pub.start()
        env = dict(os.environ, GFHOME_CONF=self.conf, GF_STATE_DIR=self.workdir,
                   GF_VERDICT_FILE=verdict, GFSINK_DUMP=self.dump,
                   GFSINK_ATTR_LOG=self.attr_log, FFLOG_STDERR="1")
        env.pop("GFSINK", None)
        env.pop("GF_SWITCH_FILE", None)
        if switches:                    # the lid closed, the button up
            self.switch_file = os.path.join(self.workdir, "switches")
            self.set_switches(LID_CLOSED)
            env["GF_SWITCH_FILE"] = self.switch_file
        self.env = env
        self.launch()
        self.sender = Sender(PORT)
        path = os.path.join(self.workdir, "grbl.ctl")
        for _ in range(50):
            if os.path.exists(path):
                break
            time.sleep(0.1)
        self.port = PortClient(path)
        # A controller writes the hold currents at its start; what the cases
        # count comes after that.
        self.base = 0
        start = self.attr_writes()
        if start != [("33", "5")]:
            fail("the controller's start wrote %r to the step currents, not the hold currents" % start)
        self.base = len(start)

    def launch(self):
        """A controller, its stderr read by ctlport_test's watch: the cases
        stand on a home, so a dropped homing reference is a starve when a
        check fails after it; the armed clamp is one at every wait."""
        self.env["FORGECTRL_PORT"] = str(free_port())     # no report listener here: a closed port of its own
        self.proc = subprocess.Popen([BIN, "-p", str(PORT)], cwd=self.workdir, env=self.env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        self.watch = ct.WATCH = ct.StderrWatch(self.proc, "manual-home", homed=True)

    def set_mode(self, mode, extra="", release=False):
        """The driver re-reads the file at every $H. manual_home_release is
        off unless release: a manual $H then declares home at once."""
        with open(self.conf, "w") as f:
            f.write("cool_fan_grace_s = 0\nlaser_disarm_s = 1\nhoming_mode = %s\n"
                    "gfcloud_home_cmd = touch %s\n%s%s"
                    % (mode, os.path.join(self.workdir, RUNNER_MARK),
                       "" if release else "manual_home_release = 0\n", extra))

    def set_switches(self, word):
        """The switch word the controller reads at its next poll, replaced
        whole."""
        with open(self.switch_file + ".new", "w") as f:
            f.write("%d\n" % word)
        os.replace(self.switch_file + ".new", self.switch_file)

    def wait_port(self, want, timeout=10.0):
        """The port's state once want(state) holds, or the last one read."""
        end = time.monotonic() + timeout
        st = self.port.state()
        while not want(st) and time.monotonic() < end:
            time.sleep(0.05)
            st = self.port.state()
        return st

    def motion_ticks(self):
        """Step and FIRE ticks shipped so far (a byte with bit 7 set is a power byte)."""
        try:
            with open(self.dump, "rb") as f:
                data = f.read()
        except OSError:
            return 0
        return sum(1 for b in data if not b & 0x80 and b & 0x35)

    def fire_ticks(self):
        """FIRE ticks shipped so far."""
        try:
            with open(self.dump, "rb") as f:
                data = f.read()
        except OSError:
            return 0
        return sum(1 for b in data if not b & 0x80 and b & 0x10)

    def raw_attr_writes(self):
        """The X and Y step-current writes the hardware would have got, in
        order, as (x, y) pairs: ("0", "0") is a release, ("33", "5") the hold
        currents, which is what an energize writes, and RUN the run currents
        a move starts with, which the hold currents follow once the move
        has played out."""
        vals = {"pic/x_step_current": [], "pic/y_step_current": []}
        try:
            with open(self.attr_log) as f:
                for line in f:
                    parts = line.split()
                    if len(parts) == 2 and parts[0] in vals:
                        vals[parts[0]].append(parts[1])
        except OSError:
            pass
        return list(zip(vals["pic/x_step_current"], vals["pic/y_step_current"]))[self.base:]

    def attr_writes(self):
        """The writes a release or an energize makes: raw_attr_writes with
        the moves' own taken out (every run pair, and the hold pair that
        follows one)."""
        out, after_run = [], False
        for pair in self.raw_attr_writes():
            if pair == RUN:
                after_run = True
                continue
            if after_run and pair == HOLD:
                after_run = False
                continue
            after_run = False
            out.append(pair)
        return out

    def wait_hold(self, timeout=2.0):
        """True once the last move's run currents have been followed by the
        hold currents (or no move has run): the drop the controller owes once
        a move has played out."""
        end = time.monotonic() + timeout
        while True:
            raw = self.raw_attr_writes()
            if RUN not in raw:
                return True
            last = len(raw) - 1 - raw[::-1].index(RUN)
            if raw[last + 1:last + 2] == [HOLD]:
                return True
            if time.monotonic() >= end:
                return False
            time.sleep(0.05)

    def respawn(self, hard=True):
        """End the controller (SIGKILL when hard: it gets no chance to tidy
        up) and start another over the same state directory."""
        self.port.close()
        self.sender.close()
        if hard:
            self.proc.kill()
        else:
            self.proc.send_signal(signal.SIGINT)
        self.proc.wait(10)
        self.watch.thread.join(2)
        self.watch.check()              # the armed clamp's starve before the end
        self.launch()
        self.sender = Sender(PORT)
        time.sleep(0.5)
        self.port = PortClient(os.path.join(self.workdir, "grbl.ctl"))

    def quiet(self):
        time.sleep(0.45)

    def settle(self, steady=0.2, timeout=5.0):
        """Wait until the stream dump's size has held for `steady` seconds
        (what the controller still ships has landed), `timeout` at most.
        True once it has held, False at the timeout (a move still running:
        the caller judges it)."""
        def size():
            try:
                return os.path.getsize(self.dump)
            except OSError:
                return 0
        end = time.monotonic() + timeout
        last, since = size(), time.monotonic()
        while time.monotonic() < end:
            time.sleep(0.02)
            now = size()
            if now != last:
                last, since = now, time.monotonic()
            elif time.monotonic() - since >= steady:
                return True
        return False

    def close(self):
        self.port.close()
        self.sender.close()
        self.proc.send_signal(signal.SIGINT)
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.watch.thread.join(2)
        if ct.WATCH is self.watch:
            ct.WATCH = None
        self.stop.set()
        self.pub.join(2)
        shutil.rmtree(self.workdir, ignore_errors=True)
        self.watch.check()              # the armed clamp's starve after the case's last wait


def declared(s):
    """The position the last manual home with an offset told the sender the
    head stood at, on the step grid, or None."""
    with s.sender.lock:
        lines = list(s.sender.other)
    for line in reversed(lines):
        m = re.search(r"Manual home: the head is at X(-?[0-9.]+) Y(-?[0-9.]+); moving it to the origin", line)
        if m:
            return float(m.group(1)), float(m.group(2))
    return None


def refused(s, line):
    """Send a line that must be refused, and return its error. The core holds
    a parser error against every g-code line that follows until an empty line
    acknowledges it (the streaming contract), so the acknowledgment is sent
    here: the next line is then judged on its own merits. A refusal is
    answered at once, so the wait for it is a shared host's pause, not the
    controller's: REFUSAL_WAIT_S. A line taken instead answers ok, and the
    caller fails on it."""
    r = s.sender.send(line, timeout=REFUSAL_WAIT_S)
    if r.startswith("error"):
        if s.sender.send("", timeout=REFUSAL_WAIT_S) != "ok":
            fail("the empty line that acknowledges %s did not get ok" % r)
        return r
    return None


def held_at_edge(s, line, axis, edge, what):
    """A jog past the bed after a home is held at the envelope's edge: it
    answers ok and the head stands at `edge` on that axis. A head already
    at the edge first steps 1 mm in, so the held jog moves (a jog to where
    the head stands shows no motion to wait for)."""
    if abs(s.port.state()["mpos"][axis] - edge) < 0.5:
        s.sender.send("$J=G91 %s%d F600" % ("XYZ"[axis], 1 if "-" in line else -1))
        s.sender.wait_state("Idle")
    r = s.sender.send(line)
    s.sender.wait_state("Idle")
    at = s.port.state()["mpos"][axis]
    if r != "ok" or abs(at - edge) > 0.01:
        fail("[%s] %s got %r and the head stands at %.3f, not at the edge %.3f" % (what, line, r, at, edge))


def travel(s, want, tag):
    """The travel limits the controller publishes in grbl.state, polled until
    they are `want` (the file follows a change within the protocol loop's
    pace, well inside its 5 s heartbeat): x and y are None while that axis
    is not homed, else its low and high edge; z is not judged here."""
    got = None
    deadline = time.monotonic() + 2.5
    while time.monotonic() < deadline:
        s.port.state()
        try:
            with open(os.path.join(s.workdir, "grbl.state")) as f:
                got = json.load(f).get("travel")
        except (OSError, ValueError):
            got = None
        if got and all(got[a] is None if w is None else got[a] is not None and
                       max(abs(got[a][i] - w[i]) for i in (0, 1)) < 0.01 for a, w in want.items()):
            z = got.get("z")
            if not (isinstance(z, list) and len(z) == 2 and z[0] < z[1]):
                fail("[%s] the published Z limits are no low and high edge: %r" % (tag, got))
            return
        time.sleep(0.1)
    fail("[%s] the published travel limits are %r, not %r" % (tag, got, want))


def test_manual_home(s):
    s.sender.send("G91")
    s.sender.send("G0 X20 Y10")                 # away from wherever X0 Y0 was
    s.sender.wait_state("Idle")
    before = s.port.state()
    if abs(before["mpos"][0]) < 1:
        fail("[manual-home] the head did not move before the home: %r" % before)
    if before["homed"] & 3:
        fail("[manual-home] X or Y homed before any home: %r" % before)
    travel(s, {"x": None, "y": None}, "manual-home")    # no limit holds an axis that is not homed
    if s.sender.send("$J=G91 X-100 F3000") != "ok":     # unhomed: no X soft limit yet
        fail("[manual-home] an unhomed jog past X0 was refused")
    s.sender.wait_state("Idle")
    time.sleep(0.5)
    ticks = s.motion_ticks()
    z_before = s.port.state()["mpos"][2]

    if s.sender.send("$H") != "ok":
        fail("[manual-home] $H under manual did not get ok")
    time.sleep(0.5)
    st = s.port.state()
    if s.motion_ticks() != ticks:
        fail("[manual-home] $H shipped %d motion ticks" % (s.motion_ticks() - ticks))
    if st["mpos"][0] != 0 or st["mpos"][1] != 0:
        fail("[manual-home] X and Y are not 0 after the home: %r" % st)
    if st["homed"] & 3 != 3:
        fail("[manual-home] X and Y are not marked homed: %r" % st)
    if st["mpos"][2] != z_before:
        fail("[manual-home] Z changed across the home: %r -> %r" % (z_before, st["mpos"][2]))
    if st["state"] != "Idle":
        fail("[manual-home] not idle after the home: %r" % st)
    if not s.sender.saw(NOTICE):
        fail("[manual-home] the sender was not told the home was set by hand")
    held_at_edge(s, "$J=G91 X-5 F600", 0, 0.0, "manual-home")    # off the bed: the soft limit is on now
    print("PASS [manual-home]: $H shipped nothing, declared X0 Y0, homed X and Y with soft "
          "limits on, kept Z, and told the sender")


def test_home_refused_in_cycle(s):
    s.sender.send("G90")
    s.sender.send("G1 X40 F300")
    time.sleep(0.5)
    if s.port.state()["state"] != "Run":
        fail("[home-in-cycle] the program is not running: %r" % s.port.state())
    r = refused(s, "$H")
    if r is None:
        fail("[home-in-cycle] $H during a program was accepted")
    if s.port.state()["homed"] & 3 != 3:
        fail("[home-in-cycle] the refused $H dropped the reference")
    s.sender.wait_state("Idle", timeout=15.0)
    print("PASS [home-in-cycle]: $H during a program got %s and changed nothing" % r)


def test_release_refused_armed(s):
    s.sender.send("M3 S100")
    s.sender.send("G1 X45 F1500")
    s.sender.wait_state("Idle")                 # motion done, the armed window still open
    if not s.sender.saw("laser armed"):
        fail("[release-armed] the laser line did not arm, so the case proves nothing")
    r = refused(s, "$MD")
    if r is None:
        fail("[release-armed] $MD under an open armed window was accepted")
    if s.attr_writes():
        fail("[release-armed] the refused $MD wrote the release: %r" % s.attr_writes())
    s.sender.send("M5")
    time.sleep(2.5)                             # past laser_disarm_s: the window closes
    print("PASS [release-armed]: $MD under an open armed window got %s and wrote nothing" % r)


def test_release_locks(s):
    if s.sender.send("$MD") != "ok":
        fail("[release] $MD at idle was refused")
    st = s.port.state()
    if s.attr_writes() != [("0", "0")]:
        fail("[release] the release was not written once: %r" % s.attr_writes())
    if not st["released"] or st["state"] != "Alarm" or st["homed"] & 3:
        fail("[release] not released, locked and unreferenced: %r" % st)
    if not st["homed"] & 4:
        fail("[release] Z lost its reference: %r" % st)
    travel(s, {"x": None, "y": None}, "release")        # the limits go with the reference
    if not s.sender.saw(RELEASED):
        fail("[release] the sender was not told")

    ticks = s.motion_ticks()
    x0 = st["mpos"][0]
    for line in ("$J=G91 X5 F600", "G0 X5", "G1 X5 F500", "G91 G1 Y3 F500"):
        if refused(s, line) is None:
            fail("[release] the sender's %r was accepted while released" % line)
    s.quiet()
    r = s.port.request("jog G91 X5 F600")
    if r != "busy:released":
        fail("[release] a port jog got %r while released" % r)
    if refused(s, "$X") is None:
        fail("[release] $X was accepted while released")
    s.set_mode("gfcloud")
    r = refused(s, "$H")
    s.set_mode("manual")
    if r is None or os.path.exists(os.path.join(s.workdir, RUNNER_MARK)):
        fail("[release] a homing runner was not refused while released (%r)" % r)
    s.sender.realtime(b"\x18")
    time.sleep(1.0)
    r = refused(s, "$X")
    st = s.port.state()
    if r is None or st["state"] != "Alarm" or not st["released"]:
        fail("[release] a soft reset and $X unlocked a released machine: %r %r" % (r, st))
    if refused(s, "G0 X5") is None:
        fail("[release] G0 after a soft reset was accepted while released")
    time.sleep(0.5)
    if s.motion_ticks() != ticks or s.port.state()["mpos"][0] != x0:
        fail("[release] something moved while released")
    if s.attr_writes() != [("0", "0")]:
        fail("[release] something other than $ME or $H wrote the step currents: %r" % s.attr_writes())
    print("PASS [release]: released, locked in alarm, X and Y unreferenced, Z kept; a sender "
          "jog, G0, program lines, a port jog, a homing runner, $X and a soft reset all "
          "refused; nothing shipped, nothing energized")


def test_energize(s):
    if s.sender.send("$ME") != "ok":
        fail("[energize] $ME was refused")
    st = s.port.state()
    if s.attr_writes() != [("0", "0"), ("33", "5")]:
        fail("[energize] the energize was not written once: %r" % s.attr_writes())
    if st["released"] or st["state"] != "Idle" or st["homed"] & 3:
        fail("[energize] not energized, idle and still unreferenced: %r" % st)
    if s.sender.send("$ME") != "ok" or s.attr_writes() != [("0", "0"), ("33", "5")]:
        fail("[energize] a second $ME wrote again: %r" % s.attr_writes())
    if s.sender.send("$J=G91 X1 F600") != "ok":
        fail("[energize] a jog after $ME was refused")
    s.sender.wait_state("Idle")
    if not s.wait_hold() or s.raw_attr_writes()[-2:] != [RUN, HOLD]:
        fail("[energize] the jog's currents were not the run currents and then the hold "
             "currents: %r" % s.raw_attr_writes())

    # The release is saved when its marker exists: the next controller's
    # start and forgectrl test only that. A marker that cannot be made (a
    # regular file where its folder goes, which stops root too) still
    # releases, the sender is told it is not saved, and a restart then
    # energizes X and Y; the first release, saved, said nothing of the kind.
    marker = os.path.join(s.workdir, "motors.released")
    if s.sender.saw("not saved"):
        fail("[energize] a release whose marker was written was reported not saved")
    plain = os.path.join(s.workdir, "plain")
    open(plain, "w").close()
    os.symlink(os.path.join(plain, "motors.released"), marker)
    try:
        s.sender.send("$MD")
        s.quiet()
        if not s.port.state()["released"] or not s.sender.saw("not saved") or os.path.exists(marker):
            fail("[energize] a release whose marker could not be made was not reported, or left a "
                 "marker: %r" % s.sender.other[-4:])
        before = len(s.attr_writes())
        s.respawn(hard=True)
    finally:
        os.unlink(marker)
        os.unlink(plain)
    st = s.port.state()
    if st["released"] or s.attr_writes()[before:] != [("33", "5")]:
        fail("[energize] a controller restarted after an unsaved release did not come up "
             "energized: %r %r" % (st, s.attr_writes()[before:]))
    # A marker that is made but whose write fails at its flush (a full
    # state directory; /dev/full stands in) is saved: nothing is reported
    # to the sender, the log warns, a restart keeps the release, and a
    # manual $H then energizes once.
    said = s.sender.saw("not saved")
    os.symlink("/dev/full", marker)
    try:
        s.sender.send("$MD")
        s.quiet()
        if not s.port.state()["released"] or s.sender.saw("not saved") != said:
            fail("[energize] a release whose marker exists was reported not saved, or did not "
                 "release: %r" % s.sender.other[-4:])
        if "was made, but its write failed" not in s.watch.text():
            fail("[energize] a marker made over a failing write was not logged as such")
        s.respawn(hard=True)
        st = s.port.state()
        if not st["released"] or st["state"] != "Alarm":
            fail("[energize] a controller restarted over a made marker did not keep the release: %r" % st)
        before = len(s.attr_writes())
        if s.sender.send("$H") != "ok":
            fail("[energize] a manual $H while released was refused")
    finally:
        if os.path.lexists(marker):
            os.unlink(marker)
    st = s.port.state()
    if s.attr_writes()[before:] != [("33", "5")]:
        fail("[energize] the manual $H did not energize exactly once: %r" % s.attr_writes()[before:])
    if st["released"] or st["state"] != "Idle" or st["homed"] & 3 != 3:
        fail("[energize] not energized, idle and homed after the manual $H: %r" % st)
    # A marker path that exists but cannot be opened for a write (a
    # directory) is saved all the same: nothing is reported and a restart
    # keeps the release. The $ME that cannot remove it energizes, and the
    # sender is told a restart releases X and Y again.
    said = s.sender.saw("not saved")
    os.mkdir(marker)
    try:
        s.sender.send("$MD")
        s.quiet()
        if not s.port.state()["released"] or s.sender.saw("not saved") != said:
            fail("[energize] a release over a marker path that cannot be opened was reported not "
                 "saved, or did not release: %r" % s.sender.other[-4:])
        s.respawn(hard=True)
        st = s.port.state()
        if not st["released"] or st["state"] != "Alarm":
            fail("[energize] a controller restarted over a marker that exists did not keep the "
                 "release: %r" % st)
        if s.sender.send("$ME") != "ok" or s.port.state()["released"]:
            fail("[energize] $ME over a marker it cannot remove did not energize")
        if not s.sender.saw("the release marker could not be removed"):
            fail("[energize] an energize that could not remove the marker did not say so: %r"
                 % s.sender.other[-4:])
        end = time.monotonic() + 2.0
        while "could not be removed" not in s.watch.text() and time.monotonic() < end:
            time.sleep(0.02)
        if "could not be removed" not in s.watch.text():
            fail("[energize] an energize that could not remove the marker did not log it")
    finally:
        os.rmdir(marker)
    # A marker already gone when the energize comes (another process
    # removed it) is no failure: nothing is reported, nor logged.
    said, logged = s.sender.saw("could not be removed"), s.watch.text().count("could not be removed")
    if s.sender.send("$MD") != "ok" or not os.path.exists(marker):
        fail("[energize] a release over a clear marker path did not save its marker")
    os.unlink(marker)
    if s.sender.send("$ME") != "ok" or s.port.state()["released"]:
        fail("[energize] $ME over a marker already gone did not energize")
    if (s.sender.saw("could not be removed") != said or
            s.watch.text().count("could not be removed") != logged):
        fail("[energize] an energize whose marker was already gone was reported as not removing it")
    print("PASS [energize]: $ME energized once and left X and Y unreferenced; a jog ran at the run "
          "currents and dropped to the hold currents; a marker that could not be made was reported "
          "not saved and a restart energized X and Y; one made over a failing write was saved, "
          "logged, kept by a restart, and a manual $H energized once and homed; one that exists "
          "but cannot be opened was saved and kept by a restart, and an $ME that could not remove "
          "it said so and logged it; an $ME whose marker was already gone said nothing")


def test_port_panel_ops(s):
    s.sender.wait_state("Idle")
    s.quiet()
    before = s.sender.count()
    for op, want in (("release", True), ("energize", False), ("release", True)):
        if s.port.request(op) != "ok":
            fail("[port] %s was refused" % op)
        if s.port.state()["released"] != want:
            fail("[port] %s left released=%r" % (op, not want))
    s.set_mode("gfcloud")
    r = s.port.request("home")
    s.set_mode("manual")
    if r != "error:mode" or os.path.exists(os.path.join(s.workdir, RUNNER_MARK)):
        fail("[port] home under gfcloud got %r" % r)
    if s.port.request("home") != "ok":
        fail("[port] home under manual was refused")
    st = s.port.state()
    if st["released"] or st["homed"] & 3 != 3 or st["state"] != "Idle":
        fail("[port] not energized, homed and idle after the port's home: %r" % st)
    if s.sender.count() != before:
        fail("[port] the sender got %d responses for the port's commands"
             % (s.sender.count() - before))
    if s.sender.send("G0 X1") != "ok":
        fail("[port] the sender's next line did not get ok")
    print("PASS [port]: release, energize and home work through the port with a sender "
          "connected, home is refused outside manual mode, and the sender's count is exact")


def test_restart_while_released(s):
    """A controller that dies under a released gantry is replaced by one that
    takes the release over before it writes its first current: it comes up
    locked, the hold currents are never written, and $ME still ends it."""
    s.sender.wait_state("Idle")
    s.wait_hold()                               # the last move's drop before the release
    if s.sender.send("$MD") != "ok":
        fail("[restart] $MD was refused")
    before = s.attr_writes()
    marker = os.path.join(s.workdir, "motors.released")
    if not os.path.exists(marker):
        fail("[restart] the release left no marker in the state directory")
    s.respawn(hard=True)
    st = s.port.state()
    if not st["released"] or st["state"] != "Alarm":
        fail("[restart] the new controller did not take the release over: %r" % st)
    started = s.attr_writes()[len(before):]
    if started != [("0", "0")]:
        fail("[restart] the new controller's start wrote %r to a released gantry, not 0 and 0" % started)
    if refused(s, "$X") is None or refused(s, "$J=G91 X5 F600") is None:
        fail("[restart] the new controller let a released machine be unlocked or jogged")
    if s.sender.send("$ME") != "ok":
        fail("[restart] $ME was refused after the restart")
    st = s.port.state()
    if st["released"] or st["state"] != "Idle" or s.attr_writes()[-1] != ("33", "5") or os.path.exists(marker):
        fail("[restart] $ME did not energize and clear the marker: %r %r" % (st, s.attr_writes()[-1:]))
    s.respawn(hard=False)
    st = s.port.state()
    if st["released"] or st["state"] != "Idle":
        fail("[restart] a controller started with no marker came up released: %r" % st)
    print("PASS [restart]: a controller killed under a released gantry was replaced by one that came "
          "up locked and wrote 0 to X and Y at its start; $ME energized and cleared the marker; the next start was normal")


def test_stop_block_offsets(s):
    """manual_home_x and _y are how far in front of the gantry stops the origin
    lies, never negative: the head at the stops is declared at minus them and
    jogs to the origin, dark, before $H answers, and the envelope starts at
    the origin."""
    s.sender.wait_state("Idle")
    s.set_mode("manual", "manual_home_x = 12.5\nmanual_home_y = 8\n")
    armed = s.sender.saw("laser armed")
    s.sender.send("M3 S100")                    # a modal beam the jog must not carry
    if s.sender.saw("laser armed") <= armed:
        fail("[offsets] the M3 did not arm, so the dark move to the origin proves nothing")
    ticks, fire = s.motion_ticks(), s.fire_ticks()
    if s.sender.send("$H") != "ok":
        fail("[offsets] $H under manual with offsets was refused")
    st = s.port.state()                         # $H answers once the head has stopped
    s.sender.send("M5")
    if st["state"] != "Idle" or st["mpos"][0] != 0 or st["mpos"][1] != 0:
        fail("[offsets] the head was not idle at the origin when $H answered: %r" % st)
    if st["homed"] & 3 != 3:
        fail("[offsets] X and Y are not marked homed: %r" % st)
    d = declared(s)
    if d is None or abs(d[0] + 12.5) > 0.01 or abs(d[1] + 8.0) > 0.01:
        fail("[offsets] the sender was told the head stood at %r, not (-12.5, -8)" % (d,))
    if s.motion_ticks() == ticks:
        fail("[offsets] the move to the origin shipped nothing")
    if s.fire_ticks() != fire:
        fail("[offsets] the move to the origin shipped %d FIRE ticks" % (s.fire_ticks() - fire))
    if s.sender.send("$J=G91 X5 Y5 F3000") != "ok":
        fail("[offsets] a jog from the origin onto the bed was refused")
    s.sender.wait_state("Idle")
    if s.sender.send("$J=G91 X-5 Y-5 F3000") != "ok":
        fail("[offsets] the jog back to the origin was refused")
    s.sender.wait_state("Idle")
    held_at_edge(s, "$J=G91 X-3 F600", 0, 0.0, "offsets")       # behind the origin
    held_at_edge(s, "$J=G91 Y-3 F600", 1, 0.0, "offsets")
    # The panel's Set home here: the port answers once the head has stopped,
    # and the sender's count stays exact.
    s.set_mode("manual", "manual_home_x = 12.5\nmanual_home_y = 8\n")
    s.quiet()
    before = s.sender.count()
    if s.port.request("home") != "ok":
        fail("[offsets] the port's home with offsets was refused")
    st = s.port.state()
    if st["state"] != "Idle" or st["mpos"][0] != 0 or st["mpos"][1] != 0:
        fail("[offsets] the head was not idle at the origin when the port's home answered: %r" % st)
    if s.sender.count() != before:
        fail("[offsets] the sender got %d responses for the port's home" % (s.sender.count() - before))
    s.set_mode("manual")
    print("PASS [offsets]: a manual home declared (-12.5, -8) and jogged to the origin before $H "
          "answered, dark under a modal M3; the envelope started at the origin; the port's home "
          "answered at the origin")


def test_origin_jog_cancel(s):
    """A jog cancel during a manual home's move to the origin ends the move at
    once, as it ends any jog, though the core's main loop is waiting for $H:
    $H answers with the head short of the origin, and the sender is told
    where it stopped."""
    s.sender.wait_state("Idle")
    s.set_mode("manual", "manual_home_y = 250\n")
    n = s.sender.count()
    s.sender.sock.sendall(("$H" + s.sender.eol).encode())
    time.sleep(0.4)                             # into a move of about 1.6 s
    s.sender.realtime(b"\x85")
    end = time.monotonic() + 5.0
    while time.monotonic() < end and s.sender.count() == n:
        time.sleep(0.01)
    with s.sender.lock:
        r = s.sender.responses[n] if len(s.sender.responses) > n else None
    st = s.port.state()
    s.set_mode("manual")
    if r != "ok":
        fail("[origin-cancel] $H got %r" % r)
    if st["state"] != "Idle" or st["mpos"][1] > -10.0:
        fail("[origin-cancel] the jog cancel did not stop the move short of the origin: %r" % st)
    if not s.sender.saw("Manual home: the move to the origin stopped at"):
        fail("[origin-cancel] the sender was not told where the move stopped")
    # The head stands behind the envelope's Y minimum: a jog that names X
    # alone moves no Y (the core refuses it, error:15, with no motion).
    if not s.settle():                          # the canceled move's last bytes land first
        fail("[origin-cancel] the stream dump was still growing 5 s after the canceled move")
    before = s.port.state()["mpos"]
    ticks = s.motion_ticks()
    r = refused(s, "$J=G91 X1 F600")
    s.settle()
    after = s.port.state()["mpos"]
    if r != "error:15" or after[:2] != before[:2] or s.motion_ticks() != ticks:
        fail("[origin-cancel] an X jog with the head behind the Y minimum got %r and moved it from "
             "%r to %r (%d ticks shipped)" % (r, before[:2], after[:2], s.motion_ticks() - ticks))
    print("PASS [origin-cancel]: a jog cancel 0.4 s into the move to the origin stopped it at Y%.1f; "
          "$H answered ok and said where it stopped" % st["mpos"][1])


def test_offsets_belong_to_their_provider(s):
    """Both pairs set at once: a manual home declares minus manual_home_* and
    never looks at gfcloud_home_*, and a camera home (a stand-in runner that
    exits 0) declares gfcloud_home_* and never looks at manual_home_*. A camera
    home may lie behind the origin, and the envelope reaches back to it."""
    both = "manual_home_x = 7\nmanual_home_y = 9\ngfcloud_home_x = -4.5\ngfcloud_home_y = 3.25\n"
    s.sender.wait_state("Idle")
    s.set_mode("manual", both)
    if s.sender.send("$H") != "ok":
        fail("[own-offsets] the manual home was refused")
    d = declared(s)
    if d is None or abs(d[0] + 7.0) > 0.01 or abs(d[1] + 9.0) > 0.01:
        fail("[own-offsets] a manual home declared %r, not its own (-7, -9)" % (d,))
    s.set_mode("gfcloud", both)
    if s.sender.send("$H", timeout=30.0) != "ok":
        fail("[own-offsets] the camera home (stand-in runner) was refused")
    s.sender.wait_state("Idle")
    st = s.port.state()
    if abs(st["mpos"][0] + 4.5) > 0.01 or abs(st["mpos"][1] - 3.25) > 0.01:
        fail("[own-offsets] a camera home declared %r, not its own (-4.5, 3.25)" % st["mpos"][:2])
    # The limits published are the ones the two held jogs below stop at.
    travel(s, {"x": [-4.5, 495.0], "y": [0.0, 279.0]}, "own-offsets")
    # They follow a change the machine's state does not show: the bed check's
    # open envelope, in Idle throughout (the port waits for a quiet sender).
    time.sleep(0.6)
    r = s.port.request("envelope open")
    if r != "ok":
        fail("[own-offsets] envelope open got %r" % r)
    travel(s, {"x": [-4.5, 525.0], "y": [0.0, 309.0]}, "own-offsets")
    r = s.port.request("envelope apply")
    if r != "ok":
        fail("[own-offsets] envelope apply got %r" % r)
    travel(s, {"x": [-4.5, 495.0], "y": [0.0, 279.0]}, "own-offsets")
    if s.sender.send("$J=G91 X2 F3000") != "ok":
        fail("[own-offsets] a jog from a camera home behind the origin was refused")
    s.sender.wait_state("Idle")
    if s.sender.send("$J=G91 X-2 F3000") != "ok":
        fail("[own-offsets] the jog back to the camera home was refused")
    s.sender.wait_state("Idle")
    held_at_edge(s, "$J=G91 X-3 F600", 0, -4.5, "own-offsets")  # behind the camera home
    held_at_edge(s, "$J=G91 Y-4 F600", 1, 0.0, "own-offsets")   # to Y-0.75, off the bed
    s.set_mode("manual")
    print("PASS [own-offsets]: with both pairs set, a manual home declared (-7, -9) and a camera home "
          "(-4.5, 3.25); the envelope reached back to the camera home on X and stopped at the origin on Y")


def homed_at_zero(st):
    return (not st["released"] and st["state"] == "Idle" and st["homed"] & 3 == 3
            and st["mpos"][0] == 0 and st["mpos"][1] == 0)


def home_release(s, tag, send):
    """A manual $H over energized motors, sent by send(): the motors are
    released for the home, with one write."""
    s.sender.send("$J=G91 X7 Y3 F3000")         # the home to come is declared somewhere new
    s.sender.wait_state("Idle")
    s.wait_hold()
    before = len(s.attr_writes())
    notices = s.sender.saw(NOTICE)
    if send() != "ok":
        fail("[%s] the home over energized motors was refused" % tag)
    st = s.port.state()
    if not st["released"] or st["state"] != "Alarm" or st["homed"] & 3:
        fail("[%s] the home did not release the motors and drop the reference: %r" % (tag, st))
    if s.attr_writes()[before:] != [("0", "0")] or s.sender.saw(NOTICE) != notices:
        fail("[%s] the release wrote %r, or a home was declared before its end"
             % (tag, s.attr_writes()[before:]))
    if refused(s, "$J=G91 X5 F600") is None:
        fail("[%s] a jog was taken over the home's release" % tag)
    return before, notices


def home_declared(s, tag, before, notices):
    st = s.wait_port(homed_at_zero)
    if not homed_at_zero(st):
        fail("[%s] the release's end did not energize and declare X0 Y0: %r" % (tag, st))
    if s.attr_writes()[before:] != [("0", "0"), ("33", "5")] or s.sender.saw(NOTICE) != notices + 1:
        fail("[%s] the end wrote %r, or did not tell the sender of the home once"
             % (tag, s.attr_writes()[before:]))
    if os.path.exists(os.path.join(s.workdir, "motors.released")):
        fail("[%s] the marker stands after the home" % tag)


def test_home_release(s):
    """Rule 10: manual_home_release on. A manual $H releases for the home
    and each end of that release declares it; $MD's release ends in none."""
    s.set_mode("manual", release=True)
    s.sender.wait_state("Idle")
    for tag, start, end in (
            ("home-release $ME", lambda: s.sender.send("$H"), lambda: s.sender.send("$ME")),
            ("home-release $H", lambda: s.sender.send("$H"), lambda: s.sender.send("$H")),
            ("home-release port", lambda: s.port.request("home"), lambda: s.port.request("energize"))):
        s.quiet()                               # the port takes no command right behind a sender's line
        before, notices = home_release(s, tag, start)
        s.quiet()
        r = end()
        if r != "ok":
            fail("[%s] the end of the release got %r" % (tag, r))
        home_declared(s, tag, before, notices)

    s.sender.send("$J=G91 X7 Y3 F3000")
    s.sender.wait_state("Idle")
    s.wait_hold()
    notices = s.sender.saw(NOTICE)
    if s.sender.send("$MD") != "ok" or s.sender.send("$ME") != "ok":
        fail("[home-release] $MD and $ME were refused")
    st = s.port.state()
    if st["released"] or st["state"] != "Idle" or st["homed"] & 3 or s.sender.saw(NOTICE) != notices:
        fail("[home-release] a release $MD made ended in a home: %r" % st)
    s.set_mode("manual")
    print("PASS [home-release]: a manual $H released the motors for the home, through the sender and "
          "the port; $ME, a second $H, and the port's energize each energized once "
          "and declared X0 Y0; $MD's release ended in no home")


def test_release_ends_at_the_machine(s):
    """Rule 11: the button and the lid closing end a release as $ME does."""
    s.set_mode("manual", release=True)
    s.sender.wait_state("Idle")

    def press():
        s.set_switches(LID_CLOSED | BUTTON)
        time.sleep(0.15)
        s.set_switches(LID_CLOSED)
        return "ok"

    def lid():
        s.set_switches(0)
        time.sleep(0.3)
        if not s.port.state()["released"]:
            fail("[at-the-machine] the lid opening ended the release")
        s.set_switches(LID_CLOSED)
        return "ok"

    for tag, end in (("at-the-machine button", press), ("at-the-machine lid", lid)):
        before, notices = home_release(s, tag, lambda: s.sender.send("$H"))
        end()
        home_declared(s, tag, before, notices)

    for tag, end in (("at-the-machine button, $MD", press), ("at-the-machine lid, $MD", lid)):
        s.sender.send("$J=G91 X7 Y3 F3000")
        s.sender.wait_state("Idle")
        s.wait_hold()
        notices = s.sender.saw(NOTICE)
        if s.sender.send("$MD") != "ok":
            fail("[%s] $MD was refused" % tag)
        end()
        st = s.wait_port(lambda st: not st["released"])
        if st["released"] or st["state"] != "Idle" or st["homed"] & 3 or s.sender.saw(NOTICE) != notices:
            fail("[%s] the release $MD made did not end energized, idle and unreferenced: %r" % (tag, st))
    print("PASS [at-the-machine]: a press and the lid closing each ended a home's release in the home, "
          "and a release $MD made energized only; the lid opening ended nothing")


def cases():
    """Every case, on one controller (and the one its restart case starts):
    a check that fails after a host starve dropped the homing reference
    runs them once more from a new one (ctlport_test's rule)."""
    s = Session()
    try:
        test_manual_home(s)
        test_home_refused_in_cycle(s)
        test_release_refused_armed(s)
        test_release_locks(s)
        test_energize(s)
        test_port_panel_ops(s)
        test_restart_while_released(s)
        test_stop_block_offsets(s)
        test_origin_jog_cancel(s)
        test_offsets_belong_to_their_provider(s)
        test_home_release(s)
    finally:
        s.close()
    s = Session(switches=True)
    try:
        test_release_ends_at_the_machine(s)
    finally:
        s.close()


def main():
    if not os.path.exists(BIN):
        fail("no controller binary at %s" % BIN)
    ct.run_case(cases)
    print("ALL PASS")


if __name__ == "__main__":
    main()
