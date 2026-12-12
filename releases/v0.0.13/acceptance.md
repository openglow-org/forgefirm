# ForgeFIRM acceptance - 20261212203609 (dev)

- Image: `20261212203609 (dev)` (forgefirm-image-dev)
- Manifest identity: `aa1b8be0edc952f391dbc1372f3069e70deea1dae042e70f541349b4c84819b6`
- Catalog: `38e8c9297faa142b310aab807cbd39cc349868b1cd3bd68c31d389f7e1704396`
- Campaign: `c-20261212204145-b2cf` opened 2026-12-12T20:41:46Z
- Last invalidate-all: log record 1483 (2026-09-26T00:00:44Z): Because
- Exported: 2026-12-12T21:54:37Z
- **Release authorized: YES**
- Tests: 43 total, 43 satisfied (5 inherited), 0 required

| Test | Kind | Result | Run at | Campaign | Inherited | Other results |
|---|---|---|---|---|---|---|
| `image.health` | auto, core | PASS | 2026-12-12T20:41:48Z | `c-20261212204145-b2cf` | no | - |
| `kernel.latch-locked-idle` | auto, core | PASS | 2026-12-12T20:41:50Z | `c-20261212204145-b2cf` | no | - |
| `kernel.k1-k2` | auto, core, takeover | PASS | 2026-12-12T20:42:14Z | `c-20261212204145-b2cf` | no | - |
| `kernel.deadman-close` | auto, core, takeover | PASS | 2026-12-12T20:42:28Z | `c-20261212204145-b2cf` | no | - |
| `kernel.backtrack-bounds` | auto, core, takeover | PASS | 2026-12-12T20:42:49Z | `c-20261212204145-b2cf` | no | - |
| `kernel.fire-line` | operator, core, takeover | PASS | 2026-12-12T20:58:58Z | `c-20261212204145-b2cf` | no | - |
| `kernel.resume-lead` | operator, takeover | PASS | 2026-12-12T16:22:05Z | `c-20261212160545-0175` | yes | - |
| `kernel.pic-soc-load` | auto | PASS | 2026-12-12T16:06:52Z | `c-20261212160545-0175` | yes | - |
| `forgectrl.auth` | auto | PASS | 2026-12-12T20:42:55Z | `c-20261212204145-b2cf` | no | - |
| `setup.check-switches` | operator | PASS | 2026-12-12T20:43:02Z | `c-20261212204145-b2cf` | no | - |
| `setup.check-airflow` | auto | PASS | 2026-12-12T20:43:44Z | `c-20261212204145-b2cf` | no | - |
| `setup.check-motion` | auto | PASS | 2026-12-12T20:44:24Z | `c-20261212204145-b2cf` | no | - |
| `setup.check-lens` | auto | PASS | 2026-12-12T20:44:59Z | `c-20261212204145-b2cf` | no | - |
| `setup.cloud-header-capture` | operator | PASS | 2026-12-12T21:02:55Z | `c-20261212204145-b2cf` | no | - |
| `setup.focus` | live | PASS | 2026-12-12T21:06:22Z | `c-20261212204145-b2cf` | no | - |
| `motion.pacing` | auto | PASS | 2026-12-12T20:44:00Z | `c-20261212204145-b2cf` | no | - |
| `motion.sound-gate` | auto | PASS | 2026-12-12T20:45:10Z | `c-20261212204145-b2cf` | no | - |
| `motion.jog-roundtrip` | auto | PASS | 2026-12-12T20:45:29Z | `c-20261212204145-b2cf` | no | - |
| `motion.microstep-modes` | auto | PASS | 2026-12-12T20:45:55Z | `c-20261212204145-b2cf` | no | - |
| `motion.liveness-probe` | auto | PASS | 2026-12-12T16:10:08Z | `c-20261212160545-0175` | yes | - |
| `motion.deadman` | auto | PASS | 2026-12-12T20:46:41Z | `c-20261212204145-b2cf` | no | - |
| `motion.step-timing-under-load` | auto | PASS | 2026-12-12T20:47:11Z | `c-20261212204145-b2cf` | no | - |
| `motion.release` | auto | PASS | 2026-12-12T20:47:44Z | `c-20261212204145-b2cf` | no | - |
| `cooling.aa-offset-calibrate` | auto | PASS | 2026-12-12T20:49:18Z | `c-20261212204145-b2cf` | no | - |
| `cooling.fail-tier-stop` | live | PASS | 2026-12-12T21:06:53Z | `c-20261212204145-b2cf` | no | - |
| `laser.emission-witness` | live, core | PASS | 2026-12-12T21:04:50Z | `c-20261212204145-b2cf` | no | - |
| `laser.armed-kill` | live | PASS | 2026-12-12T21:07:58Z | `c-20261212204145-b2cf` | no | - |
| `laser.pause-resume-lid-cancel` | live | PASS | 2026-12-12T21:08:55Z | `c-20261212204145-b2cf` | no | - |
| `camera.snapshot` | auto | PASS | 2026-12-12T20:49:36Z | `c-20261212204145-b2cf` | no | - |
| `camera.sensor-profile` | auto | PASS | 2026-12-12T20:49:50Z | `c-20261212204145-b2cf` | no | - |
| `camera.h264-stream` | auto | PASS | 2026-12-12T20:50:04Z | `c-20261212204145-b2cf` | no | - |
| `camera.frame-health` | auto | PASS | 2026-12-12T20:50:23Z | `c-20261212204145-b2cf` | no | - |
| `camera.lid-privacy` | operator | PASS | 2026-12-12T20:50:39Z | `c-20261212204145-b2cf` | no | - |
| `update.slots-and-signature` | auto | PASS | 2026-12-12T16:15:00Z | `c-20261212160545-0175` | yes | - |
| `cloud.mode-switch` | operator | PASS | 2026-12-12T20:53:23Z | `c-20261212204145-b2cf` | no | - |
| `cloud.service-protocol` | operator | PASS | 2026-12-12T21:11:02Z | `c-20261212204145-b2cf` | no | - |
| `cloud.lid-interlock-abort` | live | PASS | 2026-12-12T21:13:28Z | `c-20261212204145-b2cf` | no | - |
| `cloud.pause-resume` | live | PASS | 2026-12-12T21:16:54Z | `c-20261212204145-b2cf` | no | - |
| `cloud.oversize-stream` | live | PASS | 2026-12-12T21:20:37Z | `c-20261212204145-b2cf` | no | - |
| `cloud.button-latch` | live | PASS | 2026-12-12T21:22:04Z | `c-20261212204145-b2cf` | no | - |
| `exthost.platform` | auto | PASS | 2026-12-12T16:17:41Z | `c-20261212160545-0175` | yes | - |
| `exthost.armed-freeze` | live, takeover | PASS | 2026-12-12T21:23:29Z | `c-20261212204145-b2cf` | no | - |
| `forgectrl.tls-records` | auto | PASS | 2026-12-12T20:53:29Z | `c-20261212204145-b2cf` | no | - |

Artifact sha256: `f80e231822bb609d3bb650b1b8568f18627a0ebfcf6b52fee7511745c1f55a99`
Signed by the bench key `SHA256:vscmskmKcLiA6LTIDfqkn+QOAAPFggDR7of90hAY+mQ`
