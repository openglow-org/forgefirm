#!/usr/bin/env python3
# Copyright 2026 514 LLC d/b/a OpenGlow
# Written by Scott Wiederhold
# https://community.openglow.org
# SPDX-License-Identifier:    MIT
"""Host-side verification of the operator-armed window lifecycle.

Runs the native grblHAL_glowforge binary in null-sink mode (no
hardware, no root; arming is automatic without the physical button)
and drives jobs over TCP, asserting the window's state machine on the
reported messages:

  1. the first laser-on of a job arms exactly once; the window's
     persistence across S changes and M5/M3 toggles inside the job is
     laser_arm_test.c case I's
  2. program end (M2) closing the window, and the next job arming
     afresh: laser_stream_test session K
  3. a sender change closes the window: a reconnected client must
     re-arm - the displaced session's consent does not carry over; the
     disarm and the relock at the change are laser_arm_test.c case H,
     and a new sender's soft reset of the held job is the core's reset
     from a completed hold, session hold-reset-restart under rule 10
  4. the spindle-off grace counts down in HOLD, not only in Idle - a
     job abandoned in feed hold disarms after laser_disarm_s
  5. arming refused while the cooling verdict blocks fire, or before
     the engine acknowledges the session: laser_arm_test.c cases C, A2
     and A3, and cooling_test.c's arm-time gate; the wait for the fans
     is laser_arm_test.c case A4
  6. with a switch source present (GF_SWITCH_FILE), the arm blocks on the
     button: a press with the lid closed arms, and the lid or the
     interlock loop opening during the wait cancels the job (a clean
     soft reset, no alarm; latch relocked, never armed)
  7. outside the arm wait the button is the pause/resume toggle: a press
     while running feed-holds, a press while held resumes; the arming
     press itself is not a pause press; a travel job (no laser, no arm
     wait) takes the same toggle, and its resumed move lands on its target
  8. the lid or the interlock loop opening mid-job cancels the job (the
     default lid_policy): reason reported, armed window closed, a soft
     reset with the position kept (no alarm), the head returns to the
     job start on its own; with lid_policy = hold the stock door hold and
     cycle-start resume apply
  9. the controller publishes its state for the daemon: grbl.settings
     (the $$ view, the derived floor in force from boot) and grbl.state
     (JSON with ts_mono, machine state, sender session, laser window
     and dose model, modals) appear under GF_STATE_DIR, follow the
     sender connection and the armed window, and carry a fresh
     ts_mono
 10. the job start survives a pause: a job paused and resumed by the
     button, then canceled by the lid, returns to where the job began,
     not to where it was paused (the core restarts a held cycle through
     Idle); a job abandoned in a hold and reset ends there, so the next
     job's start is captured afresh where it begins
 11. the cooling verdict's pause tier holding the job under the open
     window without a latch write, and the clean verdict resuming it with
     no press and no second arm: laser_stream_test rule 24 and
     laser_arm_test.c case V1
 12. the verdict's fail tier ending the job (disarmed, ALARM:3, nothing
     resumed): laser_stream_test rule 25 and laser_arm_test.c case V2
 13. a sender change during a re-arm cancels it: the press that follows
     resumes nothing, the job stays held, and the new sender's own ~
     prompts afresh
 14. a jog not holding the armed window open: laser_arm_test.c case S10
 15. a press counts only after the button has been seen up: a press that
     began before the wait is not consent (the harness's own presses
     follow a fresh prompt for the same reason)
 16. a job paused on the button is not resumable past a lid open: the lid
     cancels it from the hold - reason reported, the reset banner, no
     alarm, the return to the job start - and a later press resumes
     nothing
 17. a jog cancel (0x85) stops a jog short of its target, Idle; a ^X
     mid-move asks the kernel for its ramp (cnc/stop in GFSINK_ATTR_LOG)
     and lands in Alarm with the position kept: MPos is the X that the
     shipped stream (GFSINK_DUMP) moved, an unreferenced lens is still
     held after $X, and the head does not return to the job start; $X
     recovers to Idle and the next jog ships steps
 18. a ^X during the web-service homing session keeps the lens hold: the
     session's command is ended, the stream owes no stop, the reset lands
     in Alarm, and after $X a Z jog is still refused (error 15) with MPos
     Z unmoved, while a program Z move hits the pinned lens's soft limit
     (ALARM:2)
 19. a window does not outlive its job: a job that leaves M4 modal (no
     M5, no M2) is disarmed laser_disarm_s after its last move, the
     parser's M4 goes with the window, and the next job's identical M4
     prompts; a sender change at Idle with M4 modal does the same, so the
     new sender's M4 prompts and its job is cut, not moved dark
 20. the re-arm of a held job waits for the engine: a press that lands
     before the engine has acknowledged the job is taken, the job stays
     held and unarmed meanwhile, and the acknowledgment arms it once and
     resumes it
 21. a resume under a standing pause-tier verdict with the window closed
     is refused and the job stays held, with no alarm; the same resume
     re-arms it once the verdict has cleared
 22. a manual $H closes an open window at once (the provider never enters
     the homing state), and the next job prompts
 23. a stalled job does not run on dark: a job whose sender stopped for
     longer than laser_disarm_s with M4 modal has lost its window and its
     M4; its next feed move with an S word ends it (the reason reported
     once, ALARM:3, no step of that move shipped), and started again its
     own M4 prompts; a feed move with no S word after the same stall is a
     dry run and moves with no alarm, and a cutting move planned behind a
     running dry move stops the job with none of its own steps shipped
 24. nothing a sender sends keeps a held M3 job's window open: with $63=7
     written and a spindle-stop override (0x9E) inside the hold, which
     turns the spindle back on there, a feed hold longer than
     laser_disarm_s closes the window and locks the latch, and the ~
     after it asks for the button with no FIRE tick shipped; a hold the
     cooling verdict's pause tier takes, with the same two, closes the
     window the same way, and when the verdict clears the job stays held,
     with no FIRE tick shipped, until a press
 25. no job parks in Tool Change: with $341=0 written, an M6 T1 in an
     armed M3 job is ignored, the job left longer than laser_disarm_s
     closes its window, and the ~ and the cutting move after it ship no
     FIRE tick
 26. a resume inside the grace is not delayed past it: with $673=3
     written, M8 on and the flood toggled off in the hold (so the resume
     restores it), a ~ inside the grace resumes the held job lit, with no
     disarm and no press
 27. a hold is no M5: a job whose window has fired nothing yet (a move at
     S0), held by the button and held by a pause-tier verdict, keeps its
     window through the hold (no unlit close, no disarm), and the
     button's resume and the cleared verdict's resume run it on with no
     press
 28. feed hold cannot be turned off in laser mode: M53 P0 answers
     error 20, and the job's next lines answer it too (until a $ line or
     an empty line), with no FIRE tick shipped; after it, the sender's !
     still holds an armed cut
 29. a resume inside a verdict's hold is refused: a ~, a button press and
     a ~ in a pause-tier hold, inside the grace, are each answered that
     the job stays held, and the head does not move; the window closes
     laser_disarm_s after the verdict, and when the verdict clears the
     job stays held, with no FIRE tick shipped, until a press
 30. a cut that starts under a pause-tier verdict is dark: the verdict
     turns while the armed job sits at Idle with M3 on, and the job's
     next cut is held with no FIRE tick shipped
 31. grblHAL's stop byte (0x19) mid-cut closes the window at the stop:
     its deceleration ships no FIRE tick (GFSINK_DUMP), the latch locks
     (GFSINK_LATCH_LOG), and the next M3 arms afresh; a ^X mid-cut has
     the latch locked before its alarm reaches the sender; and a stop
     while the button breathes ends the arm dark (the core's stop aborts
     the wait's pump): no alarm, the latch locked, the parser at M5, and
     the next M4 asks for its own press (test_a_stop_in_the_button_wait)
 32. with lid_policy = hold the lid closes the window of the job it
     parks, and the cycle start after it asks for the press
     (test_lid_policy_hold); a lid or loop that opens at Idle under an
     open window is switches_test.c's (grblHAL-glowforge)
 33. a web-service home started inside an open window has the latch
     locked before its runner starts
 34. the window's acknowledgment is its own, end to end: with a
     stand-in for the engine's report channel (it takes a report that
     opens a window in 0.7 s, longer than the controller's 500 ms between
     verdict reads, the acknowledgment off the file before its answer,
     and gives the acknowledgment back 1 s later), the window opens only
     once its own acknowledgment is on file; a controller that takes the
     one on file opens inside the 0.7 s on every run. The rule's unit
     cases are cooling_test.c's, but for the window recorded at its
     answer, which only this case proves; that every close reports its
     change is laser_arm_test.c's (grblHAL-glowforge)
 35. a pause wins over a resume in the same read: a held job with its
     window open, "~!" in one packet, stays held, with no FIRE tick
     shipped (on rule 36's resumed cut, in its session)
 36. an operator's pause inside a cooling hold is the operator's: a lit
     cut held by a pause-tier verdict, the sender's !, then the verdict
     clears, and the job stays held, with no FIRE tick shipped, until
     the operator's ~ (test_an_operator_pause_outlives_a_cooling_hold)
 37. the power scale holds inside the window: a job at a sync point
     (G4 P0) is at Idle with its window open, and a write there of $30,
     $31, $33, $35 or $36 (also as $030=, $30.0=, $30.0009=, $36.0005=
     or $36x=), or a $RST=$ or
     $RST=*, is refused (error 8, named) and changes nothing, while a
     read of $36 answers its value and ok; an M102
     behind the refused $36 write cuts at the first cut's FIRE fraction;
     $RST=& and $RST=# are taken inside a window; a bare $RST answers
     error 3 and the controller lives; with no window, before the job and
     after its M2, a $30 write and a $RST=$ are taken
     (test_the_power_settings_wait_for_the_window)

The disarm grace is shortened via a temp config (GFHOME_CONF), the
cooling verdict is published hermetically (GF_VERDICT_FILE), the same
overrides the emission harness uses, and the switches are driven through
the file-backed test source (GF_SWITCH_FILE: the EV_SW word as an integer).
Each session's work folder (the controller's state folder GF_STATE_DIR
with it) is on tmpfs when /dev/shm is one, as the state folder is on the
machine: the controller publishes its status file there on the protocol
thread, and on a disk that write can block the thread long enough to
split a block in the stream.

A case stops at once when its controller logs the armed clamp (the host
kept the producer off the CPU past its lead, so the stream faulted the run
on purpose and the case did not run). It runs once more from new
controllers, and a second starve fails the harness. The cases that send a
byte inside the grace of a hold (rules 24, 26 and 29) treat a hold not reached
within 6 s, or a window the grace closed before their byte, the same way:
a host too slow for the case, never a pass; so does rule 27, for its hold.
No other failure runs a case again.

Usage: laser_lifecycle_test.py [path-to-binary]
       (default ./build-native/grblHAL_glowforge)
"""
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

BIN = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "build-native/grblHAL_glowforge")


def free_port():
    """A TCP port nothing on this host holds: two harness runs on one host
    never meet on a fixed number."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


PORT = free_port()

ARMED = "laser armed"
DISARMED = "laser disarmed - latch locked"
BLOCKED = "laser fire blocked"
PROMPT = "press the button to start the laser job"
RESUME_PROMPT = "press the button to resume the laser job"
MODAL_OFF = "the next M3 or M4 asks for the button"
STAYS_HELD = "the job stays held"
UNLIT = "the laser fired nothing since its press"
STALLED = "the laser window closed while the job waited"
LID_CANCEL = "lid opened during arm - job canceled"
LOOP_CANCEL = "interlock open during arm - job canceled"

# EV_SW words for the file-backed switch source: bit 2 button, bit 3 doors
# (set = closed), bit 5 interlock loop (set = OPEN).
SW_CLOSED = 1 << 3
SW_PRESSED = SW_CLOSED | (1 << 2)
SW_LID_OPEN = 0
SW_LOOP_OPEN = SW_CLOSED | (1 << 5)


def fail(msg):
    # A check that fails in a session the host starved fails on the fault:
    # the starve is the case's verdict.
    if WATCH is not None:
        WATCH.check()
    print("FAIL: %s" % msg)
    sys.exit(1)


def check(cond, msg):
    """A check that holds under python -O too, where an assert is gone."""
    if not cond:
        fail(msg)


# The controller's line when the producer maps an event behind the ship
# cursor inside an armed window: it missed its lead, and the stream faults
# on purpose (ALARM:17, dark).
CLAMP_LINE = "late events while the laser is armed"


class HostStarved(Exception):
    """The host kept the producer off the CPU past its lead inside an armed
    window: the stream faulted the run on purpose, and the case did not
    run (run_case runs the case once more)."""


class StderrWatch:
    """Reads a controller's stderr while it runs, so the pipe never fills
    and blocks it. No session here asks for a producer stall, so the clamp
    line means the host starved the producer. check(), which every socket
    read, every failure and the session's close call, then raises
    HostStarved at once, with the worst lag from the run's summary line,
    rather than leave the case to fail at a later check that the fault
    broke."""

    def __init__(self, proc, name):
        self.name = name
        self.armed_check = True
        self.lines = []
        self.clamped = False
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self.read, args=(proc.stderr,), daemon=True)
        self.thread.start()

    def read(self, pipe):
        for raw in iter(pipe.readline, b""):
            line = raw.decode(errors="replace")
            with self.lock:
                self.lines.append(line)
                if CLAMP_LINE in line:
                    self.clamped = True

    def text(self):
        with self.lock:
            return "".join(self.lines)

    def check(self):
        if not (self.clamped and self.armed_check):
            return
        self.armed_check = False
        # The run's summary line, with the worst lag, follows the fault
        # once the stream has ramped down.
        end = time.monotonic() + 2.0
        while True:
            text = self.text()
            m = re.search(r"max behind ([\d.]+) ms", text[text.index(CLAMP_LINE):])
            if m or time.monotonic() >= end:
                break
            time.sleep(0.05)
        raise HostStarved("[%s] host starved the producer (max behind %s ms): the stream faulted "
                          "the armed run on purpose, and the case did not run"
                          % (self.name, m.group(1) if m else "?"))


WATCH = None    # the running controller's StderrWatch


def run_case(case):
    """Run one case. A case the host starved (HostStarved) runs once more,
    from new controllers; a second starve fails the harness. No other
    failure runs a case again."""
    try:
        return case()
    except HostStarved as e:
        print("RERUN: %s" % e)
    try:
        return case()
    except HostStarved as e:
        fail("%s; the rerun was starved too" % e)


def read_avail(sock, log, timeout, until=None):
    end = time.monotonic() + timeout
    buf = b""
    while time.monotonic() < end:
        if WATCH is not None:
            WATCH.check()
        sock.settimeout(max(0.05, end - time.monotonic()))
        try:
            data = sock.recv(4096)
        except socket.timeout:
            data = b""
        except OSError:
            return None
        if data:
            buf += data
            log.append(data.decode(errors="replace"))
            if until:
                text = buf.decode(errors="replace")
                for token in until:
                    if token in text or re.search(r"^%s\b" % re.escape(token), text, re.M):
                        return token
        elif until is None:
            return None
    return None


def send_line(sock, line, log, tolerate_error=False):
    sock.sendall((line + "\n").encode())
    r = read_avail(sock, log, 5.0, until=("ok", "error"))
    if r is None:
        fail("no ok/error for %r" % line)
    if r == "error" and not tolerate_error:
        fail("error response to %r" % line)
    return r


def wait_for(log, needle, timeout, sock=None):
    """Wait until needle appears in the accumulated log (draining the
    socket while waiting when one is given)."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if needle in "".join(log):
            return True
        if sock is not None:
            read_avail(sock, log, 0.2)
        else:
            time.sleep(0.1)
    return needle in "".join(log)     # what the last read brought in


def poll_reply(sock, log, timeout=0.5):
    """The first report after a '?' sent now, or "" when none comes in
    `timeout`. Whatever is already on its way is read first. A report
    cannot be matched to its '?' exactly: the core folds the '?' that
    arrive before its next protocol pass into one report, and a reset
    drops one in flight. So a report the controller made before this '?'
    but sent after the drain can stand in for its answer, and a wait for
    Idle takes two Idle answers in a row."""
    read_avail(sock, log, 0.02)
    n = len(log)
    sock.sendall(b"?")
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        read_avail(sock, log, 0.05)
        m = re.search(r"<[^>]*>", "".join(log[n:]))
        if m:
            return m.group(0)
    return ""


def state_word(report):
    """The state word of a report (e.g. 'Run', 'Hold:0', 'Door:1', 'Idle')."""
    m = re.match(r"<([A-Za-z]+(?::\d)?)", report)
    return m.group(1) if m else ""


def wait_idle(sock, log):
    """Idle in two answers in a row, 0.2 s apart: a block planned and not
    yet started answers Idle once, and is running by the second. Seeing
    the controller leave Idle first proves nothing more and can hang: a
    move shorter than a poll never answers anything but Idle."""
    seen = 0
    for _ in range(150):
        seen = seen + 1 if state_word(poll_reply(sock, log)) == "Idle" else 0
        if seen == 2:
            return
        time.sleep(0.2)
    fail("controller never returned to Idle")


def write_verdict(path, verdict, t0):
    """One verdict document from the session's live dict, written whole and
    renamed into place, as the engine writes it."""
    v = dict(verdict)
    now = time.monotonic()
    acked = v["armed_ack"] and now - t0 >= v["ack_after_s"] and now >= v.get("grant_at", 0.0)
    body = ('{"ts_mono":%.3f,"fire_ok":%s,"verdict":"%s","hold":%s,'
            '"resume_ok":%s,"armed":%s,"reason":"%s"}'
            % (time.clock_gettime(time.CLOCK_MONOTONIC),
               "true" if v["fire_ok"] else "false", v["name"],
               "true" if v["hold"] else "false",
               "true" if v["resume_ok"] else "false",
               "true" if acked else "false",
               "" if v["fire_ok"] else "harness: %s" % v["name"]))
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(body)
    os.replace(tmp, path)


def publish_verdicts(path, stop, verdict, lock):
    """Stand in for the cooling engine. `verdict` is the session's live
    dict: fire_ok, hold, resume_ok, name, armed_ack, ack_after_s, and
    grant_at (the report channel's stand-in, Engine, sets it). "armed"
    is the engine's acknowledgment that it has taken the controller's
    armed window and applied the run airflow; the controller refuses to
    fire on a verdict that lacks it, so an engine that never
    acknowledges (armed_ack False) must produce a refused arm and no
    emission. ack_after_s withholds the acknowledgment for that long
    first, which is the real engine's case: it answers on its next
    tick, and the controller has to see the refreshed verdict to get
    past the arm. With no report channel (no Engine) the controller takes
    a refused report as answered, so it reads this file as it stands."""
    t0 = verdict["t0"]
    while not stop.is_set():
        with lock:
            write_verdict(path, verdict, t0)
        stop.wait(0.5)


class Engine:
    """The cooling engine's report channel, for a case that needs it: an
    HTTP listener for the controller's POST /cool/state. A report that
    opens a window (armed=1 after armed=0) is taken in TAKE_S: the
    acknowledgment comes off the verdict file and then the report is
    answered, as forgectrl does, and the acknowledgment comes back grant_s
    later. A report that closes one
    takes nothing off: the case then shows that the controller does not
    take the last window's acknowledgment for the next."""

    # How long a report that opens a window takes to be taken, the
    # acknowledgment withdrawn and the report answered: longer than the
    # controller's 500 ms between verdict reads, so a read always lands
    # while the last window's acknowledgment is still on file, and must not
    # take it; longer too than the controller's 250 ms wait for the answer,
    # so that report counts as unanswered and the window waits for the next
    # one, answered at once.
    TAKE_S = 0.7

    def __init__(self, grant_s):
        import http.server
        self.grant_s = grant_s
        self.sess = None
        self.armed = False
        self.opens = 0
        engine = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                q = self.path.split("?", 1)[1] if "?" in self.path else ""
                armed = "armed=1" in q.split("&")
                s = engine.sess
                if s is not None and armed and not engine.armed:
                    time.sleep(Engine.TAKE_S)
                if s is not None:
                    with s.vlock:
                        if armed and not engine.armed:
                            engine.opens += 1
                            s.verdict["grant_at"] = time.monotonic() + engine.grant_s
                            write_verdict(s.verdict_path, s.verdict, s.verdict["t0"])
                        engine.armed = armed
                body = b'{"ok":true}'
                try:
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except OSError:
                    pass                # the controller stopped waiting: TAKE_S

            def log_message(self, *a):
                pass

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


def wait_for_new(log, needle, n_before, timeout, sock=None):
    """Wait until needle appears in the log more times than n_before: a
    fresh occurrence, never a stale match from an earlier job."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if "".join(log).count(needle) > n_before:
            return True
        if sock is not None:
            read_avail(sock, log, 0.2)
        else:
            time.sleep(0.1)
    return False


def tmpfs_dir():
    """/dev/shm when it is a tmpfs this process can write, else None (the
    default temp folder): where a session's work folder goes. The mount in
    force at /dev/shm is the last one /proc/mounts lists there."""
    try:
        with open("/proc/mounts") as f:
            types = [line.split()[2] for line in f if line.split()[1:2] == ["/dev/shm"]]
    except OSError:
        types = []
    on_tmpfs = types[-1:] == ["tmpfs"]
    return "/dev/shm" if on_tmpfs and os.access("/dev/shm", os.W_OK | os.X_OK) else None


class Session:
    """One controller process with the lifecycle overrides applied."""

    def __init__(self, name, fire_ok=True, disarm_s=2, switches=None, conf_extra="",
                 armed_ack=True, ack_after_s=0.0, dump=False, attr_log=False, latch_log=False,
                 engine=None):
        self.name = name
        self.workdir = tempfile.mkdtemp(prefix="laser-lifecycle-", dir=tmpfs_dir())
        # The stream the controller ships, when the case reads it.
        self.dump = os.path.join(self.workdir, "stream") if dump else None
        # The sysfs writes the hardware would get, when the case reads them.
        self.attr_log = os.path.join(self.workdir, "attr.log") if attr_log else None
        # Every latch write the controller makes, when the case reads them.
        self.latch_log = os.path.join(self.workdir, "latch.log") if latch_log else None
        conf = os.path.join(self.workdir, "forgefirm.conf")
        with open(conf, "w") as f:
            # The fan grace at 0 keeps the arm's acknowledgment budget at its
            # 5 s floor, so the refusal cases stay short; a case that wants
            # the real budget sets cool_fan_grace_s in conf_extra.
            f.write("laser_disarm_s = %d\ncool_fan_grace_s = 0\n%s" % (disarm_s, conf_extra))
        verdict = os.path.join(self.workdir, "cooling.state")
        env = dict(os.environ, GF_VERDICT_FILE=verdict, GFHOME_CONF=conf,
                   GF_STATE_DIR=self.workdir, FFLOG_STDERR="1")
        env.pop("GFSINK", None)
        env.pop("GF_SWITCH_FILE", None)
        env.pop("GFSINK_DUMP", None)
        env.pop("GFSINK_ATTR_LOG", None)
        env.pop("GFSINK_LATCH_LOG", None)
        env["FORGECTRL_PORT"] = str(free_port())     # no report listener unless an Engine: a closed port
        if self.dump:
            env["GFSINK_DUMP"] = self.dump
        if self.attr_log:
            env["GFSINK_ATTR_LOG"] = self.attr_log
        if self.latch_log:
            env["GFSINK_LATCH_LOG"] = self.latch_log
        if engine is not None:
            env["FORGECTRL_PORT"] = str(engine.port)
        self.switch_file = None
        if switches is not None:
            self.switch_file = os.path.join(self.workdir, "switches")
            self.set_switches(switches)
            env["GF_SWITCH_FILE"] = self.switch_file
        self.stop = threading.Event()
        self.verdict = {"fire_ok": fire_ok, "hold": False, "resume_ok": True, "name": "OK",
                        "armed_ack": armed_ack, "ack_after_s": ack_after_s, "grant_at": 0.0,
                        "t0": time.monotonic()}
        self.verdict_path = verdict
        self.vlock = threading.Lock()
        if engine is not None:
            engine.sess = self
        self.pub = threading.Thread(target=publish_verdicts,
                                    args=(verdict, self.stop, self.verdict, self.vlock),
                                    daemon=True)
        self.pub.start()
        global WATCH
        self.proc = subprocess.Popen([BIN, "-p", str(PORT)],
                                     cwd=self.workdir, env=env,
                                     stdout=subprocess.DEVNULL,
                                     stderr=subprocess.PIPE)
        self.watch = WATCH = StderrWatch(self.proc, name)
        self.log = []
        self.sock = self.connect()

    def connect(self):
        for _ in range(50):
            try:
                s = socket.create_connection(("127.0.0.1", PORT), timeout=1)
                read_avail(s, self.log, 0.5)    # banner
                return s
            except OSError:
                time.sleep(0.1)
        if self.proc.poll() is not None:
            self.watch.thread.join(1)
        fail("[%s] cannot connect to the controller (exit=%s)\n%s"
             % (self.name, self.proc.poll(), self.watch.text()))

    def set_switches(self, word):
        tmp = self.switch_file + ".tmp"
        with open(tmp, "w") as f:
            f.write("%d\n" % word)
        os.replace(tmp, self.switch_file)

    def set_verdict(self, name="OK", fire_ok=True, hold=False, resume_ok=True):
        """The engine's next verdicts: a pause tier (OVERTEMP: fire
        blocked, hold, no resume), a fail tier (AIRFLOW: the same under a
        name the client ends the job on), or clean."""
        self.verdict.update({"name": name, "fire_ok": fire_ok, "hold": hold,
                             "resume_ok": resume_ok})

    def count(self, needle):
        return "".join(self.log).count(needle)

    def send_raw(self, line):
        """Send a line without waiting for ok/error (the arm wait blocks
        the gcode stream, so the ok only comes once the button is pressed)."""
        self.sock.sendall((line + "\n").encode())

    def press_button(self, hold_s=0.15):
        """A momentary press: word with the button bit, then without."""
        base = SW_CLOSED if self.switch_word_closed() else SW_LID_OPEN
        self.set_switches(base | (1 << 2))
        time.sleep(hold_s)
        self.set_switches(base)

    def switch_word_closed(self):
        try:
            with open(self.switch_file) as f:
                return int(f.read().strip() or "0", 0) & SW_CLOSED
        except (OSError, ValueError):
            return True

    def state(self):
        """The state word of the answer to a fresh '?' (e.g. 'Run',
        'Hold:0', 'Door:1', 'Idle')."""
        return state_word(poll_reply(self.sock, self.log))

    def wait_state(self, prefix, timeout):
        """The state word once it starts with prefix, or None. Idle counts
        in two answers in a row (wait_idle): a block planned and not yet
        started answers Idle once, and so does a run the planner ran dry
        in the middle of a move, until the protocol starts it again."""
        end = time.monotonic() + timeout
        need = 2 if prefix == "Idle" else 1
        seen = 0
        while time.monotonic() < end:
            st = self.state()
            seen = seen + 1 if st.startswith(prefix) else 0
            if seen == need:
                return st
            time.sleep(0.1)
        return None

    def mpos_x(self):
        m = re.search(r"MPos:(-?[\d.]+)", poll_reply(self.sock, self.log))
        return float(m.group(1)) if m else None

    def mpos_z(self):
        m = re.search(r"MPos:-?[\d.]+,-?[\d.]+,(-?[\d.]+)", poll_reply(self.sock, self.log))
        return float(m.group(1)) if m else None

    def setting(self, n):
        """A $-setting's value, from a $$ dump."""
        mark = len(self.log)
        send_line(self.sock, "$$", self.log)
        m = re.search(r"\$%d=(-?[\d.]+)" % n, "".join(self.log[mark:]))
        return float(m.group(1)) if m else None

    def attr_count(self, write):
        """How many times the hardware would have been given `write`
        ("<attr> <value>") so far."""
        try:
            with open(self.attr_log) as f:
                return sum(1 for line in f if line.strip() == write)
        except OSError:
            return 0

    def shipped_x_steps(self):
        """The X steps the shipped stream moved, net: a tick byte (bit 7
        clear) with the X step bit (0x01), the X direction bit (0x02) set
        for -X."""
        try:
            with open(self.dump, "rb") as f:
                data = f.read()
        except OSError:
            return 0
        return sum((-1 if b & 0x02 else 1) for b in data if not b & 0x80 and b & 0x01)

    def dump_size(self):
        try:
            return os.path.getsize(self.dump)
        except OSError:
            return 0

    def fire_ticks(self, since=0):
        """The FIRE ticks the shipped stream carried from byte `since` on: a
        tick byte (bit 7 clear) with the FIRE bit (0x10) set."""
        try:
            with open(self.dump, "rb") as f:
                f.seek(since)
                data = f.read()
        except OSError:
            return 0
        return sum(1 for b in data if not b & 0x80 and b & 0x10)

    def latch_last(self):
        """The controller's last latch write ("lock", "unlock", ...), or ""."""
        try:
            with open(self.latch_log) as f:
                lines = f.read().split()
        except OSError:
            return ""
        return lines[-1] if lines else ""

    def armed_count(self):
        return "".join(self.log).count(ARMED)

    def disarmed_count(self):
        return "".join(self.log).count(DISARMED)

    def close(self):
        global WATCH
        try:
            self.sock.close()
        except OSError:
            pass
        self.proc.send_signal(signal.SIGINT)
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.watch.thread.join(2)
        if WATCH is self.watch:
            WATCH = None
        self.stop.set()
        self.pub.join(2)
        self.watch.check()      # a starve after the case's last read
        shutil.rmtree(self.workdir, ignore_errors=True)


def read_state(sess, key=None, timeout=8.0):
    """The published grbl.state as text, polled until `key` appears (the
    publisher runs on the protocol thread's pace; a '?' keeps it ticking)."""
    path = os.path.join(sess.workdir, "grbl.state")
    deadline = time.monotonic() + timeout
    text = ""
    while time.monotonic() < deadline:
        sess.sock.sendall(b"?")
        read_avail(sess.sock, sess.log, 0.2)
        try:
            with open(path) as f:
                text = f.read()
        except OSError:
            text = ""
        if text.endswith("\n") and (key is None or key in text):
            return text
        time.sleep(0.2)
    return text


def test_status_files():
    print("state files: settings and state published, following the edges")
    s = Session("state-files", disarm_s=30)
    try:
        st = read_state(s, '"connected":true')
        check('"state":"Idle"' in st, "state file lacks Idle: %r" % st)
        check('"connected":true' in st, "sender not reported connected: %r" % st)
        check('"armed":false' in st, "armed before any job: %r" % st)
        check('"model":"density"' in st and '"floor_pct":10' in st,
              "model/floor missing (the floor must be derived from boot): %r" % st)
        check('"curve":"bench-default"' in st,
              "the curve in force is not published: %r" % st)
        check('"modals":"[GC:' in st, "modal report missing: %r" % st)
        ts0 = float(st.split('"ts_mono":')[1].split(',')[0])

        cfg = open(os.path.join(s.workdir, "grbl.settings")).read()
        check("$35=" in cfg and "$30=" in cfg, "settings file lacks $ lines")

        # The derived floor is in force from boot, before any arm.
        check("$35=10" in cfg, "the derived floor is not in $$ from boot: %r" % [
              l for l in cfg.splitlines() if l.startswith("$35")])
        # The armed window reaches the file.
        send_line(s.sock, "G91", s.log)
        send_line(s.sock, "M3 S100", s.log)
        st = read_state(s, '"armed":true')
        check('"armed":true' in st, "armed window not published: %r" % st)
        send_line(s.sock, "M5", s.log)
        send_line(s.sock, "M2", s.log)

        # A reconnect bumps the generation and stays connected.
        gen0 = int(st.split('"generation":')[1].split(',')[0])
        s.sock.close()
        s.sock = s.connect()
        st = read_state(s, '"connected":true')
        gen1 = int(st.split('"generation":')[1].split(',')[0])
        check(gen1 > gen0, "generation did not advance on reconnect (%d -> %d)" % (gen0, gen1))
        ts1 = float(st.split('"ts_mono":')[1].split(',')[0])
        check(ts1 > ts0, "ts_mono did not advance")
        print("PASS [state-files]: published, armed/switch/revert followed, "
              "generation %d -> %d" % (gen0, gen1))
    finally:
        s.close()


def test_laser_keys_reload():
    """M102 reloads the corner gamma, the curve, and the floor inside an
    armed job, synchronized, and the state file follows them."""
    print("laser keys reload: M102 takes rewritten laser keys mid-job")
    s = Session("keys-reload", disarm_s=30, conf_extra="laser_corner_gamma = 1.5\n")
    try:
        st = read_state(s, '"gamma":1.50')
        check('"gamma":1.50' in st, "the gamma from the conf is not in force at boot: %r" % st)
        send_line(s.sock, "G91", s.log)
        send_line(s.sock, "M4 S100", s.log)
        st = read_state(s, '"armed":true')
        check('"armed":true' in st, "armed window not published: %r" % st)
        send_line(s.sock, "G1 X2 F600", s.log)
        conf = os.path.join(s.workdir, "forgefirm.conf")
        with open(conf, "w") as f:
            f.write("laser_disarm_s = 30\nlaser_corner_gamma = 1.25\nlaser_dose_curve = off\n"
                    "laser_floor_density = 0\n")
        send_line(s.sock, "M102", s.log)
        check(wait_for(s.log, "laser keys reloaded: corner gamma 1.25, curve off, floor 0 %", 5, s.sock),
              "M102 did not report the reload: %r" % s.log[-6:])
        st = read_state(s, '"gamma":1.25')
        check('"gamma":1.25' in st and '"curve":"off"' in st and '"floor_pct":0' in st,
              "the reloaded keys did not reach the state file: %r" % st)
        check('"armed":true' in st, "the reload closed the armed window: %r" % st)
        send_line(s.sock, "G1 X2 F600", s.log)
        send_line(s.sock, "M5", s.log)
        send_line(s.sock, "M2", s.log)
        print("PASS [keys-reload]: gamma 1.50 -> 1.25, the curve off, the floor 0, inside the armed job")
    finally:
        s.close()


def test_sender_change_holds_and_rearms():
    """Rule 3 on a machine with a button: a sender change mid-move, spindle
    on, holds the job where the cut stopped; the held job's resume from
    the new sender prompts for the press (collected from the poll, never
    inside the core's held state), and the press re-arms and resumes."""
    s = Session("sender-change-rearm", disarm_s=60, switches=SW_CLOSED)
    try:
        s.send_raw("M4 S100")
        if not wait_for(s.log, PROMPT, 5, s.sock):
            fail("[sender-change-rearm] no arm prompt")
        s.press_button()
        if not wait_for(s.log, ARMED, 5, s.sock):
            fail("[sender-change-rearm] the press did not arm")
        send_line(s.sock, "G1 X5 F60", s.log)             # 5 s of motion
        time.sleep(1.0)
        s.sock.close()                                     # mid-move, spindle on
        time.sleep(0.5)
        s.sock = s.connect()
        if s.wait_state("Hold", 5) is None:
            fail("[sender-change-rearm] the job was not held on the sender change")
        x_held = s.mpos_x()
        if x_held is None or not 0.5 < x_held < 4.5:
            fail("[sender-change-rearm] held outside the move (MPos X %s)" % x_held)
        before = s.armed_count()
        s.sock.sendall(b"~")
        if not wait_for(s.log, RESUME_PROMPT, 5, s.sock):
            fail("[sender-change-rearm] the resume did not prompt for the button")
        if s.wait_state("Hold", 2) is None:
            fail("[sender-change-rearm] the job left Hold before the press")
        s.press_button()
        end = time.monotonic() + 10
        while time.monotonic() < end and s.armed_count() != before + 1:
            read_avail(s.sock, s.log, 0.2)
        if s.armed_count() != before + 1:
            fail("[sender-change-rearm] the press did not re-arm the held job")
        wait_idle(s.sock, s.log)
        x_end = s.mpos_x()
        if x_end is None or abs(x_end - 5.0) > 0.01:
            fail("[sender-change-rearm] the resumed job did not finish the move "
                 "(MPos X %s)" % x_end)
        send_line(s.sock, "M5", s.log)
        print("PASS [sender-change-rearm]: held at X=%.3f, the held job prompted on ~, the "
              "press re-armed it, and it finished at X=%.3f" % (x_held, x_end))
    finally:
        s.close()


def test_resume_after_grace():
    """Rule 4, the other half: a job whose window closed while it sat in
    Hold can still be resumed. The sender's ~ prompts for the button, the
    press re-arms, and the cut finishes lit (the controller must not sit
    in the arm wait inside the held state, where a press is never read)."""
    s = Session("resume-after-grace", disarm_s=2, switches=SW_CLOSED)
    try:
        s.send_raw("M4 S100")
        if not wait_for(s.log, PROMPT, 5, s.sock):
            fail("[resume-after-grace] no arm prompt")
        s.press_button()
        if not wait_for(s.log, ARMED, 5, s.sock):
            fail("[resume-after-grace] the press did not arm")
        send_line(s.sock, "G1 X5 F60", s.log)             # 5 s of motion
        time.sleep(1.0)
        s.sock.sendall(b"!")                                # feed hold
        if not wait_for(s.log, DISARMED, 10, s.sock):
            fail("[resume-after-grace] the window did not close in the hold")
        before = s.armed_count()
        s.sock.sendall(b"~")
        if not wait_for(s.log, RESUME_PROMPT, 5, s.sock):
            fail("[resume-after-grace] the resume did not prompt for the button")
        if s.wait_state("Hold", 2) is None:
            fail("[resume-after-grace] the job left Hold before the press")
        s.press_button()
        end = time.monotonic() + 10
        while time.monotonic() < end and s.armed_count() != before + 1:
            read_avail(s.sock, s.log, 0.2)
        if s.armed_count() != before + 1:
            fail("[resume-after-grace] the press did not re-arm the held job")
        wait_idle(s.sock, s.log)
        x_end = s.mpos_x()
        if x_end is None or abs(x_end - 5.0) > 0.01:
            fail("[resume-after-grace] the resumed job did not finish the move "
                 "(MPos X %s)" % x_end)
        send_line(s.sock, "M5", s.log)
        print("PASS [resume-after-grace]: ~ prompted, the press re-armed the held job, "
              "and it finished at X=%.3f" % x_end)
    finally:
        s.close()


def test_rx_overrun_aborts():
    """A sender that writes past the RX ring (Bf: is the contract) loses
    lines, and a job with lines missing is not the job the sender wrote:
    the controller reports the overrun, stops the way a ^X stops it
    (alarm, window closed) and never runs on with a hole in it. A clean
    job after the reset arms again."""
    s = Session("rx-overrun", disarm_s=60)
    try:
        send_line(s.sock, "M4 S100", s.log)
        send_line(s.sock, "G1 X1 F600", s.log)
        if not wait_for(s.log, ARMED, 5, s.sock):
            fail("[rx-overrun] first laser-on did not arm")
        job = "".join("G1 X%d F60\n" % (2 + (i % 2)) for i in range(120))   # ~1.3 KB at once
        s.sock.sendall(job.encode())
        if not wait_for(s.log, "RX overrun", 10, s.sock):
            fail("[rx-overrun] the overrun was not reported to the sender")
        if not s.wait_state("Alarm", 5):
            fail("[rx-overrun] the overrun did not stop the job (state %s)" % s.state())
        if s.disarmed_count() < 1:
            read_avail(s.sock, s.log, 1.0)
        if s.disarmed_count() < 1:
            fail("[rx-overrun] the overrun did not close the armed window")
        send_line(s.sock, "$X", s.log)
        before = s.armed_count()
        send_line(s.sock, "M4 S100", s.log)
        send_line(s.sock, "G1 X0 F600", s.log)
        end = time.monotonic() + 5
        while time.monotonic() < end and s.armed_count() != before + 1:
            read_avail(s.sock, s.log, 0.2)
        if s.armed_count() != before + 1:
            fail("[rx-overrun] a clean job after the overrun did not arm")
        wait_idle(s.sock, s.log)
        print("PASS [rx-overrun]: the overrun was reported, the job stopped in alarm with "
              "the window closed, and the next clean job armed")
    finally:
        s.close()


def test_sigterm_mid_job():
    """Rule 5: a termination signal during an armed job is a STOP, not a
    "finish the job first". The supervisor's expected-stop path (mode
    switch, diagnostics, the emergency lever) delivers SIGTERM; the
    controller must bring motion to a controlled stop, close the armed
    window (latch relocked) and exit promptly - long before the job
    would have ended and inside the supervisor's SIGKILL grace."""
    s = Session("sigterm-mid-job", disarm_s=60)
    try:
        send_line(s.sock, "M4 S100", s.log)
        send_line(s.sock, "G1 X300 F60", s.log)          # a 5-minute move
        if not wait_for(s.log, ARMED, 5, s.sock):
            fail("[sigterm-mid-job] the job did not arm")
        # Let the run get under way.
        deadline = time.monotonic() + 5
        running = False
        while time.monotonic() < deadline and not running:
            s.sock.sendall(b"?")
            read_avail(s.sock, s.log, 0.3)
            running = "<Run" in "".join(s.log[-5:])
        if not running:
            fail("[sigterm-mid-job] the job never reported Run")
        t0 = time.monotonic()
        s.proc.send_signal(signal.SIGTERM)
        # Keep draining the sender socket so the disarm report is captured.
        exited = False
        while time.monotonic() - t0 < 10:
            read_avail(s.sock, s.log, 0.2)
            if s.proc.poll() is not None:
                exited = True
                break
        dt = time.monotonic() - t0
        if not exited:
            fail("[sigterm-mid-job] the controller did not exit within 10 s of "
                 "SIGTERM during a job (it must stop, not finish the job)")
        if dt > 3.0:
            fail("[sigterm-mid-job] exit took %.1f s after SIGTERM (want < 3 s)" % dt)
        if s.disarmed_count() < 1:
            fail("[sigterm-mid-job] no disarm (latch relock) reported before exit")
        if s.proc.returncode != 0:
            fail("[sigterm-mid-job] exit status %s (want a clean 0)" % s.proc.returncode)
        print("PASS [sigterm-mid-job]: SIGTERM during a job stopped it, relocked "
              "the latch and exited in %.2f s" % dt)
    finally:
        s.close()


def test_button_wait_arms():
    """Rule 6a: with a switch source the arm blocks on the button; a press
    with the lid closed arms; the window is not opened before it."""
    s = Session("button-wait", disarm_s=60, switches=SW_CLOSED)
    try:
        s.send_raw("M4 S100")
        s.send_raw("G1 X1 F600")
        if not wait_for(s.log, PROMPT, 5, s.sock):
            fail("[button-wait] no button prompt with a switch source present")
        read_avail(s.sock, s.log, 1.0)
        if ARMED in "".join(s.log):
            fail("[button-wait] armed before the button was pressed")
        s.set_switches(SW_PRESSED)
        if not wait_for(s.log, ARMED, 5, s.sock):
            fail("[button-wait] the button press did not arm")
        s.set_switches(SW_CLOSED)
        wait_idle(s.sock, s.log)
        print("PASS [button-wait]: the arm blocked on the button and the press armed")
    finally:
        s.close()


def test_lid_open_in_wait():
    """Rule 6b: the lid opening during the button wait cancels the job:
    the lid-open cancel is reported, no alarm is raised, the window never
    opens. A press with the lid still open must not arm either."""
    s = Session("lid-in-wait", disarm_s=60, switches=SW_CLOSED)
    try:
        s.send_raw("M4 S100")
        s.send_raw("G1 X1 F600")
        if not wait_for(s.log, PROMPT, 5, s.sock):
            fail("[lid-in-wait] no button prompt")
        s.set_switches(SW_LID_OPEN)
        if not wait_for(s.log, LID_CANCEL, 5, s.sock):
            fail("[lid-in-wait] lid open during the wait was not reported as a cancel")
        if not wait_for(s.log, "for help]", 5, s.sock):
            fail("[lid-in-wait] no reset banner after the lid-open cancel (a clean cancel, not an alarm)")
        if "ALARM" in "".join(s.log):
            fail("[lid-in-wait] an alarm was raised on the lid-open cancel")
        # Press with the lid still open: nothing may arm.
        s.set_switches(1 << 2)
        read_avail(s.sock, s.log, 1.0)
        if ARMED in "".join(s.log):
            fail("[lid-in-wait] armed after a lid-open cancel")
        # Interlock variant on a fresh session, so the alarm state does not
        # mask the check.
        s.close()
        s = Session("loop-in-wait", disarm_s=60, switches=SW_CLOSED)
        s.send_raw("M4 S100")
        s.send_raw("G1 X1 F600")
        if not wait_for(s.log, PROMPT, 5, s.sock):
            fail("[loop-in-wait] no button prompt")
        s.set_switches(SW_LOOP_OPEN)
        if not wait_for(s.log, LOOP_CANCEL, 5, s.sock):
            fail("[loop-in-wait] interlock open during the wait was not reported as a cancel")
        if ARMED in "".join(s.log):
            fail("[loop-in-wait] armed despite the open interlock loop")
        print("PASS [lid-in-wait]: lid or interlock open during the arm wait "
              "canceled the job and never armed")
    finally:
        s.close()


def start_armed_move(s, tag, gcode="G1 X30 F60"):
    """Arm through the button and get a long move under way; returns once
    the controller reports Run. The prompt and the armed message are
    waited for as fresh occurrences: a press that lands before the
    wait has begun is not consent (rule 15), so the press must follow
    THIS job's prompt, not an earlier job's."""
    prompts, armed = s.count(PROMPT), s.count(ARMED)
    s.send_raw("M4 S100")
    s.send_raw(gcode)
    if not wait_for_new(s.log, PROMPT, prompts, 5, s.sock):
        fail("[%s] no button prompt" % tag)
    s.press_button()
    if not wait_for_new(s.log, ARMED, armed, 5, s.sock):
        fail("[%s] the button press did not arm" % tag)
    if not s.wait_state("Run", 5):
        fail("[%s] the job never reported Run" % tag)


def test_button_pause_resume():
    """Rule 7: outside the arm wait the button is the pause/resume toggle -
    a press while running is a feed hold, a press while held is a cycle
    start; the arming press itself is not a pause press. A travel job takes
    the same toggle, and its resumed move lands on its target."""
    s = Session("button-toggle", disarm_s=60, switches=SW_CLOSED)
    try:
        start_armed_move(s, "button-toggle")
        time.sleep(0.5)
        if s.state().startswith("Hold"):
            fail("[button-toggle] the arming press was taken as a pause press")
        s.press_button()
        if not s.wait_state("Hold", 3):
            fail("[button-toggle] a press while running did not feed-hold (state %s)" % s.state())
        if not wait_for(s.log, "button pressed - job paused", 2, s.sock):
            fail("[button-toggle] no pause message")
        s.press_button()
        if not s.wait_state("Run", 3):
            fail("[button-toggle] a press while held did not resume (state %s)" % s.state())
        if not wait_for(s.log, "button pressed - job resumed", 2, s.sock):
            fail("[button-toggle] no resume message")
        s.sock.sendall(b"\x18")
        print("PASS [button-toggle]: press paused (Hold), press resumed (Run); the arming press did not")
    finally:
        s.close()

    # The same toggle on a travel job: no laser, so no arm wait, and the
    # move resumed from the hold lands where it was programmed to.
    s = Session("button-toggle-travel", disarm_s=60, switches=SW_CLOSED)
    try:
        x0 = s.mpos_x()
        if x0 is None:
            fail("[button-toggle-travel] no position in the status report")
        s.send_raw("M5")
        s.send_raw("G91")
        s.send_raw("G1 X40 F300")                       # 8 s
        if not s.wait_state("Run", 5):
            fail("[button-toggle-travel] the travel job never reported Run")
        if s.count(PROMPT):
            fail("[button-toggle-travel] a job with no laser asked for the arm press")
        time.sleep(1.0)
        s.press_button()
        if not s.wait_state("Hold", 3):
            fail("[button-toggle-travel] a press while running did not feed-hold (state %s)" % s.state())
        held = s.mpos_x()
        if held is None or not x0 < held < x0 + 40.0:
            fail("[button-toggle-travel] held at X %s, not part-way from %s" % (held, x0))
        time.sleep(0.5)
        s.press_button()
        if not s.wait_state("Run", 3):
            fail("[button-toggle-travel] a press while held did not resume (state %s)" % s.state())
        if not s.wait_state("Idle", 15):
            fail("[button-toggle-travel] the resumed move did not complete (state %s)" % s.state())
        x1 = s.mpos_x()
        if x1 is None or abs(x1 - x0 - 40.0) > 0.05:
            fail("[button-toggle-travel] the resumed move ended at X %s, not %.3f" % (x1, x0 + 40.0))
        print("PASS [button-toggle-travel]: a travel job held at %.3f mm and resumed to its target, "
              "%.3f mm" % (held - x0, x1 - x0))
    finally:
        s.close()


def test_lid_cancels_and_returns():
    """Rule 8 (lid_policy = cancel, the default): the lid opening mid-job
    parks the job and cancels it - reason reported, armed window closed,
    a soft reset (no alarm: position kept), then the head returns on its
    own to the job start; the sender sees the reset banner. The interlock
    loop is the same event with its own reason."""
    s = Session("lid-cancel", disarm_s=60, switches=SW_CLOSED)
    try:
        start_armed_move(s, "lid-cancel", gcode="G1 X20 F600")
        time.sleep(0.5)
        x_mid = s.mpos_x()
        s.set_switches(SW_LID_OPEN)
        if not wait_for(s.log, "lid opened - job canceled", 5, s.sock):
            fail("[lid-cancel] the lid open did not cancel the job")
        if not wait_for(s.log, DISARMED, 5, s.sock):
            fail("[lid-cancel] the cancel did not close the armed window")
        if not wait_for(s.log, "for help]", 5, s.sock):
            fail("[lid-cancel] no reset banner after the cancel")
        if not wait_for(s.log, "returned to the job start", 15, s.sock):
            fail("[lid-cancel] the head did not report returning to the job start")
        st = s.wait_state("Idle", 5)
        if not st:
            fail("[lid-cancel] not Idle after the return (state %s)" % s.state())
        if "ALARM" in "".join(s.log):
            fail("[lid-cancel] an alarm was raised on the cancel (position should be kept)")
        x_end = s.mpos_x()
        if x_end is None or abs(x_end) > 0.05:
            fail("[lid-cancel] head not back at the job start: MPos X=%s (was %s mid-job)" % (x_end, x_mid))
        print("PASS [lid-cancel]: lid open mid-job -> canceled, disarmed, reset banner, "
              "returned to X=%.3f (mid-job X=%.3f), Idle, no alarm" % (x_end, x_mid))
        s.close()
        # Interlock variant.
        s = Session("loop-cancel", disarm_s=60, switches=SW_CLOSED)
        start_armed_move(s, "loop-cancel", gcode="G1 X20 F600")
        time.sleep(0.5)
        s.set_switches(SW_LOOP_OPEN)
        if not wait_for(s.log, "interlock open - job canceled", 5, s.sock):
            fail("[loop-cancel] the interlock open did not cancel the job")
        if not wait_for(s.log, "returned to the job start", 15, s.sock):
            fail("[loop-cancel] no return to the job start after the interlock cancel")
        print("PASS [loop-cancel]: interlock open mid-job -> canceled and returned")
    finally:
        s.close()


def test_pause_then_lid_cancel_returns_to_the_job_start():
    """Rule 9: the button pause + resume does not move the job start. The
    lid cancel after a resume returns the head to where the job began;
    the pause point is not a job start. Then the other side: a job left
    in a hold and soft-reset is over, and the next job from that spot
    returns to that spot, not to the earlier job's start."""
    s = Session("pause-lid-cancel", disarm_s=60, switches=SW_CLOSED)
    try:
        start_armed_move(s, "pause-lid-cancel", gcode="G1 X30 F600")
        time.sleep(0.6)
        s.press_button()
        if not s.wait_state("Hold", 3):
            fail("[pause-lid-cancel] the press did not feed-hold (state %s)" % s.state())
        time.sleep(0.5)
        x_hold = s.mpos_x()
        if x_hold is None or x_hold < 1.0:
            fail("[pause-lid-cancel] the hold landed too close to the start to tell (X=%s)" % x_hold)
        s.press_button()
        if not s.wait_state("Run", 3):
            fail("[pause-lid-cancel] the second press did not resume (state %s)" % s.state())
        time.sleep(0.4)
        s.set_switches(SW_LID_OPEN)
        if not wait_for(s.log, "lid opened - job canceled", 5, s.sock):
            fail("[pause-lid-cancel] the lid open did not cancel the job")
        if not wait_for(s.log, "returned to the job start", 15, s.sock):
            fail("[pause-lid-cancel] the head did not report returning to the job start")
        if not s.wait_state("Idle", 5):
            fail("[pause-lid-cancel] not Idle after the return (state %s)" % s.state())
        x_end = s.mpos_x()
        if x_end is None or abs(x_end) > 0.05:
            fail("[pause-lid-cancel] the head returned to X=%s, not to the job start X=0 "
                 "(paused at X=%.3f: the resume was taken as a new job start)" % (x_end, x_hold))
        print("PASS [pause-lid-cancel]: paused at X=%.3f, resumed, lid cancel returned to X=%.3f"
              % (x_hold, x_end))
        s.close()

        # A job abandoned in a hold and reset is over: the next job starts
        # where it starts.
        s = Session("hold-reset-restart", disarm_s=60, switches=SW_CLOSED)
        start_armed_move(s, "hold-reset-restart", gcode="G1 X30 F600")
        time.sleep(0.6)
        s.press_button()
        if not s.wait_state("Hold", 3):
            fail("[hold-reset-restart] the press did not feed-hold (state %s)" % s.state())
        time.sleep(0.5)
        s.sock.sendall(b"\x18")
        if not wait_for(s.log, "for help]", 5, s.sock):
            fail("[hold-reset-restart] no reset banner")
        if not s.wait_state("Idle", 5):
            fail("[hold-reset-restart] not Idle after the reset (state %s)" % s.state())
        x_new_start = s.mpos_x()
        if x_new_start is None or x_new_start < 1.0:
            fail("[hold-reset-restart] the reset did not keep the position (X=%s)" % x_new_start)
        read_avail(s.sock, s.log, 0.3)
        start_armed_move(s, "hold-reset-restart", gcode="G1 X60 F600")     # absolute: past the old start
        time.sleep(0.5)
        s.set_switches(SW_LID_OPEN)
        if not wait_for(s.log, "returned to the job start", 15, s.sock):
            fail("[hold-reset-restart] no return to the job start after the lid cancel")
        if not s.wait_state("Idle", 5):
            fail("[hold-reset-restart] not Idle after the return (state %s)" % s.state())
        x_end = s.mpos_x()
        if x_end is None or abs(x_end - x_new_start) > 0.05:
            fail("[hold-reset-restart] the head returned to X=%s, not to this job's start X=%.3f "
                 "(the earlier job's start survived the reset)" % (x_end, x_new_start))
        print("PASS [hold-reset-restart]: a job reset from a hold ended there; the next job "
              "returned to its own start X=%.3f" % x_end)
    finally:
        s.close()


def test_cancel_and_abort():
    """Rule 17: a jog cancel (0x85) stops a jog short of its target and
    leaves the controller Idle. A ^X mid-move is a controlled abort: the
    kernel is told to stop with its ramp, Alarm, the position kept, and
    no return to the job start (that move is the lid policy's alone). The
    position kept is the X that the shipped stream moved, and the lens,
    which has no reference here, is still held where it stands. $X
    recovers to Idle, the head does not move on its own, and the next jog
    ships steps."""
    s = Session("cancel-abort", disarm_s=60, dump=True, attr_log=True)
    try:
        spm = s.setting(100)
        if not spm:
            fail("[cancel-abort] no $100 in the settings dump")
        x0 = s.mpos_x()
        if x0 is None:
            fail("[cancel-abort] no position in the status report")
        s.send_raw("$J=G91X40F2400")
        if not s.wait_state("Jog", 3):
            fail("[cancel-abort] the jog never reported Jog (state %s)" % s.state())
        time.sleep(0.3)
        s.sock.sendall(b"\x85")
        if not s.wait_state("Idle", 5):
            fail("[cancel-abort] not Idle after the jog cancel (state %s)" % s.state())
        x1 = s.mpos_x()
        if x1 is None or not 0.5 < x1 - x0 < 39.0:
            fail("[cancel-abort] the jog cancel did not stop short of the target (X %s from %.3f)"
                 % (x1, x0))

        s.send_raw("M5")
        s.send_raw("G91")
        s.send_raw("G1 X120 F3000")                     # 2.4 s
        if not s.wait_state("Run", 5):
            fail("[cancel-abort] the move never reported Run (state %s)" % s.state())
        time.sleep(0.5)
        stops = s.attr_count("cnc/stop 1")
        s.sock.sendall(b"\x18")
        if not s.wait_state("Alarm", 5):
            fail("[cancel-abort] ^X mid-move did not land in Alarm (state %s)" % s.state())
        if s.attr_count("cnc/stop 1") <= stops:
            fail("[cancel-abort] ^X mid-move did not ask the kernel to stop with its ramp "
                 "(no cnc/stop write)")
        x2 = s.mpos_x()
        if x2 is None or not 0.5 < x2 - x1 < 119.5:
            fail("[cancel-abort] the abort did not keep a plausible position (X %s from %.3f)" % (x2, x1))
        moved = s.shipped_x_steps()
        if abs(x2 * spm - moved) > 0.5:
            fail("[cancel-abort] the position after the abort is not the X the stream moved "
                 "(X %.3f is %.1f steps, the stream moved %d)" % (x2, x2 * spm, moved))
        send_line(s.sock, "$X", s.log)
        if not s.wait_state("Idle", 5):
            fail("[cancel-abort] $X did not recover to Idle (state %s)" % s.state())
        read_avail(s.sock, s.log, 1.0)
        if "returned to the job start" in "".join(s.log):
            fail("[cancel-abort] a sender abort triggered the return to the job start")
        x3 = s.mpos_x()
        if x3 is None or abs(x3 - x2) > 0.05:
            fail("[cancel-abort] the head moved on its own after the abort (X %s, was %.3f)" % (x3, x2))
        # The lens has no reference in this session, so it is held where it
        # stands, and the abort keeps it held.
        mark = len(s.log)
        if send_line(s.sock, "$J=G91Z1F100", s.log, tolerate_error=True) != "error" or \
                "error:15" not in "".join(s.log[mark:]):
            fail("[cancel-abort] a Z jog after the abort was not refused: the lens is no longer held")
        shipped = os.path.getsize(s.dump) if os.path.exists(s.dump) else 0
        s.send_raw("$J=G91X-5F2400")
        if not s.wait_state("Jog", 3) or not s.wait_state("Idle", 5):
            fail("[cancel-abort] the jog after $X did not run (state %s)" % s.state())
        grew = (os.path.getsize(s.dump) if os.path.exists(s.dump) else 0) - shipped
        if grew <= 0:
            fail("[cancel-abort] the jog after $X shipped no steps")
        print("PASS [cancel-abort]: 0x85 stopped the jog at %.3f mm of 40, Idle; ^X mid-move asked "
              "for the kernel's stop and landed in Alarm at %.3f mm, the X the stream moved, with no "
              "return and the lens still held; $X recovered to Idle and the next jog shipped %d bytes"
              % (x1 - x0, x2 - x1, grew))
    finally:
        s.close()


# The homing session's command carries this run's own tag (its process id,
# in the sleep's fraction), so another run of this harness on the host is
# never counted for it.
HOME_SESSION_CMD = "sleep 47.%06d" % os.getpid()


def home_sessions():
    """How many processes of the web-service homing session's command are
    running (the command is this run's own: no other process on the host
    uses it)."""
    r = subprocess.run(["pgrep", "-f", re.escape(HOME_SESSION_CMD) + "$"],
                       capture_output=True, text=True)
    return len(r.stdout.split())


def test_homing_abort_keeps_z_hold():
    """Rule 18: a ^X during the web-service homing session keeps the lens
    hold. The session owns the device while it runs, so the reset reads
    nothing back and the position stays lost; the lens, unreferenced in
    this session, must still be held where it stands once $X has cleared
    the alarm. The session's command is ended by the reset, and the stream
    owes the kernel no stop. A program Z move then hits the pinned lens's
    soft limit."""
    s = Session("home-reset", disarm_s=60, attr_log=True,
                conf_extra="homing_mode = gfcloud\ngfcloud_home_cmd = %s\n" % HOME_SESSION_CMD)
    try:
        if home_sessions():
            fail("[home-reset] a homing session's command is already running on the host")
        mark = len(s.log)
        if send_line(s.sock, "$J=G91Z1F100", s.log, tolerate_error=True) != "error" or \
                "error:15" not in "".join(s.log[mark:]):
            fail("[home-reset] the lens is not held before the session: a Z jog was not refused")
        send_line(s.sock, "", s.log)
        z0 = s.mpos_z()
        if z0 is None:
            fail("[home-reset] no position in the status report")
        stops = s.attr_count("cnc/stop 1")
        s.send_raw("$H")
        if not s.wait_state("Home", 5):
            fail("[home-reset] $H never reported Home (state %s)" % s.state())
        time.sleep(0.5)
        if not home_sessions():
            fail("[home-reset] the homing session's command is not running")
        mark = len(s.log)
        s.sock.sendall(b"\x18")
        if not s.wait_state("Alarm", 8):
            fail("[home-reset] ^X during the homing session did not land in Alarm (state %s)"
                 % s.state())
        read_avail(s.sock, s.log, 0.5)
        if "ALARM:6" not in "".join(s.log[mark:]):
            fail("[home-reset] the reset during homing did not raise ALARM:6")
        end = time.monotonic() + 3
        while home_sessions() and time.monotonic() < end:
            time.sleep(0.1)
        if home_sessions():
            fail("[home-reset] the homing session's command outlived the reset")
        if s.attr_count("cnc/stop 1") != stops:
            fail("[home-reset] the reset during the session wrote cnc/stop: the stream owed no stop")
        send_line(s.sock, "$X", s.log)
        if not s.wait_state("Idle", 5):
            fail("[home-reset] $X did not recover to Idle (state %s)" % s.state())
        mark = len(s.log)
        if send_line(s.sock, "$J=G91Z1F100", s.log, tolerate_error=True) != "error" or \
                "error:15" not in "".join(s.log[mark:]):
            fail("[home-reset] a Z jog after the reset was not refused: the lens hold was dropped")
        time.sleep(0.6)
        z1 = s.mpos_z()
        if z1 is None or abs(z1 - z0) > 0.001:
            fail("[home-reset] the lens moved after the reset (Z %s, was %.3f)" % (z1, z0))
        send_line(s.sock, "", s.log)
        mark = len(s.log)
        s.send_raw("G91 G1 Z1 F100")
        if read_avail(s.sock, s.log, 5.0, until=("ALARM:", "ok")) != "ALARM:" or \
                "ALARM:2" not in "".join(s.log[mark:]):
            fail("[home-reset] a program Z move did not hit the pinned lens's soft limit (ALARM:2)")
        # The soft-limit alarm asks for a reset before $X unlocks it: one
        # sent once a status report has come from the alarm's wait. A ^X
        # on the heels of the ALARM line lands while the soft limit's own
        # reset is still pending and is folded into it. The '?' polls keep
        # the controller's output flowing while it waits for the banner.
        if not s.wait_state("Alarm", 5):
            fail("[home-reset] no status report from the soft-limit alarm (state %s)" % s.state())
        banners = s.count("GrblHAL")
        s.sock.sendall(b"\x18")
        end = time.monotonic() + 5
        while s.count("GrblHAL") <= banners and time.monotonic() < end:
            s.state()
        if s.count("GrblHAL") <= banners:
            fail("[home-reset] no reset banner after the ^X that clears the soft limit")
        send_line(s.sock, "$X", s.log)
        if not s.wait_state("Idle", 5):
            fail("[home-reset] $X after the soft limit did not recover to Idle (state %s)" % s.state())
        print("PASS [home-reset]: ^X during the homing session ended its command, wrote no "
              "cnc/stop, landed in ALARM:6; after $X the Z jog was refused with Z at %.3f and "
              "a program Z move raised ALARM:2" % z1)
    finally:
        s.close()


def test_lid_cancel_from_hold():
    """Rule 16: a job paused on the button is not resumable past a lid
    open. The lid cancels it from the hold as it does from Run - the
    reason reported, the reset banner, no alarm, the head back at the job
    start - and a press once the lid is closed again resumes nothing."""
    s = Session("hold-lid-cancel", disarm_s=60, switches=SW_CLOSED)
    try:
        x0 = s.mpos_x()
        if x0 is None:
            fail("[hold-lid-cancel] no position in the status report")
        s.send_raw("M5")
        s.send_raw("G91")
        s.send_raw("G1 X40 F300")                       # 8 s
        if not s.wait_state("Run", 5):
            fail("[hold-lid-cancel] the job never reported Run")
        time.sleep(1.0)
        s.press_button()
        if not s.wait_state("Hold", 3):
            fail("[hold-lid-cancel] the press did not feed-hold (state %s)" % s.state())
        x_held = s.mpos_x()
        s.set_switches(SW_LID_OPEN)
        if not wait_for(s.log, "lid opened - job canceled", 5, s.sock):
            fail("[hold-lid-cancel] the lid open did not cancel the held job")
        if not wait_for(s.log, "for help]", 5, s.sock):
            fail("[hold-lid-cancel] no reset banner after the cancel")
        if not wait_for(s.log, "returned to the job start", 15, s.sock):
            fail("[hold-lid-cancel] the head did not report returning to the job start")
        if not s.wait_state("Idle", 5):
            fail("[hold-lid-cancel] not Idle after the return (state %s)" % s.state())
        if "ALARM" in "".join(s.log):
            fail("[hold-lid-cancel] an alarm was raised on the cancel (position should be kept)")
        x_end = s.mpos_x()
        if x_end is None or abs(x_end - x0) > 0.05:
            fail("[hold-lid-cancel] head not back at the job start: MPos X=%s (start %.3f, held "
                 "at %s)" % (x_end, x0, x_held))
        s.set_switches(SW_CLOSED)
        time.sleep(0.5)
        s.press_button()
        read_avail(s.sock, s.log, 1.0)
        st = s.state()
        x_after = s.mpos_x()
        if not st.startswith("Idle") or x_after is None or abs(x_after - x_end) > 0.05:
            fail("[hold-lid-cancel] a press after the cancel resumed the job (state %s, X=%s)"
                 % (st, x_after))
        print("PASS [hold-lid-cancel]: held at X=%.3f, the lid canceled the held job, reset "
              "banner, no alarm, returned to X=%.3f; a later press resumed nothing"
              % (x_held, x_end))
    finally:
        s.close()


def test_lid_policy_hold():
    """lid_policy = hold: the lid parks the job in Door, and the window
    closes with the lid (rule 32: the lid set the hardware button latch,
    which only a press clears). The published indication says the lid
    while it is open and, with the lid closed again, the press, written at
    the change and not at the next heartbeat. Once the lid is closed a
    cycle start asks for the press, and the press re-arms the job and
    resumes it; the job never runs on with the latch set."""
    s = Session("lid-hold", disarm_s=60, switches=SW_CLOSED, conf_extra="lid_policy = hold\n")
    try:
        start_armed_move(s, "lid-hold", gcode="G1 X20 F60")
        time.sleep(0.5)
        disarmed = s.disarmed_count()
        s.set_switches(SW_LID_OPEN)
        if not s.wait_state("Door", 3):
            fail("[lid-hold] the lid open did not park the job in Door (state %s)" % s.state())
        read_avail(s.sock, s.log, 1.0)
        if "job canceled" in "".join(s.log):
            fail("[lid-hold] the hold policy canceled the job")
        if s.disarmed_count() != disarmed + 1:
            fail("[lid-hold] the lid left the window open over the button latch it set")
        # The indication changes here with the state still Door. The file
        # is written at the change: a file left to the heartbeat carries a
        # time 5 s or more after the one before it.
        st = read_state(s, '"indication":{"lamp":"act","why":"lid"}')
        if '"indication":{"lamp":"act","why":"lid"}' not in st:
            fail("[lid-hold] the published state does not say the lid is open: %s" % st.strip())
        wrote = json.loads(st)["ts_mono"]
        s.set_switches(SW_CLOSED)
        st = read_state(s, '"indication":{"lamp":"press","why":"pause"}')
        if '"indication":{"lamp":"press","why":"pause"}' not in st:
            fail("[lid-hold] with the lid closed again the published state does not ask for the press: %s"
                 % st.strip())
        if '"state":"Door"' not in st or json.loads(st)["ts_mono"] - wrote > 4.0:
            fail("[lid-hold] the indication's change waited for the heartbeat (%.3f s after the file "
                 "before it): %s" % (json.loads(st)["ts_mono"] - wrote, st.strip()))
        prompts, armed = s.count(RESUME_PROMPT), s.armed_count()
        s.sock.sendall(b"~")
        if not wait_for_new(s.log, RESUME_PROMPT, prompts, 5, s.sock):
            fail("[lid-hold] the cycle start did not ask for the press (state %s)" % s.state())
        if s.wait_state("Door", 2) is None and s.wait_state("Hold", 1) is None:
            fail("[lid-hold] the job moved before the press (state %s)" % s.state())
        s.press_button()
        if not wait_for_new(s.log, ARMED, armed, 10, s.sock):
            fail("[lid-hold] the press did not re-arm the held job")
        if not s.wait_state("Run", 3):
            fail("[lid-hold] the re-armed job did not resume (state %s)" % s.state())
        s.sock.sendall(b"\x18")
        print("PASS [lid-hold]: with lid_policy=hold the lid parked the job in Door and closed the "
              "window; ~ asked for the press, and the press re-armed and resumed it")
    finally:
        s.close()


def test_sender_change_during_rearm_cancels():
    """Rule 13: a sender change while a re-arm waits for the press
    cancels the re-arm and the job stays held; a press then asks for a
    re-arm of its own and, still down under it, is that re-arm's consent."""
    s = Session("rearm-sender-change", disarm_s=60, switches=SW_CLOSED)
    try:
        start_armed_move(s, "rearm-sender-change", gcode="G1 X30 F120")
        time.sleep(1.0)
        s.sock.close()                                     # mid-move: held, disarmed
        time.sleep(0.5)
        s.sock = s.connect()
        if s.wait_state("Hold", 5) is None:
            fail("[rearm-sender-change] the job was not held on the sender change")
        s.sock.sendall(b"~")
        if not wait_for(s.log, RESUME_PROMPT, 5, s.sock):
            fail("[rearm-sender-change] the resume did not prompt for the button")
        # A second sender change, inside the re-arm wait. The cancel is
        # reported at the disconnect, to nobody (output with no client is
        # discarded), so the evidence is the published state: no wait.
        s.sock.close()
        time.sleep(0.5)
        s.sock = s.connect()
        st = read_state(s, '"connected":true')
        if '"arming":false' not in st:
            fail("[rearm-sender-change] the re-arm wait survived the sender change: %r" % st)
        # A press now is the machine's resume button for the new sender.
        # The displaced consent is gone: the press opens a re-arm prompt
        # of its own, and, still down once the latch is unlocked, it is
        # that re-arm's consent, so the one press re-arms the held job.
        before = s.armed_count()
        prompts = s.count(RESUME_PROMPT)
        s.press_button()
        end = time.monotonic() + 10
        while time.monotonic() < end and s.armed_count() != before + 1:
            read_avail(s.sock, s.log, 0.2)
        if s.count(RESUME_PROMPT) != prompts + 1:
            fail("[rearm-sender-change] the press after the cancel did not open a re-arm prompt of its own")
        if s.armed_count() != before + 1:
            fail("[rearm-sender-change] the press after the cancel did not re-arm the held job")
        if not s.wait_state("Run", 3):
            fail("[rearm-sender-change] the re-armed job did not resume (state %s)" % s.state())
        s.sock.sendall(b"\x18")
        print("PASS [rearm-sender-change]: the sender change canceled the re-arm; the next press "
              "prompted afresh and, still down under its own re-arm, re-armed and resumed the job")
    finally:
        s.close()


def arm_by_press(s, tag, line="M4 S100"):
    """Send a laser-on line, wait for its prompt, press, wait for the arm."""
    prompts, armed = s.count(PROMPT), s.armed_count()
    s.send_raw(line)
    if not wait_for_new(s.log, PROMPT, prompts, 5, s.sock):
        fail("[%s] %r did not prompt for the button" % (tag, line))
    s.press_button()
    if not wait_for_new(s.log, ARMED, armed, 5, s.sock):
        fail("[%s] the press did not arm" % tag)


def test_window_does_not_outlive_its_job():
    """Rule 19: M4 left modal at Idle. The grace closes the window, the
    parser's M4 goes with it, and the next identical M4 prompts; a sender
    change at Idle does the same for the new sender's first M4."""
    s = Session("modal-idle-grace", disarm_s=2, switches=SW_CLOSED)
    try:
        arm_by_press(s, "modal-idle-grace")
        send_line(s.sock, "G1 X2 F600", s.log)      # the job: one short move, no M5, no M2
        wait_idle(s.sock, s.log)
        if not wait_for(s.log, DISARMED, 6, s.sock):
            fail("[modal-idle-grace] the window outlived the job with M4 modal")
        if not wait_for(s.log, MODAL_OFF, 2, s.sock):
            fail("[modal-idle-grace] the parser kept its M4 after the window closed")
        arm_by_press(s, "modal-idle-grace")         # the next job's identical M4 prompts
        send_line(s.sock, "G1 X4 F600", s.log)
        send_line(s.sock, "M5", s.log)
        send_line(s.sock, "M2", s.log)
        print("PASS [modal-idle-grace]: the grace closed the window under a modal M4 and the "
              "next M4 prompted")
    finally:
        s.close()
    s = Session("modal-sender-change", disarm_s=60, switches=SW_CLOSED)
    try:
        arm_by_press(s, "modal-sender-change")
        send_line(s.sock, "G1 X2 F600", s.log)
        wait_idle(s.sock, s.log)
        s.sock.close()                              # at Idle, M4 modal: the window closes
        time.sleep(0.5)
        s.sock = s.connect()
        arm_by_press(s, "modal-sender-change")      # the new sender's first line is the same M4
        send_line(s.sock, "G1 X4 F600", s.log)
        wait_idle(s.sock, s.log)
        if s.count("laser fire suppressed") != 0:
            fail("[modal-sender-change] the new sender's job moved with its fire suppressed")
        send_line(s.sock, "M5", s.log)
        print("PASS [modal-sender-change]: a sender change at Idle with M4 modal closed the "
              "window, and the new sender's M4 prompted")
    finally:
        s.close()


def hold_past_the_grace(s, tag):
    """An armed move, held by the sender, left in the hold until the grace
    has closed its window."""
    arm_by_press(s, tag)
    send_line(s.sock, "G1 X5 F60", s.log)           # 5 s of motion
    time.sleep(1.0)
    s.sock.sendall(b"!")
    if not wait_for(s.log, DISARMED, 10, s.sock):
        fail("[%s] the window did not close in the hold" % tag)


def test_rearm_waits_for_the_engine():
    """Rule 20: the press of a re-arm lands before the engine has
    acknowledged the job. The press is taken, nothing is armed or resumed
    until the acknowledgment, and then the job is armed once and finishes."""
    s = Session("rearm-late-ack", disarm_s=2, switches=SW_CLOSED)
    try:
        hold_past_the_grace(s, "rearm-late-ack")
        s.verdict["armed_ack"] = False              # the engine has not taken the next window
        time.sleep(1.2)                             # past one publish and one read
        before = s.armed_count()
        s.sock.sendall(b"~")
        if not wait_for(s.log, RESUME_PROMPT, 5, s.sock):
            fail("[rearm-late-ack] the resume did not prompt for the button")
        s.press_button()
        read_avail(s.sock, s.log, 1.5)
        if s.armed_count() != before or not s.state().startswith("Hold"):
            fail("[rearm-late-ack] armed or resumed before the engine took the job "
                 "(armed %d -> %d, state %s)" % (before, s.armed_count(), s.state()))
        s.verdict["armed_ack"] = True               # the engine takes it
        end = time.monotonic() + 4
        while time.monotonic() < end and s.armed_count() != before + 1:
            read_avail(s.sock, s.log, 0.2)
        if s.armed_count() != before + 1:
            fail("[rearm-late-ack] the acknowledgment did not arm the held job (armed %d -> %d)"
                 % (before, s.armed_count()))
        wait_idle(s.sock, s.log)
        x_end = s.mpos_x()
        if x_end is None or abs(x_end - 5.0) > 0.01:
            fail("[rearm-late-ack] the resumed job did not finish the move (MPos X %s)" % x_end)
        if s.armed_count() != before + 1 or "ALARM" in "".join(s.log):
            fail("[rearm-late-ack] the resumed job was armed again or alarmed")
        send_line(s.sock, "M5", s.log)
        print("PASS [rearm-late-ack]: the press was taken before the acknowledgment, and the "
              "acknowledgment armed the job once and resumed it to X=%.3f" % x_end)
    finally:
        s.close()


def test_resume_under_a_pause_verdict_stays_held():
    """Rule 21: the window closed, a pause-tier verdict standing. The ~ is
    refused with no alarm and the job stays held; once the verdict has
    cleared the same ~ prompts and the press resumes the job."""
    s = Session("held-under-verdict", disarm_s=2, switches=SW_CLOSED)
    try:
        hold_past_the_grace(s, "held-under-verdict")
        s.set_verdict("OVERTEMP", fire_ok=False, hold=True, resume_ok=False)
        time.sleep(1.2)
        prompts = s.count(RESUME_PROMPT)
        s.sock.sendall(b"~")
        if not wait_for(s.log, STAYS_HELD, 3, s.sock):
            fail("[held-under-verdict] the refused resume did not say the job stays held")
        read_avail(s.sock, s.log, 0.5)
        if not s.state().startswith("Hold") or "ALARM" in "".join(s.log):
            fail("[held-under-verdict] the job did not stay held (state %s)" % s.state())
        if s.count(RESUME_PROMPT) != prompts:
            fail("[held-under-verdict] the resume prompted under the standing verdict")
        s.set_verdict()                             # the verdict clears
        time.sleep(1.2)
        before = s.armed_count()
        s.sock.sendall(b"~")
        if not wait_for_new(s.log, RESUME_PROMPT, prompts, 5, s.sock):
            fail("[held-under-verdict] the resume did not prompt once the verdict had cleared")
        s.press_button()
        end = time.monotonic() + 10
        while time.monotonic() < end and s.armed_count() != before + 1:
            read_avail(s.sock, s.log, 0.2)
        if s.armed_count() != before + 1:
            fail("[held-under-verdict] the press did not re-arm the held job")
        wait_idle(s.sock, s.log)
        send_line(s.sock, "M5", s.log)
        print("PASS [held-under-verdict]: the resume under OVERTEMP was refused with the job "
              "held, and it re-armed once the verdict had cleared")
    finally:
        s.close()


# The spindle-stop override, a sender's realtime byte: in a hold whose laser
# the hold has turned off, it turns the spindle back on at level 0.
SPINDLE_STOP_OVERRIDE = b"\x9e"


def held_in_time(s, tag, timeout=6.0):
    """Hold:0 within `timeout`. A hold reached later than that is a slow
    host, not the rule: the case runs once more (HostStarved, the starve
    rule), and a second miss fails the harness. The miss names the states
    seen on the way."""
    seen = []
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        st = s.state()
        if not seen or seen[-1] != st:
            seen.append(st)
        if st.startswith("Hold:0"):
            return
        time.sleep(0.1)
    raise HostStarved("[%s] no Hold:0 within %.0f s (states seen: %s)"
                      % (tag, timeout, " ".join(seen) or "none"))


def window_still_open(s, tag, what):
    """The case's next byte belongs inside the grace: a window the grace
    has already closed means the host was too slow for the case, which
    then runs once more (HostStarved) rather than pass without testing
    `what`."""
    if s.disarmed_count() != 0:
        raise HostStarved("[%s] the grace closed the window before %s: the host was too slow "
                          "for the case" % (tag, what))


def test_a_held_job_with_63_typed_closes_its_window():
    """Rule 24, the sender's hold: $63=7 from a sender, whose bit 2 would
    leave the laser on at its floor through a hold, and a spindle-stop
    override inside the hold, which turns the spindle back on there. A
    feed hold longer than the grace closes the window all the same, and
    the ~ after it ships nothing lit without a press."""
    s = Session("hold-63-feed", disarm_s=2, switches=SW_CLOSED, dump=True)
    try:
        send_line(s.sock, "$63=7", s.log)
        arm_by_press(s, "hold-63-feed", line="M3 S100")
        send_line(s.sock, "G1 X5 F60", s.log)           # 5 s of motion
        time.sleep(1.0)
        s.sock.sendall(b"!")
        held_in_time(s, "hold-63-feed")
        time.sleep(0.3)
        window_still_open(s, "hold-63-feed", "the spindle-stop override")
        s.sock.sendall(SPINDLE_STOP_OVERRIDE)           # within the grace
        time.sleep(4.0)                                 # twice the grace
        mark = s.dump_size()
        s.sock.sendall(b"~")
        read_avail(s.sock, s.log, 1.5)
        lit = s.fire_ticks(mark)
        if lit:
            fail("[hold-63-feed] the ~ after the hold shipped %d FIRE ticks with no press" % lit)
        if s.disarmed_count() != 1 or s.count(RESUME_PROMPT) != 1:
            fail("[hold-63-feed] the hold did not close the window (%d disarms) or the ~ did not "
                 "ask for the button" % s.disarmed_count())
        s.sock.sendall(b"\x18")
        print("PASS [hold-63-feed]: with $63=7 written and a spindle-stop override in the hold, "
              "the hold closed the window, and the ~ asked for the button with 0 FIRE ticks shipped")
    finally:
        s.close()


def test_a_verdict_hold_with_63_typed_closes_its_window():
    """Rule 24, the cooling verdict's hold: with $63=7 written and a
    spindle-stop override inside the hold, a pause-tier hold longer than
    the grace closes the window, and when the verdict clears the job stays
    held with nothing shipped lit until a press."""
    s = Session("hold-63-verdict", disarm_s=2, switches=SW_CLOSED, dump=True)
    try:
        send_line(s.sock, "$63=7", s.log)
        arm_by_press(s, "hold-63-verdict", line="M3 S100")
        send_line(s.sock, "G1 X10 F60", s.log)          # 10 s of motion
        time.sleep(1.0)
        s.set_verdict("OVERTEMP", fire_ok=False, hold=True, resume_ok=False)
        held_in_time(s, "hold-63-verdict")
        time.sleep(0.3)
        window_still_open(s, "hold-63-verdict", "the spindle-stop override")
        s.sock.sendall(SPINDLE_STOP_OVERRIDE)           # within the grace
        time.sleep(4.0)                                 # twice the grace
        mark = s.dump_size()
        s.set_verdict()                                 # the verdict clears
        read_avail(s.sock, s.log, 3.0)
        lit = s.fire_ticks(mark)
        if lit:
            fail("[hold-63-verdict] the cleared verdict resumed the job with no press: %d FIRE "
                 "ticks shipped" % lit)
        if s.disarmed_count() != 1 or not s.state().startswith("Hold"):
            fail("[hold-63-verdict] the verdict's hold did not close the window (%d disarms), or "
                 "the job left the hold (state %s)" % (s.disarmed_count(), s.state()))
        s.sock.sendall(b"\x18")
        print("PASS [hold-63-verdict]: with $63=7 written and a spindle-stop override in the hold, "
              "the verdict's hold closed the window, and the clear left the job held with 0 FIRE "
              "ticks shipped")
    finally:
        s.close()


def test_an_m6_parks_no_job():
    """Rule 25: an M6 in an armed M3 job, $341=0 written (the core's own
    tool-change mode, which would park the job in Tool Change with the
    laser state on). The M6 is ignored, the grace closes the window, and
    the ~ and the job's next cutting move ship nothing lit."""
    s = Session("m6-ignored", disarm_s=2, switches=SW_CLOSED, dump=True)
    try:
        send_line(s.sock, "$341=0", s.log)
        arm_by_press(s, "m6-ignored", line="M3 S100")
        send_line(s.sock, "G1 X3 F600", s.log)
        wait_idle(s.sock, s.log)
        s.send_raw("M6 T1")
        read_avail(s.sock, s.log, 0.5)
        parked = s.state()
        wait_for(s.log, DISARMED, 6, s.sock)
        mark = s.dump_size()
        s.sock.sendall(b"~")
        read_avail(s.sock, s.log, 1.5)
        s.send_raw("G1 X6 F600")
        read_avail(s.sock, s.log, 1.0)
        wait_idle(s.sock, s.log)
        lit = s.fire_ticks(mark)
        if lit:
            fail("[m6-ignored] the ~ and the next cutting move after the M6 shipped %d FIRE ticks "
                 "with no press (state after the M6: %s)" % (lit, parked))
        if parked.startswith("Tool") or s.disarmed_count() != 1:
            fail("[m6-ignored] the M6 parked the job (state %s) or the window did not close "
                 "(%d disarms)" % (parked, s.disarmed_count()))
        send_line(s.sock, "M5", s.log)
        print("PASS [m6-ignored]: the M6 parked nothing, the grace closed the window, and the ~ "
              "and the next cutting move shipped 0 FIRE ticks")
    finally:
        s.close()


# The flood coolant toggle, a sender's realtime byte.
FLOOD_TOGGLE = b"\xa0"


def test_a_resume_inside_the_grace_is_not_delayed_past_it():
    """Rule 26: $673=3 from a sender, a 3 s coolant on-delay the resume
    would wait out in the hold, after the laser's restore and before the
    cycle, and the flood toggled off in the hold so the resume restores
    it. A ~ inside the grace resumes the job lit."""
    s = Session("resume-673", disarm_s=4, switches=SW_CLOSED, dump=True)
    try:
        send_line(s.sock, "$673=3", s.log)
        send_line(s.sock, "M8", s.log)
        arm_by_press(s, "resume-673", line="M3 S100")
        send_line(s.sock, "G1 X10 F60", s.log)          # 10 s of motion
        if s.wait_state("Run", 3) is None:
            fail("[resume-673] the armed move did not start (state %s)" % s.state())
        time.sleep(1.0)
        s.sock.sendall(b"!")
        held_in_time(s, "resume-673")
        s.sock.sendall(FLOOD_TOGGLE)
        time.sleep(0.5)
        window_still_open(s, "resume-673", "the ~")
        mark = s.dump_size()
        s.sock.sendall(b"~")                            # inside the 4 s grace
        read_avail(s.sock, s.log, 5.0)
        lit = s.fire_ticks(mark)
        if not lit or s.disarmed_count() != 0 or s.count("laser fire suppressed"):
            fail("[resume-673] the ~ inside the grace did not resume the job lit (%d FIRE ticks, "
                 "%d disarms, fire suppressed %d times)"
                 % (lit, s.disarmed_count(), s.count("laser fire suppressed")))
        s.sock.sendall(b"\x18")
        print("PASS [resume-673]: with $673=3 written and the flood toggled in the hold, the ~ "
              "inside the grace resumed the job lit (%d FIRE ticks)" % lit)
    finally:
        s.close()


def test_m53_p0_is_refused():
    """Rule 28: M53 P0 from a sender, which would make the core skip every
    feed hold, the cooling verdict's pause among them. In laser mode it
    answers error 20, and so do the job's next lines (after an error the
    core refuses a job's lines until a $ line or an empty line): no
    prompt, no motion, no FIRE tick from them. After it the sender's !
    still holds an armed cut."""
    tag = "m53-refused"
    s = Session(tag, disarm_s=60, switches=SW_CLOSED, dump=True)
    try:
        if send_line(s.sock, "M53 P0", s.log, tolerate_error=True) != "error" or \
                "error:20" not in "".join(s.log):
            fail("[%s] M53 P0 was taken" % tag)
        for line in ("M3 S100", "G1 X5 F600"):
            if send_line(s.sock, line, s.log, tolerate_error=True) != "error":
                fail("[%s] the job's line %r after the refused M53 P0 was taken" % (tag, line))
        read_avail(s.sock, s.log, 0.5)
        x = s.mpos_x()
        if s.count(PROMPT) or s.armed_count() or x is None or abs(x) > 0.001 or s.fire_ticks():
            fail("[%s] the refused job ran: %d prompts, armed %d, MPos X %s, %d FIRE ticks"
                 % (tag, s.count(PROMPT), s.armed_count(), x, s.fire_ticks()))
        send_line(s.sock, "$G", s.log)                  # a $ line: the next job
        arm_by_press(s, tag, line="M3 S100")
        send_line(s.sock, "G1 X30 F60", s.log)          # 30 s of motion
        if s.wait_state("Run", 3) is None:
            fail("[%s] the armed move did not start (state %s)" % (tag, s.state()))
        time.sleep(0.5)
        s.sock.sendall(b"!")
        if s.wait_state("Hold", 3) is None:
            fail("[%s] the sender's ! did not hold the armed cut (state %s)" % (tag, s.state()))
        s.sock.sendall(b"\x18")
        print("PASS [%s]: M53 P0 and the job's lines after it answered error 20 with nothing run, "
              "and the sender's ! then held an armed cut" % tag)
    finally:
        s.close()


def test_a_resume_in_a_verdict_hold_is_refused():
    """Rule 29: a ~, a button press and a ~ inside the grace of a hold the
    cooling verdict's pause tier took. Each is refused, the job held where
    it stopped; the grace runs on from the verdict, so the window closes
    laser_disarm_s after the hold, the last ~ well inside it, and when
    the verdict clears the job stays held with nothing shipped lit until
    a press."""
    tag = "verdict-hold-resumes"
    grace_s = 3
    s = Session(tag, disarm_s=grace_s, switches=SW_CLOSED, dump=True)
    try:
        arm_by_press(s, tag, line="M3 S100")
        send_line(s.sock, "G1 X30 F60", s.log)          # 30 s of motion
        time.sleep(1.0)
        s.set_verdict("OVERTEMP", fire_ok=False, hold=True, resume_ok=False)
        held_in_time(s, tag)
        t_held = time.monotonic()                       # the grace counts from no later than this
        time.sleep(0.3)
        x_held = s.mpos_x()
        refused = s.count(STAYS_HELD)
        window_still_open(s, tag, "the ~")
        s.sock.sendall(b"~")                            # inside the grace
        read_avail(s.sock, s.log, 0.4)
        window_still_open(s, tag, "the press")
        s.press_button()                                # inside the grace
        read_avail(s.sock, s.log, 0.6)
        # The last ~ 0.7 s before the grace ends: a refusal that started
        # the grace over would hold the window open past the bound below.
        read_avail(s.sock, s.log, max(0.0, t_held + grace_s - 0.7 - time.monotonic()))
        window_still_open(s, tag, "the last ~")
        s.sock.sendall(b"~")
        read_avail(s.sock, s.log, 0.3)
        window_still_open(s, tag, "the last ~'s answer")
        x = s.mpos_x()
        if s.count(STAYS_HELD) - refused != 3 or x is None or x_held is None or \
                abs(x - x_held) > 0.001 or not s.state().startswith("Hold"):
            fail("[%s] the ~, the press and the ~ in the verdict's hold were not each refused with the "
                 "job held (%d refusals, MPos X %s -> %s, state %s)"
                 % (tag, s.count(STAYS_HELD) - refused, x_held, x, s.state()))
        if not wait_for(s.log, DISARMED, grace_s + 3, s.sock):
            fail("[%s] the grace did not close the window in the verdict's hold" % tag)
        closed_after = time.monotonic() - t_held
        if closed_after > grace_s + 1.0:
            fail("[%s] the window closed %.1f s after the hold, past laser_disarm_s (%d s) + 1 s: "
                 "a refusal started the grace over" % (tag, closed_after, grace_s))
        mark = s.dump_size()
        s.set_verdict()                                 # the verdict clears
        read_avail(s.sock, s.log, 3.0)
        lit = s.fire_ticks(mark)
        if lit:
            fail("[%s] the cleared verdict resumed the job with no press: %d FIRE ticks shipped"
                 % (tag, lit))
        if s.disarmed_count() != 1 or s.count(RESUME_PROMPT) != 1 or not s.state().startswith("Hold"):
            fail("[%s] the window closed %d times, or the clear did not ask for the button (%d "
                 "prompts, state %s)" % (tag, s.disarmed_count(), s.count(RESUME_PROMPT), s.state()))
        s.sock.sendall(b"\x18")
        print("PASS [%s]: a ~, a press and a ~ in the verdict's hold were refused with the job held; "
              "the window closed %.1f s after the hold, and the clear asked for the button with 0 FIRE "
              "ticks shipped" % (tag, closed_after))
    finally:
        s.close()


def test_a_cut_that_starts_under_a_pause_verdict_is_dark():
    """Rule 30: the verdict turns to its pause tier while the armed job
    sits at Idle with M3 on, between two of its cuts. The next cut starts
    under the verdict: it is held, and it ships nothing lit, since no cut
    was in progress for a lit deceleration to finish."""
    tag = "verdict-idle-start"
    s = Session(tag, disarm_s=60, switches=SW_CLOSED, dump=True)
    try:
        arm_by_press(s, tag, line="M3 S100")
        send_line(s.sock, "G1 X2 F600", s.log)
        wait_idle(s.sock, s.log)
        s.set_verdict("OVERTEMP", fire_ok=False, hold=True, resume_ok=False)
        time.sleep(1.6)                                 # past one publish and one read
        mark = s.dump_size()
        s.send_raw("G1 X30 F600")                       # the job's next cut
        if s.wait_state("Hold:0", 4) is None:
            fail("[%s] the cut that started under OVERTEMP was not held (state %s)" % (tag, s.state()))
        lit = s.fire_ticks(mark)
        if lit or s.disarmed_count() != 0:
            fail("[%s] the cut that started under OVERTEMP shipped %d FIRE ticks (disarms %d)"
                 % (tag, lit, s.disarmed_count()))
        s.sock.sendall(b"\x18")
        print("PASS [%s]: a cut that started under OVERTEMP was held with 0 FIRE ticks shipped" % tag)
    finally:
        s.close()


def test_manual_home_closes_the_window():
    """Rule 22: a manual home runs at Idle, so the poll's homing-state
    close never sees it; the home itself closes the window."""
    s = Session("manual-home-closes", disarm_s=60, switches=SW_CLOSED,
                conf_extra="homing_mode = manual\nmanual_home_release = 0\n")
    try:
        arm_by_press(s, "manual-home-closes")
        send_line(s.sock, "G1 X2 F600", s.log)
        send_line(s.sock, "M5", s.log)
        wait_idle(s.sock, s.log)
        if s.disarmed_count() != 0:
            fail("[manual-home-closes] the window closed before the home, so the case proves nothing")
        send_line(s.sock, "$H", s.log)
        if not wait_for(s.log, DISARMED, 2, s.sock):
            fail("[manual-home-closes] the manual home left the armed window open")
        arm_by_press(s, "manual-home-closes")       # the next job asks for its own press
        send_line(s.sock, "M5", s.log)
        print("PASS [manual-home-closes]: a manual $H closed the open window, and the next "
              "laser-on prompted")
    finally:
        s.close()


def test_the_power_settings_wait_for_the_window():
    """Rule 37: a job at a sync point (G4 P0) is at Idle with its window
    open; a write there of a power setting ($30, $31, $33, $35, $36, the
    id in any form the core stores it from: $030=, $30.0=, a fraction
    within 0.001 above it, $36.0005= and $30.0009=, and a number with
    letters behind it, $36x=), and $RST=$ and $RST=*,
    are refused with error 8 and a line that names them, and the settings
    keep their values, while a read of one ($36) answers its value and ok;
    an M102 behind the refused $36 write leaves the
    next cut's FIRE fraction at the first cut's. $RST=& and $RST=# are
    taken inside a window (each closes it with the reset it forces) and
    change no power setting. A bare $RST answers error 3, and the
    controller lives, with no window and inside one. With no window,
    before the job and after its M2, a $30 and a $36 write are taken, and
    so is $RST=$ (the defaults back)."""
    tag = "power-settings"
    s = Session(tag, disarm_s=60, switches=SW_CLOSED, dump=True)

    def answer(line):
        mark = len(s.log)
        r = send_line(s.sock, line, s.log, tolerate_error=True)
        return r, "".join(s.log[mark:])

    def cut(x):
        """A lit G1 to X `x` at F600, then a sync point: the FIRE ticks'
        share of the ticks it shipped."""
        mark = s.dump_size()
        send_line(s.sock, "G1 X%d F600" % x, s.log)
        send_line(s.sock, "G4 P0", s.log)
        time.sleep(0.5)
        with open(s.dump, "rb") as f:
            f.seek(mark)
            ticks = [b for b in f.read() if not b & 0x80]
        return sum(1 for b in ticks if b & 0x10) / max(1, len(ticks))

    def bare_rst(where):
        mark = len(s.log)
        s.sock.sendall(b"$RST\n")
        r = read_avail(s.sock, s.log, 5.0, until=("ok", "error"))
        said = "".join(s.log[mark:])
        if r != "error" or "error:3" not in said or s.proc.poll() is not None:
            fail("[%s] a bare $RST %s got %r and the controller %s" % (
                tag, where, said, "exited" if s.proc.poll() is not None else "lives"))
        if s.setting(30) is None:
            fail("[%s] the controller did not answer after a bare $RST %s" % (tag, where))

    def taken_in_window(form, x):
        """`form` inside a fresh window at a sync point: answered ok, and
        the reset it forces closes the window."""
        closed = s.disarmed_count()
        arm_by_press(s, tag, "M3 S1000")
        send_line(s.sock, "G1 X%d F600" % x, s.log)
        send_line(s.sock, "G4 P0", s.log)
        if s.disarmed_count() != closed:
            fail("[%s] the window closed before %s, so the case proves nothing" % (tag, form))
        r, said = answer(form)
        if r != "ok" or not wait_for_new(s.log, DISARMED, closed, 3, s.sock):
            fail("[%s] %s inside the window got %r, or its reset did not close the window"
                 % (tag, form, said))
        time.sleep(1.0)                 # the reset the restore forces
        read_avail(s.sock, s.log, 0.5)

    try:
        if answer("$30=800")[0] != "ok" or s.setting(30) != 800.0:
            fail("[%s] a $30 write at Idle with no window was not taken" % tag)
        if answer("$36=50")[0] != "ok" or s.setting(36) != 50.0:
            fail("[%s] a $36 write at Idle with no window was not taken" % tag)
        bare_rst("with no window")
        arm_by_press(s, tag, "M3 S1000")
        first = cut(10)
        if first <= 0.0:
            fail("[%s] the first cut shipped no FIRE tick, so the case proves nothing" % tag)
        refusals = [(30, "$30=100"), (31, "$31=500"), (33, "$33=%d" % (s.setting(33) + 100)),
                    (35, "$35=90"), (36, "$36=100"), (30, "$030=100"), (30, "$30.0=100"),
                    (36, "$36.0005=100"), (30, "$30.0009=100"), (36, "$36x=100")]
        for n, line in refusals:
            was = s.setting(n)
            r, said = answer(line)
            if r != "error" or "error:8" not in said or ("$%d is not written" % n) not in said:
                fail("[%s] %s inside the window was not refused with error 8 and its name (%r)"
                     % (tag, line, said))
            if s.setting(n) != was:
                fail("[%s] a refused %s changed $%d" % (tag, line, n))
        # A read of one ($36, no '=') is the core's: its value and ok.
        r, said = answer("$36")
        if r != "ok" or "$36=50" not in said or "error" in said:
            fail("[%s] a read of $36 inside the window was not answered with its value and ok "
                 "(%r)" % (tag, said))
        # $RST=$ and $RST=* restore $30 with the rest: refused the same way.
        for form in ("$", "*"):
            r, said = answer("$RST=%s" % form)
            if r != "error" or "error:8" not in said or ("$RST=%s is not run" % form) not in said:
                fail("[%s] $RST=%s inside the window was not refused with error 8 and its "
                     "name (%r)" % (tag, form, said))
            if s.setting(30) != 800.0 or s.setting(36) != 50.0:
                fail("[%s] a refused $RST=%s changed $30 or $36" % (tag, form))
        bare_rst("inside the window")
        # M102 puts the written power settings in force: behind the refused
        # $36 write, the next cut's power is the first cut's.
        if answer("M102")[0] != "ok":
            fail("[%s] M102 inside the window was refused" % tag)
        send_line(s.sock, "M3 S1000", s.log)
        second = cut(20)
        if abs(second - first) > 0.03:
            fail("[%s] after the refused $36 write and an M102 the cut's FIRE fraction was %.3f, "
                 "the first cut's %.3f" % (tag, second, first))
        if s.disarmed_count() != 0:
            fail("[%s] the window closed before the writes, so the case proves nothing" % tag)
        send_line(s.sock, "M5", s.log)
        send_line(s.sock, "M2", s.log)
        if not wait_for(s.log, DISARMED, 3, s.sock):
            fail("[%s] M2 did not close the window" % tag)
        if answer("$30=900")[0] != "ok" or s.setting(30) != 900.0:
            fail("[%s] a $30 write after the job's M2 was not taken" % tag)
        # $RST=& and $RST=# touch no power setting: taken inside a window.
        taken_in_window("$RST=&", 25)
        taken_in_window("$RST=#", 30)
        if s.setting(30) != 900.0 or s.setting(36) != 50.0:
            fail("[%s] $RST=& or $RST=# changed $30 or $36 (%r, %r)"
                 % (tag, s.setting(30), s.setting(36)))
        # With no window $RST=$ is the core's: the defaults ($30=1000) come back.
        if answer("$RST=$")[0] != "ok":
            fail("[%s] $RST=$ with no window was refused" % tag)
        time.sleep(1.0)                 # the reset the restore forces
        read_avail(s.sock, s.log, 0.5)
        if s.setting(30) != 1000.0:
            fail("[%s] $RST=$ with no window left $30 at %r" % (tag, s.setting(30)))
        print("PASS [%s]: power setting writes ($30, $31, $33, $35, $36, $030=, $30.0=, "
              "$36.0005=, $30.0009=, $36x=) and $RST=$ "
              "and $RST=* at a sync point inside the window were refused and named, and a read "
              "of $36 answered; an M102 "
              "behind the refused $36 write cut at the first cut's FIRE fraction (%.3f, %.3f); "
              "$RST=& and $RST=# were taken in a window; a bare $RST got error 3 with and without "
              "a window; with no window $30, $36 and $RST=$ were taken" % (tag, first, second))
    finally:
        s.close()


def stall_past_the_grace(s, tag):
    """An armed job that cuts one move and then stops sending, M4 still
    modal, until the grace has closed its window and taken its M4."""
    arm_by_press(s, tag)
    send_line(s.sock, "G1 X2 F600", s.log)
    wait_idle(s.sock, s.log)
    if not wait_for(s.log, MODAL_OFF, 6, s.sock):
        fail("[%s] the stall did not close the window and take the parser's M4" % tag)


def test_stalled_job_does_not_run_on_dark():
    """Rule 23: after the stall the job's next cutting move ends it before
    it moves; a move with no S word is a dry run and is left alone."""
    s = Session("stalled-job", disarm_s=2, switches=SW_CLOSED, dump=True)
    try:
        stall_past_the_grace(s, "stalled-job")
        steps = s.shipped_x_steps()
        s.send_raw("G1 X6 S100")                    # the job carries on with a cutting move
        if not wait_for(s.log, STALLED, 3, s.sock):
            fail("[stalled-job] the stalled job's cutting move was not stopped")
        if not wait_for(s.log, "ALARM:3", 3, s.sock) or s.wait_state("Alarm", 3) is None:
            fail("[stalled-job] the stopped job did not end in ALARM:3 (state %s)" % s.state())
        time.sleep(0.3)
        if s.shipped_x_steps() != steps:
            fail("[stalled-job] the stopped move shipped %d X steps"
                 % (s.shipped_x_steps() - steps))
        if s.count(STALLED) != 1:
            fail("[stalled-job] the reason was reported %d times" % s.count(STALLED))
        send_line(s.sock, "$X", s.log)
        arm_by_press(s, "stalled-job")              # started again: its own M4 prompts
        send_line(s.sock, "G1 X6 F600", s.log)
        wait_idle(s.sock, s.log)
        x_end = s.mpos_x()
        if x_end is None or abs(x_end - 6.0) > 0.01:
            fail("[stalled-job] the job started again did not run (MPos X %s)" % x_end)
        send_line(s.sock, "M5", s.log)
        print("PASS [stalled-job]: the stalled job's next cutting move ended it with no step "
              "shipped, and started again it prompted and ran")
    finally:
        s.close()
    s = Session("stalled-dry-run", disarm_s=2, switches=SW_CLOSED, dump=True)
    try:
        stall_past_the_grace(s, "stalled-dry-run")
        send_line(s.sock, "G1 X6 F600", s.log)      # no S word: a dry run
        wait_idle(s.sock, s.log)
        x_end = s.mpos_x()
        if x_end is None or abs(x_end - 6.0) > 0.01:
            fail("[stalled-dry-run] the dry move did not run (MPos X %s)" % x_end)
        if s.count(STALLED) != 0 or "ALARM" in "".join(s.log):
            fail("[stalled-dry-run] a move with no S word was stopped")
        # A cutting move planned behind a running dry move ships none of its
        # own steps: the reset from the running cycle stops the steppers
        # short of the dry move's end, before the cutting block is prepared.
        time.sleep(0.3)
        per_mm = s.shipped_x_steps() / 6.0          # X0 to X6 so far
        send_line(s.sock, "G1 X16 F300", s.log)     # 2 s of dry motion
        if s.wait_state("Run", 2) is None:
            fail("[stalled-dry-run] the dry move did not start")
        s.send_raw("G1 X18 S100")                   # planned behind it
        if not wait_for(s.log, STALLED, 3, s.sock):
            fail("[stalled-dry-run] the cutting move behind the dry move was not stopped")
        if not wait_for(s.log, "ALARM:3", 3, s.sock) or s.wait_state("Alarm", 3) is None:
            fail("[stalled-dry-run] the stopped job did not end in ALARM:3 (state %s)" % s.state())
        time.sleep(0.3)
        shipped = s.shipped_x_steps()
        if not 6.0 * per_mm < shipped < 16.0 * per_mm:
            fail("[stalled-dry-run] the stream shipped %d X steps; the dry move runs from %d to "
                 "%d, and a stop while it ran ships fewer" % (shipped, 6.0 * per_mm, 16.0 * per_mm))
        print("PASS [stalled-dry-run]: a feed move with no S word after the stall moved with "
              "no alarm, and a cutting move planned behind a running dry move stopped the job "
              "with none of its steps shipped")
    finally:
        s.close()


def test_an_unfired_window_survives_its_hold():
    """Rule 27: the core turns the laser off at every feed hold, and back on
    at its resume, with the job's M4 still modal; that is no M5. A job
    whose window has fired nothing yet (a move at S0), held by the button
    and held by a pause-tier verdict, keeps its window through the hold:
    no unlit close, no disarm. The button's resume, and the cleared
    verdict's, run it on with no press."""
    for tag, by_verdict in (("unfired-button-hold", False), ("unfired-verdict-hold", True)):
        s = Session(tag, disarm_s=60, switches=SW_CLOSED)
        try:
            start_armed_move(s, tag, "G1 X8 F60 S0")
            time.sleep(1.0)
            prompts = s.count(PROMPT) + s.count(RESUME_PROMPT)
            armed = s.armed_count()
            if by_verdict:
                s.set_verdict("BUTTON", fire_ok=False, hold=True, resume_ok=False)
            else:
                s.press_button()
            held_in_time(s, tag)
            time.sleep(1.5)
            read_avail(s.sock, s.log, 0.3)
            check(s.count(UNLIT) == 0 and s.disarmed_count() == 0,
                  "[%s] the hold closed a window that had not fired (unlit closes %d, disarms %d)"
                  % (tag, s.count(UNLIT), s.disarmed_count()))
            if by_verdict:
                s.set_verdict()                     # the verdict clears
            else:
                s.press_button()
            check(s.wait_state("Run", 5) is not None,
                  "[%s] the held job did not run on (state %s)" % (tag, s.state()))
            check(s.count(PROMPT) + s.count(RESUME_PROMPT) == prompts and s.armed_count() == armed,
                  "[%s] the resume asked for the button again" % tag)
            check(s.count(UNLIT) == 0 and s.disarmed_count() == 0,
                  "[%s] the resume closed the window" % tag)
            wait_idle(s.sock, s.log)
            send_line(s.sock, "M5", s.log)
        finally:
            s.close()
    print("PASS [unfired-hold]: a window that had fired nothing kept itself through a button "
          "hold and a verdict hold, and each resume ran on with no press")


def test_stop_byte_disarms():
    """Rule 31: grblHAL's stop byte (0x19) in the middle of a cut closes
    the window at the stop: the stop's deceleration ships no FIRE tick, the
    latch locks, and the next laser-on arms afresh. And a ^X in the middle
    of a cut has the latch locked before the alarm reaches the sender."""
    s = Session("stop-byte", disarm_s=60, dump=True, latch_log=True)
    try:
        armed = s.armed_count()
        send_line(s.sock, "M3 S1000", s.log)
        if s.armed_count() != armed + 1:
            fail("[stop-byte] M3 did not arm")
        s.send_raw("G1 X150 F6000")
        if not s.wait_state("Run", 5):
            fail("[stop-byte] the cut never reported Run")
        time.sleep(0.6)
        mark = s.dump_size()
        t_mark = time.monotonic()
        disarmed = s.disarmed_count()
        s.sock.sendall(b"\x19")
        t_end = time.monotonic() + 5
        while "".join(s.log).count(DISARMED) <= disarmed and time.monotonic() < t_end:
            read_avail(s.sock, s.log, 0.5, until=(DISARMED,))
        t_seen = time.monotonic()
        if "".join(s.log).count(DISARMED) <= disarmed:
            fail("[stop-byte] the stop byte left the window open")
        wait_idle(s.sock, s.log)
        lit = s.fire_ticks(mark)
        # What shipped between the mark and the gate's fall can be lit,
        # and so can the ship pass in flight then (the gate is sampled once
        # per pass, 10 ms). The controller sends the disarm line after the
        # gate falls, so the time this harness saw it bounds the first part
        # on a busy host too; 15 ms covers the pass. The 30 ms cap keeps
        # the judge never looser than 30 ms of ticks on a loaded host. A
        # stop whose deceleration plays lit is ~170 ms of FIRE ticks at
        # this feed.
        tick = re.search(r"(\d+) Hz machine tick", s.watch.text())
        if not tick:
            fail("[stop-byte] the controller did not log its machine tick")
        bound = int(int(tick.group(1)) * min(t_seen - t_mark + 0.015, 0.030))
        check(lit < bound, "[stop-byte] the stop's deceleration shipped %d FIRE ticks (bound %d)"
              % (lit, bound))
        check(s.latch_last() == "lock", "[stop-byte] the latch is not locked after the stop (%r)" % s.latch_last())
        armed = s.armed_count()
        send_line(s.sock, "M3 S1000", s.log)
        if s.armed_count() != armed + 1:
            fail("[stop-byte] the next M3 did not arm afresh: the window outlived the stop")

        s.send_raw("G1 X0 F6000")
        if not s.wait_state("Run", 5):
            fail("[stop-byte] the second cut never reported Run")
        time.sleep(0.3)
        s.sock.sendall(b"\x18")
        if read_avail(s.sock, s.log, 5.0, until=("ALARM:",)) != "ALARM:":
            fail("[stop-byte] ^X mid-cut raised no alarm")
        at_alarm = s.latch_last()
        check(at_alarm == "lock", "[stop-byte] the latch was %r when the alarm reached the sender" % at_alarm)
        if not s.wait_state("Alarm", 5):
            fail("[stop-byte] the reset did not land in Alarm (state %s)" % s.state())
        send_line(s.sock, "$X", s.log, tolerate_error=True)
        print("PASS [stop-byte]: the stop byte closed the window (%d FIRE ticks after it), the next "
              "M3 armed afresh, and a ^X had the latch locked before its alarm" % lit)
    finally:
        s.close()


def test_a_stop_in_the_button_wait():
    """Rule 31, inside an arm: grblHAL's stop while the button breathes
    ends the arm dark through the wait's own abort (the core's stop aborts
    the pump): no alarm, the latch locked, the parser at M5, and the next
    laser-on asks for its own press."""
    tag = "stop-in-arm"
    s = Session(tag, disarm_s=60, switches=SW_CLOSED, latch_log=True)
    try:
        prompts = s.count(PROMPT)
        s.send_raw("M4 S100")
        if not wait_for_new(s.log, PROMPT, prompts, 5, s.sock):
            fail("[%s] the M4 did not ask for the press" % tag)
        s.sock.sendall(b"\x19")
        wait_idle(s.sock, s.log)
        check("ALARM" not in "".join(s.log), "[%s] the stop raised an alarm" % tag)
        check(s.latch_last() == "lock", "[%s] the latch is %r after the stop" % (tag, s.latch_last()))
        mark = len(s.log)
        send_line(s.sock, "$G", s.log)
        gc = "".join(s.log[mark:])
        check(" M5" in gc, "[%s] the parser kept the job's laser-on after the stop: %r" % (tag, gc.strip()))
        prompts, armed = s.count(PROMPT), s.armed_count()
        s.send_raw("M4 S100")
        if not wait_for_new(s.log, PROMPT, prompts, 3, s.sock):
            fail("[%s] the next M4 did not ask for its own press" % tag)
        check(s.armed_count() == armed, "[%s] the next M4 armed before its press" % tag)
        s.press_button()
        if not wait_for_new(s.log, ARMED, armed, 5, s.sock):
            fail("[%s] the press did not arm the next job" % tag)
        send_line(s.sock, "M5", s.log)
        print("PASS [%s]: a stop in the button wait ended the arm dark with no alarm, and the next "
              "M4 asked for its own press" % tag)
    finally:
        s.close()


def test_an_operator_pause_outlives_a_cooling_hold():
    """Rule 36: an operator's pause inside a cooling hold is the
    operator's. A lit cut held by a pause-tier verdict, the sender's !
    while it is held, then the verdict clears: the job stays held, dark,
    and the operator's ~ resumes it. Then rule 35 on the resumed cut, its
    window open: held again, "~!" in one packet leaves it held, dark (the
    core reads a cycle start and a feed hold that come together in a held
    job as a resume; the controller withdraws the pending start when the
    hold comes)."""
    tag = "pause-in-cooling-hold"
    s = Session(tag, disarm_s=60, switches=SW_CLOSED, dump=True)
    try:
        arm_by_press(s, tag)
        send_line(s.sock, "G1 X5 F60", s.log)
        time.sleep(1.0)
        s.set_verdict("OVERTEMP", fire_ok=False, hold=True, resume_ok=False)
        end = time.monotonic() + 6
        while time.monotonic() < end and not s.state().startswith("Hold:0"):
            time.sleep(0.1)
        if not s.state().startswith("Hold:0"):
            fail("[%s] the verdict never completed its hold (state %s)" % (tag, s.state()))
        s.sock.sendall(b"!")
        read_avail(s.sock, s.log, 0.5)
        mark = s.dump_size()
        s.set_verdict()
        read_avail(s.sock, s.log, 1.2)
        st, lit = s.state(), s.fire_ticks(mark)
        check(st.startswith("Hold") and lit == 0,
              "[%s] the clean verdict resumed the job the operator paused: state %s, %d FIRE ticks"
              % (tag, st, lit))
        s.sock.sendall(b"~")
        end = time.monotonic() + 3
        while time.monotonic() < end and s.state().startswith("Hold"):
            read_avail(s.sock, s.log, 0.1)
        check(not s.state().startswith("Hold"),
              "[%s] the operator's ~ did not resume the job (state %s)" % (tag, s.state()))
        # Rule 35 on the resumed cut, its window open: held again, then
        # "~!" in one packet leaves it held, dark.
        s.sock.sendall(b"!")
        end = time.monotonic() + 5
        while time.monotonic() < end and not s.state().startswith("Hold:0"):
            time.sleep(0.1)
        if not s.state().startswith("Hold:0"):
            fail("[pause-wins] the job never completed its hold (state %s)" % s.state())
        mark = s.dump_size()
        s.sock.sendall(b"~!")
        read_avail(s.sock, s.log, 1.0)
        st, lit = s.state(), s.fire_ticks(mark)
        check(st.startswith("Hold") and lit == 0,
              "[pause-wins] '~!' in one packet resumed the held job: state %s, %d FIRE ticks" % (st, lit))
        s.sock.sendall(b"\x18")
        print("PASS [%s]: the clean verdict left the operator's pause standing (0 FIRE ticks), and ~ "
              "resumed the job" % tag)
        print("PASS [pause-wins]: '~!' in one packet left the held job held (%s, 0 FIRE ticks)" % st)
    finally:
        s.close()


def test_web_home_disarms_before_the_runner():
    """Rule 33: a web-service home started inside an open window closes the
    window before its runner starts: the runner finds the latch locked."""
    tag = "web-home-disarms"
    work = tempfile.mkdtemp(prefix="laser-lifecycle-home-", dir=tmpfs_dir())
    seen = os.path.join(work, "latch-at-start")
    s = Session(tag, disarm_s=60, latch_log=True, conf_extra="homing_mode = gfcloud\n")
    try:
        cmd = "tail -n 1 %s > %s; exit 1" % (s.latch_log, seen)
        with open(os.path.join(s.workdir, "forgefirm.conf"), "a") as f:
            f.write("gfcloud_home_cmd = %s\n" % cmd)
        send_line(s.sock, "M3 S100", s.log)
        check(s.latch_last() == "unlock", "[%s] the window did not unlock the latch" % tag)
        s.send_raw("$H")
        end = time.monotonic() + 8
        while not os.path.exists(seen) and time.monotonic() < end:
            read_avail(s.sock, s.log, 0.2)
        if not os.path.exists(seen):
            fail("[%s] the homing runner never started" % tag)
        time.sleep(0.2)
        with open(seen) as f:
            at_start = f.read().strip()
        check(at_start == "lock", "[%s] the runner started with the latch %r" % (tag, at_start))
        read_avail(s.sock, s.log, 1.0)
        print("PASS [%s]: the web-service home's runner started with the latch locked" % tag)
    finally:
        s.close()
        shutil.rmtree(work, ignore_errors=True)


def test_the_acknowledgment_is_the_windows_own():
    """Rule 34: the window's acknowledgment is its own, end to end. With
    the report channel's stand-in (Engine), which takes the acknowledgment
    off at a report that opens a window and gives it back 1 s later, the
    window opens only once the engine has given it its own acknowledgment,
    never on the one on file when it was reported."""
    tag = "own-ack"
    grant = 1.0
    engine = Engine(grant)
    s = Session(tag, disarm_s=30, engine=engine)
    took = []

    def arm_time(start, what):
        armed = s.armed_count()
        t0 = time.monotonic()
        start()
        if not wait_for_new(s.log, ARMED, armed, 8, s.sock):
            fail("[%s] %s: the window never opened" % (tag, what))
        took.append((what, time.monotonic() - t0))
        # The engine gives the acknowledgment back TAKE_S + grant after the
        # report; a window on the last one opens at the first verdict read.
        check(took[-1][1] >= Engine.TAKE_S + 0.5 * grant,
              "[%s] %s: the window opened %.2f s after its laser-on, before the engine's "
              "acknowledgment of it (%.1f s)" % (tag, what, took[-1][1], Engine.TAKE_S + grant))

    try:
        arm_time(lambda: s.send_raw("M3 S100"), "the first window")
        wait_idle(s.sock, s.log)
        send_line(s.sock, "M5", s.log)
        print("PASS [%s]: the window waited for its own acknowledgment: %s"
              % (tag, ", ".join("%s %.2f s" % (w, t) for w, t in took)))
    finally:
        s.close()
        engine.close()


def main():
    if not os.path.isfile(BIN):
        fail("controller binary not found at %s" % BIN)
    for case in (test_stop_byte_disarms,
                 test_a_stop_in_the_button_wait,
                 test_an_operator_pause_outlives_a_cooling_hold,
                 test_web_home_disarms_before_the_runner,
                 test_the_acknowledgment_is_the_windows_own,
                 test_an_unfired_window_survives_its_hold,
                 test_stalled_job_does_not_run_on_dark,
                 test_manual_home_closes_the_window,
                 test_the_power_settings_wait_for_the_window,
                 test_window_does_not_outlive_its_job,
                 test_rearm_waits_for_the_engine,
                 test_resume_under_a_pause_verdict_stays_held,
                 test_a_held_job_with_63_typed_closes_its_window,
                 test_a_verdict_hold_with_63_typed_closes_its_window,
                 test_an_m6_parks_no_job,
                 test_a_resume_inside_the_grace_is_not_delayed_past_it,
                 test_m53_p0_is_refused,
                 test_a_resume_in_a_verdict_hold_is_refused,
                 test_a_cut_that_starts_under_a_pause_verdict_is_dark,
                 test_sender_change_during_rearm_cancels,
                 test_status_files,
                 test_laser_keys_reload,
                 test_sender_change_holds_and_rearms,
                 test_rx_overrun_aborts,
                 test_resume_after_grace,
                 test_button_wait_arms,
                 test_lid_open_in_wait,
                 test_button_pause_resume,
                 test_lid_cancels_and_returns,
                 test_pause_then_lid_cancel_returns_to_the_job_start,
                 test_cancel_and_abort,
                 test_homing_abort_keeps_z_hold,
                 test_lid_cancel_from_hold,
                 test_lid_policy_hold,
                 test_sigterm_mid_job):
        run_case(case)
    print("PASS: the armed-window lifecycle holds")


if __name__ == "__main__":
    main()
