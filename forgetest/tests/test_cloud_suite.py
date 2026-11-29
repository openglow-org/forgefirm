# Copyright 2026 514 LLC d/b/a OpenGlow
# Written by Scott Wiederhold
# https://community.openglow.org
# SPDX-License-Identifier:    MIT

"""The cloud.* tests' false-PASS guards, against a fake forgectrl and a
replayed gfcloud log: the real test functions run under the real runner
Context, the operator prompts answered - and the standing notices of the
machine actions acted on - by a script that also drives the replay. The
log lines are the machine's own: the lid-abort bench excerpt, and for the
pause, the run loop's lines as its host test emits them on the print
skeleton of that excerpt.

What is proven here: each test fails when the machine did the unsafe
thing - a dark print whose press is asked for with the latch still locked,
a print the kernel plays with the hardware button latch set, a lid stop
that is polled rather than edge-driven or whose edge carries no time, a
resume the kernel refused (read across a log rotation too, and never on a
window the rotation took away), and a paused print whose latch is locked
or whose armed window is closed between the two presses.
cloud.button-latch's every judgment, and exthost.armed-freeze's of the
run's start (it runs the dark print), are proven on their sample records
over a scripted machine and a clock that moves only when the test sleeps."""
import contextlib
import gzip
import os
import shutil
import struct
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

import helpers
from forgetest.runner import Context, Failed, Run
from forgetest.suite import cloud
from forgetest.suite import cloudlatch
from forgetest.suite import exthost

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, "fixtures")


def fixture(name):
    with open(os.path.join(FIX, "gfcloud-%s.log" % name), "rb") as f:
        return f.read().decode().splitlines()


def cut(lines, marker, count=1):
    """(before, after) at the count-th line containing marker (the line
    itself opens `after`)."""
    n = 0
    for i, ln in enumerate(lines):
        if marker in ln:
            n += 1
            if n == count:
                return lines[:i], lines[i:]
    raise KeyError(marker)


def setUpModule():
    # The kernel's LASER_ON window, short for every print here: a dark
    # print's watch reads on for a window after the print, and nothing here
    # latches a count but EmissionWitnessTests, which sets its own.
    p = mock.patch.object(cloud, "LASER_ON_WINDOW_S", 0.05)
    p.start()
    unittest.addModuleCleanup(p.stop)


def dark_print(ctx):
    """The dark print as exthost.armed-freeze runs it: the cloud suite's
    dark_print_body between the offline service's setup and cleanup."""
    offset = cloud.enter_offline(ctx)
    job = cloud.offline_job(ctx, "dark.puls", seconds=30)
    off = cloud.Offline().__enter__()
    try:
        cloud.dark_print_body(ctx, ctx.evidence, off, job, offset, ctx.forgectrl)
    finally:
        off.__exit__(None, None, None)
        cloud.offline_cleanup(ctx)


class Script:
    """Answers every prompt with its first option; a hook per prompt or
    notice substring drives the fake machine and the log replay (a
    machine action is a notice the test watches the machine for, so the
    hook is what makes the machine show it)."""

    def __init__(self, run, hooks=None):
        self.run = run
        self.hooks = hooks or {}
        self.asked = []
        self.noticed = []
        self.th = threading.Thread(target=self._loop, daemon=True)
        self.stop = False

    def start(self):
        self.th.start()
        return self

    def _fire(self, text):
        for key, fn in self.hooks.items():
            if key in text:
                fn()

    def _loop(self):
        seen = None
        seen_n = None
        while not self.stop:
            n = self.run.notice
            if n and n["id"] != seen_n:
                seen_n = n["id"]
                self.noticed.append(n["text"])
                self._fire(n["text"])
            p = self.run.prompt
            if p and p["id"] != seen:
                seen = p["id"]
                self.asked.append(p["question"])
                self._fire(p["question"])
                self.run.answer(p["id"], p["options"][0])
            time.sleep(0.02)


LOCKED_ILK, UNLOCKED_ILK = "45", "37"   # cnc/interlock_circuit, the laser lock at bit 3

OFFLINE_LINE = ("2026-08-22T23:00:00.100000+00:00 gfcloud[3100] INFO offline:open OFFLINE service: "
                "no web session; listening on /run/gfcloud-offline.sock")


class FakeOffline:
    """The offline service's socket, as the tests see it: what was sent,
    and a hook that lands the machine's lines for each message."""
    on_send = None
    sent = []

    def __init__(self, path=None):
        self.events = []
        self.buf = b""

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def send(self, msg):
        FakeOffline.sent.append(msg)
        if FakeOffline.on_send:
            FakeOffline.on_send(msg)

    def poll(self):
        return []

    def print_ready(self, action_id, path, settings=None):
        self.send({"id": action_id, "action_type": "print", "status": "ready",
                   "motion_url": "file://" + path, "settings": settings or {}})

    def cancel(self, action_id, action_type="print"):
        self.send({"id": action_id, "action_type": action_type, "status": "cancelled"})


class CloudSuiteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="forgetest-cloud-")
        self.log = os.path.join(self.tmp, "gfcloud.log")
        open(self.log, "wb").close()
        self.sysfs = os.path.join(self.tmp, "sysfs") + os.sep
        os.makedirs(self.sysfs + "cnc")
        self._attr("cnc/interlock_circuit", "45")          # latch locked (bit 3)
        for attr in ("cnc/laser_enable", "cnc/laser_on", "cnc/laser_on_sampled"):
            self._attr(attr, "0")                           # dark: the emission witnesses read nothing
        self._pos(0, 0, 3)
        os.environ["GF_SYSFS_ROOT"] = self.sysfs
        # the button LEDs, dark (the tests check a cancel leaves them so)
        for n in ("button_led_1", "button_led_2", "button_led_3"):
            os.makedirs(os.path.join(self.tmp, "leds", n), exist_ok=True)
            with open(os.path.join(self.tmp, "leds", n, "brightness"), "w") as f:
                f.write("0")
        os.environ["GF_LEDS_ROOT"] = os.path.join(self.tmp, "leds") + os.sep
        self.fc = helpers.FakeForgectrl().start()
        self.grbl = None
        self.fclog = os.path.join(self.tmp, "forgectrl.log")
        open(self.fclog, "wb").close()
        self.homelog = os.path.join(self.tmp, "gfhome.log")
        open(self.homelog, "wb").close()
        self.saved = (cloud.GFCLOUD_LOG, cloud.FORGECTRL_LOG, cloud.QUIET_S, cloud.QUIET_TIMEOUT_S,
                      cloud.HUNT_TIMEOUT_S, cloud.GFHOME_LOG, cloud.Offline, cloud.OFFLINE_MARKER,
                      cloud.JOB_DIR)
        cloud.GFCLOUD_LOG = self.log
        cloud.FORGECTRL_LOG = self.fclog
        cloud.GFHOME_LOG = self.homelog
        cloud.Offline = FakeOffline
        cloud.OFFLINE_MARKER = os.path.join(self.tmp, "offline-marker")
        cloud.JOB_DIR = os.path.join(self.tmp, "jobs")
        self.saved_emu = (cloud.EMULATE_MARKER, cloud.EMULATOR_WORK, cloud.NOHUNT_MARKER)
        cloud.EMULATE_MARKER = os.path.join(self.tmp, "emulate-marker")
        cloud.EMULATOR_WORK = os.path.join(self.tmp, "emu-work")
        cloud.NOHUNT_MARKER = os.path.join(self.tmp, "nohunt-marker")
        # the bounds on ending a print a failing test leaves: the fakes do
        # not relock unless a test says so, so a wait here is the whole bound
        for name in ("PARK_END_S", "STOP_END_S"):
            p = mock.patch.object(cloud, name, 1.0)
            p.start()
            self.addCleanup(p.stop)
        FakeOffline.sent = []
        FakeOffline.on_send = None
        cloud.QUIET_S = 0.4
        # A deadline, not a wait: a quiet machine is seen at once. The
        # replays land their lines from threads, so under a loaded host a
        # tighter deadline expires before the last of them is written.
        cloud.QUIET_TIMEOUT_S = 15
        cloud.HUNT_TIMEOUT_S = 8
        self.script = None

    def tearDown(self):
        if self.script:
            self.script.stop = True
        self.fc.stop()
        if self.grbl:
            self.grbl.stop()
        (cloud.GFCLOUD_LOG, cloud.FORGECTRL_LOG, cloud.QUIET_S, cloud.QUIET_TIMEOUT_S,
         cloud.HUNT_TIMEOUT_S, cloud.GFHOME_LOG, cloud.Offline, cloud.OFFLINE_MARKER,
         cloud.JOB_DIR) = self.saved
        (cloud.EMULATE_MARKER, cloud.EMULATOR_WORK, cloud.NOHUNT_MARKER) = self.saved_emu
        os.environ.pop("GF_SYSFS_ROOT", None)
        os.environ.pop("GF_LEDS_ROOT", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -- fakes -----------------------------------------------------------
    def _attr(self, attr, val):
        with open(self.sysfs + attr, "w") as f:
            f.write(val)

    def _pos(self, x, y, z):
        with open(self.sysfs + "cnc/position", "wb") as f:
            f.write(struct.pack("<3i2I", x, y, z, 0, 0))

    def append(self, lines, delay=0.0):
        def go():
            if delay:
                time.sleep(delay)
            with open(self.log, "ab") as f:
                f.write(("\n".join(lines) + "\n").encode())
        if delay:
            threading.Thread(target=go, daemon=True).start()
        else:
            go()

    def in_cloud(self, pid=2278):
        self.fc.state["mode"] = {"mode": "cloud", "controller": "running", "pid": pid, "motion": "verified"}
        self.fc.state["settings"]["controller_mode"] = "cloud"

    def lid(self, closed):
        self.fc.state["status"]["switches"]["lid"] = bool(closed)

    def hunted(self, pid):
        """The running client homed the machine under the service (a test
        that prints reuses only such a session)."""
        self.append(["2026-08-17T09:41:20.000000+00:00 gfcloud[%d] INFO basemachine:_finish_action hunt "
                     "[1578200001]: finished with event \":completed\"" % pid])

    def in_offline(self, pid=3100):
        """Cloud mode with the offline service already up (its mark is the
        newest websocket-state line for the pid)."""
        self.in_cloud(pid=pid)
        self.append([OFFLINE_LINE.replace("gfcloud[3100]", "gfcloud[%d]" % pid)])

    def offline_print_hooks(self, pre, cancel_tail=None):
        """The fake socket's reactions: a print lands its prologue through
        the run (the operator's press is already in it), a cancel lands the
        app-cancel tail."""
        def on_send(msg):
            if msg["action_type"] == "print" and msg["status"] == "ready":
                self.append(pre, delay=0.1)
            elif msg["status"] == "cancelled" and cancel_tail:
                self.append(cancel_tail, delay=0.05)
        FakeOffline.on_send = on_send

    def run_test(self, fn, hooks=None, test_id="cloud.x"):
        run = Run("test", test_id, test_id)
        run.baseline_captured = {"mode": self.fc.state["mode"]["mode"], "position": [0, 0, 0]}
        ctx = Context(run, None, helpers.make_test(test_id, []))
        self.script = Script(run, hooks).start()
        try:
            fn(ctx)
        finally:
            self.script.stop = True
        return run

    def assertFails(self, fn, needle, hooks=None):
        with self.assertRaises(Failed) as cm:
            self.run_test(fn, hooks)
        self.assertIn(needle, str(cm.exception))
        return cm.exception

    # -- pause / resume ---------------------------------------------------------
    def pause_hooks(self, lines, latch_while_paused=UNLOCKED_ILK):
        """The app's print in cloud mode, replayed on the test's own steps,
        not the wall clock: its prologue after the cue. At the first press
        the client locks the latch for its stop and its backward run and
        logs the pause; its settle (the latch unlocked again, as
        `latch_while_paused`, None for a latch that cannot be read; the
        window armed; "paused at") lands when the test next waits on the log.
        The second press records whether "paused at" was logged by then,
        locks the latch, so a read made after it is no read of the pause,
        and writes the replay's last lines. forgectrl's controller stop, a
        failing test's end of the print, clears the client's report and locks
        the latch."""
        self.in_cloud(pid=1522)
        self.hunted(1522)
        self.append(["2026-08-17T09:41:00.500000+00:00 gfcloud[1522] INFO websocket:_on_open RX-EVENT: ready"])
        pre, rest = cut(lines, "current state: MachineState.RUNNING")
        pre, rest = pre + [rest[0]], rest[1:]
        pausing, rest = cut(rest, "machine:_run_loop paused at")
        settled, resume = rest[:1], rest[1:]
        self.paused_before_resume = None
        self.pending = None
        self.replay_done = False

        def settle():
            if latch_while_paused is None:
                os.remove(self.sysfs + "cnc/interlock_circuit")
            else:
                self._attr("cnc/interlock_circuit", latch_while_paused)
            self.fc.state["cool"]["armed"] = True
            self.append(settled)

        def press_to_pause():
            self._attr("cnc/interlock_circuit", LOCKED_ILK)    # locked for the stop and the backward run
            self.append(pausing)
            self.pending = settle

        def press_to_resume():
            with open(self.log, "rb") as f:
                self.paused_before_resume = b"paused at" in f.read()
            self._attr("cnc/interlock_circuit", LOCKED_ILK)
            self.replay_done = True
            self.append(resume)

        def controller_stop(path, form):
            if path == "/controller/stop":
                self.fc.state["cool"]["armed"] = False
                if not os.path.exists(self.sysfs + "cnc/interlock_circuit"):
                    self._attr("cnc/interlock_circuit", LOCKED_ILK)     # the stop's lock, read again
            return None
        self.fc.on_post = controller_stop
        printed = []

        def print_from_the_app():
            # the operator's Print, once, at the first print notice the
            # page shows (the arm notice replaces the watch notice at once)
            if not printed:
                printed.append(True)
                self.append(pre, delay=0.1)
        return {"Press Print in the Glowforge app": print_from_the_app,
                "the press pauses the print": press_to_pause,
                "the press resumes it": press_to_resume}

    def test_pause_resume_fails_when_the_kernel_refuses_the_resume(self):
        lines = [l.replace("machine:_resume_retraced resuming (laser lead 1950 ticks)",
                           "machine:_resume_retraced resume refused ([Errno 22] Invalid argument); canceling")
                 for l in fixture("pause")]
        with self.pause_waits():
            self.assertFails(cloud.pause_resume, "the resume was refused", hooks=self.pause_hooks(lines))
        # the latch was read once the pause had settled, and the resume press
        # was asked for only after that read
        self.assertIs(self.paused_before_resume, True)

    def test_pause_resume_fails_on_a_latch_locked_or_unreadable_while_paused(self):
        # The client logs no relock (the fixture's pause is clean), yet the
        # latch reads locked between the presses: a relock by another writer,
        # which the log never shows. An unreadable latch is no unlocked one.
        for latch in (LOCKED_ILK, None):
            self._attr("cnc/interlock_circuit", LOCKED_ILK)
            with self.subTest(latch=latch), self.pause_waits():
                self.assertFails(cloud.pause_resume, "the latch is not unlocked while the print waits paused",
                                 hooks=self.pause_hooks(fixture("pause"), latch_while_paused=latch))

    def test_pause_resume_fails_on_fire_driven_during_the_pause(self):
        # The lock is read, then the FIRE line reads driven while the print
        # stops and backs up: the pause is not dark.
        hooks = self.pause_hooks(fixture("pause"))
        pause = hooks["the press pauses the print"]
        hooks["the press pauses the print"] = lambda: (pause(), self._attr("cnc/laser_enable", "1"))
        with self.pause_waits():
            self.assertFails(cloud.pause_resume, "the pause was not dark", hooks=hooks)

    def test_pause_resume_fails_on_a_crash_during_the_pause(self):
        # forgectrl logs the crash watch's fail tier as the print stops and
        # backs up: the test fails by that name, whatever the print does next.
        hooks = self.pause_hooks(fixture("pause"))
        pause = hooks["the press pauses the print"]

        def crash():
            pause()
            with open(self.fclog, "ab") as f:
                f.write(b"2026-08-17T09:42:01.000000+00:00 forgectrl[400] WARNING cool: "
                        b"HEAD CRASH SIGNAL (axes x) - motion stopped, laser locked\n")
        hooks["the press pauses the print"] = crash
        with self.pause_waits():
            self.assertFails(cloud.pause_resume, "the crash watch raised CRASH", hooks=hooks)

    def test_pause_resume_judges_no_crash_before_its_mark(self):
        # An earlier test's fail tier in forgectrl's log, written before this
        # test starts: not this print's, so whatever the replay ends in, it
        # is not that.
        with open(self.fclog, "ab") as f:
            f.write(b"2026-08-17T09:30:00.000000+00:00 forgectrl[400] WARNING cool: "
                    b"HEAD CRASH SIGNAL (axes y) - motion stopped, laser locked\n")
        with self.pause_waits():
            try:
                self.run_test(cloud.pause_resume, self.pause_hooks(fixture("pause")))
            except Failed as e:
                self.assertNotIn("the crash watch raised CRASH", str(e))

    @contextlib.contextmanager
    def pause_waits(self):
        """The module's log wait on the replay's steps: a settle pending
        from the press lands first, and once the replay has written its last
        line, one read answers, since a line not in the log by then never
        comes. A replay that stalls is still bounded, generously."""
        saved = cloud.wait_log

        def wait(ctx, offset, needles, timeout, poll=0.5):
            settle, self.pending = self.pending, None
            if settle:
                settle()
            if self.replay_done:
                lines = cloud.log_lines_since(cloud.GFCLOUD_LOG, offset)
                return {n: next((ln for ln in lines if n in ln), None) for n in needles}
            return saved(ctx, offset, needles, min(timeout, 30), poll=0.05)
        cloud.wait_log = wait
        press = cloud.PRESS_TIMEOUT_S
        cloud.PRESS_TIMEOUT_S = 30
        try:
            yield
        finally:
            cloud.wait_log = saved
            cloud.PRESS_TIMEOUT_S = press

    # -- the merged lid + interlock abort test -------------------------------
    def abort_parts(self):
        """The lid-abort excerpt split for the merged test: the print
        prologue (replayed for both prints), the lid stop + park + cancel,
        and the same tail with the interlock as the trigger, cut where the
        test stops to have the lid opened during the park."""
        lines = fixture("lidabort")
        pre, rest = cut(lines, "waiting for button")
        run_pre, rest = cut(rest, "machine:_run_loop starting run")
        pre, rest = pre + run_pre + [rest[0]], rest[1:]
        ilk = [l.replace("lid opened mid-run; stopping motion",
                         "interlock opened mid-run; stopping motion") for l in rest]
        stop, tail = cut(ilk, "start return home")
        return pre, rest, stop + [tail[0]], tail[1:]

    def abort_hooks(self, pre, lid_tail, ilk_stop, ilk_park, prints):
        def on_send(msg):
            if msg["status"] == "ready":
                prints.append(msg["id"])
                self.append(pre, delay=0.1)
        FakeOffline.on_send = on_send

        def pull_interlock():
            self.fc.state["status"]["switches"]["interlock_ok"] = False
            self.append(ilk_stop, delay=0.05)

        def restore():
            self.lid(True)
            self.fc.state["status"]["switches"]["interlock_ok"] = True
        return {"leave the lid open until the head has returned": lambda: (self.lid(False),
                                                                           self.append(lid_tail, delay=0.05)),
                "Close the lid.": lambda: self.lid(True),
                "Open the remote-interlock loop": pull_interlock,
                "on its way back": lambda: (self.lid(False), self.append(ilk_park, delay=0.05)),
                "Restore the remote-interlock loop": restore}

    def test_lid_interlock_abort_fails_when_the_lid_stop_is_not_edge_driven(self):
        # a polled stop (the pre-parity behavior) shows up as a long edge->stop gap
        self.in_offline()
        pre, lid_tail, ilk_stop, ilk_park = self.abort_parts()
        lid_tail = [l.replace("2026-08-17T09:42:30.838627", "2026-08-17T09:42:31.838627")
                    if "lid opened mid-run; stopping motion" in l else l for l in lid_tail]
        self.assertFails(cloud.lid_interlock_abort, "not edge-driven",
                         hooks=self.abort_hooks(pre, lid_tail, ilk_stop, ilk_park, []))

    def test_lid_interlock_abort_fails_when_the_edge_has_no_time(self):
        # a log line whose time does not parse leaves the edge-to-stop time
        # unjudged: that is a failure, never a skipped check
        self.in_offline()
        pre, lid_tail, ilk_stop, ilk_park = self.abort_parts()
        lid_tail = [l.replace("2026-08-17T09:42:30.832527+00:00", "--:--:--")
                    if l.endswith("_switch_event lid opened") else l for l in lid_tail]
        self.assertFails(cloud.lid_interlock_abort, "edge-to-stop time cannot be judged",
                         hooks=self.abort_hooks(pre, lid_tail, ilk_stop, ilk_park, []))

    def test_the_mode_switch_turns_cloud_mode_on_with_the_phrase_and_puts_it_back(self):
        # cloud mode off, as a reset machine has it: the switch to the cloud
        # controller is refused without it. The test fails here on the lid,
        # and puts the setting back all the same.
        self.fc.state["settings"]["cloud_enabled"] = ""
        self.lid(False)
        self.assertFails(cloud.mode_switch, "close the lid first")
        writes = [f for p, f in self.fc.posts if p == "/settings"]
        self.assertEqual(writes, [{"cloud_enabled": "1", "phrase": "I UNDERSTAND"}, {"cloud_enabled": ""}])

    def test_an_absence_is_read_across_a_rotation_and_never_on_a_lost_window(self):
        # The refused resume was written before the log rotated: the live
        # file is shorter than the test's mark, and the line is in the
        # rotated file. A window the rotation took away cannot be judged.
        ctx = Context(Run("test", "cloud.x", "cloud.x"), None, helpers.make_test("cloud.x", []))
        got = {n: "line" for n in cloud.PAUSE_LINES + cloud.RESUME_LINES}
        got["button pressed mid-run; pausing"] = got["paused at"] = "line"
        mark = b"x" * 4096 + b"\n"
        with gzip.open(self.log + ".1.gz", "wb") as f:
            f.write(mark + b"2026-08-17T09:42:34.7 gfcloud[1522] INFO machine:_resume_retraced resume refused "
                           b"([Errno 22] Invalid argument); canceling\n")
        with open(self.log, "wb") as f:
            f.write(b"2026-08-17T09:42:40.0 gfcloud[1522] INFO a line after the rotation\n")
        with self.assertRaises(Failed) as cm:
            cloud.check_pause_resume(ctx, got, len(mark))
        self.assertIn("the resume was refused", str(cm.exception))
        os.remove(self.log + ".1.gz")
        with self.assertRaises(Failed) as cm:
            cloud.check_pause_resume(ctx, got, len(mark))
        self.assertIn("cannot be read", str(cm.exception))

    # -- the dark print exthost.armed-freeze runs: unlocked at the button ------
    def dark_parts(self):
        """(the print prologue through the button prompt, the run and the
        print's end with no pause in it)."""
        lines = fixture("pause")
        pre, rest = cut(lines, "waiting for button")
        pre = pre + [rest[0]]
        _, run = cut(rest, "machine:_run_loop starting run")
        run = [l for l in run if "paus" not in l and "resum" not in l]
        return pre, run

    def test_a_print_a_failing_test_leaves_is_ended_before_the_failure_goes_on(self):
        # The offline print: the service's cancel, never a press (a press
        # during a pause resumes the print), and no stop once the cancel
        # parked it; a cancel that did not end it, the controller's stop.
        # The app's print: the controller's stop.
        ctx = Context(Run("test", "cloud.x", "cloud.x"), None, helpers.make_test("cloud.x", []))
        relock = lambda: self._attr("cnc/interlock_circuit", "45")             # noqa: E731
        FakeOffline.on_send = lambda msg: relock() if msg.get("status") == "cancelled" else None
        self._attr("cnc/interlock_circuit", "37")                             # the print's latch, unlocked
        off = FakeOffline()
        off.current = 9001
        cloud.end_print(ctx, off)
        self.assertEqual(FakeOffline.sent, [{"id": 9001, "action_type": "print", "status": "cancelled"}])
        self.assertNotIn("/controller/stop", [p for p, _ in self.fc.posts])
        self.fc.on_post = lambda path, form: relock() if path == "/controller/stop" else None
        FakeOffline.on_send = None                                            # the cancel ends nothing
        self._attr("cnc/interlock_circuit", "37")
        cloud.end_print(ctx, off)
        self.assertEqual([p for p, _ in self.fc.posts], ["/controller/stop"])
        self._attr("cnc/interlock_circuit", "37")
        cloud.end_print(ctx)
        self.assertEqual([p for p, _ in self.fc.posts], ["/controller/stop", "/controller/stop"])

    def test_a_print_left_running_is_locked_before_its_stop_is_asked_for(self):
        # The app's print whose stop forgectrl refuses: the latch lock, a
        # sysfs write, comes first and needs no answer from the daemon.
        ctx = Context(Run("test", "cloud.x", "cloud.x"), None, helpers.make_test("cloud.x", []))
        self._attr("cnc/interlock_circuit", "37")                             # the print's latch, unlocked
        latch = self.sysfs + "cnc/laser_latch"
        at_stop = []

        def refuse(path, form):
            at_stop.append(open(latch).read().strip() if os.path.exists(latch) else None)
            return 401, {"error": "unauthorized"}
        self.fc.on_post = refuse
        cloud.end_print(ctx)
        self.assertEqual(at_stop, ["1"])

    def test_dark_print_fails_when_the_latch_is_locked_at_the_button(self):
        # The press is asked for with the lock still held (setUp's state):
        # the hardware would not count it.
        self.in_offline()
        pre, run = self.dark_parts()
        self.offline_print_hooks(pre)
        hooks = {"press it. The print runs dark": lambda: self.append(run, delay=0.05)}
        self.assertFails(dark_print, "the latch is locked at the button wait", hooks=hooks)

    def test_dark_print_fails_when_the_latch_is_unlocked_before_the_print(self):
        self.in_offline()
        pre, run = self.dark_parts()
        self._attr("cnc/interlock_circuit", "37")          # unlocked with no print asked for
        self.offline_print_hooks(pre)
        hooks = {"press it. The print runs dark": lambda: self.append(run, delay=0.05)}
        self.assertFails(dark_print, "the latch is unlocked before the print", hooks=hooks)

    # -- cloud.button-latch: the hardware latch while the kernel plays -----------
    def test_button_latch_fails_when_the_print_runs_with_the_hardware_latch_set(self):
        # The lock is released for the press and through the run, as it
        # should be, but the hardware's own latch never clears: a press the
        # chain did not count. The kernel plays the job all the same.
        self.in_offline()
        pre, run = self.dark_parts()
        self._attr("cnc/button_latch", "1")
        self._attr("cnc/state", "idle")
        self.offline_print_hooks(pre)
        landed = FakeOffline.on_send

        def on_send(msg):
            if msg["action_type"] == "print" and msg["status"] == "ready":
                self._attr("cnc/interlock_circuit", "37")  # the client unlocks, then asks for the press
            landed(msg)
        FakeOffline.on_send = on_send
        saved = cloudlatch.SAMPLE_S
        cloudlatch.SAMPLE_S = 0.02
        self.addCleanup(setattr, cloudlatch, "SAMPLE_S", saved)

        def pressed():
            self.append(run, delay=0.05)
            self._attr("cnc/state", "running")
            threading.Timer(2.5, lambda: self._attr("cnc/state", "idle")).start()
        hooks = {"press it once. The print runs dark": pressed}
        self.assertFails(cloudlatch.button_latch_print,
                         "the hardware button latch read set while the kernel ran", hooks=hooks)


Ctx, Clock = helpers.JudgeCtx, helpers.Clock
LOCKED, UNLOCKED = "45", "37"           # cnc/interlock_circuit, the laser lock at bit 3


class ButtonLatchJudgeTests(unittest.TestCase):
    """cloud.button-latch's judgment (button_latch_body) over a scripted
    machine: the hardware button latch (cnc/button_latch, 1 set) and the
    laser lock as the kernel shows them, the cloud client's waits answered
    at once. A print that holds every rule passes; one rule broken, the
    rest held, fails on that rule."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="forgetest-latch-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        os.makedirs(os.path.join(self.tmp, "cnc"))
        os.environ["GF_SYSFS_ROOT"] = self.tmp + os.sep
        self.addCleanup(os.environ.pop, "GF_SYSFS_ROOT", None)
        self.clock = Clock(self.tick)
        self.ran = 0
        for name, fn in (("wait_button_wait", lambda ctx, offset, timeout, also=(): "waiting for button"),
                         ("wait_print_running", lambda ctx, offset, timeout: "starting run"),
                         ("wait_action_finished",
                          lambda ctx, offset, action, timeout, poll=0.5: "t gfcloud[1] INFO " + cloud.COMPLETED),
                         ("log_lines_since", lambda path, offset: ["t gfcloud[1] INFO button pushed"] * self.presses),
                         ("settle_cloud", lambda ctx, offset: None)):
            p = mock.patch.object(cloud, name, fn)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(cloudlatch, "time", self.clock)
        p.start()
        self.addCleanup(p.stop)

    def attr(self, name, value):
        with open(os.path.join(self.tmp, "cnc", name), "w") as f:
            f.write(str(value))

    def tick(self):
        """The kernel plays the job for run_samples of the body's reads,
        then the client relocks (the lock, and the latch with it)."""
        if self.ran is None:
            return
        self.ran += 1
        if self.m["lock_in_run"] and self.ran == 3:
            self.attr("interlock_circuit", LOCKED)
        if self.ran >= self.m["run_samples"]:
            self.attr("state", "idle")
            if self.m["relock_after"]:
                self.attr("interlock_circuit", LOCKED)
                self.attr("button_latch", 1)
            self.ran = None

    def judge(self, latch_before=1, unlock_for_press=True, latch_at_button=1, run_samples=25,
              lock_in_run=False, presses=1, relock_after=True, laser_on_count=0):
        self.m = dict(lock_in_run=lock_in_run, run_samples=run_samples, relock_after=relock_after)
        self.presses = presses
        self.attr("laser_on_sampled", laser_on_count)
        self.attr("button_latch", latch_before)
        self.attr("interlock_circuit", LOCKED)
        self.attr("state", "idle")
        self.ran = None

        def print_ready(action_id, job):
            # the client waits out the verdict, releases the lock, asks for the press
            if unlock_for_press:
                self.attr("interlock_circuit", UNLOCKED)
            self.attr("button_latch", latch_at_button)

        def press():
            # the press clears the latch; the client has the lock released by now
            self.attr("button_latch", 0)
            self.attr("interlock_circuit", UNLOCKED)
            self.attr("state", "running")
            self.ran = 0
        ctx = Ctx(press=press)
        cloudlatch.button_latch_body(ctx, ctx.evidence, types.SimpleNamespace(print_ready=print_ready), "job", 0)
        return ctx

    def assertJudged(self, needle, **machine):
        with self.assertRaises(Failed) as cm:
            self.judge(**machine)
        self.assertIn(needle, str(cm.exception))

    def test_a_print_that_holds_every_rule_passes(self):
        ctx = self.judge()
        self.assertEqual(ctx.evidence["samples_in_run"], 25)

    def test_a_laser_on_count_during_the_dark_print_fails(self):
        self.assertJudged("LASER_ON counted during a dark print", laser_on_count=2)

    def test_too_few_samples_while_the_kernel_plays_fail(self):
        self.assertJudged("samples were taken", run_samples=cloudlatch.SAMPLES_MIN - 1)

    def test_the_lock_held_while_the_button_is_asked_for_fails(self):
        self.assertJudged("the lock is still held", unlock_for_press=False)

    def test_a_latch_already_clear_before_the_press_fails(self):
        self.assertJudged("before any press", latch_at_button=0)

    def test_a_latch_clear_before_the_print_fails(self):
        self.assertJudged("before the print", latch_before=0)

    def test_the_lock_held_while_the_kernel_plays_fails(self):
        self.assertJudged("the lock was held while the kernel ran", lock_in_run=True)

    def test_a_second_press_fails(self):
        self.assertJudged("2 presses", presses=2)

    def test_a_latch_not_set_again_after_the_job_fails(self):
        self.assertJudged("after the print", relock_after=False)


class ArmedFreezeJudgeTests(unittest.TestCase):
    """exthost.armed-freeze's judgment of its samples: the run's start is
    the kernel's first running sample after the window opens, and the group
    must be frozen by then. The package, the dark print and the machine are
    scripted against the test's clock, which moves only when the sampler
    sleeps (0.2 s a sample)."""

    OPEN, CLOSE, END = 1005.1, 1025.1, 1036.0       # the armed window, and the print's end

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="forgetest-freeze-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.clock = Clock()
        self.spans = {"frozen": (1005.5, 1026.0), "running": (1008.0, 1024.0), "unlocked": (1006.0, 1025.0)}
        ext = os.path.join(self.tmp, "data", "forgefirm", "ext")
        os.makedirs(os.path.join(ext, "keys"))
        pub = os.path.join(self.tmp, "ref.pub")
        with open(pub, "wb") as f:
            f.write(b"key")

        def write_file(path, data):
            with open(path, "wb") as f:
                f.write(data)

        def print_ends(ctx, ev, off, job, offset, fc):
            while self.clock.t < self.END:
                time.sleep(0.0005)
        machine = {
            "time": self.clock, "EXT_ROOT": ext, "SAFE_FILE": os.path.join(self.tmp, "no-safe-mode"),
            "_host_pids": lambda: [1], "read_file": lambda path: "record", "record_path": lambda: "setup.json",
            "_tree": lambda root: {}, "request": lambda *a, **k: (200, b"", {"etag": "e1"}),
            "lan_ip": lambda: "192.0.2.1", "_pack_reference": lambda work, lan, **k: ("ref.ffx", pub),
            "write_file": write_file, "_forgeext": lambda *a, **k: {"ok": True},
            "_until": lambda ctx, cond, seconds, poll=0.25: True, "_svc": lambda id_: {"pid": 77},
            "_read": lambda path, default="": "still" if self.at("frozen") else str(int(self.clock.t * 2)),
            "_frozen": lambda id_: self.at("frozen"), "latch_locked": lambda: not self.at("unlocked"),
            "hw": types.SimpleNamespace(sysfs_read=lambda attr: "running" if self.at("running") else "idle"),
            "enter_offline": lambda ctx: 0, "offline_job": lambda ctx, name, seconds=30: "job",
            "Offline": FakeOffline, "dark_print_body": print_ends, "offline_cleanup": lambda ctx: None,
            "_put_back": lambda *a: None,
            "_confinement": lambda pid: (self.report, CONFINED_LIMITS),
        }
        self.report = confined_report()
        for name, value in machine.items():
            p = mock.patch.object(exthost, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch("tempfile.mkdtemp", return_value=self.tmp)
        p.start()
        self.addCleanup(p.stop)

    def at(self, what):
        span = self.spans[what]
        return span is not None and span[0] <= self.clock.t <= span[1]

    def judge(self):
        armed = lambda: self.OPEN <= self.clock.t <= self.CLOSE            # noqa: E731

        def get(path, params=None, raw=False):
            if path == "/cool/status":
                return 200, {"armed": armed()}
            if path == "/cam/snapshot":
                return (409, b"refused: the laser is armed") if armed() else (200, b"\xff\xd8\xff")
            return None, None
        fc = types.SimpleNamespace(base="http://forgectrl", host_header=lambda: "forgectrl",
                                   wait_idle=lambda timeout=None, abort=None: True,
                                   settings=lambda: {"ext_enabled": ""}, post=lambda *a, **k: (200, {}), get=get)
        ctx = Ctx(forgectrl=fc)
        exthost.armed_freeze(ctx)
        return ctx

    def test_a_freeze_in_place_before_the_run_passes(self):
        ctx = self.judge()
        self.assertGreater(ctx.evidence["freeze_led_the_run_s"], 0)

    PUT_BACK = staticmethod(exthost._put_back)          # setUp stands it in

    def test_a_put_back_whose_takeover_is_refused_names_the_record(self):
        # nothing after the put-back judges the setup record: a takeover that
        # refuses (a window still armed) writes nothing, and the record is
        # named for the hand-back, unless the one on disk is the one found
        for raw, named_now in (("the record found", ["setup record"]), ("record", [])):
            with self.subTest(raw=raw):
                named = []

                class Refused:
                    def __enter__(self):
                        raise Failed("takeover: refused")

                    def __exit__(self, *a):
                        return False

                    def _leftover(self, item, *a):
                        named.append(item)
                ctx = Ctx()
                ctx.takeover = Refused
                fc = types.SimpleNamespace(post=lambda *a, **k: (200, {}))
                with self.assertRaises(Failed):
                    self.PUT_BACK(ctx, fc, os.path.join(self.tmp, "work"), "1", "e1", raw, 0o755)
                self.assertEqual(named, named_now)        # the record on disk reads "record" (setUp)

    def test_a_run_that_starts_before_the_freeze_fails(self):
        self.spans.update(frozen=(1006.5, 1026.0), running=(1005.2, 1024.0))
        with self.assertRaises(Failed) as cm:
            self.judge()
        self.assertIn("the run started before the freeze", str(cm.exception))

    def test_a_kernel_that_never_reads_running_fails(self):
        self.spans["running"] = None
        with self.assertRaises(Failed) as cm:
            self.judge()
        self.assertIn("the kernel never read running", str(cm.exception))

    def test_a_service_that_reaches_past_its_sandbox_fails(self):
        self.report["calls"]["memfd_create"] = "taken"
        with self.assertRaises(Failed):
            self.judge()


def confined_report():
    """The reference service's report as the sandbox holds it."""
    report = dict(exthost.CONFINED, api_traversal=[400, {"error": "the path holds .."}])
    report["calls"] = dict({n: "EPERM" for n in exthost.REFUSED_CALLS}, clone3="ENOSYS")
    return report


CONFINED_LIMITS = ("Limit                     Soft Limit           Hard Limit           Units     \n"
                   "Max open files            1024                 4096                 files     \n"
                   "Max nice priority         0                    0                    \n"
                   "Max realtime priority     0                    0                    \n")


class ConfinementJudgeTests(unittest.TestCase):
    """exthost.armed-freeze's judgment of the reference service's own look at
    its confinement: a pass on the sandbox's answers, and each kind of reach
    past it a fail."""

    def test_the_sandboxs_answers_pass_and_each_reach_past_them_fails(self):
        self.assertIsNone(exthost.confinement_why(confined_report(), CONFINED_LIMITS))
        cases = {
            "a write the sandbox let through": lambda r, l: (r.__setitem__("write_tmp", "ok"), l)[1],
            "the pulse device reachable": lambda r, l: (r.__setitem__("pulse_device", "EACCES"), l)[1],
            "a call the filter let through": lambda r, l: (r["calls"].__setitem__("clone_10000000", "EINVAL"), l)[1],
            "a call left out of the report": lambda r, l: (r["calls"].pop("io_setup"), l)[1],
            "clone3 refused by EPERM": lambda r, l: (r["calls"].__setitem__("clone3", "EPERM"), l)[1],
            "a traversal served": lambda r, l: (r.__setitem__("api_traversal", [200, {}]), l)[1],
            "a traversal routed past the request line": lambda r, l: (
                r.__setitem__("api_traversal", [404, {"error": "not found"}]), l)[1],
            "a realtime limit raised": lambda r, l: l.replace("Max realtime priority     0                    0",
                                                              "Max realtime priority     0                    99"),
            "no limits read": lambda r, l: "",
            "no report": None,
        }
        for name, spoil in cases.items():
            with self.subTest(name):
                report = confined_report()
                limits = spoil(report, CONFINED_LIMITS) if spoil else CONFINED_LIMITS
                self.assertIsNotNone(exthost.confinement_why(None if spoil is None else report, limits))


class DarkJobTests(unittest.TestCase):
    """The job the offline prints play, as puls.py writes it and puls.parse
    reads it back, raw and gzip-compressed: the stream opens on a power
    byte at duty 0, every power byte is at duty 0, and no other byte
    carries the LASER (FIRE) bit."""

    def test_the_written_job_is_dark(self):
        tmp = tempfile.mkdtemp(prefix="forgetest-dark-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        for compress in (False, True):
            with self.subTest(compress=compress):
                path = os.path.join(tmp, "dark-%d.puls" % compress)
                cloud.puls.write_job(path, compress=compress)
                with open(path, "rb") as f:
                    data = f.read()
                self.assertEqual(data[:2] == b"\x1f\x8b", compress)
                _tags, body = cloud.puls.parse(data)
                self.assertTrue(body and body[0] & cloud.puls.POWER, "the stream does not open on a power byte")
                self.assertEqual([b for b in body if b & cloud.puls.POWER and b & 0x7F], [])
                self.assertEqual([b for b in body if not b & cloud.puls.POWER and b & cloud.puls.LASER], [])


class EmissionWitnessTests(unittest.TestCase):
    def test_a_dark_print_fails_on_any_count_or_an_unread_one(self):
        self.assertEqual(cloud.emission_hits([(0.0, "0"), (0.4, "0")]), [])
        self.assertEqual(cloud.emission_hits([(0.0, "0"), (0.4, "3"), (0.8, None)]), [(0.4, "3"), (0.8, None)])

    def test_a_pause_is_dark_from_its_lock_to_the_resume_press(self):
        lit_tail = [(0.0, 37, "1", "1", "200")]                  # the cut before the lock: not judged
        locked = [(0.1 + i * 0.1, 45, "0", "0", "200" if i < 5 else "0") for i in range(30)]
        self.assertIsNone(cloud.pause_dark_why(lit_tail + locked))
        for name, samples in (
                ("the lock never read", lit_tail),
                ("FIRE driven after the lock", lit_tail + locked[:10] + [(1.2, 37, "1", "0", "0")]),
                ("LASER_ON after the lock", lit_tail + locked[:10] + [(1.2, 45, "0", "1", "0")]),
                ("a count in a window after the lock", lit_tail + locked + [(3.5, 37, "0", "0", "4")])):
            with self.subTest(name):
                self.assertIsNotNone(cloud.pause_dark_why(samples))

    def watched(self, count, body_s=0.0):
        """A dark print's watch over a body of body_s seconds, the kernel's
        window at 0.1 s; count(t, watch) is laser_on_sampled at t seconds
        after the watch began (t_end: when the body returned)."""
        marks = {}
        ctx = types.SimpleNamespace(evidence={}, log=lambda *a: None)

        def check(cond, msg, *a):
            if not cond:
                raise Failed(msg % a if a else msg)
        ctx.check = check

        def sysfs_read(attr, default=None):
            t = time.monotonic() - marks["t0"]
            return count(t, marks.get("t_end"), watch)
        with mock.patch.object(cloud, "LASER_ON_WINDOW_S", 0.1), \
                mock.patch.object(cloud.hw, "sysfs_read", sysfs_read):
            marks["t0"] = time.monotonic()
            watch = cloud.EmissionWatch(ctx, "print")
            with watch:
                threading.Event().wait(body_s)
                marks["t_end"] = time.monotonic() - marks["t0"]
            return watch

    def test_a_count_that_latches_after_the_print_is_read(self):
        # The window under way when the body returns latches up to a window
        # later: half a window after the body, and at the very end (once the
        # watch has stopped polling).
        for name, count in (
                ("half a window after the body",
                 lambda t, end, w: "3" if end is not None and t >= end + 0.05 else "0"),
                ("at the end", lambda t, end, w: "3" if w._stop.is_set() else "0")):
            with self.subTest(name):
                watch = self.watched(count)
                with self.assertRaises(Failed):
                    watch.check()

    def test_a_window_counted_mid_print_is_read(self):
        # One window of count in the middle of the body: read at least twice
        # a window, the watch sees it.
        watch = self.watched(lambda t, end, w: "2" if 0.15 <= t < 0.25 else "0", body_s=0.4)
        with self.assertRaises(Failed):
            watch.check()


if __name__ == "__main__":
    unittest.main()
