# ForgeFIRM acceptance - 20261130220400 (dev)

- Image: `20261130220400 (dev)` (forgefirm-image-dev)
- Manifest identity: `ed67e32c0708a303b8da8a5bdfc085eeb47a3854425feb1df93b40ea06fb5081`
- Catalog: `3884ce11871e3472a9e5fd05562850d4fabb726856ebfaad33f73c03f9dbd7ff`
- Campaign: `c-20261130221641-a46f` opened 2026-11-30T22:16:42Z
- Last invalidate-all: log record 1483 (2026-09-26T00:00:44Z): Because
- Exported: 2026-11-30T23:01:22Z
- **Release authorized: YES**
- Tests: 42 total, 42 satisfied (0 inherited), 0 required

| Test | Kind | Result | Run at | Campaign | Inherited | Other results |
|---|---|---|---|---|---|---|
| `image.health` | auto, core | PASS | 2026-11-30T22:16:48Z | `c-20261130221641-a46f` | no | - |
| `kernel.latch-locked-idle` | auto, core | PASS | 2026-11-30T22:16:50Z | `c-20261130221641-a46f` | no | - |
| `kernel.k1-k2` | auto, core, takeover | PASS | 2026-11-30T22:17:13Z | `c-20261130221641-a46f` | no | - |
| `kernel.deadman-close` | auto, core, takeover | PASS | 2026-11-30T22:17:26Z | `c-20261130221641-a46f` | no | - |
| `kernel.backtrack-bounds` | auto, core, takeover | PASS | 2026-11-30T22:17:47Z | `c-20261130221641-a46f` | no | - |
| `kernel.fire-line` | operator, core, takeover | PASS | 2026-11-30T22:38:31Z | `c-20261130221641-a46f` | no | - |
| `kernel.resume-lead` | operator, takeover | PASS | 2026-11-30T22:38:48Z | `c-20261130221641-a46f` | no | - |
| `kernel.pic-soc-load` | auto | PASS | 2026-11-30T22:17:52Z | `c-20261130221641-a46f` | no | - |
| `forgectrl.auth` | auto | PASS | 2026-11-30T22:17:58Z | `c-20261130221641-a46f` | no | - |
| `setup.check-switches` | operator | PASS | 2026-11-30T22:18:06Z | `c-20261130221641-a46f` | no | - |
| `setup.check-airflow` | auto | PASS | 2026-11-30T22:18:47Z | `c-20261130221641-a46f` | no | - |
| `setup.check-motion` | auto | PASS | 2026-11-30T22:19:26Z | `c-20261130221641-a46f` | no | - |
| `setup.check-lens` | auto | PASS | 2026-11-30T22:20:01Z | `c-20261130221641-a46f` | no | - |
| `setup.cloud-header-capture` | operator | PASS | 2026-11-30T22:40:27Z | `c-20261130221641-a46f` | no | - |
| `setup.focus` | live | PASS | 2026-11-30T22:44:42Z | `c-20261130221641-a46f` | no | - |
| `motion.pacing` | auto | PASS | 2026-11-30T22:19:03Z | `c-20261130221641-a46f` | no | - |
| `motion.jog-roundtrip` | auto | PASS | 2026-11-30T22:20:20Z | `c-20261130221641-a46f` | no | - |
| `motion.microstep-modes` | auto | PASS | 2026-11-30T22:20:46Z | `c-20261130221641-a46f` | no | - |
| `motion.liveness-probe` | auto | PASS | 2026-11-30T22:20:58Z | `c-20261130221641-a46f` | no | - |
| `motion.deadman` | auto | PASS | 2026-11-30T22:21:43Z | `c-20261130221641-a46f` | no | - |
| `motion.step-timing-under-load` | auto | PASS | 2026-11-30T22:22:13Z | `c-20261130221641-a46f` | no | - |
| `motion.release` | auto | PASS | 2026-11-30T22:22:45Z | `c-20261130221641-a46f` | no | - |
| `cooling.aa-offset-calibrate` | auto | PASS | 2026-11-30T22:24:19Z | `c-20261130221641-a46f` | no | - |
| `cooling.fail-tier-stop` | live | PASS | 2026-11-30T22:45:53Z | `c-20261130221641-a46f` | no | - |
| `laser.emission-witness` | live, core | PASS | 2026-11-30T22:43:13Z | `c-20261130221641-a46f` | no | - |
| `laser.armed-kill` | live | PASS | 2026-11-30T22:46:37Z | `c-20261130221641-a46f` | no | - |
| `laser.pause-resume-lid-cancel` | live | PASS | 2026-11-30T22:47:45Z | `c-20261130221641-a46f` | no | - |
| `camera.snapshot` | auto | PASS | 2026-11-30T22:24:36Z | `c-20261130221641-a46f` | no | - |
| `camera.sensor-profile` | auto | PASS | 2026-11-30T22:24:49Z | `c-20261130221641-a46f` | no | - |
| `camera.h264-stream` | auto | PASS | 2026-11-30T22:25:03Z | `c-20261130221641-a46f` | no | - |
| `camera.frame-health` | auto | PASS | 2026-11-30T22:25:22Z | `c-20261130221641-a46f` | no | - |
| `camera.lid-privacy` | operator | PASS | 2026-11-30T22:25:38Z | `c-20261130221641-a46f` | no | - |
| `update.slots-and-signature` | auto | PASS | 2026-11-30T22:25:42Z | `c-20261130221641-a46f` | no | - |
| `cloud.mode-switch` | operator | PASS | 2026-11-30T22:27:29Z | `c-20261130221641-a46f` | no | - |
| `cloud.service-protocol` | operator | PASS | 2026-11-30T22:48:57Z | `c-20261130221641-a46f` | no | - |
| `cloud.lid-interlock-abort` | live | PASS | 2026-11-30T22:51:24Z | `c-20261130221641-a46f` | no | - |
| `cloud.pause-resume` | live | PASS | 2026-11-30T22:54:14Z | `c-20261130221641-a46f` | no | - |
| `cloud.oversize-stream` | live | PASS | 2026-11-30T22:57:57Z | `c-20261130221641-a46f` | no | - |
| `cloud.button-latch` | live | PASS | 2026-11-30T22:59:25Z | `c-20261130221641-a46f` | no | - |
| `exthost.platform` | auto | PASS | 2026-11-30T22:27:49Z | `c-20261130221641-a46f` | no | - |
| `exthost.armed-freeze` | live, takeover | PASS | 2026-11-30T23:00:49Z | `c-20261130221641-a46f` | no | - |
| `forgectrl.tls-records` | auto | PASS | 2026-11-30T22:27:55Z | `c-20261130221641-a46f` | no | - |

Artifact sha256: `e835ea22db555c1a69c3416f70408e5868fbeda9ae59a0f2453ca1224786223a`
Signed by the bench key `SHA256:vscmskmKcLiA6LTIDfqkn+QOAAPFggDR7of90hAY+mQ`
