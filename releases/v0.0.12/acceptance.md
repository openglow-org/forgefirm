# ForgeFIRM acceptance - 20261201224410 (dev)

- Image: `20261201224410 (dev)` (forgefirm-image-dev)
- Manifest identity: `6def6903f794ba1594c7dbc61b5927c0604abaa0fb50b8616c3afe71523bf24f`
- Catalog: `3884ce11871e3472a9e5fd05562850d4fabb726856ebfaad33f73c03f9dbd7ff`
- Campaign: `c-20261201230857-08c4` opened 2026-12-01T23:08:59Z
- Last invalidate-all: log record 1483 (2026-09-26T00:00:44Z): Because
- Exported: 2026-12-01T23:48:47Z
- **Release authorized: YES**
- Tests: 42 total, 42 satisfied (0 inherited), 0 required

| Test | Kind | Result | Run at | Campaign | Inherited | Other results |
|---|---|---|---|---|---|---|
| `image.health` | auto, core | PASS | 2026-12-01T23:09:05Z | `c-20261201230857-08c4` | no | - |
| `kernel.latch-locked-idle` | auto, core | PASS | 2026-12-01T23:09:06Z | `c-20261201230857-08c4` | no | - |
| `kernel.k1-k2` | auto, core, takeover | PASS | 2026-12-01T23:09:30Z | `c-20261201230857-08c4` | no | - |
| `kernel.deadman-close` | auto, core, takeover | PASS | 2026-12-01T23:09:43Z | `c-20261201230857-08c4` | no | - |
| `kernel.backtrack-bounds` | auto, core, takeover | PASS | 2026-12-01T23:10:05Z | `c-20261201230857-08c4` | no | - |
| `kernel.fire-line` | operator, core, takeover | PASS | 2026-12-01T23:22:05Z | `c-20261201230857-08c4` | no | - |
| `kernel.resume-lead` | operator, takeover | PASS | 2026-12-01T23:22:22Z | `c-20261201230857-08c4` | no | - |
| `kernel.pic-soc-load` | auto | PASS | 2026-12-01T23:10:10Z | `c-20261201230857-08c4` | no | - |
| `forgectrl.auth` | auto | PASS | 2026-12-01T23:10:16Z | `c-20261201230857-08c4` | no | - |
| `setup.check-switches` | operator | PASS | 2026-12-01T23:10:23Z | `c-20261201230857-08c4` | no | - |
| `setup.check-airflow` | auto | PASS | 2026-12-01T23:11:04Z | `c-20261201230857-08c4` | no | - |
| `setup.check-motion` | auto | PASS | 2026-12-01T23:11:44Z | `c-20261201230857-08c4` | no | - |
| `setup.check-lens` | auto | PASS | 2026-12-01T23:12:18Z | `c-20261201230857-08c4` | no | - |
| `setup.cloud-header-capture` | operator | PASS | 2026-12-01T23:26:19Z | `c-20261201230857-08c4` | no | - |
| `setup.focus` | live | PASS | 2026-12-01T23:30:46Z | `c-20261201230857-08c4` | no | - |
| `motion.pacing` | auto | PASS | 2026-12-01T23:11:21Z | `c-20261201230857-08c4` | no | - |
| `motion.jog-roundtrip` | auto | PASS | 2026-12-01T23:12:37Z | `c-20261201230857-08c4` | no | - |
| `motion.microstep-modes` | auto | PASS | 2026-12-01T23:13:03Z | `c-20261201230857-08c4` | no | - |
| `motion.liveness-probe` | auto | PASS | 2026-12-01T23:13:14Z | `c-20261201230857-08c4` | no | - |
| `motion.deadman` | auto | PASS | 2026-12-01T23:13:59Z | `c-20261201230857-08c4` | no | - |
| `motion.step-timing-under-load` | auto | PASS | 2026-12-01T23:14:29Z | `c-20261201230857-08c4` | no | - |
| `motion.release` | auto | PASS | 2026-12-01T23:15:01Z | `c-20261201230857-08c4` | no | - |
| `cooling.aa-offset-calibrate` | auto | PASS | 2026-12-01T23:16:35Z | `c-20261201230857-08c4` | no | - |
| `cooling.fail-tier-stop` | live | PASS | 2026-12-01T23:32:08Z | `c-20261201230857-08c4` | no | - |
| `laser.emission-witness` | live, core | PASS | 2026-12-01T23:29:18Z | `c-20261201230857-08c4` | no | - |
| `laser.armed-kill` | live | PASS | 2026-12-01T23:33:20Z | `c-20261201230857-08c4` | no | - |
| `laser.pause-resume-lid-cancel` | live | PASS | 2026-12-01T23:33:53Z | `c-20261201230857-08c4` | no | - |
| `camera.snapshot` | auto | PASS | 2026-12-01T23:16:52Z | `c-20261201230857-08c4` | no | - |
| `camera.sensor-profile` | auto | PASS | 2026-12-01T23:17:06Z | `c-20261201230857-08c4` | no | - |
| `camera.h264-stream` | auto | PASS | 2026-12-01T23:17:19Z | `c-20261201230857-08c4` | no | - |
| `camera.frame-health` | auto | PASS | 2026-12-01T23:17:37Z | `c-20261201230857-08c4` | no | - |
| `camera.lid-privacy` | operator | PASS | 2026-12-01T23:17:53Z | `c-20261201230857-08c4` | no | - |
| `update.slots-and-signature` | auto | PASS | 2026-12-01T23:17:56Z | `c-20261201230857-08c4` | no | - |
| `cloud.mode-switch` | operator | PASS | 2026-12-01T23:20:40Z | `c-20261201230857-08c4` | no | - |
| `cloud.service-protocol` | operator | PASS | 2026-12-01T23:35:58Z | `c-20261201230857-08c4` | no | - |
| `cloud.lid-interlock-abort` | live | PASS | 2026-12-01T23:38:26Z | `c-20261201230857-08c4` | no | - |
| `cloud.pause-resume` | live | PASS | 2026-12-01T23:41:13Z | `c-20261201230857-08c4` | no | - |
| `cloud.oversize-stream` | live | PASS | 2026-12-01T23:44:57Z | `c-20261201230857-08c4` | no | - |
| `cloud.button-latch` | live | PASS | 2026-12-01T23:46:25Z | `c-20261201230857-08c4` | no | - |
| `exthost.platform` | auto | PASS | 2026-12-01T23:21:00Z | `c-20261201230857-08c4` | no | - |
| `exthost.armed-freeze` | live, takeover | PASS | 2026-12-01T23:47:51Z | `c-20261201230857-08c4` | no | - |
| `forgectrl.tls-records` | auto | PASS | 2026-12-01T23:21:04Z | `c-20261201230857-08c4` | no | - |

Artifact sha256: `0b6200b697d6aea94160f079b8e63e79d1017666ab06752bf4f64d592734220f`
Signed by the bench key `SHA256:vscmskmKcLiA6LTIDfqkn+QOAAPFggDR7of90hAY+mQ`
