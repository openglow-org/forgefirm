# ForgeFIRM acceptance - 20261201205336 (dev)

- Image: `20261201205336 (dev)` (forgefirm-image-dev)
- Manifest identity: `d3adb06e9c98a5e2aacfe228ef312f5b123d4d9624b45cf27460b39d0bdd21ad`
- Catalog: `3884ce11871e3472a9e5fd05562850d4fabb726856ebfaad33f73c03f9dbd7ff`
- Campaign: `c-20261201211150-5441` opened 2026-12-01T21:11:51Z
- Last invalidate-all: log record 1483 (2026-09-26T00:00:44Z): Because
- Exported: 2026-12-01T21:53:04Z
- **Release authorized: YES**
- Tests: 42 total, 42 satisfied (0 inherited), 0 required

| Test | Kind | Result | Run at | Campaign | Inherited | Other results |
|---|---|---|---|---|---|---|
| `image.health` | auto, core | PASS | 2026-12-01T21:11:59Z | `c-20261201211150-5441` | no | - |
| `kernel.latch-locked-idle` | auto, core | PASS | 2026-12-01T21:12:00Z | `c-20261201211150-5441` | no | - |
| `kernel.k1-k2` | auto, core, takeover | PASS | 2026-12-01T21:12:24Z | `c-20261201211150-5441` | no | - |
| `kernel.deadman-close` | auto, core, takeover | PASS | 2026-12-01T21:12:37Z | `c-20261201211150-5441` | no | - |
| `kernel.backtrack-bounds` | auto, core, takeover | PASS | 2026-12-01T21:12:58Z | `c-20261201211150-5441` | no | - |
| `kernel.fire-line` | operator, core, takeover | PASS | 2026-12-01T21:25:08Z | `c-20261201211150-5441` | no | - |
| `kernel.resume-lead` | operator, takeover | PASS | 2026-12-01T21:25:26Z | `c-20261201211150-5441` | no | - |
| `kernel.pic-soc-load` | auto | PASS | 2026-12-01T21:13:02Z | `c-20261201211150-5441` | no | - |
| `forgectrl.auth` | auto | PASS | 2026-12-01T21:13:08Z | `c-20261201211150-5441` | no | - |
| `setup.check-switches` | operator | PASS | 2026-12-01T21:13:16Z | `c-20261201211150-5441` | no | - |
| `setup.check-airflow` | auto | PASS | 2026-12-01T21:13:57Z | `c-20261201211150-5441` | no | - |
| `setup.check-motion` | auto | PASS | 2026-12-01T21:14:38Z | `c-20261201211150-5441` | no | - |
| `setup.check-lens` | auto | PASS | 2026-12-01T21:15:13Z | `c-20261201211150-5441` | no | - |
| `setup.cloud-header-capture` | operator | PASS | 2026-12-01T21:27:18Z | `c-20261201211150-5441` | no | - |
| `setup.focus` | live | PASS | 2026-12-01T21:30:11Z | `c-20261201211150-5441` | no | - |
| `motion.pacing` | auto | PASS | 2026-12-01T21:14:14Z | `c-20261201211150-5441` | no | - |
| `motion.jog-roundtrip` | auto | PASS | 2026-12-01T21:15:32Z | `c-20261201211150-5441` | no | - |
| `motion.microstep-modes` | auto | PASS | 2026-12-01T21:15:58Z | `c-20261201211150-5441` | no | - |
| `motion.liveness-probe` | auto | PASS | 2026-12-01T21:16:10Z | `c-20261201211150-5441` | no | - |
| `motion.deadman` | auto | PASS | 2026-12-01T21:16:57Z | `c-20261201211150-5441` | no | - |
| `motion.step-timing-under-load` | auto | PASS | 2026-12-01T21:17:27Z | `c-20261201211150-5441` | no | - |
| `motion.release` | auto | PASS | 2026-12-01T21:18:00Z | `c-20261201211150-5441` | no | - |
| `cooling.aa-offset-calibrate` | auto | PASS | 2026-12-01T21:19:34Z | `c-20261201211150-5441` | no | - |
| `cooling.fail-tier-stop` | live | PASS | 2026-12-01T21:31:32Z | `c-20261201211150-5441` | no | - |
| `laser.emission-witness` | live, core | PASS | 2026-12-01T21:28:42Z | `c-20261201211150-5441` | no | - |
| `laser.armed-kill` | live | PASS | 2026-12-01T21:33:20Z | `c-20261201211150-5441` | no | - |
| `laser.pause-resume-lid-cancel` | live | PASS | 2026-12-01T21:33:53Z | `c-20261201211150-5441` | no | - |
| `camera.snapshot` | auto | PASS | 2026-12-01T21:19:51Z | `c-20261201211150-5441` | no | - |
| `camera.sensor-profile` | auto | PASS | 2026-12-01T21:20:05Z | `c-20261201211150-5441` | no | - |
| `camera.h264-stream` | auto | PASS | 2026-12-01T21:20:18Z | `c-20261201211150-5441` | no | - |
| `camera.frame-health` | auto | PASS | 2026-12-01T21:20:36Z | `c-20261201211150-5441` | no | - |
| `camera.lid-privacy` | operator | PASS | 2026-12-01T21:20:53Z | `c-20261201211150-5441` | no | - |
| `update.slots-and-signature` | auto | PASS | 2026-12-01T21:20:56Z | `c-20261201211150-5441` | no | - |
| `cloud.mode-switch` | operator | PASS | 2026-12-01T21:23:41Z | `c-20261201211150-5441` | no | - |
| `cloud.service-protocol` | operator | PASS | 2026-12-01T21:35:49Z | `c-20261201211150-5441` | no | - |
| `cloud.lid-interlock-abort` | live | PASS | 2026-12-01T21:38:18Z | `c-20261201211150-5441` | no | - |
| `cloud.pause-resume` | live | PASS | 2026-12-01T21:41:02Z | `c-20261201211150-5441` | no | - |
| `cloud.oversize-stream` | live | PASS | 2026-12-01T21:44:47Z | `c-20261201211150-5441` | no | - |
| `cloud.button-latch` | live | PASS | 2026-12-01T21:46:16Z | `c-20261201211150-5441` | no | - |
| `exthost.platform` | auto | PASS | 2026-12-01T21:24:01Z | `c-20261201211150-5441` | no | - |
| `exthost.armed-freeze` | live, takeover | PASS | 2026-12-01T21:47:39Z | `c-20261201211150-5441` | no | - |
| `forgectrl.tls-records` | auto | PASS | 2026-12-01T21:24:05Z | `c-20261201211150-5441` | no | - |

Artifact sha256: `f1e76cca7901d75a692e0c76e4b3285446f81a596ebcafdd6de9d79dfd7387b6`
Signed by the bench key `SHA256:vscmskmKcLiA6LTIDfqkn+QOAAPFggDR7of90hAY+mQ`
