#!/usr/bin/env python3
# Copyright 2026 514 LLC d/b/a OpenGlow
# Written by Scott Wiederhold
# https://community.openglow.org
# SPDX-License-Identifier:    MIT
"""Host-side verification of the M-codes an extension package answers.

Runs the native grblHAL_glowforge binary in null-sink mode, with the
scripted sender and the port client of ctlport_test.py standing in for a
sender and for the machine daemon:

  1. the table: the port's mcodes op takes "-" or numbers from M160 to
     M179, each once, the whole range included, and refuses every other
     form, leaving the table as it was
  2. a number nothing answers is an unsupported command where the line is
     parsed (error:20), and so is every number outside the table; a G49
     with a decimal (G49.1) is a value that is not an integer (error:23)
  3. an answered M-code is a barrier: sent right behind a move, it is
     named only once the planner has drained (the head at the move's
     end); the sender's line waits for its ok,
     the port's state names the M-code with its P, Q and R words and its
     seq, the head does not move, a port jog is refused (busy:mcode), and
     the answer lets the line finish with a [MSG:] of its words; a second
     answer, or one under another seq, is stale, and one out of form is
     refused
  4. an answer that says the work was not done holds the job with a
     [MSG:] of its words, and a cycle start resumes it
  5. a soft reset ends the wait at once, and the controller answers the
     next line
  6. no answer in GFMCODE_WAIT_S holds the job: 5 s in the host build
     (configured with -DGFMCODE_WAIT_S=5.0, as grblHAL-glowforge's CI
     does; the image keeps 30 s), longer than any case here waits at a
     barrier on purpose
  7. the kernel's drain: with a stand-in kernel that plays 1.5 s past
     the last shipped byte (GFSINK_DRAIN_MS), the M-code is named only
     once that tail has played
  8. the barrier is dark: under an open armed window with M3 S500, a job
     waiting at an M-code ships no FIRE tick, the window stays open across
     the wait, and the next laser move fires again
  9. an answer's lens move (mcode_result <seq> move <z>): the lens goes to
     machine Z <z> with X and Y where they were before the line gets its
     ok, and a relative move after it leaves Z there; an axis word, an
     I, J or K, a G28 or a G30 on a package's M-code line is error:31; a Z outside the lens's range holds
     the job with the lens where it was and no alarm; with the lens under
     way a port jog is refused (busy:mcode) and a feed hold holds the job
     until the resume; a form that is no number is refused
 10. a cooling verdict that turns to a hold during a lens move loses none
     of the lines queued behind the M-code; a lens move inside the armed
     window is not made: the job is held, and no step and no FIRE tick ship
 11. the lid opening with the lens under way cancels the job as it does
     under any move: nothing behind the M-code runs, and the lens returns
     to the job's start

Usage: mcode_test.py [path/to/grblHAL_glowforge]
       (a build configured with -DGFMCODE_WAIT_S=5.0)
"""
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ctlport_test as ct  # noqa: E402

fail = ct.fail
WAIT_S = 5.0            # the host build's GFMCODE_WAIT_S
GRID = 0.18             # mm: just over half a lens step (0.342 mm)
LONG_UP_MM = 1.9        # above the lens's reference, inside its travel: the far end of a long lens move


def send_nowait(s, line):
    """A sender line whose response is not waited for; the count before it."""
    n = s.sender.count()
    s.sender.sock.sendall((line + "\n").encode())
    return n


def wait_pending(s, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        st = s.port.state()
        if st.get("mcode"):
            return st
        time.sleep(0.05)
    fail("no M-code waits in the port's state: %r" % s.port.state())


def test_table(s):
    if s.port.state().get("mcode", "missing") is not None:
        fail("[table] the state carries no mcode null when nothing waits: %r" % s.port.state())
    for good in ("-", ",".join(str(n) for n in range(160, 180)), "160", "160,179,165"):
        r = s.port.request("mcodes " + good)
        if r != "ok":
            fail("[table] mcodes %s -> %r" % (good, r))
    # one form per refusal: out of range, twice, a separator with nothing
    # after it, not a number, and nothing at all
    for bad in ("159", "160,160", "160,", ",160", ""):
        r = s.port.request("mcodes " + bad)
        if r != "error:invalid":
            fail("[table] mcodes %r -> %r, not error:invalid" % (bad, r))
    # the refusals left the last good table: 160, 179 and 165
    n = send_nowait(s, "M165")
    m = wait_pending(s)["mcode"]
    if m.get("code") != 165:
        fail("[table] a refused list changed the table: %r" % m)
    s.port.request("mcode_result %d ok" % m["seq"])
    end = time.monotonic() + 3
    while s.sender.count() == n and time.monotonic() < end:
        time.sleep(0.02)
    if s.sender.responses[n:n + 1] != ["ok"]:
        fail("[table] M165 got %r" % s.sender.responses[n:])
    print("PASS [table]: the port takes '-' and numbers from M160 to M179, the whole range; a form "
          "of each refusal is refused, the table left as it was")


def test_unanswered(s):
    s.port.request("mcodes 160")
    # The core holds a parser error against every later block until an empty
    # line (the sync) or a reset: after an unsupported command a job halts.
    for line in ("M161", "M179", "M159", "M180 P1"):
        r = s.sender.send(line)
        if r != "error:20":
            fail("[unanswered] %s with only M160 answered got %r, not error:20" % (line, r))
        s.sender.send("")
    s.port.request("mcodes -")
    r = s.sender.send("M160")
    if r != "error:20":
        fail("[unanswered] M160 with nothing answered got %r" % r)
    s.sender.send("")
    # A G-code number with a decimal that the parser does not define.
    r = s.sender.send("G49.1")
    if r != "error:23":
        fail("[unanswered] G49.1 got %r, not error:23 (a G49 with a decimal)" % r)
    s.sender.send("")
    print("PASS [unanswered]: a number nothing answers is error:20 where it is parsed; "
          "G49.1 is error:23")


def test_answered(s):
    s.port.request("mcodes 160,161")
    s.sender.send("G91")
    x_start = s.port.state()["mpos"][0]
    # The move and the M-code back to back: the M-code is named only once
    # the planner has drained, with the head at the move's end.
    s.sender.send("G1 X20 F1200")
    n = send_nowait(s, "M160 P2 Q3.5 R-1")
    st = wait_pending(s)
    m = st["mcode"]
    if m.get("code") != 160 or m.get("words") != {"P": 2, "Q": 3.5, "R": -1} or not m.get("seq"):
        fail("[answered] the state names %r" % m)
    if abs(st["mpos"][0] - (x_start + 20)) > 0.01:
        fail("[answered] the M-code was named with the move before it still under way: X %.3f, not %.3f"
             % (st["mpos"][0], x_start + 20))
    x0 = st["mpos"]
    time.sleep(1.0)
    st2 = s.port.state()
    if st2["mpos"] != x0 or st2["state"] != "Idle":
        fail("[answered] the head moved or the state is %s while the job waits: %r -> %r"
             % (st2["state"], x0, st2["mpos"]))
    if s.sender.count() != n:
        fail("[answered] the M-code line got its response before the answer: %r" % s.sender.responses[n:])
    r = s.port.request("jog G91 X1 F600")
    if r != "busy:mcode":
        fail("[answered] a port jog while the job waits -> %r, not busy:mcode" % r)
    for bad in ("mcode_result %d maybe" % m["seq"], "mcode_result x ok", "mcode_result 0 ok",
                "mcode_result %d ok [bracket]" % m["seq"], "mcode_result %d ok %s" % (m["seq"], "w" * 97)):
        r = s.port.request(bad)
        if r not in ("error:invalid", "error:stale"):
            fail("[answered] %r -> %r" % (bad, r))
    if s.port.request("mcode_result %d ok" % (m["seq"] + 7)) != "error:stale":
        fail("[answered] an answer under another seq was taken")
    if s.port.state().get("mcode") is None:
        fail("[answered] a refused answer ended the wait")
    r = s.port.request("mcode_result %d ok all set" % m["seq"])
    if r != "ok":
        fail("[answered] the answer -> %r" % r)
    end = time.monotonic() + 3
    while s.sender.count() == n and time.monotonic() < end:
        time.sleep(0.02)
    if s.sender.responses[n:n + 1] != ["ok"]:
        fail("[answered] the M-code line got %r after the answer" % s.sender.responses[n:])
    if not s.sender.saw("M160: done: all set"):
        fail("[answered] the sender got no [MSG:] of the answer's words")
    if s.port.request("mcode_result %d ok" % m["seq"]) != "error:stale":
        fail("[answered] a second answer was taken")
    if s.port.state().get("mcode") is not None:
        fail("[answered] the state still names an M-code")
    if s.sender.send("G0 X-20") != "ok":
        fail("[answered] the job did not go on")
    print("PASS [answered]: sent behind a move, the M-code was named at the move's end; the line "
          "waited for the answer with the head still and a port jog refused; the state named M160 "
          "with P, Q and R; the answer let it go on with its words")


def test_fail_holds(s):
    s.sender.wait_state("Idle")
    n = send_nowait(s, "M161")
    m = wait_pending(s)["mcode"]
    s.port.request("mcode_result %d fail the exhaust did not start" % m["seq"])
    end = time.monotonic() + 3
    while s.sender.count() == n and time.monotonic() < end:
        time.sleep(0.02)
    s.sender.wait_state("Hold", timeout=5)
    if not s.sender.saw("M161: the exhaust did not start: the job is held"):
        fail("[fail] the sender got no [MSG:] of why the job is held")
    want = '"indication":{"lamp":"act","why":"mcode"}'
    text, end = "", time.monotonic() + 8
    while want not in text and time.monotonic() < end:
        try:
            with open(os.path.join(s.workdir, "grbl.state")) as f:
                text = f.read()
        except OSError:
            text = ""
        time.sleep(0.1)
    if want not in text:
        fail("[fail] the published state does not say the job is held at an M-code: %s" % text.strip())
    s.sender.realtime(b"~")
    s.sender.wait_state("Idle", timeout=5)
    if s.sender.send("G0 X1") != "ok":
        fail("[fail] the job did not go on after the resume")
    print("PASS [fail]: an answer that the work was not done held the job with its words, the published "
          "state naming the M-code; a cycle start resumed it")


def test_reset_ends_wait(s):
    s.sender.wait_state("Idle")
    send_nowait(s, "M160")
    wait_pending(s)
    t0 = time.monotonic()
    s.sender.realtime(b"\x18")
    end = time.monotonic() + 3
    while time.monotonic() < end and s.port.state().get("mcode") is not None:
        time.sleep(0.02)
    dt = time.monotonic() - t0
    if s.port.state().get("mcode") is not None:
        fail("[reset] the wait outlived a soft reset")
    time.sleep(0.5)
    s.sender.send("$X")
    if s.sender.send("G0 X1") != "ok":
        fail("[reset] the controller did not answer after the reset")
    print("PASS [reset]: a soft reset ended the wait in %.2f s" % dt)


def test_timeout_holds(s):
    s.port.request("mcodes 160")
    s.sender.wait_state("Idle")
    t0 = time.monotonic()
    send_nowait(s, "M160")
    wait_pending(s)
    s.sender.wait_state("Hold", timeout=WAIT_S + 5)
    dt = time.monotonic() - t0
    if dt < WAIT_S - 0.1:
        fail("[timeout] the job was held after %.1f s, not after the wait" % dt)
    if not s.sender.saw("M160 had no answer from its extension"):
        fail("[timeout] the sender got no [MSG:] of the timeout")
    s.sender.realtime(b"~")
    s.sender.wait_state("Idle", timeout=5)
    print("PASS [timeout]: with no answer the job was held after %.1f s, and resumed" % dt)


def test_drain():
    """The kernel's drain: a stand-in kernel that plays 1.5 s past the last
    shipped byte (GFSINK_DRAIN_MS), and the M-code named only once it has."""
    s = ct.Session(env_extra={"GFSINK_DRAIN_MS": "1500"})
    try:
        s.port.request("mcodes 160")
        s.sender.send("G91")
        x_start = s.port.state()["mpos"][0]
        s.sender.send("G1 X5 F1200")
        n = send_nowait(s, "M160")
        t_done = t_named = None
        end = time.monotonic() + 10
        while time.monotonic() < end and t_named is None:
            st = s.port.state()
            now = time.monotonic()
            if t_done is None and abs(st["mpos"][0] - (x_start + 5)) < 0.01:
                t_done = now
            if st.get("mcode"):
                t_named = now
            time.sleep(0.02)
        if t_named is None:
            fail("[drain] the M-code was never named: %r" % s.port.state())
        if t_done is None or t_named - t_done < 1.0:
            fail("[drain] the M-code was named %s after the move's last step, before the kernel played "
                 "its 1.5 s tail" % ("%.2f s" % (t_named - t_done) if t_done else "before or at once"))
        s.port.request("mcode_result %d ok" % st["mcode"]["seq"])
        end = time.monotonic() + 3
        while s.sender.count() == n and time.monotonic() < end:
            time.sleep(0.02)
        if s.sender.responses[n:n + 1] != ["ok"]:
            fail("[drain] M160 got %r after the answer" % s.sender.responses[n:])
        print("PASS [drain]: the M-code was named %.2f s after the move's last step, once the kernel "
              "had played what was shipped" % (t_named - t_done))
    finally:
        s.close()


def test_dark():
    s = ct.Session(laser=True)
    try:
        s.port.request("mcodes 160")
        s.sender.send("G91")
        s.sender.send("M3 S500")
        s.sender.send("G1 X10 F1500")
        s.sender.wait_state("Idle")
        time.sleep(0.5)
        if not s.sender.saw("laser armed"):
            fail("[dark] the laser line did not arm: the case would prove nothing")
        steps0, fire0 = s.ticks()
        if fire0 == 0:
            fail("[dark] the armed G1 shipped no FIRE tick: the dump cannot see emission")
        send_nowait(s, "M160")
        m = wait_pending(s)["mcode"]
        time.sleep(3.0)
        steps1, fire1 = s.ticks()
        s.port.request("mcode_result %d ok" % m["seq"])
        time.sleep(0.3)
        s.sender.send("G1 X5 F1500")
        s.sender.wait_state("Idle")
        time.sleep(0.5)
        steps2, fire2 = s.ticks()
        if fire1 != fire0 or steps1 != steps0:
            fail("[dark] the job waiting at M160 under M3 S500 shipped %d FIRE ticks and %d steps"
                 % (fire1 - fire0, steps1 - steps0))
        if s.sender.saw("laser disarmed"):
            fail("[dark] the armed window closed across the wait")
        if fire2 <= fire1:
            fail("[dark] the laser move after the answer shipped no FIRE: the case would prove nothing")
        print("PASS [dark]: 3 s waiting at M160 under an open window with M3 S500 shipped no FIRE tick "
              "and no step; the window stayed open and the next move fired (%d ticks)" % (fire2 - fire1))
    finally:
        s.close()


def answer(s, n, line):
    """The port's answer to the M-code that waits, then the sender line's response."""
    r = s.port.request(line)
    if r != "ok":
        fail("%r -> %r" % (line, r))
    end = time.monotonic() + 8
    while s.sender.count() == n and time.monotonic() < end:
        time.sleep(0.02)


def dones(s):
    """How many times the sender was told an M-code was done."""
    return sum("M160: done" in line for line in s.sender.other)


def settled(s):
    s.sender.wait_state("Idle")
    return s.port.state()["mpos"]


def test_move():
    s = ct.Session(name="mcode-move", state_files={"lens.home": "edge 0 3 3\n"})
    try:
        s.port.request("mcodes 160")
        s.sender.send("G91")
        x0, y0, z0 = settled(s)[:3]
        z1 = round(z0 - 0.3, 3)
        # Nothing on a package's M-code line moves the head: an axis word,
        # an I, J or K, a G28 or a G30 is refused where the line is parsed.
        for line in ("M160 X5", "M160 G2 I5 F600", "M160 G28", "M160 G30"):
            r = s.sender.send(line)
            if r != "error:31" or s.port.state().get("mcode") is not None:
                fail("[move] %s -> %r, the state %r" % (line, r, s.port.state().get("mcode")))
            s.sender.send("")       # the sync that ends the core's hold on the error
        n = send_nowait(s, "M160")
        m = wait_pending(s)["mcode"]
        for bad in ("move", "move ", "move x", "move nan", "move 1.0x"):
            r = s.port.request("mcode_result %d %s" % (m["seq"], bad))
            if r != "error:invalid":
                fail("[move] %r -> %r, not error:invalid" % (bad, r))
        answer(s, n, "mcode_result %d move %.3f" % (m["seq"], z1))
        if s.sender.responses[n:n + 1] != ["ok"]:
            fail("[move] the line got %r after a lens move" % s.sender.responses[n:])
        x, y, z = settled(s)[:3]
        # The lens stands on its step grid: within half a step of what was asked.
        if abs(z - z1) > GRID or abs(x - x0) > 0.001 or abs(y - y0) > 0.001:
            fail("[move] after move %.3f the head is at %.3f %.3f %.3f (from %.3f %.3f %.3f)"
                 % (z1, x, y, z, x0, y0, z0))
        # The parser holds the lens where the answer put it: a relative
        # move after it leaves Z there.
        s.sender.send("G1 X5 F1200")
        x, y, z = settled(s)[:3]
        if abs(z - z1) > GRID or abs(x - (x0 + 5)) > 0.01:
            fail("[move] G91 G1 X5 after the lens move: X %.3f Z %.3f, not X %.3f Z %.3f" % (x, z, x0 + 5, z1))
        # Outside the lens's range: held, nothing moved, no alarm.
        n = send_nowait(s, "M160")
        m = wait_pending(s)["mcode"]
        done = dones(s)
        if s.port.request("mcode_result %d move 50" % m["seq"]) != "ok":
            fail("[move] the answer with Z50 was not taken")
        s.sender.wait_state("Hold", timeout=5)
        if abs(s.port.state()["mpos"][2] - z1) > GRID or dones(s) != done:
            fail("[move] a refused lens move: Z %.3f, and %d report(s) that the M-code was done"
                 % (s.port.state()["mpos"][2], dones(s) - done))
        s.sender.realtime(b"~")
        s.sender.wait_state("Idle", timeout=5)
        # A long lens move: a port jog is refused while the lens is under
        # way, a feed hold holds the job, and a resume lets it go on.
        z3 = round(z0 + LONG_UP_MM, 3)
        n = send_nowait(s, "M160")
        m = wait_pending(s)["mcode"]
        if s.port.request("mcode_result %d move %.3f" % (m["seq"], z3)) != "ok":
            fail("[move] the long lens move was not taken")
        time.sleep(0.1)
        r = s.port.request("jog G91 X1 F600")
        s.sender.realtime(b"!")
        if r != "busy:mcode":
            fail("[move] a port jog with the lens under way -> %r, not busy:mcode" % r)
        s.sender.wait_state("Hold", timeout=5)
        time.sleep(0.5)
        if s.sender.count() != n:
            fail("[move] the line got %r under a feed hold sent with the lens under way" % s.sender.responses[n:])
        # A resume sent before the hold has come to rest is not taken:
        # it is sent until the line answers.
        end = time.monotonic() + 10
        while s.sender.count() == n and time.monotonic() < end:
            s.sender.realtime(b"~")
            time.sleep(0.5)
        if s.sender.responses[n:n + 1] != ["ok"] or abs(settled(s)[2] - z3) > GRID:
            fail("[move] after the resume the line got %r and the lens is at Z%.3f, not Z%.3f"
                 % (s.sender.responses[n:], s.port.state()["mpos"][2], z3))
        if s.sender.send("G0 X-5") != "ok":
            fail("[move] the job did not go on")
        print("PASS [move]: the answer's lens move put Z at %.3f with X and Y still, and a relative move "
              "after it left Z there; an axis word, an I, G28 and G30 are error:31; Z50 held the job with the lens where it was; "
              "with the lens under way a port jog was refused and a feed hold held the job until the "
              "resume" % z1)
    finally:
        s.close()


def test_move_armed():
    s = ct.Session(laser=True, name="mcode-move-armed", state_files={"lens.home": "edge 0 3 3\n"})
    try:
        s.port.request("mcodes 160")
        s.sender.send("G91")
        z0 = s.port.state()["mpos"][2]
        # Before the window opens, with a cooling verdict that turns to a
        # hold while the lens moves: every line queued behind the M-code
        # gets its response.
        n = s.sender.count()
        s.sender.sock.sendall(b"M160\nG0 X1\nG0 X1\nG0 X1\n")
        m = wait_pending(s)["mcode"]
        s.stop.set()
        s.pub.join()
        if s.port.request("mcode_result %d move %.3f" % (m["seq"], z0 + LONG_UP_MM)) != "ok":
            fail("[move-armed] the lens move was not taken")
        with open(os.path.join(s.workdir, "cooling.state"), "w") as f:
            f.write('{"ts_mono":%.3f,"fire_ok":true,"verdict":"HOLD","hold":true,"resume_ok":false,'
                    '"armed":true,"reason":"test hold"}' % time.clock_gettime(time.CLOCK_MONOTONIC))
        time.sleep(1.0)
        s.stop.clear()
        s.pub = ct.threading.Thread(target=ct.publish_verdicts,
                                    args=(os.path.join(s.workdir, "cooling.state"), s.stop), daemon=True)
        s.pub.start()
        end = time.monotonic() + 15
        while s.sender.count() < n + 4 and time.monotonic() < end:
            s.sender.realtime(b"~")
            time.sleep(0.5)
        if s.sender.responses[n:] != ["ok"] * 4:
            fail("[move-armed] M160 and three lines behind it, a hold verdict during the lens move: %r"
                 % s.sender.responses[n:])
        s.sender.wait_state("Idle")
        # Inside the armed window the lens move is not made.
        s.sender.send("M3 S500")
        s.sender.send("G1 X10 F1500")
        s.sender.wait_state("Idle")
        time.sleep(0.5)
        if not s.sender.saw("laser armed"):
            fail("[move-armed] the laser line did not arm: the case would prove nothing")
        z1 = s.port.state()["mpos"][2]
        steps0, fire0 = s.ticks()
        n = send_nowait(s, "M160")
        m = wait_pending(s)["mcode"]
        answer(s, n, "mcode_result %d move %.3f" % (m["seq"], z1 - 0.7))
        s.sender.wait_state("Hold", timeout=5)
        time.sleep(1.0)
        steps1, fire1 = s.ticks()
        if steps1 != steps0 or fire1 != fire0 or abs(s.port.state()["mpos"][2] - z1) > 0.001:
            fail("[move-armed] a lens move inside the armed window shipped %d steps and %d FIRE ticks, Z %.3f -> %.3f"
                 % (steps1 - steps0, fire1 - fire0, z1, s.port.state()["mpos"][2]))
        print("PASS [move-armed]: a hold verdict during a lens move lost none of the three lines queued "
              "behind the M-code; inside the armed window the lens move was not made: the job was held "
              "with no step and no FIRE tick")
    finally:
        s.close()


SW_LID_CLOSED = 1 << 3      # the EV_SW word of the switch stand-in (GF_SWITCH_FILE): lid closed
SW_LID_OPEN = 0


def test_move_lid():
    sw = os.path.join(tempfile.mkdtemp(prefix="mcode-sw-"), "switches")

    def switches(word):
        with open(sw + ".tmp", "w") as f:
            f.write("%d\n" % word)
        os.replace(sw + ".tmp", sw)
    switches(SW_LID_CLOSED)
    s = ct.Session(name="mcode-move-lid", state_files={"lens.home": "edge 0 3 3\n"},
                   env_extra={"GF_SWITCH_FILE": sw})
    try:
        s.port.request("mcodes 160")
        s.sender.send("G91")
        z0 = settled(s)[2]
        n = s.sender.count()
        s.sender.sock.sendall(b"M160\nG0 X1\nG0 X1\n")
        m = wait_pending(s)["mcode"]
        if s.port.request("mcode_result %d move %.3f" % (m["seq"], z0 + LONG_UP_MM)) != "ok":
            fail("[move-lid] the lens move was not taken")
        time.sleep(0.1)
        switches(SW_LID_OPEN)
        end = time.monotonic() + 15
        while not s.sender.saw("returned to the job start") and time.monotonic() < end:
            time.sleep(0.1)
        s.sender.wait_state("Idle")
        st = s.port.state()
        if not s.sender.saw("lid opened - job canceled") or dones(s) or s.sender.responses[n:] or st["state"] != "Idle" \
                or abs(st["mpos"][2] - z0) > 0.001 or abs(st["mpos"][0]) > 0.001 or st.get("mcode"):
            fail("[move-lid] the lid opened with the lens under way: responses %r, state %r"
                 % (s.sender.responses[n:], st))
        print("PASS [move-lid]: the lid opening with the lens under way canceled the job: the M-code and "
              "the two lines behind it got no ok, and the lens returned to the job's start")
    finally:
        s.close()
        shutil.rmtree(os.path.dirname(sw), ignore_errors=True)


def main():
    if not os.path.exists(ct.BIN):
        fail("no controller binary at %s" % ct.BIN)
    s = ct.Session()
    try:
        test_table(s)
        test_unanswered(s)
        test_answered(s)
        test_fail_holds(s)
        test_reset_ends_wait(s)
        test_timeout_holds(s)
    finally:
        s.close()
    test_drain()
    ct.run_case(test_dark)      # armed: a host starve runs it once more
    test_move()
    ct.run_case(test_move_armed)
    test_move_lid()
    print("ALL PASS")


if __name__ == "__main__":
    main()
