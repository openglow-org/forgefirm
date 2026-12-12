# Copyright 2026 514 LLC d/b/a OpenGlow
# Written by Scott Wiederhold
# https://community.openglow.org
# SPDX-License-Identifier:    MIT

"""Hardware and service access for the suite: forgectrl's HTTP API, the
kernel module's sysfs, the init scripts, and the Grbl TCP port.

Everything is reachable through environment overrides so the suite can be
exercised against a mock on a host:
  FORGECTRL_URL          default http://127.0.0.1
  FORGECTRL_TOKEN_FILE   default /data/forgefirm/panel.token
  GF_SYSFS_ROOT          default /sys/glowforge/  (must end with '/')
  GRBL_HOST / GRBL_PORT  default 127.0.0.1 / 23
  FORGETEST_INITD        default /etc/init.d
"""
import glob
import gzip
import json
import os
import re
import select
import socket
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib


class HwError(Exception):
    pass


# ------------------------------------------------------------ forgectrl

# The supervisor's levers answer only when the switch is done: a mode
# switch waits for the old controller to exit, the new one to start (a
# pending liveness probe first) and its first job-state report (up to
# 15 s; the emulator's comes with its start, a real client's with its
# machine); a stop waits for the child to go. They get their own timeout,
# above the daemon's own deadlines, so a slow but honest switch is never
# read as a dead daemon.
SLOW_PATHS = ("/mode", "/controller/start", "/controller/stop")
SLOW_TIMEOUT_S = 120.0
# The typed phrase POST /settings takes with cloud_enabled=1 from off (the
# cloud step's consent); a test that needs cloud mode gives it, as the
# runner does for a test that declares cloud mode.
CLOUD_PHRASE = "I UNDERSTAND"


class Forgectrl:
    """Thin client for the machine-services daemon."""

    def __init__(self, base=None, token=None, timeout=10.0, slow_timeout=SLOW_TIMEOUT_S):
        self.base = (base or os.environ.get("FORGECTRL_URL") or "http://127.0.0.1").rstrip("/")
        self.timeout = timeout
        self.slow_timeout = slow_timeout
        self._token = token

    def timeout_for(self, method, path):
        return self.slow_timeout if method == "POST" and path in SLOW_PATHS else self.timeout

    @property
    def token(self):
        if self._token is None:
            path = os.environ.get("FORGECTRL_TOKEN_FILE") or "/data/forgefirm/panel.token"
            try:
                with open(path, "r", encoding="utf-8") as f:
                    self._token = f.read().strip()
            except OSError:
                self._token = ""
        return self._token

    def host_header(self):
        return urllib.parse.urlsplit(self.base).netloc

    def request(self, method, path, params=None, data=None, headers=None, auth=True, raw=False):
        """Returns (status, body). body is parsed JSON when the response
        is JSON, else text (or bytes when raw=True). Never raises on an
        HTTP error status - the suite asserts on codes."""
        url = self.base + path
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        body = None
        hdrs = {"Host": self.host_header()}
        if headers:
            hdrs.update(headers)
        if data is not None:
            if isinstance(data, (dict, list)):
                body = urllib.parse.urlencode(data).encode()
                hdrs.setdefault("Content-Type", "application/x-www-form-urlencoded")
            elif isinstance(data, str):
                body = data.encode()
            else:
                body = data
        if auth and self.token:
            hdrs.setdefault("X-ForgeFIRM-Token", self.token)
        req = urllib.request.Request(url, data=body, method=method, headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_for(method, path)) as resp:
                status = resp.status
                content = resp.read()
                ctype = resp.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            status = e.code
            content = e.read()
            ctype = e.headers.get("Content-Type", "") if e.headers else ""
        except (urllib.error.URLError, socket.timeout, OSError) as e:
            raise HwError("forgectrl %s %s: %s" % (method, path, e))
        if raw:
            return status, content
        text = content.decode("utf-8", "replace")
        if "json" in ctype:
            try:
                return status, json.loads(text)
            except ValueError:
                pass
        return status, text

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def post(self, path, **kw):
        return self.request("POST", path, **kw)

    def status(self):
        st, body = self.get("/status")
        if st != 200 or not isinstance(body, dict):
            raise HwError("forgectrl /status -> %s" % st)
        return body

    def settings(self):
        st, body = self.get("/settings")
        if st != 200 or not isinstance(body, dict):
            raise HwError("forgectrl /settings -> %s" % st)
        return body

    def wait_idle(self, timeout=60.0, poll=0.5, abort=None):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if abort and abort():
                raise HwError("aborted while waiting for idle")
            try:
                if self.status().get("state") == "idle":
                    return True
            except HwError:
                pass
            time.sleep(poll)
        return False


# ---------------------------------------------------------------- sysfs

def sysfs_root():
    r = os.environ.get("GF_SYSFS_ROOT") or "/sys/glowforge/"
    return r if r.endswith("/") else r + "/"


def sysfs_read(attr, default=None):
    try:
        with open(sysfs_root() + attr, "r") as f:
            return f.read().strip()
    except OSError:
        return default


def sysfs_int(attr, default=None):
    v = sysfs_read(attr)
    if v is None or v == "":
        return default
    try:
        return int(v.split()[0], 0)
    except ValueError:
        return default


def sysfs_write(attr, value):
    with open(sysfs_root() + attr, "w") as f:
        f.write(str(value))


# ------------------------------------------------------ head accelerometer

# The head accelerometer (LIS2HH12 on i2c-3 at 0x1e): the supervisor's
# motion-liveness witness, and the catalog's. Resolved by bus address,
# never by iio index. The raw sysfs read is slow (~150 ms), which still
# lands several samples in a one-second move; the verdict is peak-to-peak
# on X or Y, against the thresholds forgectrl's probe established (a live
# head reads 1800-2900 on its probe move, a wedged one <= 250).
HEAD_ACCEL_I2C = "3-001e"
ACCEL_P2P_MOVING = 800
# The fewest samples a window holds before it can show the head at rest:
# one sample has a peak-to-peak of 0 whatever the head did. The sampler
# lands two to three reads a second on the bench reference.
ACCEL_STILL_MIN_SAMPLES = 5
# How long the sampler waits after a read that failed before it reads
# again, so a part that stops answering is not polled in a tight loop.
ACCEL_RETRY_S = 0.1
# forgectrl's probe line: "head accel p2p x=<n> y=<n> (moving>=... dead<=...)".
_PROBE_P2P = re.compile(r"head accel p2p x=(-?\d+) y=(-?\d+)")


def head_accel_dir():
    """The head accel's iio directory, or None. GF_IIO_ROOT overrides the
    /sys/bus/iio/devices root (host tests)."""
    root = os.environ.get("GF_IIO_ROOT") or "/sys/bus/iio/devices"
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return None
    for n in names:
        d = os.path.join(root, n)
        try:
            target = os.readlink(d)
        except OSError:
            target = ""
        if HEAD_ACCEL_I2C in target or HEAD_ACCEL_I2C in n:
            return d
        # a plain directory (host fixture): its name carries the address
        try:
            with open(os.path.join(d, "name")) as f:
                if HEAD_ACCEL_I2C in f.read():
                    return d
        except OSError:
            pass
    return None


def head_accel_read(d):
    """(x, y) raw counts, or None."""
    out = []
    for axis in ("x", "y"):
        try:
            with open(os.path.join(d, "in_accel_%s_raw" % axis)) as f:
                out.append(int(f.read().strip()))
        except (OSError, ValueError):
            return None
    return tuple(out)


def probe_p2p(line):
    """The (x, y) peak-to-peak forgectrl's liveness probe reports in its
    line, or None when the line carries no reading."""
    m = _PROBE_P2P.search(line or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def probe_moved(line):
    """What the probe's own reading says, judged against the moving
    threshold, whatever word the line ends on: True when it reached it,
    False when it did not, None when the line carries no reading."""
    p = probe_p2p(line)
    return None if p is None else max(p) >= ACCEL_P2P_MOVING


class AccelSampler:
    """Samples the head accelerometer in a thread for as long as it is
    running; `p2p(t0, t1)` is the peak-to-peak on X and Y over the samples
    in that window and how many there were, and `moved` and `still` are the
    judgments of a window. A read that fails is no sample: it is counted,
    with its time, and never stands in for a reading. Used as a context
    manager around a motion the test wants the head to have made."""

    def __init__(self, period=0.0):
        self.dir = head_accel_dir()
        self.period = period
        self.samples = []            # (t, x, y)
        self._stop = threading.Event()
        self._th = None
        self.errors = 0
        self.error_times = []        # when each failed read was made

    @property
    def available(self):
        return self.dir is not None

    def __enter__(self):
        if self.dir is not None:
            self._th = threading.Thread(target=self._loop, daemon=True, name="forgetest-accel")
            self._th.start()
        return self

    def __exit__(self, *a):
        self._stop.set()
        if self._th is not None:
            self._th.join(2.0)
        return False

    def _loop(self):
        while not self._stop.is_set():
            v = head_accel_read(self.dir)
            now = time.monotonic()
            if v is None:
                self.errors += 1
                self.error_times.append(now)
                self._stop.wait(ACCEL_RETRY_S)
                continue
            self.samples.append((now, v[0], v[1]))
            if self.period:
                self._stop.wait(self.period)

    def p2p(self, t0, t1=None):
        """(p2p_x, p2p_y, n) over [t0, t1]; (0, 0, 0) with no samples."""
        t1 = time.monotonic() if t1 is None else t1
        xs = [x for t, x, _y in self.samples if t0 <= t <= t1]
        ys = [y for t, _x, y in self.samples if t0 <= t <= t1]
        if not xs:
            return 0, 0, 0
        return max(xs) - min(xs), max(ys) - min(ys), len(xs)

    def window_errors(self, t0, t1=None):
        """How many reads failed in [t0, t1]."""
        t1 = time.monotonic() if t1 is None else t1
        return sum(1 for t in self.error_times if t0 <= t <= t1)

    def moved(self, t0, t1=None):
        """The head moved in [t0, t1]: its peak-to-peak on X or Y reached
        ACCEL_P2P_MOVING."""
        p2px, p2py, _n = self.p2p(t0, t1)
        return max(p2px, p2py) >= ACCEL_P2P_MOVING

    def still(self, t0, t1=None, floor=ACCEL_STILL_MIN_SAMPLES):
        """True when [t0, t1] shows the head at rest, False when it shows it
        moving, None when the window cannot say: fewer than `floor` samples,
        or a read that failed inside it (a window with gaps reads quieter
        than the head was)."""
        _x, _y, n = self.p2p(t0, t1)
        if n < floor or self.window_errors(t0, t1):
            return None
        return not self.moved(t0, t1)


# ----------------------------------------------------------- button LEDs

BUTTON_LEDS = ("button_led_1", "button_led_2", "button_led_3")


def leds_root():
    r = os.environ.get("GF_LEDS_ROOT") or "/sys/class/leds/"
    return r if r.endswith("/") else r + "/"


def button_leds():
    """The three button LEDs' commanded levels (the smooth trigger's
    `target`, which the controller writes; `brightness` follows it with
    a fade and is read where no target exists), or None where unreadable."""
    out = []
    for name in BUTTON_LEDS:
        val = None
        for attr in ("target", "brightness"):
            try:
                with open(leds_root() + name + "/" + attr) as f:
                    val = int(f.read().strip())
                break
            except (OSError, ValueError):
                continue
        out.append(val)
    return out


def button_pulses():
    """The three button LEDs' pulse_on in milliseconds, or None where
    unreadable. A pulsing LED's target is the level it swings up to, so this
    is what tells a pattern."""
    out = []
    for name in BUTTON_LEDS:
        try:
            with open(leds_root() + name + "/pulse_on") as f:
                out.append(int(f.read().strip()))
        except (OSError, ValueError):
            out.append(None)
    return out


SMOKE_LIGHT = [0, 128, 255]         # forgectrl's led.h: the smoke clear's sky blue


def button_lit():
    """True when any button LED is on or pulsing, False when all three read
    0, None when none is readable. The cooling engine's smoke-clear light
    (solid sky blue, nothing pulsing) reads False: it follows every armed
    session for the length of the smoke clear and is no job's light."""
    leds, pulses = button_leds(), button_pulses()
    vals = [v for v in leds + pulses if v is not None]
    if not vals:
        return None
    if leds == SMOKE_LIGHT and pulses == [0, 0, 0]:
        return False
    return any(v > 0 for v in vals)


def button_asks():
    """True when the button's green pulses alone: breathing green (a press
    arms the laser and starts or continues the job) or blinking green (a
    press resumes an armed, paused job), which the button shows only while a
    job waits for the press. False in any other pattern, a solid light and
    setup's breathing teal among them; None when an LED's pattern is not
    readable."""
    vals = button_pulses()
    if any(v is None for v in vals):
        return None
    red, green, blue = vals
    return green > 0 and red == 0 and blue == 0


# ----------------------------------------------------------- the button

EV_SW = 0x05
SW_BUTTON = 2               # the button's EV_SW code (bit 2 of the switch word)


def switches_device():
    """The machine's switches as forgectrl and the controller find them:
    GF_SWITCH_DEV, else the input device the device tree names
    "switches". None when there is none."""
    dev = os.environ.get("GF_SWITCH_DEV")
    if dev:
        return dev
    for d in sorted(glob.glob("/sys/class/input/event*")):
        try:
            with open(os.path.join(d, "device", "name")) as f:
                if f.read().strip() == "switches":
                    return "/dev/input/" + os.path.basename(d)
        except OSError:
            continue
    return None


SW_INTERLOCK = 5            # EV_SW code 5: the remote-interlock loop reads open
SW_INTERLOCK_LATCH = 6      # EV_SW code 6: the interlock latch is set (LASER_ON blocked)


def switch_bits():
    """The switches' current EV_SW state as a bitmap (bit n is code n), read
    with EVIOCGSW from the device the switches_device() names, without a
    grab; None when there is no device or it cannot be read."""
    dev = switches_device()
    if not dev:
        return None
    try:
        import fcntl
        fd = os.open(dev, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0))
    except (ImportError, OSError):
        return None
    try:
        buf = bytearray(8)
        # EVIOCGSW(len) = _IOC(_IOC_READ, 'E', 0x1b, len)
        fcntl.ioctl(fd, (2 << 30) | (len(buf) << 16) | (ord("E") << 8) | 0x1b, buf, True)
        return int.from_bytes(bytes(buf), "little")
    except OSError:
        return None
    finally:
        os.close(fd)


class ButtonEdges:
    """The button as edges, from the switches' input events. A press is an
    event however short it is, so nothing has to be held long enough for a
    poll to land on it: an operator's press is never longer than a quarter
    second. Open it before the press is asked for. It reads without a
    grab, so forgectrl and the controller see the switches as always."""

    EVENT = struct.Struct("llHHi")      # struct input_event: time, type, code, value

    def __init__(self):
        self.fd = None
        self.pending = b""          # events read and not yet looked at
        dev = switches_device()
        if dev:
            try:
                self.fd = os.open(dev, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0))
            except OSError:
                self.fd = None

    @property
    def available(self):
        return self.fd is not None

    def wait(self, value, timeout, checkpoint=None):
        """The seconds until the button's next edge to `value` (1 pressed,
        0 released), or None at the timeout. checkpoint() is called about
        every 0.1 s (an abort raises out of it)."""
        size = self.EVENT.size
        t0 = time.monotonic()
        while True:
            # The events already read come first: a short press arrives
            # with its release in one read, and the release is the next
            # wait's.
            while len(self.pending) >= size:
                _sec, _usec, typ, code, val = self.EVENT.unpack_from(self.pending, 0)
                self.pending = self.pending[size:]
                if typ == EV_SW and code == SW_BUTTON and val == value:
                    return time.monotonic() - t0
            if time.monotonic() - t0 >= timeout:
                return None
            if checkpoint:
                checkpoint()
            ready, _, _ = select.select([self.fd], [], [], 0.1)
            if not ready:
                continue
            try:
                data = os.read(self.fd, size * 64)
            except BlockingIOError:
                continue
            if not data:
                time.sleep(0.02)        # a FIFO with no writer (the host tests) reads empty
                continue
            self.pending += data

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None


# ----------------------------------------------------------------- logs

class LogMark(int):
    """Where a log file ends, in bytes, and the file's inode then: the start
    of a window log_window reads. It is the byte offset wherever an offset
    is used; arithmetic on it gives a plain offset, with no inode."""

    def __new__(cls, size, ino=None):
        mark = super().__new__(cls, size)
        mark.ino = ino
        return mark


def log_size(path):
    """Where a log file ends now (a LogMark): the offset a window starts
    at, with the file's inode. 0, with no inode, for a file that does not
    exist."""
    try:
        st = os.stat(path)
    except OSError:
        return LogMark(0)
    return LogMark(st.st_size, st.st_ino)


def _whole(path):
    """A file's bytes, gunzipped when its name ends in .gz, or None."""
    try:
        if path.endswith(".gz"):
            with gzip.open(path, "rb") as f:
                return f.read()
        with open(path, "rb") as f:
            return f.read()
    except (OSError, EOFError, zlib.error):
        return None


def log_window(path, offset):
    """The text written to a log since `offset` (a LogMark, or a plain
    offset), or None when the window cannot be read. The logs rotate by
    rename (forgefirm.logrotate: logrotate renames the file, creates a new
    one, then compresses the old one to .1.gz). The log rotated inside the
    window when the live file is not the one the mark was taken on (another
    inode) or is shorter than the offset: the window is then the rotated
    file from the offset (.1, or .1.gz once compressed) and the live file
    whole. A window that reaches neither (no rotated file as long as the
    offset, a file that cannot be read, a live file that is not there)
    cannot be read, and a check of a line's absence has nothing to judge
    on. A plain offset carries no inode: only a shorter live file shows its
    rotation."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    size = st.st_size
    ino = getattr(offset, "ino", None)
    if size >= offset and (ino is None or st.st_ino == ino):
        try:
            with open(path, "rb") as f:
                f.seek(offset)
                return f.read().decode("utf-8", "replace")
        except OSError:
            return None
    old = None
    for rotated in (path + ".1", path + ".1.gz"):
        data = _whole(rotated)
        if data is not None and len(data) >= offset:
            old = data[offset:]
            break
    live = _whole(path)
    if old is None or live is None:
        return None
    return (old + live).decode("utf-8", "replace")


# --------------------------------------------------------------- init.d

def initd(service, action, timeout=120):
    """Run /etc/init.d/<service> <action>; returns (rc, output). The
    default bound holds forgectrl's stop: its wait for the daemon, then its
    kill."""
    base = os.environ.get("FORGETEST_INITD") or "/etc/init.d"
    script = os.path.join(base, service)
    try:
        p = subprocess.run([script, action], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, str(e)
    return p.returncode, p.stdout.decode("utf-8", "replace")


# The extension host's side of the machine (forgefirm-sandbox, forgeext).
EXT_POOL_FIRST, EXT_POOL_LAST = 800, 831
EXT_ROOT = "/data/forgefirm/ext"
EXT_TEST_PREFIX = "org.forgetest."          # a package a test made; every other one is the operator's
FORGEEXT = "/usr/bin/forgeext"


def pool_pids():
    """{pid: uid} of every process that runs under an extension pool account."""
    out = {}
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        return out
    for pid in pids:
        try:
            with open("/proc/%s/status" % pid) as f:
                line = next((x for x in f if x.startswith("Uid:")), "")
            uid = int(line.split()[1])              # the real uid; a service has all four alike
        except (OSError, IndexError, ValueError):
            continue
        if EXT_POOL_FIRST <= uid <= EXT_POOL_LAST:
            out[int(pid)] = uid
    return out


def ext_packages():
    """The ids of the installed extension packages."""
    try:
        return sorted(d for d in os.listdir(EXT_ROOT + "/pkg") if os.path.isdir(os.path.join(EXT_ROOT, "pkg", d)))
    except OSError:
        return []


def pidof(comm):
    """PIDs whose /proc/<pid>/comm equals comm (15-char kernel limit applies)."""
    out = []
    try:
        for pid in os.listdir("/proc"):
            if not pid.isdigit():
                continue
            try:
                with open("/proc/%s/comm" % pid) as f:
                    if f.read().strip() == comm:
                        out.append(int(pid))
            except OSError:
                pass
    except OSError:
        pass
    return out


def pgrep_f(needle):
    """PIDs whose /proc/<pid>/cmdline contains needle (a script run by an
    interpreter has the interpreter's comm, so pidof cannot see it)."""
    out = []
    try:
        for pid in os.listdir("/proc"):
            if not pid.isdigit():
                continue
            try:
                with open("/proc/%s/cmdline" % pid, "rb") as f:
                    if needle.encode() in f.read():
                        out.append(int(pid))
            except OSError:
                pass
    except OSError:
        pass
    return out


def pids_holding(path):
    """PIDs with `path` open: one of their descriptors links to it. Reads
    /proc (FORGETEST_PROC_ROOT for tests)."""
    proc = os.environ.get("FORGETEST_PROC_ROOT") or "/proc"
    out = []
    try:
        pids = [p for p in os.listdir(proc) if p.isdigit()]
    except OSError:
        return out
    for pid in pids:
        fd_dir = os.path.join(proc, pid, "fd")
        try:
            fds = os.listdir(fd_dir)
        except OSError:
            continue
        for fd in fds:
            try:
                if os.readlink(os.path.join(fd_dir, fd)) == path:
                    out.append(int(pid))
                    break
            except OSError:
                continue
    return out


def listens_on(pid, path):
    """Process pid holds a listening UNIX socket bound at path: one of its
    own descriptors is that socket, so a socket file another process left
    behind does not count. Reads /proc (FORGETEST_PROC_ROOT for tests)."""
    if not pid:
        return False
    proc = os.environ.get("FORGETEST_PROC_ROOT") or "/proc"
    inodes = set()
    try:
        with open(os.path.join(proc, "net", "unix")) as f:
            next(f, None)                       # the header line
            for ln in f:
                # Num RefCount Protocol Flags Type St Inode Path
                parts = ln.split()
                try:
                    if len(parts) >= 8 and parts[7] == path and int(parts[3], 16) & 0x10000:
                        inodes.add(parts[6])    # __SO_ACCEPTCON: a listener
                except ValueError:
                    continue
    except OSError:
        return False
    if not inodes:
        return False
    fd_dir = os.path.join(proc, str(pid), "fd")
    try:
        fds = os.listdir(fd_dir)
    except OSError:
        return False
    for fd in fds:
        try:
            link = os.readlink(os.path.join(fd_dir, fd))
        except OSError:
            continue
        if link.startswith("socket:[") and link[8:-1] in inodes:
            return True
    return False


def run(cmd, timeout=60):
    """Run a command list; returns (rc, combined output)."""
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, str(e)
    return p.returncode, p.stdout.decode("utf-8", "replace")


# ------------------------------------------------------------------ grbl

def grbl_port_open(timeout=5):
    """True when the Grbl port accepts a connection (closed again at once)."""
    try:
        s = socket.create_connection((os.environ.get("GRBL_HOST") or "127.0.0.1",
                                      int(os.environ.get("GRBL_PORT") or 23)), timeout=timeout)
        s.close()
        return True
    except OSError:
        return False


class Grbl:
    """Minimal Grbl-over-TCP client. The suite is the only client while a
    motion test runs; nothing here is used to poll status when a sender
    may be attached (position for display comes from forgectrl)."""

    def __init__(self, host=None, port=None, timeout=5.0):
        self.host = host or os.environ.get("GRBL_HOST") or "127.0.0.1"
        self.port = int(port or os.environ.get("GRBL_PORT") or 23)
        self.timeout = timeout
        self.sock = None
        self.buf = b""

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, *exc):
        self.close()

    def connect(self):
        self.sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        # Drain the greeting.
        time.sleep(0.3)
        self.drain()

    def close(self):
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None

    def _recv(self):
        """Pull whatever is waiting into the buffer; never blocks long."""
        self.sock.settimeout(0.05)
        try:
            while True:
                d = self.sock.recv(4096)
                if not d:
                    break
                self.buf += d
        except (socket.timeout, OSError):
            pass

    def _take_report(self):
        """Remove every complete <...> report from the buffer and return the
        last one, keeping the text around them. Status reports are the only
        thing consumed here: the driver's [MSG:] lines stay for drain()."""
        last = None
        while True:
            i = self.buf.find(b"<")
            j = self.buf.find(b">", i + 1) if i >= 0 else -1
            if i < 0 or j <= i:
                return last
            last = self.buf[i + 1:j].decode("utf-8", "replace")
            self.buf = self.buf[:i] + self.buf[j + 1:]

    def drain(self):
        self._recv()
        out, self.buf = self.buf, b""
        return out.decode("utf-8", "replace")

    def send_raw(self, data):
        self.sock.settimeout(self.timeout)
        self.sock.sendall(data)

    def command(self, line, timeout=None):
        """Send one line, return the response lines up to ok/error. A line
        answered with neither in time (the reply lost, the connection
        closed) raises HwError: the lines collected so far are no answer,
        and a caller looking for an error line would read them as
        accepted."""
        self.send_raw((line.strip() + "\n").encode())
        lines = self.wait_response(timeout or self.timeout)
        if not lines or not (lines[-1] == "ok" or lines[-1].startswith("error:")):
            raise HwError("grbl: no ok or error: for %r (got %r)" % (line.strip(), lines))
        return lines

    def wait_response(self, timeout):
        deadline = time.monotonic() + timeout
        lines = []
        self.sock.settimeout(0.2)
        while time.monotonic() < deadline:
            try:
                d = self.sock.recv(4096)
                if not d:
                    break
                self.buf += d
            except socket.timeout:
                pass
            while b"\n" in self.buf:
                raw, self.buf = self.buf.split(b"\n", 1)
                s = raw.decode("utf-8", "replace").strip()
                if not s:
                    continue
                lines.append(s)
                if s == "ok" or s.startswith("error:"):
                    return lines
        return lines

    def realtime(self, byte):
        self.send_raw(bytes([byte]))

    def status_report(self):
        """One '?' report, parsed: {'state': 'Idle', 'MPos': (x,y,z), ...}.
        The '?' is re-sent every 0.5 s until a report arrives: a soft
        reset (^X) flushes the controller's read buffer and eats a '?'
        that lands in it. Reports already buffered are stale and dropped -
        but only the reports: anything else the controller said is left in
        the buffer, so a test that polls for a state does not lose the
        [MSG:] line that explains it."""
        self._recv()
        self._take_report()                 # stale: predates this '?'
        self.send_raw(b"?")
        deadline = time.monotonic() + self.timeout
        resend = time.monotonic() + 0.5
        self.sock.settimeout(0.2)
        while time.monotonic() < deadline:
            try:
                d = self.sock.recv(4096)
                if d:
                    self.buf += d
            except socket.timeout:
                pass
            if time.monotonic() >= resend:
                self.send_raw(b"?")
                resend = time.monotonic() + 0.5
            rep = self._take_report()
            if rep is not None:
                return parse_report(rep)
        raise HwError("no status report from grbl")


def parse_report(rep):
    parts = rep.split("|")
    out = {"state": parts[0]}
    for p in parts[1:]:
        if ":" in p:
            k, v = p.split(":", 1)
            if k in ("MPos", "WPos", "WCO"):
                try:
                    out[k] = tuple(float(x) for x in v.split(","))
                except ValueError:
                    out[k] = v
            else:
                out[k] = v
    return out
