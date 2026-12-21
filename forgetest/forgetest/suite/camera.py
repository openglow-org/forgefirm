# Copyright 2026 514 LLC d/b/a OpenGlow
# Written by Scott Wiederhold
# https://community.openglow.org
# SPDX-License-Identifier:    MIT

"""camera.* - the lid camera pipeline through forgectrl."""
import http.client
import threading
import time

from ..catalog import test
from .. import hw
from ..baseline import LID_LAMP_ATTR

# A lid-camera stream stops within a frame or so of the lid opening: what
# it may deliver after the lid is seen open, in frames of the size it was
# delivering before, and the time it may take to end.
STREAM_FRAMES_AFTER_EDGE = 3
STREAM_END_S = 5.0
JPEG_SOI = b"\xff\xd8"


class StreamWatch:
    """A running MJPEG stream, read in a thread as fast as it arrives, so
    nothing piles up in the socket buffers and every chunk has the time it
    came: what the stream sent after a moment is measured, not a backlog.
    Only a transport error ends the read; a judgment is never made here."""

    def __init__(self, stream):
        self.stream = stream
        self.chunks = []            # (arrival time, bytes, frame starts in it)
        self.end = None             # (time, how) once the stream ended
        self._carry = b""
        self._th = threading.Thread(target=self._loop, daemon=True, name="forgetest-stream")
        self._th.start()

    def _loop(self):
        read = getattr(self.stream, "read1", None) or self.stream.read
        while True:
            try:
                data = read(65536)
            except (OSError, http.client.HTTPException, ValueError) as e:
                self.end = (time.monotonic(), type(e).__name__)
                return
            if not data:
                self.end = (time.monotonic(), "EOF")
                return
            # a marker split between two reads is counted with the second
            self.chunks.append((time.monotonic(), len(data), (self._carry + data).count(JPEG_SOI)))
            self._carry = data[-1:]

    def wait_frames(self, n, timeout):
        """True once n frames have arrived; False at the timeout or the end."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if sum(c[2] for c in list(self.chunks)) >= n:
                return True
            if self.end is not None:
                return False
            time.sleep(0.05)
        return False

    def after_edge(self, t_edge, end_s=STREAM_END_S):
        """What the stream delivered after t_edge, read once it ended or
        end_s later: whether it ended, the frames and bytes after the edge,
        and a frame's size before it."""
        deadline = time.monotonic() + end_s
        while self.end is None and time.monotonic() < deadline:
            time.sleep(0.05)
        chunks = list(self.chunks)
        before = [c for c in chunks if c[0] <= t_edge]
        after = [c for c in chunks if c[0] > t_edge]
        frames_before = sum(c[2] for c in before)
        return {"ended": self.end is not None, "how": self.end[1] if self.end else None,
                "frames": sum(c[2] for c in after), "bytes": sum(c[1] for c in after),
                "frame_bytes": sum(c[1] for c in before) // frames_before if frames_before else 0,
                "frames_before": frames_before}

    def stop(self):
        try:
            self.stream.close()
        except OSError:
            pass


def lid_stream_failure(verdict):
    """What camera.lid-privacy fails a lid stream for once the lid is seen
    open (StreamWatch.after_edge's verdict), or None: a stream that has not
    ended, or that delivered more than STREAM_FRAMES_AFTER_EDGE frames'
    worth of bytes after the edge."""
    if not verdict["ended"]:
        return ("the stream was still delivering %.0f s after the lid opened (%d bytes since)"
                % (STREAM_END_S, verdict["bytes"]))
    if verdict["bytes"] > STREAM_FRAMES_AFTER_EDGE * verdict["frame_bytes"]:
        return ("the stream delivered %d bytes (%d frames) after the lid opened; a frame is about %d bytes"
                % (verdict["bytes"], verdict["frames"], verdict["frame_bytes"]))
    return None

_CAM_COVERS = [("forgectrl", "src/cam.*"), ("forgectrl", "src/camhealth.*"), ("forgectrl", "src/camlamp.*"),
               ("forgectrl", "src/debayer.*"), ("forgectrl", "src/vpu_jpeg.*"),
               ("forgectrl", "src/vpu_h264.*"), ("forgectrl", "src/mp4mux.*"),
               ("forgectrl", "src/gpu_debayer.*"), ("forgectrl", "src/ipu_copy.*"),
               ("forgectrl", "src/main.c")]

# The privacy gate spans forgectrl's camera path and the lid read it
# depends on: the one capture path the cloud clients have.
_PRIVACY_COVERS = _CAM_COVERS + [("forgectrl", "src/status.*")]

# The sensors the machine ships with, and the geometry each one implies.
# A machine reports exactly one of these; anything else means the sensor
# bound to a driver the capture path has no profile for.
_SENSOR_GEOMETRY = {
    "OV5648": (2592, 1944),
    "OV8856": (3264, 2448),
}


MEASURE_ATTR = "head/measure_laser"


def _measured_snapshot(fc, params):
    """A head snapshot that asks for the measuring laser (measure=1): its
    answer, whether the laser read lit while the request was in flight, and
    the laser's reading once it was answered."""
    lit = []
    done = threading.Event()

    def watch():
        while not done.is_set():
            if (hw.sysfs_int(MEASURE_ATTR, 0) or 0) > 0:
                lit.append(time.monotonic())
            time.sleep(0.01)

    th = threading.Thread(target=watch, daemon=True, name="forgetest-measure")
    th.start()
    try:
        st, data = fc.get("/cam/snapshot", params=dict(params, cam="head", measure="1"), raw=True)
    finally:
        done.set()
        th.join(2)
        after = hw.sysfs_int(MEASURE_ATTR, -1)
        if after != 0:
            hw.sysfs_write(MEASURE_ATTR, "0")       # hand the head back dark whatever the build did
    return st, data, bool(lit), after


def _jpeg_size(data):
    """(width, height) from a JPEG's first SOFn marker, or None."""
    i = 2
    n = len(data)
    while i + 3 < n:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        seglen = (data[i + 2] << 8) | data[i + 3]
        # SOFn, excluding the non-frame markers in the same range
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            if i + 9 > n:
                return None
            return ((data[i + 7] << 8) | data[i + 8],
                    (data[i + 5] << 8) | data[i + 6])
        i += 2 + seglen
    return None


@test("camera.snapshot", title="Lid camera snapshot and stream", subsystem="camera",
      kind="auto", mode="grbl", est_min=2,
      covers=_CAM_COVERS,
      steps=["Setup: lid closed."],
      description="/cam/snapshot returns a JPEG of a plausible size (a black frame compresses "
                  "far smaller), a second snapshot with the lid lamp switched off differs from it "
                  "and is smaller (the capture is live, not a frame the pipeline is re-serving, "
                  "and the lamp lights what the camera sees), and the MJPEG stream starts and "
                  "stops. A viewer refuses no capture: while the lid stream is open, a capture "
                  "of the head camera marked background=1 is served, the stream then runs on, on "
                  "the lid camera, and the operator's own unmarked capture is served too. A "
                  "background value that is neither 0 nor 1 is refused. A head snapshot that "
                  "asks for the measuring laser (measure=1) is served with the laser read lit "
                  "while the frame is taken and out after it, with the engine on the head "
                  "camera and with the frame borrowed from the lid stream; the lid camera "
                  "has no measuring laser.")
def snapshot(ctx):
    fc = ctx.forgectrl
    ev = ctx.evidence
    st, body = fc.get("/cam/status")
    ctx.check(st == 200 and isinstance(body, dict), "GET /cam/status -> %s", st)
    ev["cam_status"] = body
    ctx.log("cam status: %s", body)

    st, data = fc.get("/cam/snapshot", params={"cam": "lid", "res": "half"}, raw=True)
    ctx.log("GET /cam/snapshot?cam=lid&res=half -> %s (%d bytes)", st, len(data) if data else 0)
    ctx.check(st == 200, "snapshot -> %s %s", st, data[:120] if data else "")
    ctx.check(data[:2] == b"\xff\xd8" and data[-2:] == b"\xff\xd9", "snapshot is not a complete JPEG")
    ev["snapshot_bytes"] = len(data)
    ctx.check(len(data) > 20000, "snapshot is only %d bytes - a dark or empty frame?", len(data))

    # Live, and lit: the same frame with the lid lamp off must be a
    # different and smaller picture. The lamp is put back where it was.
    lamp0 = hw.sysfs_read(LID_LAMP_ATTR)
    ev["lid_lamp"] = lamp0
    ctx.check(lamp0 is not None, "the lid lamp (%s) is not readable", LID_LAMP_ATTR)
    try:
        hw.sysfs_write(LID_LAMP_ATTR, "0")
        ctx.sleep(1.5)
        st, dark = fc.get("/cam/snapshot", params={"cam": "lid", "res": "half"}, raw=True)
    finally:
        hw.sysfs_write(LID_LAMP_ATTR, lamp0)
    ctx.check(st == 200 and dark and dark[:2] == b"\xff\xd8", "snapshot with the lamp off -> %s", st)
    ev["snapshot_dark_bytes"] = len(dark)
    ctx.log("lamp %s -> %d bytes; lamp off -> %d bytes", lamp0, len(data), len(dark))
    ctx.check(dark != data, "the snapshot with the lamp off is byte-identical to the lit one: the "
                            "capture is not live")
    ctx.check(len(dark) < len(data), "the frame with the lamp off is not smaller than the lit one "
                                     "(%d vs %d bytes): the lamp is not lighting what the camera "
                                     "sees", len(dark), len(data))

    st, data = fc.get("/cam/snapshot", params={"cam": "lid", "res": "full"}, raw=True)
    ctx.log("GET /cam/snapshot?cam=lid&res=full -> %s (%d bytes)", st, len(data) if data else 0)
    ctx.check(st == 200 and data[:2] == b"\xff\xd8", "full-resolution snapshot -> %s", st)
    ev["snapshot_full_bytes"] = len(data)

    # the stream: fetch a little of it and let it close
    import urllib.request
    req = urllib.request.Request(fc.base + "/cam/stream", headers={"Host": fc.host_header()})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            ctype = r.headers.get("Content-Type", "")
            chunk = r.read(65536)
    except Exception as e:  # noqa: BLE001
        ctx.fail("stream did not open: %s", e)
    ev["stream_ctype"] = ctype
    ctx.log("stream: %s, first %d bytes", ctype, len(chunk))
    ctx.check("multipart" in ctype and b"\xff\xd8" in chunk, "stream is not an MJPEG multipart")

    # The measuring laser, for a head snapshot that asks for it: lit while
    # the frame is taken and out once it is answered. Here the engine runs
    # on the head camera for the snapshot; under the held stream below the
    # head borrows the path.
    st_, data_, lit, after = _measured_snapshot(fc, {"res": "half"})
    ev["measure_snapshot"] = [st_, len(data_ or b""), lit, after]
    ctx.log("head snapshot under the measuring laser -> %s (%d bytes), lit in flight %s, %s after",
            st_, len(data_ or b""), lit, after)
    ctx.check(st_ == 200 and data_ and data_[:2] == b"\xff\xd8",
              "a head snapshot under the measuring laser was not served: %s %s", st_, (data_ or b"")[:120])
    ctx.check(lit, "the measuring laser never read lit while its snapshot was taken")
    ctx.check(after == 0, "the measuring laser reads %s after its snapshot", after)
    bad = fc.get("/cam/snapshot", params={"cam": "lid", "measure": "1"})
    ev["measure_lid"] = bad
    ctx.check(bad[0] == 400, "a lid snapshot that asks for the measuring laser -> %s", bad)

    # A viewer refuses no capture, a program's (background=1) included. One
    # of the head camera borrows the path from the lid stream: the stream
    # pauses for the frame and then runs on. The stream above is closed by
    # now, so one is opened and held here.
    bad = fc.get("/cam/snapshot", params={"cam": "lid", "background": "maybe"})
    ev["background_bad_value"] = bad
    ctx.check(bad[0] == 400, "background=maybe -> %s", bad)

    held = urllib.request.urlopen(
        urllib.request.Request(fc.base + "/cam/stream", headers={"Host": fc.host_header()}), timeout=10)
    try:
        held.read(8192)
        watching = None
        for _ in range(40):
            st_, body_ = fc.get("/cam/status")
            if isinstance(body_, dict) and body_.get("clients"):
                watching = body_
                break
            ctx.sleep(0.25)
        ev["clients_while_watching"] = (watching or {}).get("clients")
        ctx.check(watching, "no viewer was counted while the stream was held: %s", body_)
        st_, data_, lit, after = _measured_snapshot(fc, {"res": "half", "background": "1"})
        ev["background_while_watched"] = [st_, len(data_ or b""), lit, after]
        ctx.log("background capture of the head camera, under the measuring laser, while a viewer watches "
                "the lid -> %s (%d bytes), lit in flight %s, %s after", st_, len(data_ or b""), lit, after)
        ctx.check(st_ == 200 and data_ and data_[:2] == b"\xff\xd8",
                  "a background capture was not served while a viewer watched: %s %s", st_, (data_ or b"")[:120])
        ctx.check(lit, "the measuring laser never read lit while the borrowed frame was taken")
        ctx.check(after == 0, "the measuring laser reads %s after the borrowed frame", after)
        _, first = fc.get("/cam/status")
        then = None
        for _ in range(40):
            ctx.sleep(0.25)
            _, then = fc.get("/cam/status")
            if (isinstance(first, dict) and isinstance(then, dict)
                    and then.get("frames", 0) > first.get("frames", 0)):
                break
        ev["stream_after_background"] = [first, then]
        ctx.check(isinstance(first, dict) and isinstance(then, dict) and then.get("cam") == "lid"
                  and then.get("clients") and then.get("frames", 0) > first.get("frames", 0),
                  "the lid stream did not run on after the background capture: %s then %s", first, then)
        st_, data_ = fc.get("/cam/snapshot", params={"cam": "lid", "res": "half"}, raw=True)
        ev["operator_while_watched"] = [st_, len(data_ or b"")]
        ctx.check(st_ == 200 and data_ and data_[:2] == b"\xff\xd8",
                  "the operator's own capture was refused while watching: %s", st_)
    finally:
        held.close()

    ctx.sleep(2)
    st, body = fc.get("/cam/status")
    ev["cam_status_after"] = body
    ctx.log("cam status after: %s", body)
    ctx.log("PASS: half-res snapshot %d bytes, %d with the lamp off; full-res %d; stream %s",
            ev["snapshot_bytes"], len(dark), len(data), ctype)


@test("camera.sensor-profile", title="Camera geometry follows the fitted sensor", subsystem="camera",
      kind="auto", est_min=1,
      covers=_CAM_COVERS,
      description="/cam/status names the sensor that bound (OV5648 on a 5 MP machine, OV8856 on an "
                  "8 MP 'HD' one) and reports the geometry that sensor implies, and the JPEGs it "
                  "actually returns are that size. A machine that reports 'unknown', or whose frames "
                  "do not match what it advertises, is running the wrong capture profile.")
def sensor_profile(ctx):
    fc = ctx.forgectrl
    ev = ctx.evidence

    st, body = fc.get("/cam/status")
    ctx.check(st == 200 and isinstance(body, dict), "GET /cam/status -> %s", st)
    sensor = body.get("sensor")
    ev["sensor"] = sensor
    ctx.log("sensor: %s", sensor)
    ctx.check(sensor in _SENSOR_GEOMETRY,
              "sensor %r is not one this build has a capture profile for", sensor)

    want_w, want_h = _SENSOR_GEOMETRY[sensor]
    snap = body.get("snapshot") or {}
    stream = body.get("stream") or {}
    ev["geometry"] = {"snapshot": snap, "stream": stream}
    ctx.log("advertised: snapshot %sx%s, stream %sx%s",
            snap.get("width"), snap.get("height"), stream.get("width"), stream.get("height"))
    ctx.check(snap.get("width") == want_w and snap.get("height") == want_h,
              "%s should advertise %dx%d snapshots, got %sx%s",
              sensor, want_w, want_h, snap.get("width"), snap.get("height"))
    ctx.check(stream.get("width") == want_w // 2 and stream.get("height") == want_h // 2,
              "%s should advertise %dx%d stream frames, got %sx%s",
              sensor, want_w // 2, want_h // 2, stream.get("width"), stream.get("height"))

    # What it advertises is what it delivers.
    for res, (w, h) in (("full", (want_w, want_h)), ("half", (want_w // 2, want_h // 2))):
        st, data = fc.get("/cam/snapshot", params={"cam": "lid", "res": res}, raw=True)
        ctx.check(st == 200 and data and data[:2] == b"\xff\xd8",
                  "%s snapshot -> %s", res, st)
        got = _jpeg_size(data)
        ev["jpeg_%s" % res] = got
        ctx.log("%s snapshot: %s (%d bytes)", res, got, len(data))
        ctx.check(got == (w, h), "%s snapshot is %s, not %dx%d", res, got, w, h)


@test("camera.h264-stream", title="H.264 live stream", subsystem="camera",
      kind="auto", est_min=2,
      covers=_CAM_COVERS,
      steps=["Setup: lid closed."],
      description="/cam/h264 answers a fragmented MP4: a codec header naming the SPS profile, an "
                  "init segment (ftyp+moov) followed by media fragments (moof+mdat) within a few "
                  "seconds, and /cam/status reporting the H.264 encoder active with this client "
                  "counted. Also records which demosaic path (GPU or CPU) served the stream. The "
                  "image ships the encoder, so a 503 (no Mesa, or an encoder that refused) fails "
                  "the test, with the endpoint's answer in the evidence.")
def h264_stream(ctx):
    import urllib.error
    import urllib.request

    fc = ctx.forgectrl
    ev = ctx.evidence

    req = urllib.request.Request(fc.base + "/cam/h264?cam=lid",
                                 headers={"Host": fc.host_header()})
    try:
        r = urllib.request.urlopen(req, timeout=20)
    except urllib.error.HTTPError as e:
        ev["status"] = e.code
        ev["body"] = e.read()[:200].decode("utf-8", "replace")
        ctx.fail("H.264 refused with %s: %s", e.code, ev["body"])
    with r:
        codec = r.headers.get("X-H264-Codec", "")
        ctype = r.headers.get("Content-Type", "")
        ev["codec"] = codec
        ev["content_type"] = ctype
        ctx.log("codec %s, content-type %s", codec, ctype)
        ctx.check(ctype == "video/mp4", "content type is %r", ctype)
        ctx.check(codec.startswith("avc1."), "codec header is %r", codec)

        # Init segment, then at least one media fragment.
        data = b""
        while len(data) < 512 * 1024:
            chunk = r.read(65536)
            if not chunk:
                break
            data += chunk
            if b"moof" in data and b"mdat" in data:
                break
    ev["bytes"] = len(data)
    ctx.check(data[4:8] == b"ftyp", "stream does not start with ftyp")
    ctx.check(b"moov" in data, "no moov (init segment)")
    ctx.check(b"avcC" in data, "no avcC in the init segment")
    ctx.check(b"moof" in data and b"mdat" in data,
              "no media fragment arrived in %d bytes", len(data))

    st, body = fc.get("/cam/status")
    ctx.check(st == 200 and isinstance(body, dict), "GET /cam/status -> %s", st)
    ev["cam_status"] = body
    ctx.log("convert=%s h264=%s", body.get("convert"), body.get("h264"))
    h = body.get("h264") or {}
    ctx.check(h.get("active") is True, "/cam/status does not report the H.264 encoder active: %s",
              body)


@test("camera.frame-health", title="Capture delivers whole frames", subsystem="camera",
      kind="auto", est_min=1,
      covers=_CAM_COVERS,
      description="The capture queue flags a frame errored when it is short, torn, or arrived "
                  "after the CSI-2 receiver lost sync; forgectrl drops those rather than "
                  "demosaicing them, restarts the stream if they persist, and withholds the "
                  "stream frames on either side of one. A healthy machine captures a burst of "
                  "snapshots and a few seconds of stream with none of them flagged and none "
                  "withheld, and reports the stream's per-stage timing while a viewer watches. "
                  "A nonzero corrupt count here is a real signal - a marginal camera ribbon, a "
                  "mistimed D-PHY - even though the frames themselves never reach a client.")
def frame_health(ctx):
    fc = ctx.forgectrl
    ev = ctx.evidence

    def health():
        st, body = fc.get("/cam/status")
        ctx.check(st == 200 and isinstance(body, dict), "GET /cam/status -> %s", st)
        h = body.get("health")
        ctx.check(isinstance(h, dict), "/cam/status carries no health block: %s", body)
        return h

    before = health()
    ev["health_before"] = before
    ctx.log("before: %s", before)

    # A burst, so the count covers a run of frames rather than a single grab.
    for _ in range(3):
        st, data = fc.get("/cam/snapshot", params={"cam": "lid", "res": "half"}, raw=True)
        ctx.check(st == 200 and data and data[:2] == b"\xff\xd8", "snapshot -> %s", st)

    after = health()
    ev["health_after"] = after
    ctx.log("after: %s", after)

    captured = (after.get("captured") or 0) - (before.get("captured") or 0)
    corrupt = (after.get("corrupt") or 0) - (before.get("corrupt") or 0)
    restarts = (after.get("restarts") or 0) - (before.get("restarts") or 0)
    ev["captured"] = captured
    ev["corrupt"] = corrupt
    ev["restarts"] = restarts
    ctx.log("captured %d frames, %d corrupt, %d stream restarts", captured, corrupt, restarts)

    ctx.check(captured > 0, "no frames were dequeued during three snapshots")
    ctx.check(corrupt == 0, "%d of %d captured frames came back errored", corrupt, captured)
    ctx.check(restarts == 0, "the capture stream was restarted %d time(s)", restarts)

    # The stream path: five seconds of MJPEG, so the frame gate judges a
    # few dozen frames and the timing covers two whole windows. A frame is
    # withheld only next to one the receiver flagged, so a healthy machine
    # withholds none, and the per-stage timing is reported while the
    # viewer watches.
    import time
    import urllib.request
    s0 = health()
    stream = urllib.request.urlopen(
        urllib.request.Request(fc.base + "/cam/stream", headers={"Host": fc.host_header()}),
        timeout=10)
    try:
        got = 0
        t_end = time.monotonic() + 5.0
        while time.monotonic() < t_end:
            got += len(stream.read(65536))
        st, body = fc.get("/cam/status")
        timing = body.get("timing") if isinstance(body, dict) else None
    finally:
        stream.close()
    s1 = health()
    ev["stream_bytes"] = got
    ev["stream_timing"] = timing
    ev["stream_health"] = [s0, s1]
    ctx.log("stream: %d bytes in 5 s, timing %s", got, timing)
    s_captured = (s1.get("captured") or 0) - (s0.get("captured") or 0)
    s_corrupt = (s1.get("corrupt") or 0) - (s0.get("corrupt") or 0)
    s_withheld = (s1.get("withheld") or 0) - (s0.get("withheld") or 0)
    ev["stream_captured"] = s_captured
    ev["stream_withheld"] = s_withheld
    ctx.check(s_captured >= 30, "only %d frames were dequeued in 5 s of stream", s_captured)
    ctx.check(s_corrupt == 0, "%d stream frames came back errored", s_corrupt)
    ctx.check("withheld" in s1, "/cam/status health carries no withheld count: %s", s1)
    ctx.check(s_withheld == 0, "%d stream frames were withheld with none flagged", s_withheld)
    ctx.check(isinstance(timing, dict) and
              all(k in timing for k in ("latency_ms", "convert_ms", "copy_ms", "encode_ms")),
              "/cam/status carries no timing block while a viewer watches: %s", body)
    latency = (timing or {}).get("latency_ms") or 0
    ctx.check(0 < latency < 250, "capture to publication took %.1f ms while streaming", latency)


@test("camera.lid-privacy", title="Cameras see the room only with the lid closed", subsystem="camera",
      kind="operator", est_min=3,
      covers=_PRIVACY_COVERS + [("forgectrl", "src/auth.*")],
      actions=["lid"],
      steps=["Start with the lid closed; you will be told to open it, then close it again.",
             "Nothing moves and the laser is not involved."],
      description="The privacy gate: with the lid open the lid camera does not capture, and the head "
                  "camera captures only for a local viewer. A running lid-camera stream stops within a "
                  "frame or so of the lid opening, /cam/status reports capture as not allowed, and the "
                  "lid camera's snapshot and stream are refused with 409 and a reason naming the lid, "
                  "to the panel too. The head camera, which looks down at the bed, still answers the "
                  "panel (its token) and the extension host (its client header from this host), while "
                  "the same snapshot and stream asked without either - the cloud client's form - are "
                  "refused for the lid. Closing the lid restores all of it. This is what stops the "
                  "machine - and in cloud mode the Glowforge service - from imaging the room through "
                  "an open lid.")
def lid_privacy(ctx):
    import urllib.error
    import urllib.request

    fc = ctx.forgectrl
    ev = ctx.evidence

    def status():
        st, body = fc.get("/cam/status")
        ctx.check(st == 200 and isinstance(body, dict), "GET /cam/status -> %s", st)
        return body

    def snapshot():
        """(status, body) for a half-res lid snapshot."""
        st, data = fc.get("/cam/snapshot", params={"cam": "lid", "res": "half"}, raw=True)
        return st, data or b""

    # --- lid closed: the baseline the rest is measured against ----------
    ctx.act("lid", "close")
    body = status()
    ctx.check(body.get("capture_allowed") is True,
              "with the lid closed /cam/status should allow capture, got %r",
              body.get("capture_allowed"))
    st, data = snapshot()
    ctx.check(st == 200 and data[:2] == b"\xff\xd8",
              "snapshot with the lid closed -> %s", st)
    ev["closed_snapshot_bytes"] = len(data)
    ctx.log("lid closed: snapshot %d bytes", len(data))

    # --- a live stream must die when the lid opens ----------------------
    req = urllib.request.Request(fc.base + "/cam/stream?cam=lid",
                                 headers={"Host": fc.host_header()})
    stream = urllib.request.urlopen(req, timeout=15)
    watch = StreamWatch(stream)
    try:
        ctx.check(watch.wait_frames(2, 15), "the stream did not deliver two frames before the lid test")
        ctx.act("lid", "open", text="The stream is running.")
        # The engine tears the pipeline down on the next frame and the
        # stream ends. The watch has read the stream as it arrived, so what
        # comes after the lid is seen open is what the engine sent after it,
        # not a backlog: a frame or so, then the end.
        verdict = watch.after_edge(time.monotonic())
        ev["stream_after_lid_open"] = verdict
        ctx.log("after the lid opened: %s", verdict)
        why = lid_stream_failure(verdict)
        ctx.check(why is None, "%s", why)
    finally:
        watch.stop()

    # --- lid open: everything is refused, and says why ------------------
    body = status()
    ev["status_lid_open"] = body
    ctx.check(body.get("capture_allowed") is False,
              "with the lid open /cam/status should refuse capture, got %r",
              body.get("capture_allowed"))
    ctx.check(body.get("stopped_by_lid") is True,
              "the engine should record that the lid stopped it, got %r",
              body.get("stopped_by_lid"))
    ctx.check(body.get("running") is False,
              "the capture engine should not still be running with the lid open")

    st, data = snapshot()
    ev["snapshot_lid_open"] = [st, data[:120].decode("utf-8", "replace")]
    ctx.log("lid open: snapshot -> %s %s", st, data[:120])
    ctx.check(st == 409, "snapshot with the lid open should be refused with 409, got %s", st)
    ctx.check(b"lid" in data.lower(), "the refusal should name the lid: %r", data[:120])
    ctx.check(data[:2] != b"\xff\xd8", "a JPEG was returned with the lid open")

    # The head camera looks at the bed: a local viewer still has it, the cloud client's form does not.
    st, data = fc.get("/cam/snapshot", params={"cam": "head", "res": "half"}, raw=True)
    ctx.log("lid open: the panel's head snapshot -> %s", st)
    ctx.check(st == 200 and data[:2] == b"\xff\xd8", "the panel's head snapshot with the lid open -> %s", st)
    st, data = fc.get("/cam/snapshot", params={"cam": "head", "res": "half"}, raw=True, auth=False,
                      headers={"X-ForgeFIRM-Client": "extension-host"})
    ctx.log("lid open: the extension host's head snapshot -> %s", st)
    ctx.check(st == 200 and data[:2] == b"\xff\xd8", "the extension host's head snapshot with the lid open -> %s", st)
    st, data = fc.get("/cam/snapshot", params={"cam": "head", "res": "half"}, raw=True, auth=False)
    ev["head_cloud_form_lid_open"] = [st, (data or b"")[:120].decode("utf-8", "replace")]
    ctx.log("lid open: head snapshot without a token or the header -> %s %s", st, (data or b"")[:120])
    ctx.check(st == 409 and b"lid" in (data or b"").lower(),
              "the head camera without a token or the header should be refused for the lid, got %s", st)
    try:
        hreq = urllib.request.Request(fc.base + "/cam/stream?cam=head", headers={"Host": fc.host_header()})
        with urllib.request.urlopen(hreq, timeout=10) as r:
            ctx.fail("the head stream opened with the lid open, for no local viewer (%s)", r.status)
    except urllib.error.HTTPError as e:
        ctx.log("lid open: head stream for no local viewer -> %s", e.code)
        ctx.check(e.code == 409, "the head stream for no local viewer should be refused with 409, got %s", e.code)

    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            ctx.fail("the stream opened with the lid open (%s)", r.status)
    except urllib.error.HTTPError as e:
        ctx.log("lid open: stream -> %s", e.code)
        ctx.check(e.code == 409, "the stream should be refused with 409, got %s", e.code)

    # --- closing the lid restores it -----------------------------------
    ctx.act("lid", "close")
    body = status()
    ctx.check(body.get("capture_allowed") is True,
              "closing the lid should allow capture again, got %r",
              body.get("capture_allowed"))
    st, data = snapshot()
    ctx.check(st == 200 and data[:2] == b"\xff\xd8",
              "snapshot after closing the lid -> %s", st)
    ctx.log("lid closed again: snapshot %d bytes", len(data))
