#!/usr/bin/env python3
# Copyright 2026 514 LLC d/b/a OpenGlow
# Written by Scott Wiederhold
# https://community.openglow.org
# SPDX-License-Identifier:    MIT
"""Host-side verification of the laser pulse-stream emission.

Runs the native grblHAL_glowforge binary in null-sink mode with
GFSINK_DUMP capturing the shipped byte stream, drives small laser jobs
over TCP, then checks the dumps against the kernel feeder contract:

  1. a power byte (bit 7) leads the stream, before any tick byte
  2. no two consecutive power bytes (the SDMA script drops the second)
  3. the first FIRE bit (0x10) comes after a nonzero power byte
  4. power values match the S words through the core's mapping, floor
     included ($30=1000, $31=0, $35 = the board's floor), and no duty
     under FIRE falls below that floor
  5. FIRE only spans the cutting moves: none before the job, none during
     the G0 return, none at the tail
  6. step accounting survives the insertions: X returns to net zero and
     peaks at the programmed 10 mm
  7. termination: every stream ends with FIRE clear, including an M3
     (constant-power) job whose core never issues a laser-off update -
     the stream must never lean on the kernel's end-of-data backstop
  8. no FIRE bit ever rides a zero-step gap: a stepless run of stream
     bytes carrying FIRE longer than any legitimate between-step
     interval is a stationary dwell burn, and so is a FIRE tick deeper
     into a stepless run than that interval, however it is spaced (the
     density dither masks a stale fire state into bursts split by dark
     ticks, so FIRE continuity says nothing under it; depth does)
  9. rules 7-8 hold across rapid cycle stop/start churn (planner-starve
     shaped jobs), where the FIRE state of the previous cycle must not
     leak into the idle-gap pad bytes
 10. a power ladder fires every rung at the duty commanded for it: no
     FIRE tick rides a duty that was never commanded (a fire bit reaching
     the stream ahead of the rung's power byte would fire at a duty left
     from before it: the previous rung's, or the zero duty a run start
     resets the hardware to), and the
     fire ticks divide evenly across the rungs, which is what fails if a
     rung's opening ticks carry the previous rung's duty
 11. under the density dose model no level ever reaches PWMSAR: every
     power byte carries full duty (one still leads each kernel run)
 12. density matches the level the core commanded, rung by rung, each
     rung lit for its whole length, and no burst is longer than the base
     period
 13. the model is a mask and never a source: run the same job under both
     models and every FIRE tick of the density run is a FIRE tick of the
     analog run, on an identical motion grid
 15. the minimum pulse width holds: no emitted burst is shorter than
     laser_pulse_min_ticks, and the levels too faint to fill it still
     render their exact average density - the debt is carried, so a low
     level becomes fewer full-width pulses rather than stubs
 14. a laser state change made while the stream is idle survives to the
     next run: a standalone S word between moves, from a sender slow
     enough to drain the planner, must still cut at the level it asked
     for rather than dark or at a stale level (judged under the shipped
     density model, where the level is the FIRE density), and over the
     whole move: a level applied late shows as a lit span shorter than
     the move
 16. and the off transition survives the same way: an M5 executed with
     the planner drained and the kernel run over must darken the rapids
     that follow it, and a bare G0 sent with the spindle off must ship
     dark under the density dose model - the stream's wanted fire state is
     the only thing those moves consult, and a stale true there lights
     the next run at the last level (full duty under density)
 17. and a job's first cut at the level the previous job ended at
     fires: S is modal across M2, the core records the level a set_state
     carries and skips the per-segment update while it is unchanged, so
     the M3 that opens the next job is the only thing that can light its
     first move - set_state must push the whole state, fire included,
     never the duty alone
 22. a jog never fires, whatever the modal spindle says: M3 S1000 with
     the window open and then jogs from Idle (a sender's Fire button plus
     its Move panel) ship every jog tick dark, and the cut after them lit
 23. the corner rolloff shapes against the executing block's own S: two
     cuts at S300 and S1000 queued together render the S300 cruise at the
     S300 density however far ahead the parser has read
 18. the floor is derived, never typed: $35 is loaded from the floor
     key at every precompute, so a $35 typed by the sender is
     overwritten - the ladder renders through the key's floor, and the
     arm report names the model, the floor and the curve in force;
     read with $$ on the fresh controller and again after the arm, $31
     is 0 (the floor, not $31, sets the bottom of the S range) and $35
     is the board's floor, landing at PWMSAR_FLOOR_MIN or above
 19. the dose curve's mapping of S onto delivered light is
     laser_arm_test.c case P's, and the rolloff reference run (rule 23)
     pins one point of it end to end: the S300 cruise renders the density
     the curve maps 30 % light onto; every laser session but the rolloff
     ones (rules 20 and 23) and the jog run (rule 22) runs with
     laser_dose_curve = off so its S-to-level arithmetic stays exact
 20. the corner rolloff starves the slow spots: under M4 with the curve
     in force, the accelerate-in head of a line renders less density at
     the default gamma of 2 than at gamma 1, and the cruise middle
     renders the same - the exponent shapes only the velocity-scaled
     rolloff, never the programmed level
 24. the verdict's pause tier, on an M4 cut: with the engine's verdict at
     a pause (OVERTEMP: hold, fire blocked, no resume) the client holds the
     job under the open window; the deceleration into that first hold runs
     lit to the stop, as a feed hold's does (the segments already planned
     at speed would otherwise play dark and leave a gap in the cut), which
     under M4 needs both the per-tick gate and every segment's laser update
     to pass the pause, and
     the stream engine's per-tick gate masks the stream from the stop on,
     so the stationary stretch of the hold ships no FIRE;
     a ~ under that verdict, which is what a button press or a sender
     does, is refused: the job stays held where it stopped, and says so;
     the clean verdict then resumes
     the hold the client took with no new press, and the rest of the line
     cuts lit. The latch is never written by a pause (a lock sets the
     hardware button latch, which only a press clears): the latch
     sideband (GFSINK_LATCH_LOG) carries the unlock at the arm and the
     lock at the program end and nothing between
 25. the verdict's fail tier: a verdict named AIRFLOW (fire blocked, hold,
     no resume) mid-M3 ends the job: the window closes, the latch locks,
     the job is reset with ALARM:3, the stream ends dark well short of the
     line, and a ~ under the clean verdict that follows resumes nothing;
     the sideband ends on the lock and carries no unlock after it
 26. a sender change mid-M3 closes the window and holds the job, and the
     deceleration into that hold ships dark: the gate follows the window
     on every tick, so a fire state the core never updates cannot outlive
     the consent it rode on
 27. a verdict that goes stale (the engine stops publishing mid-cut)
     holds the job the moment the client's cache expires, on its own
     clock between two of its file reads, and strips fire at once: with
     the engine gone nothing vouches for the airflow, so the deceleration
     runs dark; the hold's stationary stretch ships no FIRE; the engine's
     return resumes the cut lit
 28. a scheduling stall of the step producer (GFSINK_STALL_MS: the
     producer is kept off the CPU longer than its lead) maps events
     behind the ship cursor. Inside an armed window that is a fault:
     ALARM:17, the window closed, the stream ended dark, no step burst
     shipped (the clamped events are never compressed onto later bytes),
     and no FIRE on the ticks the stalled producer had not reached (rule
     8 over the session); the session homes first, and the fault drops
     that reference: homed, a jog past X min is held at the edge, and
     after $X a jog to X-5 ends there (no X/Y soft limit)
     and the homing anchor is gone. Unarmed it is a warning in the log and the move completes
     with every step in the stream, compressed
 29. a stall of the kernel write (GFSINK_WRITE_STALL_MS: the sink holds
     the write the way a full ring holds it) stalls nothing but the
     shipper: the producer keeps mapping at wall pace behind it, so the
     job completes lit with no clamp, no burst, and a dark end
 30. a laser state pushed at Idle lights nothing it did not command:
     under M3 with the window open, a G1 to the current position (or one
     shorter than a step, or a dot's G1 and dwell), a jog of zero length,
     and a power override at Idle, up or down, each push a laser-on with
     no motion to ride; the rapid or the S0 move that follows ships dark
     on every tick, and a cut after it is lit
 31. a canceled jog leaves no fire behind it: under M3 S1000 with the
     window open a jog canceled by the sender (0x85, one jog or two
     queued), or by the cooling client on a holding verdict, is followed
     by a rapid and by an S0 move that ship dark on every tick, under M4
     as under M3, as after a jog that ends by itself; the report during a
     laser jog reads spindle 0, as during a rapid; a cut at the S in
     force, after the planner ran dry or after a completed jog, is lit
     for its whole length. The controller port's cancels are
     ctlport_test's
 32. a door byte from the sender is no door: the machine's door is the
     lid, read by the switch module. A 0x84 during a jog under M3 S1000,
     then a cycle start, ships no FIRE on any tick of the jog, M5 or not;
     and a 0x84 riding a line during a cut (the second byte of a UTF-8
     character in a comment) cancels nothing: the cut runs to its end,
     lit, with no lid message
 33. a cut the planner ran dry in the middle of (the protocol thread held
     off the CPU longer than the prepared segments last, by the
     GFSINK_PROTO_STALL_MS test hook) relights for the rest of its block,
     under M3 as under M4
 34. G28 and G30 traverse dark: with G1 modal and M3 or M4 on, a G28 or
     G30 with an intermediate point, the incremental G28 X0 Y0, and a
     bare G28 ship no FIRE tick, and the cuts before and after them are
     lit
 35. a canned cycle traverses dark: G73, G81, G82, G83, G85, G86 (its
     spindle-off, retract and restore) and G89
     under M3, with G1, G0 or G2 modal before each, ship no FIRE tick on
     any move of the cycle (the rapid to the hole, the moves in Z), and
     the cuts between the cycles are lit; under M4 a canned block takes
     the same static path, so this one session proves both. The bottom
     of each G73 and G83 peck, and of G81 and G85, is a turn with no
     dwell; G82, G89 and G86 dwell there for their P word
 The sessions of rules 30 to 35 judge their idle gaps (rule 8) and their
 end (rule 7) as well

Each session's work folder (the stream dump, the controller's state
folder GF_STATE_DIR, the verdict file) is on tmpfs when /dev/shm is one,
as the state folder is on the machine (/run/forgefirm). The controller
publishes its status file there on the protocol thread at every change
of state; on a disk that write can block that thread for longer than the
core has segments prepared at a block's start, the planner runs dry
mid-block, and the stream restarts with a whole preload, which the rules
here would count as a move, a hold or a fire span too many.

A session that did not ask for a stall of the producer (GFSINK_STALL_MS;
a session that asks for one judges a clamp by its own checks) stops at
once when the controller logs the armed clamp. That holds for the
session that stalls the sink's write (GFSINK_WRITE_STALL_MS) too: a
write stall cannot clamp by itself (rule 29), so a clamp there once is
the host's, and one in the rerun as well fails the harness. The host kept the
producer off the CPU past its lead, the stream faulted the run on purpose,
and the rule did not run. A session whose moves stand on the lens
reference (session Z, the canned cycles), whose controller logged the
lens reference dropped (late step events outside a window that owed the
lens a full step), is judged at a check that fails, in the session or in
its judging after it: that failure is the starve, and a session that
passes passes. A starved session runs once more from a new
controller, and a second starve fails the harness; no other failure runs
a session again. CI gives the controller cap_sys_nice, as the board runs
it, so the producer runs SCHED_FIFO.

The analog sessions select the reference mode through the config; on
hardware the controller ignores it (density is the only product model -
analog's strike transient puts a spot at every beam-on), but the
null-sink build honors it so these rules can hold the density model to
account against the continuous rendering (rule 13's mask above all).

Usage: laser_stream_test.py [path-to-binary]   (default ./build-native/grblHAL_glowforge)
"""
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

# The XY microstep mode. No session below writes xy_microsteps, so every
# one of them runs at the driver's default (boards/glowforge.h
# XY_MICROSTEPS_DEFAULT). $100/$101 and the machine tick are the x8 base
# scaled by the mode, so both move together and a mode change is one
# edit here.
XY_MICROSTEPS_BASE = 8                          # the factory x8 reference the scaling divides by
XY_MICROSTEPS_DEFAULT = 32                      # the mode an unset xy_microsteps key reads as
XY_SCALE = XY_MICROSTEPS_DEFAULT // XY_MICROSTEPS_BASE
STEPS_PER_MM_X8 = 53.333                        # DEFAULT_X/Y_STEPS_PER_MM, the x8 base
STEPS_PER_MM = STEPS_PER_MM_X8 * XY_SCALE       # $100/$101 at the mode in force

# The S -> level mapping the board defaults produce: $30 = 1000, $31 = 0,
# and a $35 floor (boards/glowforge.h DEFAULT_SPINDLE_PWM_MIN_VALUE)
# against the hardware's 127-count period. The shipped floor is the
# density one; the analog sessions below select their model explicitly
# rather than inheriting the default, so both paths stay covered. Changing the board's floor
# changes every expectation below, which is why it is mirrored here
# rather than inferred from the stream.
PWM_PERIOD = 127
PWM_MIN_PCT = 10.0
PWM_MIN = int(PWM_PERIOD * PWM_MIN_PCT / 100.0)
RPM_MAX = 1000.0
# The floor lands at this PWMSAR count or above: the level the tube needs
# for a nonzero S to emit at all (rule 18 reads it off the controller).
PWMSAR_FLOOR_MIN = 12


def duty_for(s):
    """Duty the core computes for an S word, floor included."""
    return int(s * (PWM_PERIOD - PWM_MIN) / RPM_MAX) + PWM_MIN

# The machine tick: one stream byte per tick, so byte counts are
# durations. The factory travel tick is the x8 one (GF_TICK_X8_HZ),
# scaled with the mode so the ticks per step stay the same.
MACHINE_TICK_X8_HZ = 28160.0
MACHINE_TICK_HZ = MACHINE_TICK_X8_HZ * XY_SCALE
# Longest stepless run allowed to carry FIRE, in machine ticks. The
# slowest legitimate between-step interval in these jobs is the first
# step of an accel-from-rest: sqrt(2 * (1/STEPS_PER_MM mm) / 700 mm/s^2),
# which at x8 is 7.3 ms = ~206 ticks at 28160 Hz. A finer mode shortens
# that interval by sqrt(k) but speeds the tick by k, so the interval
# measured in ticks grows as sqrt(k): ~412 ticks at x32. The limit scales
# with it to keep the same >2x margin while staying far below any
# idle-gap pad run.
FIRE_GAP_LIMIT_TICKS = int(500 * XY_SCALE ** 0.5)

WAIT_IDLE = ("wait_idle",)

# Session A: the original M4 dynamic-power job (rules 1-6).
JOB_M4 = [
    "M4 S0",
    "G1 X5 F600 S500",
    "G1 X10 S1000",
    "G0 X0",
    "M5",
]

# Session Z: the lens is in the stream. The controller takes the lens
# reference the daemon left (staged by the runner below), so Z is open
# here: a 1 mm move up and back at the screw's 2.922 half-steps per
# millimeter, three Z steps with the direction bit set, three with it
# clear.
JOB_Z = [
    "G0 Z4",
    "G0 Z3",
]

# The session opens at the hall edge, so the edge is pinned to the height
# the moves are counted from: Z3 is 9 half-steps on the screw, Z4 is 12.
LENS_CONF = "lens_hall_edge_z_mm = 3\n"

# M3 constant power to the end of the stream (session F). The core never
# issues a laser-off update for M3, so the stream engine itself must
# terminate the cycle dark (rule 7).
JOB_M3_TERM = [
    "M3 S1000",
    "G1 X5 F600",
    WAIT_IDLE,
    ("sleep", 1.0),
    "M5",
]

# Session C: rapid cycle churn - many tiny laser moves sent one at a
# time with small gaps, so cycles stop and restart the way a planner
# starve produces them (rules 8-9).
JOB_CHURN = []
for _ in range(30):
    JOB_CHURN.append("G1 X0.2 F600 S800")
    JOB_CHURN.append(("sleep", 0.02))
    JOB_CHURN.append("G1 X0 S800")
    JOB_CHURN.append(("sleep", 0.02))
JOB_CHURN.insert(0, "M4 S0")
JOB_CHURN.append("M5")
# Rule 17's budget, derived from the job rather than measured: 60 moves of
# 0.2 mm at F600 plus the scripted gaps. A stream longer than this is dark
# pad, and dark pad is time the machine keeps moving after the sender has
# been told the job is done.
CHURN_MOTION_S = 60 * (0.2 / (600.0 / 60.0))
CHURN_GAPS_S = 60 * 0.02
CHURN_BUDGET_S = (CHURN_MOTION_S + CHURN_GAPS_S) * 1.5 + 0.2

# Session D: a power ladder in the shape the bench threshold drill uses -
# constant power (M3) so the commanded duty is the tested duty, rungs
# ascending, a dark G0 between them. Full power is deliberately absent
# from the ladder, so duty 127 under FIRE can only be a leak.
LADDER_S = (20, 30, 60, 120, 200, 300)
LADDER_DUTY = tuple(duty_for(s) for s in LADDER_S)
LADDER_MM = 5.0
LADDER_FEED = 300
JOB_LADDER = ["G91", "G21", "M3"]
for _i, _s in enumerate(LADDER_S):
    JOB_LADDER.append("S%d" % _s)
    JOB_LADDER.append("G1 X%g F%d" % (LADDER_MM if _i % 2 == 0 else -LADDER_MM,
                                     LADDER_FEED))
    JOB_LADDER.append("G0 Y1")
JOB_LADDER.append("M5")
# One rung's length in machine ticks: the span each rung must stay lit for.
LADDER_TICKS = LADDER_MM / (LADDER_FEED / 60.0) * MACHINE_TICK_HZ


# Sessions E-G: the density dose model. $35 = 0 for the ladder because
# the floor exists only to keep an analog duty out of the tube's dead
# band - under density every pulse is full-power, and a floor would just
# clamp the light end of the range.
# The floors are config keys, loaded into $35 at every arm (rule 18).
# The analog sessions pin theirs at the board's density floor so the
# duty expectations above hold unchanged; the analog default is the
# tube's lasing duty (16), covered by the switch sessions below.
ANALOG_FLOOR_DEFAULT_PCT = 16.0
ANALOG_CONF = ("laser_power_model = analog\n"
               "laser_dose_curve = off\n"
               "laser_floor_analog = %g\n" % PWM_MIN_PCT)
# Both keys are in ticks of the x8 reference tick, and the stream scales
# them to the tick in force, so the period is a time at every microstep
# mode (glowforge_laser.c, laser_pulse_ticks). The config carries the x8
# numbers; the burst lengths measured out of the stream are in the mode's
# own machine ticks, so the expectations are scaled.
DENSITY_PERIOD = 20
DENSITY_MIN_TICKS = 3
DENSITY_PERIOD_TICKS = DENSITY_PERIOD * XY_SCALE
DENSITY_MIN_MACHINE_TICKS = DENSITY_MIN_TICKS * XY_SCALE
DENSITY_CONF_BASE = ("laser_pulse_ticks = %d\n"
                     "laser_pulse_min_ticks = %d\n"
                     % (DENSITY_PERIOD, DENSITY_MIN_TICKS))
# The density ladder runs unfloored: the floor exists only to keep an
# analog duty out of the tube's dead band, and here it would just clamp
# the light end of the range. A floor of 0 is honored as written.
DENSITY_CONF = ("laser_power_model = density\n"
                "laser_dose_curve = off\n"
                "laser_floor_density = 0\n" + DENSITY_CONF_BASE)
# The shipped density default: no floor key, so the board's floor applies.
DENSITY_CONF_FLOORED = ("laser_power_model = density\n"
                        "laser_dose_curve = off\n" + DENSITY_CONF_BASE)
# The shipped default: the bench curve in force (no keys at all).
DENSITY_CONF_CURVED = "laser_power_model = density\n" + DENSITY_CONF_BASE
# Rule 19's end-to-end point: 30 % light (S300) through the bench-default
# curve (glowforge_laser.c curve_default) lands between its (45 % density,
# 21 % light) and (60 %, 37 %) points, 45 + 9/16 x 15 = 53.44 % density,
# level 68 of 127. Mirrored here the way the floor is: changing the curve
# changes this expectation.
CURVE_S300_LEVEL = 68
CURVE_S300_DENSITY = CURVE_S300_LEVEL / float(PWM_PERIOD)

DENSITY_LEVEL = tuple(int(x * PWM_PERIOD / RPM_MAX) for x in LADDER_S)
# A $35 typed ahead of the job: rule 18 says the arm overwrites it.
JOB_DENSITY = ["$35=0"] + JOB_LADDER


def duty_for_floor(s, floor_pct):
    """Duty the core computes for an S word against a given floor."""
    lo = int(PWM_PERIOD * floor_pct / 100.0)
    return int(s * (PWM_PERIOD - lo) / RPM_MAX) + lo


# Session I: the levels arrive on their own lines, and the moves are long
# enough that the planner drains between them, so each S is executed with
# nothing streaming. The state has no event to ride and must be
# re-asserted at the next run's first byte.
IDLE_S_LEVELS = (100, 300, 600)
IDLE_S_MM = 5.0
IDLE_S_FEED = 300
JOB_IDLE_S = ["G91", "G21", "M3"]
for _i, _s in enumerate(IDLE_S_LEVELS):
    JOB_IDLE_S.append("S%d" % _s)
    JOB_IDLE_S.append("G1 X%g F%d" % (IDLE_S_MM if _i % 2 == 0 else -IDLE_S_MM,
                                      IDLE_S_FEED))
JOB_IDLE_S.append("M5")
# One move's length in machine ticks: the span each level must stay lit for.
IDLE_S_TICKS = IDLE_S_MM / (IDLE_S_FEED / 60.0) * MACHINE_TICK_HZ


# Session J: the bench ladder's shape. M5 executes with the planner
# drained and the kernel run over, and the rapids that follow start a
# new run; the core issues no per-segment laser update for moves made
# with the spindle off, so the stream's wanted state is all that decides
# whether those rapids fire. A bare G0 with no M3 since the M5 is the
# same case one step further.
M5_IDLE_MM = 5.0
M5_IDLE_FEED = 600
M5_IDLE_TICKS = M5_IDLE_MM / (M5_IDLE_FEED / 60.0) * MACHINE_TICK_HZ
JOB_M5_IDLE = [
    "G91", "G21",
    "M3 S500",
    "G1 X%g F%d" % (M5_IDLE_MM, M5_IDLE_FEED),
    WAIT_IDLE, ("sleep", 0.5),
    "M5", ("sleep", 0.5),
    "G0 X%g" % -M5_IDLE_MM, "G0 Y1",
    WAIT_IDLE,
    "G0 X%g" % M5_IDLE_MM,
    WAIT_IDLE,
    "M3 S500",
    "G1 X%g" % -M5_IDLE_MM,
    WAIT_IDLE, ("sleep", 0.5),
    "M5",
]


# Session K: two jobs in one controller process, the second at the level
# the first ended at. M2 leaves S modal and resets the motion mode to G1,
# so the next job's M3 executes at that S; the core records it and issues
# no per-segment update for a G1 at the same level, so the set_state is
# the only thing that can light it. The parser starts in G0, which is why
# a process's FIRST job never shows this: its M3 runs at rpm 0.
JOB_NEXT = [
    "G91", "G21", "M3", "S500",
    "G1 X%g F%d" % (M5_IDLE_MM, M5_IDLE_FEED),
    WAIT_IDLE, ("sleep", 0.5),
    "M5", "G0 X%g" % -M5_IDLE_MM, "G0 Y1",
    WAIT_IDLE, "G90", "M2", ("sleep", 1.0),
]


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


def fail(msg):
    # A check that fails in a session the host starved fails on the fault:
    # the starve is the session's verdict. So is a check of a session's
    # judging that fails after its controller dropped the reference the
    # session stood on (DROPPED).
    global DROPPED
    if WATCH is not None:
        WATCH.fail_check()
    if DROPPED is not None:
        name, DROPPED = DROPPED, None
        raise HostStarved("[%s] host starved the producer: late step events dropped the lens "
                          "reference the session stands on, and its judging failed after it" % name)
    print("FAIL: %s" % msg)
    sys.exit(1)


# The controller's line when the producer maps an event behind the ship
# cursor inside an armed window: it missed its lead, and the stream faults
# on purpose (ALARM:17, dark). GFSINK_STALL_MS forces it.
CLAMP_LINE = "late events while the laser is armed"

# The controller's line when late step events outside an armed window owed
# the lens a full step and dropped its reference: a session whose Z moves
# stand on that reference cannot run past it. No session here homes X and
# Y, so their drop leaves nothing a session stands on.
DROP_LINE = "gfstream: late step events dropped the lens reference"


class HostStarved(Exception):
    """The host kept the producer off the CPU past its lead, in a session
    that did not ask for a stall: inside an armed window the stream
    faulted the run on purpose, or outside one the lens reference the
    session stands on was dropped. The rule did not run (run_session runs
    the session once more)."""


class StderrWatch:
    """Reads a controller's stderr while it runs, so the pipe never fills
    and blocks it. In a session that did not ask for a stall, the clamp
    line means the host starved the producer: check(), which every socket
    read calls, then raises HostStarved at once, rather than leave the
    session to fail at a later check that the fault broke. The drop line
    in a session that stands on the lens reference (needs_reference) means
    the same, but breaks nothing already checked: fail_check(), at a check
    that fails, raises on it, and the session's judging after it reads
    dropped_reference()."""

    def __init__(self, proc, name, stall_asked, needs_reference=False):
        self.name = name
        self.armed_check = not stall_asked
        self.needs_reference = needs_reference
        self.lines = []
        self.clamped = False
        self.dropped = False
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
                if DROP_LINE in line:
                    self.dropped = True

    def text(self):
        with self.lock:
            return "".join(self.lines)

    def starved(self):
        """True once the clamp line has come in a session that did not ask
        for a stall."""
        return self.clamped and self.armed_check

    def dropped_reference(self):
        """True when the controller dropped the reference the session
        stands on, in a session that did not ask for a stall."""
        return self.dropped and self.needs_reference and self.armed_check and not self.clamped

    def fail_check(self):
        """A check failed: a dropped reference the session stands on is the
        starve that failed it; else the armed clamp, as check()."""
        if self.dropped_reference():
            self.armed_check = False
            raise HostStarved("[%s] host starved the producer: late step events dropped the lens "
                              "reference the session stands on, and a check failed after it" % self.name)
        self.check()

    def check(self):
        if not self.starved():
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
                          "the armed run on purpose, and the rule did not run"
                          % (self.name, m.group(1) if m else "?"))


WATCH = None    # the running controller's StderrWatch
DROPPED = None  # the session being judged, when its controller dropped the reference it stood on


def send_line(sock, line, log):
    sock.sendall((line + "\n").encode())
    while True:
        r = read_avail(sock, log, 5.0, until=("ok", "error"))
        if r is None:
            fail("no ok/error for %r" % line)
        if r == "error":
            fail("error response to %r" % line)
        return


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
        if data:
            buf += data
            log.append(data.decode(errors="replace"))
            if until:
                for token in until:
                    if re.search(r"^%s\b" % token, buf.decode(errors="replace"), re.M):
                        return token
        elif until is None:
            return None
    return None


def status_text(sock, log, timeout=0.5):
    """The first report (e.g. '<Jog|MPos:...|FS:1000,0>') after a '?' sent
    now, or None when none comes in `timeout`. Whatever is already on its
    way is read first. A report cannot be matched to its '?' exactly: the
    core folds the '?' that arrive before its next protocol pass into one
    report, and a reset drops one in flight. So a report the controller
    made before this '?' but sent after the drain can stand in for its
    answer, and a wait for Idle takes two Idle answers 0.2 s apart."""
    read_avail(sock, log, 0.02)
    n = len(log)
    sock.sendall(b"?")
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        read_avail(sock, log, 0.05)
        m = re.search(r"<[^>]*>", "".join(log[n:]))
        if m:
            return m.group(0)
    return None


def status_reply(sock, log, timeout=0.5):
    """The state word (e.g. 'Hold:0') of the report that answers a '?' sent
    now (status_text)."""
    report = status_text(sock, log, timeout)
    m = re.match(r"<([A-Za-z]+(?::\d)?)", report or "")
    return m.group(1) if m else None


def wait_idle(sock, log):
    """Idle in two answers in a row, 0.2 s apart: a block planned and not
    yet started reports Idle once, and is running by the second. Seeing
    the controller leave Idle first proves nothing more and can hang: a
    move shorter than a poll (a dot, a G1 to the current position, a jog
    of zero length) never answers anything but Idle."""
    seen = 0
    for _ in range(150):
        seen = seen + 1 if status_reply(sock, log) == "Idle" else 0
        if seen == 2:
            return
        time.sleep(0.2)
    fail("controller never returned to Idle")


def wait_state(sock, log, prefix, timeout=5.0):
    """Poll '?' until the answer's state word starts with prefix (e.g.
    'Hold:0')."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        st = status_reply(sock, log)
        if st is not None and st.startswith(prefix):
            return
        time.sleep(0.1)
    fail("controller never reached %s" % prefix)


# The published verdict is clean unless a session sets a mode: "hold" is
# the engine's pause tier (OVERTEMP: hold, fire blocked, no resume) and
# "fail" its fail tier (AIRFLOW: the same flags under a name the client
# ends the job on). A ("verdict", <mode>) step sets it, ("verdict",
# "clean") clears it.
VERDICT_MODE = {"mode": "clean"}
VERDICT_NAMES = {"hold": "OVERTEMP", "fail": "AIRFLOW"}


def publish_verdicts(path, stop):
    """Publish a fresh cooling verdict every 0.5 s (the arm flow refuses
    without one; freshness window is 2 s), clean unless VERDICT_MODE
    says otherwise. Same-host monotonic clock, atomic rename so the
    reader never sees a torn file. "armed" is the engine's
    acknowledgment that it has taken the controller's armed window; the
    arm waits for it, so a stand-in engine that means to let jobs run
    must assert it."""
    while not stop.is_set():
        mode = VERDICT_MODE["mode"]
        if mode == "stale":
            stop.wait(0.5)              # the engine has stopped publishing
            continue
        blocked = mode != "clean"
        body = ('{"ts_mono":%.3f,"fire_ok":%s,"verdict":"%s","hold":%s,'
                '"resume_ok":%s,"armed":true,"reason":"%s"}'
                % (time.clock_gettime(time.CLOCK_MONOTONIC),
                   "false" if blocked else "true",
                   VERDICT_NAMES.get(mode, "OK"),
                   "true" if blocked else "false",
                   "false" if blocked else "true",
                   ("harness: %s" % VERDICT_NAMES[mode]) if blocked else ""))
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            f.write(body)
        os.replace(tmp, path)
        stop.wait(0.5)


def run_session(name, steps, conf=None, workdir=None, keep=False,
                arm_required=True, env_extra=None, needs_reference=False, judge=None):
    """Launch the controller, run the job steps, return the dump bytes.

    Pass workdir + keep to chain launches over one settings file: the
    core precomputes the spindle PWM mapping once, when the spindle is
    enabled, so a $35 written at runtime only takes effect on the next
    controller start. env_extra adds to the controller's environment
    (the host stall knobs). The controller's log (stderr) is kept in
    run_session.err.

    A session the host starved (HostStarved) runs once more, from a new
    controller; a second starve fails the harness. No other failure runs
    a session again, and a session that asks for a stall of the producer
    (GFSINK_STALL_MS) is never judged starved: its own checks judge a
    clamp, with no rerun. A stall of the sink's write
    (GFSINK_WRITE_STALL_MS) clamps nothing by itself, so that session is
    judged starved like any other. needs_reference: the
    session's moves stand on the lens reference, so a dropped homing
    reference is a starve too when a check fails after it, in the session
    or in judge, which takes the dump and runs inside the rerun."""
    global DROPPED
    args = (name, steps, conf, workdir, keep, arm_required, env_extra, needs_reference)

    def attempt():
        global DROPPED
        data = run_session_once(*args)
        if judge is not None:
            judge(data)
        DROPPED = None                      # judged and passed: the session passes
        return data

    try:
        return attempt()
    except HostStarved as e:
        print("RERUN: %s" % e)
    try:
        return attempt()
    except HostStarved as e:
        DROPPED = None
        fail("%s; the rerun was starved too" % e)


def run_session_once(name, steps, conf, workdir, keep, arm_required, env_extra, needs_reference):
    """One launch of run_session's session."""
    global WATCH, DROPPED
    DROPPED = None
    if workdir is None:
        workdir = tempfile.mkdtemp(prefix="laser-test-", dir=tmpfs_dir())
    dump = os.path.join(workdir, "stream.bin")
    verdict = os.path.join(workdir, "cooling.state")
    latch_log = os.path.join(workdir, "latch.log")
    env = dict(os.environ, GFSINK_DUMP=dump, GF_VERDICT_FILE=verdict,
               GFSINK_LATCH_LOG=latch_log, FFLOG_STDERR="1")
    env.update(env_extra or {})
    # The lens reference the daemon leaves before a controller starts:
    # forgectrl sweeps the carriage onto the hall edge and marks it, and
    # the controller opens the Z envelope on that mark. Without one Z
    # stays pinned and every Z move is refused, so a session with the
    # lens in it has to stage the mark the way the daemon writes it.
    state_dir = os.path.join(workdir, "state")
    os.makedirs(state_dir, exist_ok=True)
    with open(os.path.join(state_dir, "lens.home"), "w") as f:
        f.write("edge 0 3 3\n")
    env["GF_STATE_DIR"] = state_dir
    env.pop("GFSINK", None)
    if conf is not None:
        conf_path = os.path.join(workdir, "forgefirm.conf")
        with open(conf_path, "w") as f:
            f.write(conf)
        env["GFHOME_CONF"] = conf_path

    stop = threading.Event()
    VERDICT_MODE["mode"] = "clean"
    run_session.polls = []
    pub = threading.Thread(target=publish_verdicts, args=(verdict, stop), daemon=True)
    pub.start()

    env["FORGECTRL_PORT"] = str(free_port())     # no report listener here: a closed port of its own
    proc = subprocess.Popen([BIN, "-p", str(PORT)], cwd=workdir, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    # A stall of the producer the session asks for itself: its own checks
    # judge the clamp it forces (rule 28), with no rerun. A stall of the
    # sink's write clamps nothing by itself (rule 29), so a clamp in that
    # session is the host's, as in any other. One the caller's environment
    # carries is the host's as far as the session knows.
    stall_asked = bool((env_extra or {}).get("GFSINK_STALL_MS"))
    watch = WATCH = StderrWatch(proc, name, stall_asked, needs_reference)
    try:
        sock = None
        for _ in range(50):
            try:
                sock = socket.create_connection(("127.0.0.1", PORT), timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        if sock is None:
            if proc.poll() is not None:
                watch.thread.join(1)
            fail("[%s] cannot connect to the controller (exit=%s)\n%s"
                 % (name, proc.poll(), watch.text()))

        log = []
        read_avail(sock, log, 0.5)          # banner / hello

        for step in steps:
            if step == WAIT_IDLE:
                wait_idle(sock, log)
            elif isinstance(step, tuple) and step[0] == "sleep":
                time.sleep(step[1])
            elif isinstance(step, tuple) and step[0] == "rt":
                sock.sendall(step[1])           # a realtime character: no ok follows
            elif isinstance(step, tuple) and step[0] == "wait_state":
                wait_state(sock, log, step[1], step[2] if len(step) > 2 else 5.0)
            elif isinstance(step, tuple) and step[0] == "verdict":
                VERDICT_MODE["mode"] = step[1]
            elif isinstance(step, tuple) and step[0] == "poll":
                run_session.polls.append(status_text(sock, log))   # the report, as a sender sees it
            elif isinstance(step, tuple) and step[0] == "expect_text":
                if not wait_text(sock, log, step[1], step[2] if len(step) > 2 else 5.0):
                    fail("[%s] the controller never said %r" % (name, step[1]))
            elif isinstance(step, tuple) and step[0] == "reply":
                # A line whose answer is judged: ("reply", line, "ok" or "error").
                sock.sendall((step[1] + "\n").encode())
                r = read_avail(sock, log, 5.0, until=("ok", "error"))
                if r != step[2]:
                    fail("[%s] %r answered %s, not %s" % (name, step[1], r, step[2]))
            elif isinstance(step, tuple) and step[0] == "call":
                step[1](state_dir)              # a check of the state directory mid-session
            elif isinstance(step, tuple) and step[0] == "reconnect":
                # A sender change: the socket closes and a new one connects.
                sock.close()
                time.sleep(step[1] if len(step) > 1 else 0.3)
                sock = socket.create_connection(("127.0.0.1", PORT), timeout=1)
                read_avail(sock, log, 0.5)
            else:
                send_line(sock, step, log)

        # Wait for the motion to play out on the wall clock (the shipper
        # is wall-paced), then for the Idle report.
        wait_idle(sock, log)
        time.sleep(1.0)                     # let the shipper drain the tail
        watch.check()
        text = "".join(log)

        run_session.text = text
        if arm_required and "laser armed" not in text:
            fail("[%s] no 'laser armed' message (arming flow did not run)" % name)

        sock.close()
    finally:
        proc.send_signal(signal.SIGINT)
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.kill()
        watch.thread.join(2)
        run_session.err = watch.text()
        WATCH = None
        if watch.dropped_reference():
            DROPPED = name                  # the judging after it reads it at a failure
        stop.set()
        pub.join(2)
        VERDICT_MODE["mode"] = "clean"

    data = open(dump, "rb").read()
    try:
        run_session.latch = open(latch_log).read().split()
    except OSError:
        run_session.latch = []
    if not data and arm_required:
        fail("[%s] empty stream dump" % name)
    if not keep:
        shutil.rmtree(workdir, ignore_errors=True)
    return data


def wait_text(sock, log, needle, timeout):
    """Drain the socket until needle appears in the accumulated log."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if needle in "".join(log):
            return True
        read_avail(sock, log, 0.2)
    return needle in "".join(log)


def latch_transitions(lines):
    """The sideband's lock/unlock lines with repeats collapsed: the
    ownership sequence as transitions."""
    out = []
    for ln in lines:
        if ln in ("lock", "unlock") and (not out or out[-1] != ln):
            out.append(ln)
    return out


def holds_in(ticks, min_run=2000):
    """The stationary stretches (no X/Y/Z step for min_run ticks) inside
    the motion, as (start, end) tick spans."""
    step = [1 if t & 0x25 else 0 for t in ticks]
    first = step.index(1)
    last = len(step) - 1 - step[::-1].index(1)
    holds, run = [], 0
    for i in range(first, last + 1):
        if step[i]:
            if run >= min_run:
                holds.append((i - run, i))
            run = 0
        else:
            run += 1
    return holds


# The deceleration into a hold from F3000 (50 mm/s) at the board's
# 700 mm/s^2: 71 ms, about 2000 ticks at x8. A gate that closes with the
# hold darkens all of it but the producer's lead (10 ms, ~280 ticks at
# x8); a fire state that outlives the gate lights it to the last step.
# Both are durations, so the tick counts scale with the mode's tick.
DECEL_TICKS = int(50.0 / 700.0 * MACHINE_TICK_HZ)
DECEL_DARK_MIN = DECEL_TICKS - 600 * XY_SCALE


def dark_lead(ticks, hold):
    """Ticks between the last FIRE tick before `hold` and its stop."""
    h0 = hold[0]
    last = next((i for i in range(h0 - 1, -1, -1) if ticks[i] & 0x10), None)
    return h0 - last if last is not None else h0


def check_decel_dark(name, ticks, hold, what):
    """No FIRE tick in the deceleration into `hold` beyond the lead: the
    gate closed with the cause (a closed window, a lost sender)."""
    lead = dark_lead(ticks, hold)
    if lead < DECEL_DARK_MIN:
        fail("[%s] the deceleration into the hold ran lit: the last FIRE tick is %d "
             "ticks before the stationary stretch, expected at least %d (%s)"
             % (name, lead, DECEL_DARK_MIN, what))
    return lead


# A lit deceleration ends within the producer's lead (10 ms) plus one
# shipper period (10 ms) of the stop: the gate closes when the core
# reports the hold complete, and the bytes produced ahead of the cursor
# by then ship dark. 1000 x8 ticks is 35 ms, under 0.2 mm at the end of
# a ramp from 50 mm/s; a gate that closed before the head stopped shows
# as the whole deceleration (DECEL_TICKS) or more. The budget is a
# duration, so it scales with the mode's tick.
DECEL_LIT_MAX = 1000 * XY_SCALE


def check_decel_lit(name, ticks, hold, what):
    """FIRE ran to the stop: the pause tier keeps the beam through the
    deceleration it planned, so no dark motion precedes the hold."""
    lead = dark_lead(ticks, hold)
    if lead > DECEL_LIT_MAX:
        fail("[%s] %d ticks (%.0f ms) of dark motion before the stop, expected at most %d: "
             "the gate closed before the head stopped (%s)"
             % (name, lead, lead * 1e3 / MACHINE_TICK_HZ, DECEL_LIT_MAX, what))
    return lead


# One step pulse straddles each edge of a hold's stationary stretch, so
# the edges are left out of its FIRE count (rule 21's margin).
HOLD_EDGE_TICKS = int(120 * XY_SCALE)


def check_hold_dark(name, ticks, hold, what):
    """No FIRE tick inside the stationary stretch of `hold`, its edges
    aside: the beam is off for as long as the job is held."""
    hs, he = hold
    lit = sum(1 for t in ticks[hs + HOLD_EDGE_TICKS:he - HOLD_EDGE_TICKS] if t & 0x10)
    if lit:
        fail("[%s] FIRE while held: %d fire ticks in the stationary stretch of %d ticks (%s)"
             % (name, lit, he - hs, what))
    return he - hs


def tick_bytes(data):
    """The stream with power bytes stripped (tick bytes only)."""
    return bytes(b for b in data if not b & 0x80)


def check_fire_gaps(name, data):
    """Rule 8, read both ways so it holds under either power model: no
    stepless run carrying FIRE on every tick for the limit (a stale fire
    state as the analog model renders it), and no FIRE tick farther than
    the limit from every step, the one before it and the one after it
    (the same state as the density model renders it: the dither masks it
    into bursts shorter than the limit, split by dark ticks, so the first
    reading never trips). A cut's first FIRE tick leads its first step by
    the accel-from-rest interval and its last trails its last step by
    less, both inside the limit; a FIRE tick with no step that near on
    either side is in a gap, and lit."""
    ticks = tick_bytes(data)
    n = len(ticks)
    # Ticks from each tick to the next step tick at or after it.
    ahead = [n] * n
    nxt = None
    for i in range(n - 1, -1, -1):
        if ticks[i] & 0x25:                 # an X/Y/Z step
            nxt = i
        if nxt is not None:
            ahead[i] = nxt - i
    run = 0        # consecutive stepless ticks carrying FIRE
    since = n      # ticks since the last step
    worst = 0
    for tick, b in enumerate(ticks):
        if b & 0x25:
            run = since = 0
            continue
        since += 1
        if not b & 0x10:
            run = 0
            continue
        run += 1
        worst = max(worst, run)
        if run >= FIRE_GAP_LIMIT_TICKS:
            fail("[%s] FIRE carried across a %d-tick zero-step gap "
                 "ending at tick %d (stationary dwell burn)"
                 % (name, run, tick))
        if since > FIRE_GAP_LIMIT_TICKS and ahead[tick] > FIRE_GAP_LIMIT_TICKS:
            fail("[%s] FIRE %d ticks after a step and %d before the next, "
                 "at tick %d (stationary dwell burn, masked by the dither)"
                 % (name, since, ahead[tick], tick))
    return worst


def check_z_move(name, data):
    """The lens in the stream: a job's Z move steps it, up with the
    direction bit set, down with it clear, the count the scale gives."""
    ticks = tick_bytes(data)
    up = sum(1 for b in ticks if b & 0x20 and b & 0x40)
    down = sum(1 for b in ticks if b & 0x20 and not b & 0x40)
    if up != 3 or down != 3:
        fail("[%s] Z steps up %d, down %d (expected 3 and 3 for 1 mm at "
             "2.922 half-steps per mm)" % (name, up, down))
    print("PASS [%s]: a 1 mm Z move steps the lens %d up and %d back" % (name, up, down))


def check_termination(name, data):
    """Rule 7: the stream's final tick byte must carry FIRE clear."""
    ticks = tick_bytes(data)
    if not ticks:
        fail("[%s] no tick bytes in the stream" % name)
    if ticks[-1] & 0x10:
        fail("[%s] stream ends with FIRE set (0x%02x) - termination "
             "rule violated, relies on the end-of-data backstop"
             % (name, ticks[-1]))


def check_m4_job(data):
    """Rules 1-6 on the original M4 job."""
    if not data[0] & 0x80:
        fail("stream does not lead with a power byte (first byte 0x%02x)" % data[0])

    prev_power = False
    cur_power = 0
    fire_ticks = []                 # (tick_index, power_at_that_tick)
    x_pos = 0
    x_min = x_max = 0
    tick = 0
    first_fire_power = None
    for b in data:
        if b & 0x80:
            if prev_power:
                fail("consecutive power bytes at tick %d" % tick)
            prev_power = True
            cur_power = b & 0x7F
            continue
        prev_power = False
        if b & 0x10:
            if first_fire_power is None:
                first_fire_power = cur_power
            fire_ticks.append((tick, cur_power))
        if b & 0x01:
            x_pos += -1 if b & 0x02 else 1
            x_min = min(x_min, x_pos)
            x_max = max(x_max, x_pos)
        if b & 0x24:
            fail("unexpected Y/Z step at tick %d (byte 0x%02x)" % (tick, b))
        tick += 1

    if not fire_ticks:
        fail("no FIRE bits in the stream")
    if first_fire_power == 0:
        fail("first FIRE bit rides duty 0 (power-before-fire violated)")

    powers = sorted(set(p for _, p in fire_ticks))
    if powers[-1] != PWM_PERIOD:
        fail("S1000 did not reach duty %d (max %d)" % (PWM_PERIOD, powers[-1]))
    want = duty_for(500)
    if not any(abs(p - want) <= 2 for p in powers):
        fail("S500 plateau (~%d) not seen (powers %s)" % (want, powers[:20]))
    if powers[0] < PWM_MIN:
        fail("duty %d under FIRE is below the $35 floor of %d: M4's ramp is "
             "commanding power the tube cannot lase at" % (powers[0], PWM_MIN))

    expect_peak = round(10 * STEPS_PER_MM)
    if abs(x_max - expect_peak) > 2:
        fail("X peak %d steps, expected ~%d" % (x_max, expect_peak))
    if x_pos != 0:
        fail("X net %d steps after return to 0" % x_pos)
    if x_min < 0:
        fail("X went negative (min %d)" % x_min)

    last_fire = fire_ticks[-1][0]
    tail_steps = 0
    tick = 0
    for b in data:
        if b & 0x80:
            continue
        if tick > last_fire and b & 0x01:
            tail_steps += 1
        tick += 1
    if tail_steps < 400:
        fail("only %d fire-free steps after the last FIRE bit - G0 return not dark" % tail_steps)

    return fire_ticks, powers, x_max, tail_steps


def check_power_ladder(name, data, expect):
    """Rule 10: every FIRE tick rides the duty commanded for its rung."""
    cur = None
    order = []                      # duties in the order they carry FIRE
    counts = {}
    for b in data:
        if b & 0x80:
            cur = b & 0x7F
            continue
        if b & 0x10:
            if cur is None:
                fail("[%s] FIRE bit ahead of any power byte" % name)
            counts[cur] = counts.get(cur, 0) + 1
            if not order or order[-1] != cur:
                order.append(cur)

    stray = sorted(d for d in counts if d not in expect)
    if stray:
        fail("[%s] FIRE rode uncommanded duty %s (commanded %s): power the "
             "job never asked for is uncommanded energy"
             % (name, stray, list(expect)))
    if order != list(expect):
        fail("[%s] duty sequence under FIRE was %s, expected %s"
             % (name, order, list(expect)))

    # Equal-length rungs at one feed burn equal numbers of fire ticks.
    # A rung whose opening ticks carry the previous rung's duty shows up
    # here as a surplus on one duty and a deficit on the next.
    lo, hi = min(counts.values()), max(counts.values())
    if hi > lo * 1.05:
        fail("[%s] fire ticks per rung uneven (%d..%d, %s): a rung is "
             "firing at its neighbor's duty" % (name, lo, hi, counts))
    return counts


RUNG_SPLIT_TICKS = 500 * XY_SCALE


def fire_spans(ticks, gap=RUNG_SPLIT_TICKS):
    """Tick spans carrying fire, split on dark gaps (the G0 between
    rungs). Within a rung the model's own dark stretches are at most a
    couple of base periods, far below the split. Both the G0 gap and
    those stretches are measured in machine ticks, so the split scales
    with the microstep mode's tick."""
    spans = []
    start = last = None
    for i, b in enumerate(ticks):
        if b & 0x10:
            if start is None:
                start = i
            elif i - last > gap:
                spans.append((start, last + 1))
                start = i
            last = i
    if start is not None:
        spans.append((start, last + 1))
    return spans


def check_density(name, data, levels, period, min_ticks, move_ticks=None):
    """Rules 11-12: pinned duty, density per rung matching the level, and
    with move_ticks given, each rung's span the whole move long."""
    # A power byte still leads every kernel run - the run start resets the
    # hardware duty - but under this model it only ever carries full duty:
    # the level rides the FIRE bits, never PWMSAR.
    powers = [b & 0x7F for b in data if b & 0x80]
    if not powers or set(powers) != {PWM_PERIOD}:
        fail("[%s] density mode shipped power bytes %s; every one must be "
             "full duty, or a level reached PWMSAR" % (name, sorted(set(powers))))

    ticks = tick_bytes(data)
    spans = fire_spans(ticks)
    if len(spans) != len(levels):
        fail("[%s] %d fire spans, expected one per rung (%d): %s"
             % (name, len(spans), len(levels), spans[:8]))

    out = []
    for (a, b), level in zip(spans, levels):
        # The span is the whole move: a level applied late renders the
        # right density over a shorter span, which the density alone
        # cannot see. The lowest levels open and close a few periods of
        # carried debt inside the move, well under the margin.
        if move_ticks is not None and not 0.9 * move_ticks <= b - a <= 1.1 * move_ticks:
            fail("[%s] level %d fire span of %d ticks, expected ~%d (the whole "
                 "move): the move ran dark before the level was applied, or "
                 "FIRE outlived it" % (name, level, b - a, move_ticks))
        seg = ticks[a:b]
        got = sum(1 for t in seg if t & 0x10) / float(len(seg))
        want = level / float(PWM_PERIOD)
        out.append((level, round(got, 4)))
        # A span is clipped to whole ticks, not whole periods, so allow a
        # little slack at the edges; the accumulator carries the rest.
        if abs(got - want) > max(0.01, want * 0.06):
            fail("[%s] level %d rendered density %.4f, expected %.4f"
                 % (name, level, got, want))
        # Burst lengths inside the span. The last one can be clipped by
        # the core turning fire off mid-burst, so it is not held to the
        # minimum; every other burst is a whole pulse the model chose.
        runs, run = [], 0
        for t in seg:
            if t & 0x10:
                run += 1
            elif run:
                runs.append(run)
                run = 0
        if run:
            runs.append(run)
        if not runs:
            fail("[%s] level %d produced no bursts at all" % (name, level))
        if max(runs) > period:
            fail("[%s] level %d burst of %d ticks exceeds the %d-tick base "
                 "period" % (name, level, max(runs), period))
        short = [r for r in runs[:-1] if r < min_ticks]
        if short:
            fail("[%s] level %d emitted %d burst(s) below the %d-tick minimum "
                 "(shortest %d): a stub too brief for the supply to strike"
                 % (name, level, len(short), min_ticks, min(short)))
    return out


def check_mask(analog, density):
    """Rule 13: same motion, and density fire is a subset of analog fire.
    The two sessions are compared move by move, each move on its own ticks
    and the fire-gap limit around them: the idle gaps between moves are
    wall time, and two sessions never match there. The moves are found in
    step order, not in each session's own gaps: a move begins at a step
    whose gap from the step before is longer than RUN_GAP_TICKS in either
    session. A host's pause between two moves that meet at rest (the
    sender's next line late, the planner run dry there) leaves an idle gap
    in one session where the other has a short one; split at the same step
    in both, the two moves still compare tick for tick. The margins around
    a move are the fire-gap limit, or half the gap to the move beside it in
    either session where that is shorter."""
    ta, td = tick_bytes(analog), tick_bytes(density)
    pa = [i for i, b in enumerate(ta) if b & 0x25]
    pd = [i for i, b in enumerate(td) if b & 0x25]
    if len(pa) != len(pd):
        fail("[mask] %d step ticks under analog, %d under density: the two runs are not the "
             "same motion" % (len(pa), len(pd)))
    starts = [0] + [j for j in range(1, len(pa))
                    if pa[j] - pa[j - 1] > RUN_GAP_TICKS or pd[j] - pd[j - 1] > RUN_GAP_TICKS]
    bounds = starts + [len(pa)]
    fire_a = fire_d = 0
    for k in range(len(starts)):
        j0, j1 = bounds[k], bounds[k + 1] - 1
        a0, a1, d0, d1 = pa[j0], pa[j1], pd[j0], pd[j1]
        if j0 > 0:
            lo = min(FIRE_GAP_LIMIT_TICKS, (a0 - pa[j0 - 1]) // 2, (d0 - pd[j0 - 1]) // 2)
        else:
            lo = min(FIRE_GAP_LIMIT_TICKS, a0, d0)
        if j1 + 1 < len(pa):
            hi = min(FIRE_GAP_LIMIT_TICKS, (pa[j1 + 1] - a1 - 1) // 2, (pd[j1 + 1] - d1 - 1) // 2)
        else:
            hi = min(FIRE_GAP_LIMIT_TICKS, len(ta) - 1 - a1, len(td) - 1 - d1)
        sa, sd = ta[a0 - lo:a1 + hi + 1], td[d0 - lo:d1 + hi + 1]
        if len(sa) != len(sd):
            fail("[mask] move %d is %d ticks under analog, %d under density: the two runs "
                 "are not the same motion" % (k + 1, len(sa), len(sd)))
        for i, (a, b) in enumerate(zip(sa, sd)):
            if (a & ~0x10) != (b & ~0x10):
                fail("[mask] motion differs at tick %d of move %d (analog 0x%02x, density "
                     "0x%02x)" % (i, k + 1, a, b))
        stray = [i for i, (a, b) in enumerate(zip(sa, sd)) if (b & 0x10) and not (a & 0x10)]
        if stray:
            fail("[mask] density fired %d tick(s) the core never commanded in move %d, first "
                 "at %d - the model is acting as a source of emission, not a mask"
                 % (len(stray), k + 1, stray[0]))
        fire_a += sum(1 for a in sa if a & 0x10)
        fire_d += sum(1 for b in sd if b & 0x10)
    if fire_d != count_fire(density) or fire_a != count_fire(analog):
        fail("[mask] FIRE outside every move (analog %d of %d, density %d of %d fire ticks on "
             "the moves)" % (fire_a, count_fire(analog), fire_d, count_fire(density)))
    return fire_d, fire_a


def count_fire(data):
    return sum(1 for b in tick_bytes(data) if b & 0x10)


def check_cut_spans(name, ticks, n, cut_ticks, what):
    """Exactly n fire spans, each one cutting move long, none stepping
    at a rapid's rate: FIRE rode nothing but the G1s."""
    spans = fire_spans(ticks)
    if len(spans) != n:
        fail("[%s] %d fire spans, expected exactly %d (%s) (spans %s)"
             % (name, len(spans), n, what, spans))
    for s0, s1 in spans:
        if not 0.8 * cut_ticks <= s1 - s0 <= 1.25 * cut_ticks:
            fail("[%s] fire span of %d ticks, expected ~%d (one G1): FIRE "
                 "carried into the move after it" % (name, s1 - s0, cut_ticks))
        # A G1 at F600 steps once per ~53 ticks; a rapid at 200 mm/s
        # steps every ~2.6. Any 100-tick window under FIRE with more
        # than a handful of steps is a rapid being cut.
        worst = 0
        for i in range(s0, max(s0 + 1, s1 - 100), 50):
            worst = max(worst, sum(1 for b in ticks[i:i + 100]
                                   if (b & 0x10) and (b & 0x25)))
        if worst > 8:
            fail("[%s] %d steps in a 100-tick window under FIRE: a rapid "
                 "was cut" % (name, worst))
    return spans


# Separate moves sit an idle gap apart in the dump (a fresh stream leads
# with a stream depth of pad, 200 ms), far longer than any stepless stretch
# inside one move (the accel-from-rest step, FIRE_GAP_LIMIT_TICKS at most).
RUN_GAP_TICKS = 3 * FIRE_GAP_LIMIT_TICKS


def motion_runs(ticks):
    """(first step, last step) of each move in the dump, split on stepless
    gaps longer than RUN_GAP_TICKS."""
    runs = []
    start = last = None
    for i, b in enumerate(ticks):
        if b & 0x25:
            if start is None:
                start = i
            elif i - last > RUN_GAP_TICKS:
                runs.append((start, last))
                start = i
            last = i
    if start is not None:
        runs.append((start, last))
    return runs


def fire_on_run(ticks, run):
    """FIRE ticks on a move and within the fire-gap limit of its ends: a
    lit move's FIRE leads its first step and trails its last by less."""
    a = max(0, run[0] - FIRE_GAP_LIMIT_TICKS)
    b = min(len(ticks), run[1] + FIRE_GAP_LIMIT_TICKS)
    return sum(1 for t in ticks[a:b] if t & 0x10)


def check_runs(name, data, marks, what):
    """Judge every move of a session by its mark, in order: 'd' ships no
    FIRE tick, 'l' is lit over at least half its ticks (a cut at S500 and
    up under the floored density model renders more), and '-' is not
    judged; '*' and a mark judge every move before the last by that mark,
    one at least. The last mark is the witness cut: lit, in a session that
    arms once, and again only right after an M5 closed a window that fired
    nothing, so the window was open through every move judged dark and
    their darkness is the stream's, never a closed window's. The idle
    gaps between the moves are judged too: no FIRE tick away from every
    step (rule 8), and the stream ends dark (rule 7)."""
    ticks = tick_bytes(data)
    runs = motion_runs(ticks)
    check_fire_gaps(name, data)
    check_termination(name, data)
    if marks.startswith("*"):
        # Every move before the witness is judged by the mark that
        # follows the star, however many moves there are: a hold splits
        # one jog into two.
        if len(runs) < 2:
            fail("[%s] %d moves in the stream: nothing before the witness to judge" % (name, len(runs)))
        marks = marks[1] * (len(runs) - 1) + marks[2:]
    if len(runs) != len(marks):
        fail("[%s] %d moves in the stream, expected %d (%s): %s"
             % (name, len(runs), len(marks), marks, runs))
    # An M5 that ends a window which fired nothing closes it, and the next
    # laser-on arms afresh (the driver says so). Every arm past the first
    # must follow such a close of its own, in order, so every move is still
    # judged inside an open window.
    arms = closes = 0
    for said in re.findall(r"laser armed|the laser fired nothing since its press", run_session.text):
        if said != "laser armed":
            closes += 1
            continue
        arms += 1
        if arms > 1 and closes == 0:
            fail("[%s] arm %d follows no window an M5 closed unlit: a window closed under the "
                 "session otherwise, so its dark moves prove nothing" % (name, arms))
        if arms > 1:
            closes -= 1
    if arms == 0:
        fail("[%s] the session never armed" % name)
    out = []
    for i, (run, mark) in enumerate(zip(runs, marks)):
        lit = fire_on_run(ticks, run)
        out.append(lit)
        if mark == "d" and lit:
            fail("[%s] move %d of %d shipped %d FIRE ticks over %d ticks of motion: %s"
                 % (name, i + 1, len(runs), lit, run[1] - run[0] + 1, what))
        if mark == "l" and lit < 0.5 * (run[1] - run[0] + 1):
            fail("[%s] move %d of %d is lit over %d of its %d ticks: a cut ran dark (%s)"
                 % (name, i + 1, len(runs), lit, run[1] - run[0] + 1, what))
    return out


# The cut that closes every session of rules 30 to 33: relative, at its own
# S, under whatever spindle mode is modal.
WITNESS = ["G91", "G1 X5 F600 S500", WAIT_IDLE]


def rule_30_idle_push():
    """Rule 30: a laser state pushed at Idle lights nothing it did not
    command. Each push is the only lit request since the last M5, so each
    move judged dark is the push's own."""
    name = "idle-push"
    steps = ["G90", "G21", "M3 S1000", WAIT_IDLE,
             "G0 X10", WAIT_IDLE,                       # M3 at Idle, then a rapid
             "G1 X10 F600", WAIT_IDLE,                  # a G1 to the current position
             "G0 X20", WAIT_IDLE,
             "M5", "M3", "G1 X20 S1000", "G4 P0.2",     # a dot: G1 on the spot, a dwell
             "G0 X30", WAIT_IDLE,
             "M5", "M3", "G1 X30.001 S1000",            # a G1 shorter than one step
             "G0 X40", WAIT_IDLE,
             "M5", "M3 S0", "G1 X40 S1000",             # S0, then a G1 on the spot at S1000
             "G1 X60 S0 F3000", WAIT_IDLE,
             "M5", "G0", "M3 S1000", "$J=G91 X0 F1000",  # a jog of zero length
             "G0 X70", WAIT_IDLE] + WITNESS
    data = run_session(name, steps, conf=DENSITY_CONF_FLOORED)
    lit = check_runs(name, data, "ddddddl",
                     "a G1 on the spot, a dot, a sub-step G1 or a zero-length jog left a laser-on "
                     "behind for the next move, which no motion carried")
    print("PASS [%s]: after M3 at Idle, a G1 on the spot, a dot, a sub-step G1, an on-the-spot "
          "G1 at S1000 under S0 and a zero-length jog, the rapids and the S0 move shipped dark; "
          "the cut after is lit (%d)" % (name, lit[-1]))

    name = "idle-override"
    steps = ["G90", "G21", "G1 F1200", "M3 S500", "G1 X10", "G0 X20", WAIT_IDLE,
             ("rt", b"\x9a"), ("sleep", 0.3),           # the power override up, at Idle
             "G0 X40", WAIT_IDLE,
             "M5", "G1 F1200", "M3 S500", "G1 X50", "G0 X60", WAIT_IDLE,
             ("rt", b"\x9b"), ("sleep", 0.3),           # and down
             "G0 X80", WAIT_IDLE] + WITNESS
    data = run_session(name, steps, conf=DENSITY_CONF_FLOORED)
    lit = check_runs(name, data, "-d-dl",
                     "a power override at Idle pushed a laser-on that the next rapid carried")
    print("PASS [%s]: a power override up and down at Idle, each after a cut and a rapid, left the "
          "next rapid dark; the cut after is lit (%d)" % (name, lit[-1]))


# A jog of 1.8 s at 1000 mm/min, canceled 0.4 s in, mid-motion.
JOG_LONG = "$J=G91 X30 F1000"
JOG_BACK = "$J=G91 X-30 F1000"


def jog_canceled(jog, by):
    """The steps of a jog canceled mid-motion: by the sender's 0x85, or by
    the cooling client on a holding verdict (it cancels a jog the moment a
    verdict holds)."""
    if by == "0x85":
        return [jog, ("sleep", 0.4), ("rt", b"\x85"), WAIT_IDLE]
    return [jog, ("sleep", 0.4), ("verdict", "hold"), ("sleep", 1.0),
            ("verdict", "clean"), ("sleep", 1.0), WAIT_IDLE]


def rule_31_canceled_jog():
    """Rule 31: a canceled jog leaves no fire behind it. Every cancel comes
    from a fresh M3 S1000 at Idle (an M5 before it, in a session with an
    earlier cancel), so the laser-on the jog could leave behind is the one
    pushed at Idle, and the move after the cancel is judged dark."""
    m3 = ["G90", "G21", "M3 S1000", WAIT_IDLE]
    fresh = ["M5", "M3 S1000", WAIT_IDLE]
    sessions = (
        ("jog-cancel", m3 + ["$J=G91 X10 F1000", WAIT_IDLE, "G0 X40", WAIT_IDLE]  # a jog that ends
         + [JOG_BACK, ("sleep", 0.2), ("poll",), ("sleep", 0.2), ("rt", b"\x85"), WAIT_IDLE]
         + ["G0 X60", WAIT_IDLE]
         + fresh + ["$J=G91 X15 F1000", "$J=G91 X15 F1000",       # two jogs queued
                    ("sleep", 0.4), ("rt", b"\x85"), WAIT_IDLE, "G0 X0", WAIT_IDLE]
         + fresh + jog_canceled(JOG_LONG, "0x85") + ["G1 X0 S0 F3000", WAIT_IDLE],
         "ddddddddl"),
        ("jog-cancel-m4", ["G90", "G21", "M4 S1000", WAIT_IDLE] + jog_canceled(JOG_LONG, "0x85")
         + ["G0 X0", WAIT_IDLE], "ddl"),
        ("jog-hold", m3 + jog_canceled(JOG_LONG, "hold") + ["G0 X0", WAIT_IDLE]
         + fresh + jog_canceled(JOG_LONG, "hold") + ["G1 X0 S0 F3000", WAIT_IDLE], "ddddl"),
    )
    for name, steps, marks in sessions:
        data = run_session(name, steps + WITNESS, conf=DENSITY_CONF_FLOORED)
        lit = check_runs(name, data, marks,
                         "a canceled jog left the modal S1000 lit for the move after it")
        if run_session.polls:
            # The sender's view of a laser jog: it runs at zero power, as a
            # rapid does, so the report's spindle speed reads 0 while the
            # modal S stays 1000 for the next cut.
            report = run_session.polls[-1] or ""
            m = re.search(r"\|FS:[\d.]+,([\d.]+)", report)
            if not report.startswith("<Jog") or not m:
                fail("[%s] the poll during the jog read %r: no jog to judge" % (name, report))
            if float(m.group(1)) != 0.0:
                fail("[%s] the report during a laser jog under M3 S1000 reads spindle %s, not 0: "
                     "the jog was planned at the modal power (%r)" % (name, m.group(1), report))
        print("PASS [%s]: the jogs and the move after the cancel shipped dark; the cut after is "
              "lit (%d)" % (name, lit[-1]))

    # A cut at the S in force, with no S word since the last, is lit for
    # its whole length after the planner ran dry and after a jog that ended
    # by itself: nothing that keeps a jog or a rapid dark darkens the job.
    name = "same-s-cuts"
    steps = ["G90", "G21", "G1 F1200", "M3 S1000", "G1 X5", WAIT_IDLE,
             "G1 X10", WAIT_IDLE, "$J=G91 X10 F1000", WAIT_IDLE, "G1 X25", WAIT_IDLE]
    data = run_session(name, steps, conf=DENSITY_CONF_FLOORED)
    lit = check_runs(name, data, "lldl", "a cut at the S in force ran dark")
    runs = motion_runs(tick_bytes(data))
    for k, what in ((1, "after the planner ran dry"), (3, "after a completed jog")):
        span = runs[k][1] - runs[k][0] + 1
        if lit[k] < 0.9 * span:
            fail("[%s] the cut at the S in force %s is lit over %d of its %d ticks: it must be "
                 "lit for its whole length" % (name, what, lit[k], span))
    print("PASS [%s]: cuts at the S in force after the planner ran dry and after a completed jog "
          "are lit over their length (%d and %d fire ticks)" % (name, lit[1], lit[3]))


def rule_32_door_byte():
    """Rule 32: a door byte from the sender is no door."""
    door = ["$J=G91 X20 F600", ("sleep", 0.6), ("rt", b"\x84"), ("sleep", 0.5), ("rt", b"~"),
            WAIT_IDLE]
    for name, steps in (("door-byte", ["G90", "G21", "M3 S1000", WAIT_IDLE] + door),
                        ("door-byte-m5", ["G90", "G21", "M3 S1000", "M5", WAIT_IDLE] + door
                         + ["M3 S500"])):
        data = run_session(name, steps + WITNESS, conf=DENSITY_CONF_FLOORED)
        lit = check_runs(name, data, "*dl",
                         "a 0x84 during a jog under M3 S1000 and a cycle start ran the rest of the "
                         "jog as a lit cycle")
        print("PASS [%s]: a 0x84 and a cycle start during a jog shipped no FIRE tick; the cut "
              "after is lit (%d)" % (name, lit[-1]))

    # The second byte of 'n with acute' (UTF-8 C5 84), in a comment of a
    # line sent while a cut runs.
    name = "door-byte-comment"
    steps = ["G90", "G21", "G1 F1200", "M3 S500", "G1 X20", "G1 X25 (\u0144)", WAIT_IDLE]
    data = run_session(name, steps, conf=DENSITY_CONF_FLOORED)
    text = run_session.text
    if "lid opened" in text or "<Door" in text:
        fail("[%s] a 0x84 riding a comment took the door: %r" % (name, text[-300:]))
    ticks = tick_bytes(data)
    xsteps = sum(1 for t in ticks if t & 0x01)
    if abs(xsteps - round(25 * STEPS_PER_MM)) > 2:
        fail("[%s] %d X steps, expected %d: the cut did not run to its end"
             % (name, xsteps, round(25 * STEPS_PER_MM)))
    lit = check_runs(name, data, "l", "the cut was cut short")
    print("PASS [%s]: a 0x84 in a comment during a cut canceled nothing: the cut ran its %d X "
          "steps, lit (%d)" % (name, xsteps, lit[0]))


def rule_33_starve_mid_block():
    """Rule 33: a cut that the planner ran dry in the middle of relights
    for the rest of its block. The protocol-thread stall test hook
    (GFSINK_PROTO_STALL_MS) holds the protocol thread off the CPU once, a
    second into the cut, longer than the prepared segments last: the
    producer runs out mid-block, the run ends, and the same block runs on
    as a second run. The cut's first segment carried the level (a rapid
    came before it), so under M3 no later segment of the block carries
    one; the run-start re-assert lights the rest. M4 updates every
    segment."""
    for mode in ("M3", "M4"):
        name = "starve-%s" % mode.lower()
        steps = ["G90", "G21", "%s S1000" % mode, WAIT_IDLE, "G0 X5", WAIT_IDLE,
                 "G1 X40 F1200", WAIT_IDLE] + WITNESS
        data = run_session(name, steps, conf=DENSITY_CONF_FLOORED,
                           env_extra={"GFSINK_PROTO_STALL_MS": "600"})
        # The rapid, the cut's two runs on either side of the starve, the
        # witness: a cut that shows as one run had no starve to judge.
        lit = check_runs(name, data, "dlll", "the rest of the cut after the starve ran dark")
        print("PASS [%s]: the cut ran dry mid-block and its rest relit (%d and %d FIRE ticks on "
              "either side of the starve)" % (name, lit[1], lit[2]))


def rule_34_go_home_dark():
    """Rule 34: G28 and G30 traverse dark. Both are non-modal, so the cut's
    G1 stays modal through them; in laser mode their moves (to the
    intermediate point, and to the stored position) are restricted laser
    motions, planned at zero power under M3 and M4 alike, while the cut
    before each and after each stays lit."""
    for mode in ("M3", "M4"):
        name = "go-home-%s" % mode.lower()
        # Short moves: the rule judges the level a traversal is planned at.
        cut = ["G1 X6", WAIT_IDLE]
        steps = (["G90", "G21", "G28.1", "G30.1", "G1 F1200", "%s S1000" % mode] + cut
                 + ["G28 X8 Y0", WAIT_IDLE] + cut                  # via an intermediate point
                 + ["G91", "G28 X0 Y0", "G90", WAIT_IDLE] + cut    # the post idiom
                 + ["G30 X8 Y0", WAIT_IDLE] + cut
                 + ["G28", WAIT_IDLE] + cut)                       # straight to the stored position
        data = run_session(name, steps, conf=DENSITY_CONF_FLOORED)
        lit = check_runs(name, data, "ldldldldl",
                         "a G28 or G30 traversal carried the modal power of the cut before it")
        print("PASS [%s]: four G28/G30 traversals with G1 modal shipped dark; the five cuts around "
              "them are lit (%s)" % (name, lit[0::2]))


# The Z turns of the canned-m3 session (a Z step down, then the next Z
# step up: a hole's or a peck's bottom), in order, and which of them a P
# word dwells at. A one-step Z move to the bottom and the one back up turn
# in about 200 ms of stream on their own; a dwell, however short, adds a
# stop and a fresh stream's pad, about 375 ms in all. 290 ms splits them.
PECK_TURN_CYCLE = ("G81", "G82 P0.05", "G83 peck 1", "G83 peck 2", "G73 peck 1",
                   "G73 peck 2", "G85", "G89 P0.05", "G86 P0.05")
PECK_TURN_DWELLS = (False, True, False, False, False, False, False, True, True)
PECK_TURN_MAX_TICKS = int(0.29 * MACHINE_TICK_HZ)


def z_turns(ticks):
    """The stepless ticks between a Z step down and the Z step up after it,
    for each such turn in the dump."""
    turns, last = [], None
    for i, b in enumerate(ticks):
        if b & 0x20:
            up = bool(b & 0x40)
            if last is not None and up and not last[1]:
                turns.append(i - last[0])
            last = (i, up)
    return turns


def rule_35_canned_dark():
    """Rule 35: a canned cycle traverses dark. In laser mode G73, G81, G82,
    G83, G85, G86 and G89 are restricted laser motions: every move of a
    cycle (the rapid to the hole, the rapid to R, the feeds in Z, the
    retracts) is planned at zero power, whatever motion mode was modal
    before it (G1, G0 and G2 each come before two of the first six), and
    the cuts between the cycles are lit; G86's spindle-off before its
    retract and its restore after it light nothing. The one session, canned-m3, proves the rule under
    M4 as well: a restricted block is never rate-adjusted, so under M4 a
    canned block is planned static at zero, on the same path as under M3
    (rule 34 keeps its M4 half, where the core takes another path: no
    forced sync). The Z moves step a few
    times a millimeter, so a cycle shows as a rapid and a run of single Z
    steps: every move that is no cut is judged dark, the cuts are counted,
    and Z steps between two cuts show that a cycle ran there. Z stays
    inside the lens's envelope (its reference is 3.42 here), and the moves
    are short: what the rule judges is the level each move is planned at,
    not its length. Each Z turn (a step down, then a step up) is a hole's
    or a peck's bottom: G81, G85 and every G83 and G73 peck turn there
    with no dwell, and G82, G89 and G86 dwell for their P word, which shows
    the gauge sees a dwell as short as 50 ms."""
    cycles = [
        "G1 X56 Y50",                               # a cut: G1 modal
        "G81 X53 Y53 Z3.0 R3.5 F600", "G80",
        "G1 X58 Y53 F1200",                         # a cut: G1 modal
        "G82 X53 Y50 Z3.0 R3.5 P0.05 F600", "G80",
        "G0 X50 Y50",                               # a rapid: G0 modal
        "G83 X53 Y53 Z3.0 R3.5 Q0.25 F600", "G80",
        "G0 X50 Y53",
        "G73 X53 Y50 Z3.0 R3.5 Q0.25 F600", "G80",
        "G2 X57 Y50 I2 J0 F1200",                   # a cut: G2 modal
        "G85 X53 Y53 Z3.0 R3.5 F600", "G80",
        "G2 X49 Y53 I-2 J0 F1200",                  # a cut: G2 modal
        "G89 X53 Y50 Z3.0 R3.5 P0.05 F600", "G80",
        "G1 X58 Y50 F1200",                         # a cut: G1 modal
        "G86 X53 Y53 Z3.0 R3.5 P0.05 F600", "G80",  # its spindle-off, retract and restore
        "G1 X58 Y53 F1200",                         # the cut after
    ]
    cuts = 6
    name = "canned-m3"
    steps = ["G90", "G21", "G0 X50 Y50", WAIT_IDLE, "F1200", "M3 S1000"]
    for line in cycles:
        steps += [line] if line == "G80" else [line, WAIT_IDLE]
    def judge(data):
        ticks = tick_bytes(data)
        runs = motion_runs(ticks)
        check_fire_gaps(name, data)
        check_termination(name, data)
        if run_session.text.count("laser armed") != 1:
            fail("[%s] armed %d times: the window closed under the session, so its dark moves "
                 "prove nothing" % (name, run_session.text.count("laser armed")))
        lit = []
        for i, run in enumerate(runs):
            fire = fire_on_run(ticks, run)
            if fire >= 0.5 * (run[1] - run[0] + 1):
                lit.append(i)
            elif fire:
                fail("[%s] move %d of %d is no cut and shipped %d FIRE ticks over %d ticks of "
                     "motion: a canned cycle ran at the modal power"
                     % (name, i + 1, len(runs), fire, run[1] - run[0] + 1))
        if len(lit) != cuts:
            fail("[%s] %d lit moves, expected the %d cuts: %s" % (name, len(lit), cuts, runs))
        for a, b in zip(lit, lit[1:]):
            if not any(t & 0x20 for r in runs[a + 1:b] for t in ticks[r[0]:r[1] + 1]):
                fail("[%s] no Z step between cut %d and cut %d: no canned cycle ran there"
                     % (name, lit.index(a) + 1, lit.index(b) + 1))
        turns = z_turns(ticks)
        if len(turns) != len(PECK_TURN_DWELLS):
            fail("[%s] %d Z turns (down, then up), expected %d: %s"
                 % (name, len(turns), len(PECK_TURN_DWELLS), turns))
        for k, (gap, dwells) in enumerate(zip(turns, PECK_TURN_DWELLS)):
            if (gap > PECK_TURN_MAX_TICKS) != dwells:
                fail("[%s] Z turn %d of %d (%s) waits %d ticks (%.0f ms): %s"
                     % (name, k + 1, len(turns), PECK_TURN_CYCLE[k], gap,
                        gap * 1e3 / MACHINE_TICK_HZ,
                        "its P dwell did not show" if dwells else
                        "a peck or a hole bottom that no P word asks to dwell dwelled"))
        print("PASS [%s]: seven canned cycles and the rapids between them shipped no FIRE tick "
              "(%d moves); the six cuts between the cycles are lit; the bottoms of G81, "
              "G85 and the G83 and G73 pecks turn in at most %.0f ms, the P-dwelling G82, "
              "G89 and G86 longer (%s ms)"
              % (name, len(runs) - cuts, PECK_TURN_MAX_TICKS * 1e3 / MACHINE_TICK_HZ,
                 ", ".join("%.0f" % (g * 1e3 / MACHINE_TICK_HZ) for g in turns)))

    run_session(name, steps, conf=DENSITY_CONF_FLOORED, needs_reference=True, judge=judge)


def main():
    # --- session A: M4 dynamic power, rules 1-6 + 7-8 -------------------
    data = run_session("m4", JOB_M4, conf=ANALOG_CONF)
    fire_ticks, powers, x_max, tail_steps = check_m4_job(data)
    check_termination("m4", data)

    # --- session Z: the lens in the stream --------------------------------
    run_session("z", JOB_Z, conf=LENS_CONF, arm_required=False, needs_reference=True,
                judge=lambda zdata: check_z_move("z", zdata))
    gap_a = check_fire_gaps("m4", data)
    print("PASS [m4]: %d bytes, %d power bytes, %d fire ticks, powers %s, "
          "X peak %d steps net 0, %d dark return steps, max fire gap %d"
          % (len(data), sum(1 for b in data if b & 0x80), len(fire_ticks),
             powers, x_max, tail_steps, gap_a))

    # --- session D: power ladder, rule 10 -------------------------------
    data = run_session("ladder", JOB_LADDER, conf=ANALOG_CONF)
    counts = check_power_ladder("ladder", data, LADDER_DUTY)
    check_termination("ladder", data)
    gap_d = check_fire_gaps("ladder", data)
    print("PASS [ladder]: %d bytes, duties %s fire ticks %s, max fire gap %d"
          % (len(data), list(LADDER_DUTY),
             [counts[d] for d in LADDER_DUTY], gap_d))

    # --- session E: the same ladder under the density model -------------
    # Unfloored through the config key (laser_floor_density = 0), which
    # the arm loads into $35.
    dens = run_session("density", JOB_LADDER, conf=DENSITY_CONF)
    rendered = check_density("density", dens, DENSITY_LEVEL, DENSITY_PERIOD_TICKS,
                             DENSITY_MIN_MACHINE_TICKS, LADDER_TICKS)
    check_termination("density", dens)
    if "laser armed (density, floor 0 %, curve off)" not in run_session.text:
        fail("[density] the arm did not select the density model at floor 0")
    print("PASS [density]: %d bytes, %d power bytes all at full duty, "
          "level->density %s"
          % (len(dens), sum(1 for b in dens if b & 0x80), rendered))

    # --- rule 13: the model masks, it never sources ---------------------
    d_fire, a_fire = check_mask(data, dens)
    print("PASS [mask]: identical motion grid, %d density fire ticks all "
          "inside the %d the core commanded" % (d_fire, a_fire))

    # --- session F: full level under the model is continuous fire -------
    full = run_session("density-full", JOB_M3_TERM, conf=DENSITY_CONF)
    ticks = tick_bytes(full)
    spans = fire_spans(ticks)
    if not spans:
        fail("[density-full] no FIRE bits in the stream")
    a, b = spans[0]
    got = sum(1 for t in ticks[a:b] if t & 0x10) / float(b - a)
    if got != 1.0:
        fail("[density-full] S1000 rendered density %.4f, expected 1.0" % got)
    check_termination("density-full", full)
    gap_f = check_fire_gaps("density-full", full)
    print("PASS [density-full]: S1000 -> density 1.0000 over %d ticks, ends dark, max fire gap %d"
          % (b - a, gap_f))

    # --- session G: churn under the model (rules 7-9 still hold) --------
    ch = run_session("density-churn", JOB_CHURN, conf=DENSITY_CONF)
    if not count_fire(ch):
        fail("[density-churn] no FIRE bits in the stream")
    check_termination("density-churn", ch)
    gap_e = check_fire_gaps("density-churn", ch)
    # Rule 17: the churn stream carries no runaway pad. Bytes are the time
    # axis, one per machine tick, so the stream's length IS how long the
    # machine plays it. A cycle that resumes while the kernel still drains
    # re-bases production onto the wall cursor; if the producer's lead lets
    # production stay ahead of that cursor across the gap, the re-base is
    # skipped and the overshoot is inherited by every cycle after it. That
    # is what GFSINK_LEAD_MS_MAX bounds, and this is what catches it.
    churn_s = len(ch) / MACHINE_TICK_HZ
    if churn_s > CHURN_BUDGET_S:
        fail("[density-churn] stream is %.0f ms of playout, over the %.0f ms budget: "
             "the cycle re-base is leaving pad behind"
             % (churn_s * 1e3, CHURN_BUDGET_S * 1e3))
    print("PASS [density-churn]: %d bytes, %d fire ticks, max fire gap %d, "
          "%.0f ms of playout (budget %.0f)"
          % (len(ch), count_fire(ch), gap_e, churn_s * 1e3, CHURN_BUDGET_S * 1e3))

    # --- session I: a level set while idle still cuts (rule 14) ---------
    # Under the shipped density model the level rides the FIRE bits at full
    # duty: each move's span must render the level its own S asked for, not
    # the one before it, and the stream ends dark.
    idle_s = run_session("idle-s", JOB_IDLE_S, conf=DENSITY_CONF_FLOORED)
    got = check_density("idle-s", idle_s, tuple(duty_for(l) for l in IDLE_S_LEVELS),
                        DENSITY_PERIOD_TICKS, DENSITY_MIN_MACHINE_TICKS, IDLE_S_TICKS)
    check_termination("idle-s", idle_s)
    print("PASS [idle-s]: standalone S across idle gaps -> densities %s, each its own level"
          % [d for _l, d in got])

    # --- session J: M5 executed while idle darkens the next run (rule 16) ---
    name = "m5-idle-density"
    data = run_session(name, JOB_M5_IDLE, conf=DENSITY_CONF)
    spans = check_cut_spans(name, tick_bytes(data), 2, M5_IDLE_TICKS,
                            "the two G1 moves: FIRE rode a rapid after M5, "
                            "or the bare G0 sent with the spindle off")
    check_termination(name, data)
    print("PASS [%s]: M5 at idle -> the rapids after it and a bare G0 ship "
          "dark; 2 fire spans of %s ticks"
          % (name, [s1 - s0 for s0, s1 in spans]))

    # --- session K: the next job, at the same level, fires (rule 17) ---
    name = "next-job-density"
    data = run_session(name, JOB_NEXT + JOB_NEXT, conf=DENSITY_CONF)
    text = run_session.text
    if text.count("laser armed") != 2 or text.count("laser disarmed") != 2:
        fail("[%s] expected two armed windows closed by M2 (armed %d, "
             "disarmed %d)" % (name, text.count("laser armed"),
                               text.count("laser disarmed")))
    spans = check_cut_spans(name, tick_bytes(data), 2, M5_IDLE_TICKS,
                            "one G1 per job: the second job's M3 at the "
                            "first job's S lit nothing, or a rapid fired")
    check_termination(name, data)
    print("PASS [%s]: the next job's M3 at the previous job's S fires its "
          "G1; 2 fire spans of %s ticks"
          % (name, [s1 - s0 for s0, s1 in spans]))

    # --- rule 18: the floor is derived from the key, never typed --------
    # The same ladder with a $35=0 typed ahead of it, under the shipped
    # density default (no floor key): the arm loads the board's floor and
    # every rung renders through it.
    floored = run_session("floor-derived", ["$$"] + JOB_DENSITY + [WAIT_IDLE, "$$"],
                          conf=DENSITY_CONF_FLOORED)
    text = run_session.text
    expect_levels = tuple(duty_for(x) for x in LADDER_S)
    check_density("floor-derived", floored, expect_levels, DENSITY_PERIOD_TICKS,
                  DENSITY_MIN_MACHINE_TICKS, LADDER_TICKS)
    if "laser armed (density, floor %g %%, curve off)" % PWM_MIN_PCT not in text:
        fail("[floor-derived] the arm report does not name the derived floor "
             "(text: %r)" % text[-400:])
    # The two $$ reads: the fresh controller's, and the one after the arm
    # overwrote the typed $35. The typed line itself is not echoed.
    reads = {k: [float(v) for v in re.findall(r"^\$%s=([-\d.]+)" % k, text, re.M)]
             for k in ("31", "35")}
    if len(reads["31"]) != 2 or len(reads["35"]) != 2:
        fail("[floor-derived] expected two $$ reads of $31 and $35, got %s" % reads)
    if reads["31"] != [0.0, 0.0]:
        fail("[floor-derived] $31 reads %s, not 0: the bottom of the S range is no longer "
             "the floor" % reads["31"])
    if reads["35"] != [PWM_MIN_PCT, PWM_MIN_PCT]:
        fail("[floor-derived] $35 reads %s (fresh, after the arm), expected the board's floor "
             "%g both times" % (reads["35"], PWM_MIN_PCT))
    counts = int(PWM_PERIOD * reads["35"][0] / 100.0)
    if counts < PWMSAR_FLOOR_MIN:
        fail("[floor-derived] the floor lands at PWMSAR %d, below the %d the tube needs"
             % (counts, PWMSAR_FLOOR_MIN))
    print("PASS [floor-derived]: a typed $35=0 is overwritten at the arm; the "
          "ladder renders through the %g %% floor key, levels %s; $31=0 and $35=%g "
          "(PWMSAR %d) fresh and after the arm"
          % (PWM_MIN_PCT, list(expect_levels), PWM_MIN_PCT, counts))

    # --- rule 20: the corner rolloff starves the accel head -------------
    # One long M4 line from rest under the curve, at gamma 1 and the
    # default 2. The accelerate-in head runs velocity-scaled; its
    # rendered density must drop with the exponent while the cruise
    # middle stays put.
    # F6000 = 100 mm/s: the accel from rest lasts ~143 ms (~4000 ticks),
    # so the first 2000 ticks are genuinely velocity-scaled.
    JOB_M4_LONG = ["G91", "G21", "M4 S1000", "G1 X60 F6000", "M5"]
    head_ticks = 2000
    dens_head = {}
    dens_mid = {}
    for gname, gconf in (("g1", "laser_corner_gamma = 1\n"), ("g2", "")):
        data = run_session("rolloff-" + gname, JOB_M4_LONG,
                           conf=DENSITY_CONF_CURVED + gconf)
        ticks = tick_bytes(data)
        spans = fire_spans(ticks)
        if len(spans) != 1:
            fail("[rolloff-%s] %d fire spans, expected 1" % (gname, len(spans)))
        a, b = spans[0]
        seg = ticks[a:b]
        head = seg[:head_ticks]
        mid_a = len(seg) // 2 - 2000
        mid = seg[mid_a:mid_a + 4000]
        dens_head[gname] = sum(1 for t in head if t & 0x10) / float(len(head))
        dens_mid[gname] = sum(1 for t in mid if t & 0x10) / float(len(mid))
    if not dens_head["g2"] < dens_head["g1"] - 0.02:
        fail("[rolloff] gamma 2 does not starve the accel head (g1 %.3f, g2 %.3f)"
             % (dens_head["g1"], dens_head["g2"]))
    if abs(dens_mid["g2"] - dens_mid["g1"]) > 0.02:
        fail("[rolloff] gamma changed the cruise density (g1 %.3f, g2 %.3f): it "
             "must shape only the rolloff" % (dens_mid["g1"], dens_mid["g2"]))
    print("PASS [rolloff]: accel-head density %.3f at gamma 1 -> %.3f at the "
          "default 2; cruise %.3f alike" % (dens_head["g1"], dens_head["g2"],
                                            dens_mid["g1"]))

    # --- rule 21: a feed hold leaves no dark ground, in either mode -----
    # One long line at 100 mm/s, held mid-move and resumed. The planned
    # deceleration runs lit (M4 velocity-scaled, M3 constant), the
    # stationary stretch is dark, and the acceleration out of the hold is
    # lit from its first step: a pause is a sharp corner in time. The
    # first-window check is what pins the M3 resume, which once ran dark
    # for a segment buffer because the segments prepped while held
    # carried no spindle update.
    HOLD_WIN = int(0.025 * MACHINE_TICK_HZ)         # 25 ms at the machine tick
    HOLD_EDGE = int(120 * XY_SCALE)                 # one pulse straddles each edge
    for mode, job in (("m4", ["G90", "G21", "M4 S0", "G1 X150 F6000 S500"]),
                      ("m3", ["G90", "G21", "M3 S500", "G1 X150 F6000"])):
        steps = job + [("sleep", 0.7), ("rt", b"!"), ("wait_state", "Hold:0"),
                       ("sleep", 0.5), ("rt", b"~"), WAIT_IDLE, "M5"]
        data = run_session("hold-" + mode, steps, conf=DENSITY_CONF_FLOORED)
        check_fire_gaps("hold-" + mode, data)
        ticks = tick_bytes(data)
        step = [1 if t & 0x05 else 0 for t in ticks]
        fire = [1 if t & 0x10 else 0 for t in ticks]
        first = step.index(1)
        last = len(step) - 1 - step[::-1].index(1)
        best, run = (0, 0), 0
        for i in range(first, last + 1):
            if step[i]:
                if run > best[0]:
                    best = (run, i - run)
                run = 0
            else:
                run += 1
        dlen, dstart = best
        dend = dstart + dlen
        if dlen < 2000:
            fail("[hold-%s] no hold in the stream (longest stepless run %d ticks)"
                 % (mode, dlen))
        decel = sum(fire[dstart - HOLD_WIN:dstart])
        dwell = sum(fire[dstart + HOLD_EDGE:dend - HOLD_EDGE])
        accel = sum(fire[dend:dend + HOLD_WIN])
        if decel < 50:
            fail("[hold-%s] the deceleration into the hold ran dark (%d fire ticks in "
                 "its last 25 ms)" % (mode, decel))
        if dwell:
            fail("[hold-%s] FIRE while held: %d fire ticks in the stationary stretch"
                 % (mode, dwell))
        if accel < 50:
            fail("[hold-%s] the resume ran dark (%d fire ticks in the 25 ms after the "
                 "first step)" % (mode, accel))
        print("PASS [hold-%s]: lit into the hold (%d fire ticks), dark while held "
              "(%d ticks), lit from the first step out (%d fire ticks)"
              % (mode, decel, dlen, accel))

    # --- rule 24: the verdict's pause tier -------------------------------
    # One long line at 50 mm/s, under M4. Mid-move the engine's verdict
    # goes to its pause tier (OVERTEMP: hold, fire blocked, no resume): the
    # client takes the feed hold, and the deceleration into it stays lit to
    # the stop. Under M4 the core updates the power on every segment of the
    # ramp, so the cut proves both gates the pause holds open: the per-tick
    # gate and the per-segment update (under M3 only the first). The
    # stationary stretch is dark; the latch is not written. A ~ under the standing verdict,
    # which is what a button press or a sender does, is refused at the
    # resume gate: the job stays held where it stopped, one hold in the
    # stream, and the refusal says so. The clean verdict then resumes the
    # hold the client took, and the rest of the line cuts lit; M2 closes
    # the window and locks.
    TICK_HZ = MACHINE_TICK_HZ
    steps = ["G90", "G21", "M4 S500", "G1 X150 F3000", ("sleep", 0.7),
             ("verdict", "hold"), ("wait_state", "Hold:0"), ("sleep", 0.5),
             ("rt", b"~"), ("sleep", 1.2), ("wait_state", "Hold:0"),
             ("sleep", 0.5), ("verdict", "clean"), WAIT_IDLE, "M5", "M2",
             ("expect_text", "laser disarmed")]
    data = run_session("verdict-rehold", steps, conf=DENSITY_CONF_FLOORED)
    check_fire_gaps("verdict-rehold", data)
    text = run_session.text
    if "the job stays held" not in text or "held again" in text:
        fail("[verdict-rehold] the ~ under the standing verdict was not refused with the job held")
    if "resuming" not in text:
        fail("[verdict-rehold] the client did not resume its own hold once the verdict cleared")
    if "fire masked, job held" not in text:
        fail("[verdict-rehold] the pause tier did not report the masked hold")
    if text.count("laser armed") != 1:
        fail("[verdict-rehold] armed %d times: the pause tier closed the window and the "
             "resume re-armed it (it must hold under the open window)" % text.count("laser armed"))
    if "latch locked" in text.split("Pgm End")[0]:
        fail("[verdict-rehold] the pause tier locked the latch")
    if "ALARM" in text:
        fail("[verdict-rehold] the pause tier raised an alarm")
    ticks = tick_bytes(data)
    fire = [1 if t & 0x10 else 0 for t in ticks]
    step = [1 if t & 0x05 else 0 for t in ticks]
    last = len(step) - 1 - step[::-1].index(1)
    holds = holds_in(ticks)
    if len(holds) != 1:
        fail("[verdict-rehold] expected one hold in the stream (the ~ refused), found %d: %s"
             % (len(holds), holds))
    lit_lead = check_decel_lit("verdict-rehold", ticks, holds[0],
                               "a pause keeps the beam through its first deceleration")
    held = check_hold_dark("verdict-rehold", ticks, holds[0],
                           "the pause tier masks FIRE while it holds")
    lit_after = sum(fire[holds[0][1]:last + 1])
    if lit_after < 50:
        fail("[verdict-rehold] the resume after the clean verdict ran dark (%d fire ticks)"
             % lit_after)
    seq = latch_transitions(run_session.latch)
    if seq != ["unlock", "lock"]:
        fail("[verdict-rehold] latch ownership sequence %s, expected unlock (arm) and lock "
             "(program end) only: a pause must not write the latch" % seq)
    print("PASS [verdict-rehold]: held lit to %d ticks before the stop, dark while held (%d "
          "ticks), the ~ refused with the job held, lit after the clear (%d fire ticks), latch %s"
          % (lit_lead, held, lit_after, seq))

    # --- rule 25: the verdict's fail tier --------------------------------
    # The same line; mid-move the verdict goes to AIRFLOW. The job ends:
    # window closed, latch locked, ALARM:3, the stream short and dark at
    # its end, and the clean verdict that follows resumes nothing.
    steps = ["G90", "G21", "M3 S500", "G1 X150 F3000", ("sleep", 0.7),
             ("verdict", "fail"), ("wait_state", "Alarm", 5.0),
             ("expect_text", "laser disarmed"), ("verdict", "clean"), ("sleep", 1.0),
             ("rt", b"~"), ("sleep", 0.5), ("wait_state", "Alarm", 2.0), "$X"]
    data = run_session("verdict-fail", steps, conf=DENSITY_CONF_FLOORED)
    text = run_session.text
    if "ALARM:3" not in text:
        fail("[verdict-fail] the fail tier did not end the job with ALARM:3")
    if "AIRFLOW" not in text:
        fail("[verdict-fail] the fail tier did not name the verdict")
    if "resuming" in text or "held again" in text:
        fail("[verdict-fail] the fail tier was treated as a pause")
    check_termination("verdict-fail", data)
    line_ticks = 150.0 / 50.0 * TICK_HZ
    lit = count_fire(data)
    if lit > line_ticks * 0.5:
        fail("[verdict-fail] %d fire ticks: the job ran on past the fail-tier verdict "
             "(the whole line is %d)" % (lit, line_ticks))
    seq = latch_transitions(run_session.latch)
    if seq != ["unlock", "lock"]:
        fail("[verdict-fail] latch ownership sequence %s, expected unlock (arm), lock "
             "(the fail tier), and nothing after" % seq)
    print("PASS [verdict-fail]: AIRFLOW mid-cut ended the job with ALARM:3, %d of %d ticks "
          "lit, ends dark, latch %s, ~ resumed nothing" % (lit, line_ticks, seq))

    # --- rule 26: a sender change mid-M3 darkens the hold's decel ---------
    steps = ["G90", "G21", "M3 S500", "G1 X150 F3000", ("sleep", 0.7),
             ("reconnect", 0.3), ("wait_state", "Hold:0", 5.0), ("sleep", 0.5),
             ("rt", b"\x18"), ("sleep", 0.5)]
    data = run_session("sender-drop", steps, conf=DENSITY_CONF_FLOORED)
    ticks = tick_bytes(data)
    check_fire_gaps("sender-drop", data)
    check_termination("sender-drop", data)
    # No cycle follows the hold here, so the stream ends on the hold's
    # deceleration: the stop is the tick after the last step.
    step = [1 if t & 0x25 else 0 for t in ticks]
    if 1 not in step:
        fail("[sender-drop] no motion in the stream")
    stop = len(step) - step[::-1].index(1)
    if count_fire(data) < 1000:
        fail("[sender-drop] the cut before the sender change ran dark (%d fire ticks)"
             % count_fire(data))
    dark = check_decel_dark("sender-drop", ticks, (stop, stop),
                            "the gate must follow the window closed on the sender change")
    seq = latch_transitions(run_session.latch)
    if seq != ["unlock", "lock"]:
        fail("[sender-drop] latch ownership sequence %s, expected unlock (arm), lock "
             "(the sender change), and nothing after it: the reset unlocks nothing" % seq)
    print("PASS [sender-drop]: the sender change held the job with the decel dark from %d "
          "ticks before the stop, latch %s" % (dark, seq))

    # --- rule 27: a stale verdict holds the moment the cache expires -----
    # The engine stops publishing mid-cut. The client reads the file
    # every 500 ms and its cache expires on its own clock between two
    # reads: the hold must land at the expiry, not at the next read. With
    # the engine gone nothing vouches for the airflow, so fire is stripped
    # at once and the deceleration runs dark. The session runs under M3,
    # where FIRE needs only the per-tick gate: a gate left open shows here,
    # where under M4 the per-segment update could hide it. The engine's
    # return resumes the cut lit.
    steps = ["G90", "G21", "M3 S500", "G1 X150 F3000", ("sleep", 0.7),
             ("verdict", "stale"), ("wait_state", "Hold:0", 6.0), ("sleep", 0.5),
             ("verdict", "clean"), WAIT_IDLE, "M5", "M2", ("expect_text", "laser disarmed")]
    data = run_session("verdict-stale", steps, conf=DENSITY_CONF_FLOORED)
    check_fire_gaps("verdict-stale", data)
    text = run_session.text
    if "cooling service lost" not in text:
        fail("[verdict-stale] the client did not report the engine gone")
    if "resuming" not in text or "restored" not in text:
        fail("[verdict-stale] the client did not resume once the engine returned")
    ticks = tick_bytes(data)
    holds = holds_in(ticks)
    if len(holds) != 1:
        fail("[verdict-stale] expected one hold in the stream, found %d: %s" % (len(holds), holds))
    dark = check_decel_dark("verdict-stale", ticks, holds[0],
                            "a stale verdict strips fire at once: its deceleration runs dark")
    held = check_hold_dark("verdict-stale", ticks, holds[0], "a stale verdict masks FIRE while it holds")
    fire = [1 if t & 0x10 else 0 for t in ticks]
    step = [1 if t & 0x05 else 0 for t in ticks]
    last = len(step) - 1 - step[::-1].index(1)
    lit_after = sum(fire[holds[0][1]:last + 1])
    if lit_after < 50:
        fail("[verdict-stale] the resume after the engine's return ran dark (%d fire ticks)" % lit_after)
    seq = latch_transitions(run_session.latch)
    if seq != ["unlock", "lock"]:
        fail("[verdict-stale] latch ownership sequence %s, expected unlock (arm) and lock "
             "(program end) only" % seq)
    print("PASS [verdict-stale]: the expired cache held the job dark from %d ticks (%.0f ms) "
          "before the stop, dark while held (%d ticks), lit after the return (%d fire ticks), "
          "latch %s" % (dark, dark * 1e3 / MACHINE_TICK_HZ, held, lit_after, seq))

    # --- rules 28 and 29: the stalls -------------------------------------
    # The step density the job plans: F3000 at 53.333 steps/mm is 2667
    # steps/s, 9.5 per 100 ticks. A clamp compresses the late events onto
    # consecutive bytes, which is what the window count catches.
    STALL_JOB = ["G90", "G21", "G1 X150 F3000"]
    ARMED_STALL_JOB = ["G90", "G21", "M3 S500", "G1 X150 F3000"]
    PLANNED_PER_100 = 3000.0 / 60.0 * STEPS_PER_MM / MACHINE_TICK_HZ * 100.0
    BURST_LIMIT = int(PLANNED_PER_100 * 1.3) + 1

    def max_steps_per_window(ticks, win=100):
        worst = 0
        for i in range(0, max(1, len(ticks) - win), win // 2):
            worst = max(worst, sum(1 for t in ticks[i:i + win] if t & 0x01))
        return worst

    # 28a: the armed stall is a fault. The job ends in ALARM:17; a reset
    # and an unlock bring the controller back so the session can end. The
    # session homes first (the scripted gfcloud home): the fault drops the
    # reference it set. Homed, a jog past X min is held at the edge (the
    # X/Y soft limits: no motion, Idle) and the anchor is published; after
    # the fault and $X, a jog to X-5 ends there (no soft limit: X and Y are
    # not homed) and the anchor is gone.
    def anchor_is(present):
        def judge_anchor(state_dir):
            if os.path.exists(os.path.join(state_dir, "grblhal.homed")) != present:
                fail("[stall-armed] the homing anchor is %s" % ("missing after the home" if present
                                                               else "still there after the fault"))
        return judge_anchor
    steps = (["$H", WAIT_IDLE, ("reply", "$J=G91X-1000F600", "ok"), ("sleep", 0.3), ("poll",),
              ("call", anchor_is(True))]
             + ARMED_STALL_JOB
             + [("wait_state", "Alarm", 6.0), ("expect_text", "laser disarmed", 3.0),
                ("rt", b"\x18"), ("sleep", 1.0), "$X", ("call", anchor_is(False)),
                ("reply", "$J=G90X-5F600", "ok"), WAIT_IDLE, ("poll",)])
    data = run_session("stall-armed", steps,
                       conf=DENSITY_CONF_FLOORED + "homing_mode = gfcloud\ngfcloud_home_cmd = true\n",
                       env_extra={"GFSINK_STALL_MS": "300"})
    text, err = run_session.text, run_session.err
    held = run_session.polls[0] if run_session.polls else ""
    if not held.startswith("<Idle"):
        fail("[stall-armed] homed, a jog past X min was not held at the edge: %r" % held)
    after = run_session.polls[1] if len(run_session.polls) > 1 else ""
    m = re.search(r"MPos:(-?[\d.]+)", after)
    if not m or float(m.group(1)) > -4.0:
        fail("[stall-armed] after the fault and $X a jog to X-5 did not run past X0: %r" % after)
    if "ALARM:17" not in text:
        fail("[stall-armed] a producer stall inside the armed window did not fault (no ALARM:17)")
    # The sender is told the cause and that the reference went, ahead of
    # the alarm: its stock recovery unlocks after ALARM:17.
    told = text.find("Home before the coordinates are trusted")
    if told < 0 or told > text.find("ALARM:17") or "late steps while the laser was armed" not in text:
        fail("[stall-armed] no message naming the cause and the lost reference ahead of ALARM:17")
    if "late events while the laser is armed" not in err:
        fail("[stall-armed] the fault was not named in the log")
    ticks = tick_bytes(data)
    burst = max_steps_per_window(ticks)
    if burst > BURST_LIMIT:
        fail("[stall-armed] %d steps in a 100-tick window (planned %.1f): the clamped events "
             "were shipped as a burst" % (burst, PLANNED_PER_100))
    # The ticks the stalled producer had not reached ship dark: no FIRE on
    # the stepless stretch the stall leaves (the head may have stopped).
    check_fire_gaps("stall-armed", data)
    check_termination("stall-armed", data)
    seq = latch_transitions(run_session.latch)
    if seq != ["unlock", "lock"]:
        fail("[stall-armed] latch ownership sequence %s, expected unlock (arm), lock (the fault)" % seq)
    print("PASS [stall-armed]: a 300 ms producer stall while armed faulted with ALARM:17, "
          "%d steps per 100 ticks at most (planned %.1f), ends dark, latch %s; the home's "
          "reference and its anchor went with the fault" % (burst, PLANNED_PER_100, seq))

    # 28b: unarmed, the same stall is a warning and the move completes with
    # every step, compressed.
    data = run_session("stall-unarmed", STALL_JOB, conf=DENSITY_CONF_FLOORED,
                       arm_required=False, env_extra={"GFSINK_STALL_MS": "300"})
    text, err = run_session.text, run_session.err
    if "ALARM" in text:
        fail("[stall-unarmed] an unarmed stall raised an alarm")
    if "late events clamped" not in err:
        fail("[stall-unarmed] the clamp was not warned about in the log")
    ticks = tick_bytes(data)
    total = sum(1 for t in ticks if t & 0x01)
    want = round(150 * STEPS_PER_MM)
    if abs(total - want) > 2:
        fail("[stall-unarmed] %d X steps in the stream, expected %d: steps were lost" % (total, want))
    burst = max_steps_per_window(ticks)
    if burst <= BURST_LIMIT:
        fail("[stall-unarmed] no step burst in the stream (%d per 100 ticks): the stall knob "
             "did not stall the producer" % burst)
    print("PASS [stall-unarmed]: the same stall unarmed was warned, the move completed with "
          "all %d steps, the clamp visible as %d steps per 100 ticks" % (total, burst))

    # 29: a write stall stalls only the shipper. The producer keeps its
    # pace behind it, so nothing clamps and nothing bursts.
    data = run_session("write-stall", ARMED_STALL_JOB + [WAIT_IDLE, "M5"], conf=DENSITY_CONF_FLOORED,
                       env_extra={"GFSINK_WRITE_STALL_MS": "300"})
    text, err = run_session.text, run_session.err
    if "ALARM" in text:
        fail("[write-stall] a write stall raised an alarm")
    if "clamped" in err:
        fail("[write-stall] a write stall clamped producer events: the back-off held the lock")
    ticks = tick_bytes(data)
    total = sum(1 for t in ticks if t & 0x01)
    if abs(total - want) > 2:
        fail("[write-stall] %d X steps in the stream, expected %d" % (total, want))
    burst = max_steps_per_window(ticks)
    if burst > BURST_LIMIT:
        fail("[write-stall] %d steps in a 100-tick window (planned %.1f): a burst" % (burst, PLANNED_PER_100))
    lit = count_fire(data)
    if lit < 0.8 * want:
        fail("[write-stall] the cut ran dark through the stall (%d fire ticks)" % lit)
    check_termination("write-stall", data)
    print("PASS [write-stall]: a 300 ms write stall left the producer on pace: all %d steps, "
          "%d per 100 ticks at most, %d fire ticks, ends dark" % (total, burst, lit))

    # --- rule 22: a jog never fires, whatever the modal spindle says ----
    # The arm flow runs on the M3 (window open), the modal spindle is on
    # at S1000, and the jogs come from Idle: exactly what a sender's Fire
    # button plus its Move panel sends. Every jog tick ships dark, and the
    # cut after them is lit, from a stream state the jogs did not disturb.
    JOB_JOG = ["G91", "G21", "M3 S1000", WAIT_IDLE,
               "$J=G91X10F1200", WAIT_IDLE, "$J=G91X-10F1200", WAIT_IDLE,
               "G1 X10 F1200", WAIT_IDLE, "M5"]
    data = run_session("jog-dark", JOB_JOG)
    ticks = tick_bytes(data)
    # Runs sit back to back in the dump, so the three moves are told
    # apart by their steps: each is 10 mm, and the cut is the last third.
    total = sum(1 for t in ticks if t & 0x01)
    want_jog = 3 * round(10 * STEPS_PER_MM)
    if abs(total - want_jog) > 12 * XY_SCALE:
        fail("[jog-dark] %d X steps, expected about %d (three 10 mm moves)" % (total, want_jog))
    cut_from = 2 * (total // 3) - 2              # a fire tick may lead the cut's first step
    jog_fire = cut_fire = steps = 0
    for t in ticks:
        if t & 0x01:
            steps += 1
        if t & 0x10:
            if steps < cut_from:
                jog_fire += 1
            else:
                cut_fire += 1
    if jog_fire:
        fail("[jog-dark] %d FIRE ticks inside the jogs: a jog fired at the modal S" % jog_fire)
    if cut_fire < 100:
        fail("[jog-dark] the cut after the jogs ran dark (%d fire ticks)" % cut_fire)
    print("PASS [jog-dark]: two jogs under M3 S1000 shipped dark (%d fire ticks), the "
          "cut after them lit (%d)" % (jog_fire, cut_fire))

    # --- rules 30 to 32: no fire state outlives what commanded it --------
    rule_30_idle_push()
    rule_31_canceled_jog()
    rule_32_door_byte()
    rule_33_starve_mid_block()
    rule_34_go_home_dark()
    rule_35_canned_dark()

    # --- rule 23: the rolloff shapes against the block's own S ----------
    # Under the default gamma 2, a second cut at S1000 queued behind the
    # S300 cut must not change what the S300 cruise renders: the ratio the
    # rolloff bends is the segment's own velocity ratio, never the newest
    # S over the executing one.
    ref = run_session("rolloff-ref", ["G91", "G21", "M4 S300", "G1 X30 F6000", "M5"],
                      conf=DENSITY_CONF_CURVED)
    two = run_session("rolloff-two", ["G91", "G21", "M4 S300", "G1 X30 F6000",
                                      "G1 X30 F6000 S1000", "M5"],
                      conf=DENSITY_CONF_CURVED)
    rt = tick_bytes(ref)
    rs = fire_spans(rt)
    if len(rs) != 1:
        fail("[rolloff-two] reference: %d fire spans, expected 1" % len(rs))
    a, b = rs[0]
    mid = rt[(a + b) // 2 - 1000:(a + b) // 2 + 1000]
    dens_ref = sum(1 for t in mid if t & 0x10) / float(len(mid))
    # Rule 19: the reference cut is one M4 line at a known S under the
    # shipped curve, so its cruise (velocity ratio 1, no rolloff) pins the
    # curve's rendering end to end.
    if abs(dens_ref - CURVE_S300_DENSITY) > 0.02:
        fail("[rolloff-ref] the S300 cruise renders %.3f, expected %.3f through the "
             "bench-default curve" % (dens_ref, CURVE_S300_DENSITY))
    tt = tick_bytes(two)
    ts = fire_spans(tt)
    if len(ts) != 1:
        fail("[rolloff-two] %d fire spans, expected 1 (the two cuts join)" % len(ts))
    a, b = ts[0]
    q = a + (b - a) // 4                                  # the first cut's cruise
    first = tt[q - 1000:q + 1000]
    dens_first = sum(1 for t in first if t & 0x10) / float(len(first))
    if abs(dens_first - dens_ref) > 0.02:
        fail("[rolloff-two] the S300 cruise renders %.3f with S1000 queued behind it, "
             "%.3f alone: the rolloff shaped it against the parser's S" % (dens_first, dens_ref))
    print("PASS [rolloff-two]: the S300 cruise renders %.3f with S1000 queued behind it, "
          "%.3f alone" % (dens_first, dens_ref))

    print("PASS: all stream emission rules hold")


if __name__ == "__main__":
    main()
