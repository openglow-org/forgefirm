#!/usr/bin/env python3
# Copyright 2026 514 LLC d/b/a OpenGlow
# Written by Scott Wiederhold
# https://community.openglow.org
# SPDX-License-Identifier:    MIT
"""Stepper fault path drill - runs ON the board, debug-kernel dev image only.

    fault_inject_drill.py [--dir +x|-x]

A stepper driver fault in the middle of a run stops the engine at once,
parks FIRE and latches the fault. The module of the debug-kernel image
(GF_FAULT_INJECT) carries a write-only cnc/inject_fault: a write of a fault
line's number (0 to 2) takes that line's falling edge through the real
fault path (cnc_fault_inject, cnc.c): the line pending and the fault
tasklet scheduled, which latches the fault and, from any state but
"fault", stops the driver into "fault" (cnc_fault_halts, cnc_backtrack.h;
_driver_stop(self, STATE_FAULT) in fault_tasklet_fn) before it logs
"driver fault N" and "critical fault occurred: emergency stop". An enable
recovers a fault to idle once its lines read clear (cnc_cmd_enable,
cnc_cmd.h; cnc_op_clear_faults, cnc.c).

The drill, dark throughout: the laser latch stays locked, every stream
starts with a power byte of duty 0 and carries no FIRE bit, and Y and Z
stay locked (motor_lock 14, X live).

  masked  each line masked alone (ignored_faults): the write answers EPERM,
          the kernel stays idle and nothing latches or is logged.
  idle    one injection at idle: the fault latches and the driver goes to
          "fault" with nothing moving (cnc_fault_halts stops it from any
          state but "fault"), the three log lines; then the enable clears it.
  run     for each line: a dark run of 6 mm on X at 10 mm/s from where the
          head stands; once the X counter has advanced 1 mm, the line's
          number goes to cnc/inject_fault, and cnc/state, the position and
          the laser readbacks (laser_on, laser_enable) are sampled until the
          state reads "fault". Judged: "fault" within FAULT_BOUND_S of the
          write, the position still from there on, the readbacks 0 at every
          sample, the line's bit in cnc/faults, and the kernel log's
          "fault injection: stepper fault line N", "driver fault N" and
          "critical fault occurred: emergency stop" in that order. Then the
          enable clears the fault, the kernel reads idle with no fault, and
          a dark run back by the counted steps puts the head where it
          started, the X counter judged against the start.

The run's direction: with X referenced (the home anchor names X), the side
with 11 mm of the 495 mm work area free, or the one --dir names if it has
that room; with X unreferenced, --dir is required: you say which way has
11 mm free. The head moves 6 mm at most, and comes back.

Refuses (exit 2, nothing changed) unless cnc/inject_fault exists, the
kernel reads idle with no fault latched, the laser latch reads locked
(interlock_circuit bit 3), the X microstep mode is known, and nothing
holds the pulse device but forgectrl and what it supervises. With forgectrl
running, the drill stops it (/etc/init.d/forgectrl stop) and starts it
again at the end, then waits for the controller start's zeroing of the X
and Y counters, as every controller start leaves them; under the bench
page's takeover forgectrl is already stopped and the drill leaves it so.

Hand-back on every way out, the page's Abort (SIGTERM), a lost terminal
(SIGHUP) and a Ctrl-C included (the first sets all three to ignore, and
SIGTSTP is ignored throughout): the latch locked, a run left playing
halted, a latched fault cleared, ignored_faults, motor_lock and step_freq
as found, and the head returned by the counted steps when the counters'
frame is unchanged. Each check prints PASS or FAIL; a JSON record goes to
the bench data directory. Exit 0 only when every check passes.
"""
import argparse
import errno
import json
import math
import os
import signal
import subprocess
import sys
import time

import debug_kernel_drills as kmsg          # mark(), dmesg_since(): the kernel log window
import gate_a_kernel_drills as gate_a       # rd/wr/rd_pos, the pulse device, the signal ending
from gfbench import arming_processes, data_path
from forgetest import baseline
from forgetest.suite import kernel as catalog

rd, wr, rd_pos = gate_a.rd, gate_a.wr, gate_a.rd_pos

INJECT = 'cnc/inject_fault'
LINES = (0, 1, 2)                       # enum fault_condition: X, Y1, Y2
TICK_HZ = gate_a.TICK_HZ
X_LIVE = 14                             # motor_lock: Y1, Y2 and Z locked, X live
DIR_BACK = 0x02                         # step byte bit 1: X direction, set = -X
X_STEP = 0x01
RATE_MM_S = 10.0
ACCEL_MM_S2 = 100.0
RUN_MM = 6.0
INJECT_AFTER_MM = 1.0
EDGE_MARGIN_MM = 5.0
WORK_X_MM = 495.0                       # the work area's X (technical/machine/motion-hardware.md)
LEAD_S = 0.05                           # pads before a ramp
TAIL_S = 0.05
# The drill's limit for "fault" after the write, not a figure measured on
# the bench reference: the write schedules the fault tasklet, which stops
# the driver on its first pass. The latency measured is in each run's
# record.
FAULT_BOUND_S = 0.05
STOP_WAIT_S = 1.0                       # a fault that has not come by then has not come
HOLD_S = 0.3                            # the position watched after the stop
SAMPLE_S = 0.002
WRONG_WAY_STEPS = 8                     # X counted the other way: the run halts
FORGECTRL = '/etc/init.d/forgectrl'
FORGECTRL_STOP_S = 20.0
CONTROLLER_START_S = 120.0
SUPERVISED = ('forgectrl', 'grblHAL_glowfor', 'gfcloud.py')


class Refused(Exception):
    pass


class DrillStop(Exception):
    """Something the drill must not move on from: the put-back follows."""


class Drill(object):
    def __init__(self):
        self.checks = []
        self.record = {'tool': 'fault_inject_drill', 'lines': {}, 'idle': {}, 'masked': {}}
        self.samples = 0
        self.laser_hits = []
        self.fd = None
        self.start = None
        self.frame = None
        self.spm = None
        self.found = {}
        self.stopped_forgectrl = False

    # ------------------------------------------------------------ verdicts

    def check(self, name, ok, detail=''):
        ok = bool(ok)
        self.checks.append({'check': name, 'pass': ok, 'detail': detail})
        print('%s: %s%s' % ('PASS' if ok else 'FAIL', name, (' (%s)' % detail) if detail else ''), flush=True)
        return ok

    def sample(self, t0):
        """One sample: state, X counter, the laser readbacks. A readback
        that is not 0 is a hit, kept with the drill's whole record."""
        st = rd('cnc/state')
        x = rd_pos()[0]
        on = rd('cnc/laser_on')
        en = rd('cnc/laser_enable')
        self.samples += 1
        t = time.monotonic() - t0
        if on != '0' or en != '0':
            self.laser_hits.append({'t': round(t, 4), 'laser_on': on, 'laser_enable': en})
        return t, st, x, on == '0' and en == '0'

    # ------------------------------------------------------------ streams

    def ramp(self, steps, back):
        """steps X steps at RATE_MM_S, ramped at ACCEL_MM_S2 at both ends
        (a trapezoid, or a triangle when it is short), one byte a tick: at
        most one step a byte, the direction bit on every byte."""
        d = DIR_BACK if back else 0
        v = RATE_MM_S * self.spm
        a = ACCEL_MM_S2 * self.spm
        ta = v / a
        da = 0.5 * a * ta * ta
        if 2 * da > steps:
            ta = math.sqrt(steps / a)
            v = a * ta
            da = steps / 2.0
        tc = (steps - 2 * da) / v
        total = 2 * ta + tc
        out = bytearray()
        done = 0
        i = 0
        while done < steps:
            i += 1
            t = float(i) / TICK_HZ
            if t < ta:
                s = 0.5 * a * t * t
            elif t < ta + tc:
                s = da + v * (t - ta)
            elif t < total:
                u = total - t
                s = steps - 0.5 * a * u * u
            else:
                s = steps
            if int(s + 1e-9) > done:
                out.append(d | X_STEP)
                done += 1
            else:
                out.append(d)
        return bytes(out)

    def stream(self, steps, back):
        d = bytes([DIR_BACK if back else 0])
        return (gate_a.POWER0 + d * int(LEAD_S * TICK_HZ) + self.ramp(steps, back)
                + gate_a.PAD * int(TAIL_S * TICK_HZ))

    def load(self, data):
        os.lseek(self.fd, 1, os.SEEK_SET)    # the program and byte counters; never the position
        os.write(self.fd, data)

    # ------------------------------------------------------------ the head

    def frame_kept(self):
        return baseline.counter_frame() == self.frame

    def return_to(self, x_target):
        """A dark run by the counted steps to x_target, from idle and in
        the counters' frame the drill started in: True once the X counter
        reads x_target."""
        x = rd_pos()[0]
        if x == x_target:
            return True
        if rd('cnc/state') != 'idle':
            print('cannot return the head: the kernel reads %s' % rd('cnc/state'))
            return False
        if not self.frame_kept():
            print('cannot return the head: the counters were zeroed during the drill')
            return False
        steps = x_target - x
        data = self.stream(abs(steps), steps < 0)
        self.load(data)
        wr('cnc/run', 1)
        t0 = time.monotonic()
        deadline = t0 + float(len(data)) / TICK_HZ + 2.0
        st = 'running'
        while time.monotonic() < deadline:
            _, st, _, _ = self.sample(t0)
            if st != 'running' and time.monotonic() - t0 > 0.05:
                break
            time.sleep(SAMPLE_S)
        if st == 'running':
            gate_a.halt_cut_run()
        return rd_pos()[0] == x_target

    # ------------------------------------------------------------ refusals

    def refuse_unless_ready(self):
        if not os.path.exists(catalog.hw.sysfs_root() + INJECT):
            raise Refused('no %s: not the debug-kernel dev image (a module built with GF_FAULT_INJECT=1)' % INJECT)
        state, faults = rd('cnc/state'), rd('cnc/faults')
        if state != 'idle' or faults != '0':
            raise Refused('the kernel reads state=%s faults=%s; it must be idle with no fault latched'
                          % (state, faults))
        ilk = int(rd('cnc/interlock_circuit'))
        if not ilk & catalog.LATCH_BIT:
            raise Refused('the laser latch reads unlocked (interlock_circuit=%d, bit 3 clear)' % ilk)

    def choose_side(self, want, x_counter):
        """True to run toward -X. With X referenced, the side with room in
        the work area (want, when it has it); unreferenced, want."""
        need = RUN_MM + EDGE_MARGIN_MM
        x_mm = machine_x_mm(x_counter, self.spm)
        self.record['x_mm'] = x_mm
        if x_mm is None:
            if want is None:
                raise Refused('X is not referenced (no home anchor names X): say which way has %.0f mm '
                              'free with --dir +x or --dir -x' % need)
            return want == '-x'
        room = {'+x': WORK_X_MM - x_mm, '-x': x_mm}
        for side in ([want] if want else ['+x', '-x']):
            if room[side] >= need:
                return side == '-x'
        raise Refused('the head at X %.1f mm has under %.0f mm free %s' % (
            x_mm, need, ('toward ' + want) if want else 'on either side'))

    # ------------------------------------------------------------ forgectrl

    def take_the_device(self):
        owners = arming_processes()
        if not owners:
            return
        names = [o.split(' ', 1)[1] if ' ' in o else o for o in owners]
        if not any(n == 'forgectrl' for n in names) or any(n not in SUPERVISED for n in names):
            raise Refused('%s holds or can hold the pulse device; stop it first' % ', '.join(owners))
        print('stopping forgectrl for the drill (%s)' % ', '.join(owners), flush=True)
        forgectrl('stop')
        self.stopped_forgectrl = True
        t0 = time.monotonic()
        while arming_processes() and time.monotonic() - t0 < FORGECTRL_STOP_S:
            time.sleep(0.25)
        left = arming_processes()
        if left:
            raise Refused('%s still running %.0f s after the stop' % (', '.join(left), FORGECTRL_STOP_S))

    def give_back_forgectrl(self):
        if not self.stopped_forgectrl:
            return
        print('starting forgectrl again', flush=True)
        forgectrl('start')
        t0 = time.monotonic()
        pos = None
        while time.monotonic() - t0 < CONTROLLER_START_S:
            names = [o.split(' ', 1)[-1] for o in arming_processes()]
            pos = rd_pos()
            if any(n in ('grblHAL_glowfor', 'gfcloud.py') for n in names) and pos[0] == 0 and pos[1] == 0:
                break
            time.sleep(0.5)
        self.check('hand-back: forgectrl started and the controller start zeroed the X and Y counters',
                   pos is not None and pos[0] == 0 and pos[1] == 0,
                   'counters %s after %.0f s' % (list(pos[:3]) if pos else None, time.monotonic() - t0))

    # ------------------------------------------------------------ the drills

    def masked(self):
        for line in LINES:
            tag = kmsg.mark('fault-masked-%d-%d' % (os.getpid(), line))
            err = None
            wr('cnc/ignored_faults', 1 << line)
            try:
                wr(INJECT, line)
            except OSError as e:
                err = e.errno
            finally:
                wr('cnc/ignored_faults', self.found['ignored_faults'])
            log = kmsg.dmesg_since(tag)
            state, faults = rd('cnc/state'), rd('cnc/faults')
            self.record['masked'][line] = {'errno': err, 'state': state, 'faults': faults}
            self.check('masked line %d: the write answers EPERM, the kernel stays idle with nothing latched or logged'
                       % line, err == errno.EPERM and state == 'idle' and faults == '0'
                       and ('fault injection: stepper fault line %d' % line) not in log,
                       'errno=%s state=%s faults=%s' % (err and errno.errorcode.get(err, err), state, faults))

    def clear(self, what):
        """The enable, the recovery from "fault" (cnc_cmd_enable): True
        once the kernel reads idle with no fault."""
        err = None
        if rd('cnc/state') == 'fault':
            try:
                wr('cnc/enable', 1)
            except OSError as e:
                err = e
        state, faults = rd('cnc/state'), rd('cnc/faults')
        return self.check('%s: the enable clears the fault, the kernel idle with no fault' % what,
                          state == 'idle' and faults == '0',
                          'state=%s faults=%s%s' % (state, faults, (' enable: %s' % err) if err else ''))

    def idle(self, line):
        tag = kmsg.mark('fault-idle-%d-%d' % (os.getpid(), line))
        before = rd_pos()
        t0 = time.monotonic()
        wr(INJECT, line)
        t_write = time.monotonic()
        st, dark = 'idle', True
        while time.monotonic() - t_write < STOP_WAIT_S:
            _, st, _, ok = self.sample(t0)
            dark = dark and ok
            if st == 'fault':
                break
        latency = time.monotonic() - t_write
        faults = int(rd('cnc/faults'))
        after = rd_pos()
        why = log_order(kmsg.dmesg_since(tag), line)
        self.record['idle'] = {'line': line, 'latency_ms': round(latency * 1000, 2), 'state': st,
                               'faults': faults, 'log': why or 'in order'}
        name = 'idle injection, line %d' % line
        self.check(name + ': the fault latches and the driver goes to fault (cnc_fault_halts: any state but fault)',
                   st == 'fault' and latency <= FAULT_BOUND_S and faults & (1 << line),
                   'state=%s after %.1f ms, faults=%d' % (st, latency * 1000, faults))
        self.check(name + ': nothing moves and the laser readbacks read 0',
                   before[:3] == after[:3] and dark, 'position %s -> %s, readbacks %s' % (
                       list(before[:3]), list(after[:3]), 'dark' if dark else 'NOT dark'))
        self.check(name + ': the kernel log names the injection, the fault and the stop', why is None, why or '')
        if not self.clear(name):
            raise DrillStop('the fault does not clear')

    def run_line(self, line, back):
        name = 'line %d' % line
        sign = -1 if back else 1
        x0 = rd_pos()[0]
        if x0 != self.start[0] or rd('cnc/state') != 'idle':
            raise DrillStop('%s: the head is not at the start or the kernel is not idle' % name)
        steps = int(round(RUN_MM * self.spm))
        inject_at = int(round(INJECT_AFTER_MM * self.spm))
        data = self.stream(steps, back)
        tag = kmsg.mark('fault-run-%d-%d' % (os.getpid(), line))
        self.load(data)
        wr('cnc/run', 1)
        t0 = time.monotonic()
        run_deadline = t0 + float(len(data)) / TICK_HZ + 1.0
        t_write = t_fault = x_write = x_fault = None
        st, dark, err = 'running', True, None
        while True:
            t, st, x, ok = self.sample(t0)
            dark = dark and ok
            moved = (x - x0) * sign
            if moved < -WRONG_WAY_STEPS:
                gate_a.halt_cut_run()
                raise DrillStop('%s: X counted the other way (%d steps): halted' % (name, x - x0))
            if t_write is None:
                if moved >= inject_at and st == 'running':
                    try:
                        wr(INJECT, line)
                    except OSError as e:
                        err = e
                    t_write, x_write = time.monotonic() - t0, x
                    if err is not None:
                        break
                    continue                 # straight on: the tightest look at the stop
                if (st != 'running' and t > 0.2) or time.monotonic() > run_deadline:
                    break
                time.sleep(SAMPLE_S)
                continue
            if st == 'fault':
                t_fault, x_fault = t, x
                break
            if t - t_write > STOP_WAIT_S or st != 'running':
                break
        if rd('cnc/state') == 'running':
            gate_a.halt_cut_run()
        # the position from the stop on
        held = []
        h0 = time.monotonic()
        while time.monotonic() - h0 < HOLD_S:
            _, _, x, ok = self.sample(t0)
            dark = dark and ok
            held.append(x)
            time.sleep(SAMPLE_S)
        faults = int(rd('cnc/faults'))
        sampled = rd('cnc/laser_on_sampled')
        why = log_order(kmsg.dmesg_since(tag), line)
        latency = None if t_fault is None or t_write is None else t_fault - t_write
        rec = {'direction': '-x' if back else '+x', 'steps_planned': steps, 'x_start': x0,
               'x_at_write': x_write, 'x_at_fault': x_fault, 'x_after_hold': held[-1] if held else None,
               'latency_ms': None if latency is None else round(latency * 1000, 2),
               'state': st, 'faults': faults, 'laser_on_sampled': sampled, 'log': why or 'in order',
               'inject_error': str(err) if err else None}
        self.record['lines'][line] = rec
        self.check(name + ': injected while the run was moving', t_write is not None and err is None,
                   'X advanced %s steps at the write' % (None if x_write is None else (x_write - x0) * sign)
                   if err is None else 'write: %s' % err)
        self.check(name + ': the state reads fault within %.0f ms of the write' % (FAULT_BOUND_S * 1000),
                   latency is not None and latency <= FAULT_BOUND_S,
                   'state=%s, %s' % (st, 'no fault' if latency is None else '%.2f ms' % (latency * 1000)))
        self.check(name + ': the position stops advancing', x_fault is not None and held
                   and all(h == x_fault for h in held) and abs(x_fault - x0) < steps,
                   'X %s at the fault, %s after %.1f s, %d of %d steps played' % (
                       x_fault, held[-1] if held else None, HOLD_S,
                       abs((x_fault if x_fault is not None else (held[-1] if held else x0)) - x0), steps))
        self.check(name + ': the laser readbacks read 0 at every sample', dark and sampled == '0',
                   'laser_on_sampled=%s' % sampled)
        self.check(name + ': cnc/faults shows the line\'s bit', faults & (1 << line), 'faults=%d' % faults)
        self.check(name + ': the kernel log names the injection, the fault and the stop', why is None, why or '')
        cleared = self.clear(name)
        back_home = cleared and self.return_to(x0)
        self.check(name + ': the head is back where it started', back_home,
                   'X %d, start %d' % (rd_pos()[0], x0))
        if not back_home:
            raise DrillStop('%s: the head is not back' % name)

    # ------------------------------------------------------------ the whole

    def put_back(self):
        """Only once the drill holds the pulse device: before that it has
        written nothing."""
        if self.fd is None:
            return
        steps = [('lock the laser latch', lambda: wr('cnc/laser_latch', 1)),
                 ('halt a run left playing', gate_a.halt_cut_run),
                 ('clear a latched fault', lambda: rd('cnc/state') == 'fault' and wr('cnc/enable', 1))]
        if 'ignored_faults' in self.found:
            steps.append(('put ignored_faults back', lambda: wr('cnc/ignored_faults', self.found['ignored_faults'])))
        if self.start is not None:
            steps.append(('return the head', lambda: self.return_to(self.start[0])))
        for attr in ('motor_lock', 'step_freq'):
            if attr in self.found:
                steps.append(('put %s back' % attr, lambda a=attr: wr('cnc/' + a, self.found[a])))
        steps.append(('lock the laser latch', lambda: wr('cnc/laser_latch', 1)))
        for label, step in steps:
            try:
                step()
            except BaseException as e:      # noqa: B036 - each step runs whatever the one before it did
                print('WARNING: could not %s: %s: %s' % (label, type(e).__name__, e), flush=True)
        try:
            gate_a.fcntl.flock(self.fd, gate_a.fcntl.LOCK_UN)
        finally:
            os.close(self.fd)
            self.fd = None

    def hand_back(self):
        if self.start is not None:
            end = rd_pos()
            self.record['end'] = list(end[:3])
            self.check('hand-back: the head where it started', end[:3] == self.start[:3],
                       'counters %s, start %s' % (list(end[:3]), list(self.start[:3])))
        state, faults = rd('cnc/state'), rd('cnc/faults')
        self.check('hand-back: the kernel idle with no fault', state == 'idle' and faults == '0',
                   'state=%s faults=%s' % (state, faults))
        ilk = int(rd('cnc/interlock_circuit'))
        self.check('hand-back: the laser latch locked', ilk & catalog.LATCH_BIT, 'interlock_circuit=%d' % ilk)
        now = {a: rd('cnc/' + a) for a in self.found}
        self.check('hand-back: ignored_faults, motor_lock and step_freq as found',
                   all(str(self.found[a]) == now[a] for a in self.found), 'found %s, now %s' % (self.found, now))
        self.give_back_forgectrl()

    def run(self, want):
        self.refuse_unless_ready()
        mode = rd('cnc/x_mode')
        self.spm = baseline.XY_STEPS_PER_MM_OF.get(int(mode)) if mode.isdigit() else None
        if self.spm is None:
            raise Refused('cnc/x_mode reads %r, not a known XY microstep mode' % mode)
        x_before = rd_pos()[0]
        back = self.choose_side(want, x_before)     # refused here, forgectrl is left running
        self.take_the_device()
        self.refuse_unless_ready()           # again, with forgectrl gone (its close locks the latch)
        if rd_pos()[0] != x_before:
            back = self.choose_side(want, rd_pos()[0])
        self.found = {'motor_lock': rd('cnc/motor_lock'), 'step_freq': rd('cnc/step_freq')}
        self.fd = gate_a.open_pulsedev()
        self.found['ignored_faults'] = rd('cnc/ignored_faults')    # the open sets it to 0
        wr('cnc/laser_latch', 1)
        wr('cnc/motor_lock', X_LIVE)
        wr('cnc/step_freq', TICK_HZ)
        self.start = rd_pos()
        self.frame = baseline.counter_frame()
        self.record.update({'start': list(self.start[:3]), 'steps_per_mm': self.spm,
                            'direction': '-x' if back else '+x', 'fault_bound_ms': FAULT_BOUND_S * 1000})
        print('start: counters %s, %s at %.0f mm/s, %.1f mm, fault injected after %.1f mm'
              % (list(self.start[:3]), '-X' if back else '+X', RATE_MM_S, RUN_MM, INJECT_AFTER_MM), flush=True)
        self.masked()
        self.idle(LINES[0])
        for line in LINES:
            self.run_line(line, back)


def machine_x_mm(x_counter, spm):
    """The head's X in the work area, from the home anchor (anchor plus
    counters is the machine position), or None while no anchor names X."""
    try:
        with open(baseline.ANCHOR_PATH) as f:
            parts = f.read().split()
        if not int(parts[3]) & 1:
            return None
        return float(parts[0]) + x_counter / spm
    except (OSError, ValueError, IndexError):
        return None


def log_order(text, line):
    """None when the kernel log holds the injection, the fault and the
    stop in that order (cnc_fault_inject, then fault_tasklet_fn), else what
    is missing."""
    pos = 0
    for needle in ('fault injection: stepper fault line %d' % line, 'driver fault %d' % line,
                   'critical fault occurred: emergency stop'):
        i = text.find(needle, pos)
        if i < 0:
            return 'no %r after the line before it' % needle
        pos = i + len(needle)
    return None


def forgectrl(action):
    subprocess.run([FORGECTRL, action], capture_output=True, timeout=60)


def main():
    ap = argparse.ArgumentParser(description='Stepper fault path drill (debug-kernel dev image).')
    ap.add_argument('--dir', choices=('+x', '-x'), help='the side with room, required while X is not referenced')
    args = ap.parse_args()
    signal.signal(signal.SIGTSTP, signal.SIG_IGN)
    for sig in gate_a.ENDING:
        signal.signal(sig, gate_a.end_on_signal)
    d = Drill()
    rc = None
    try:
        d.run(args.dir)
    except Refused as e:
        print('REFUSED: %s' % e)
        rc = 2
    except DrillStop as e:
        d.check('the drill runs to its end', False, str(e))
    finally:
        for sig in gate_a.ENDING:            # no later signal cuts the way out short
            signal.signal(sig, signal.SIG_IGN)
        d.put_back()
        if rc == 2:
            d.give_back_forgectrl()
        else:
            d.hand_back()
    if rc == 2:
        return 2
    d.check('the laser readbacks read 0 at every one of %d samples' % d.samples, not d.laser_hits,
            '%d hits: %s' % (len(d.laser_hits), d.laser_hits[:5]) if d.laser_hits else '')
    ok = all(c['pass'] for c in d.checks)
    d.record.update({'checks': d.checks, 'samples': d.samples, 'laser_hits': d.laser_hits,
                     'forgectrl_stopped_by_drill': d.stopped_forgectrl, 'verdict': 'PASS' if ok else 'FAIL',
                     'time': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())})
    path = data_path('fault_inject_drill-%s.json' % time.strftime('%Y%m%d%H%M%S', time.gmtime()))
    with open(path, 'w') as f:
        json.dump(d.record, f, indent=1, sort_keys=True)
    print('record: %s' % path)
    print('%s: %d of %d checks pass' % ('PASS' if ok else 'FAIL', sum(c['pass'] for c in d.checks), len(d.checks)))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
