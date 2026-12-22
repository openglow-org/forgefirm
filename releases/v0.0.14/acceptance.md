# ForgeFIRM acceptance - 20261222005543 (dev)

- Image: `20261222005543 (dev)` (forgefirm-image-dev)
- Manifest identity: `d865007e08b37c7f16ac236a439b3b41eaa4d363d5e40533da30114d50cf6b1d`
- Catalog: `38e8c9297faa142b310aab807cbd39cc349868b1cd3bd68c31d389f7e1704396`
- Campaign: `c-20261222010831-0698` opened 2026-12-22T01:08:32Z
- Last invalidate-all: log record 1483 (2026-09-26T00:00:44Z): Because
- Exported: 2026-12-22T01:49:09Z
- **Release authorized: YES**
- Tests: 43 total, 43 satisfied (5 inherited), 0 required

| Test | Kind | Result | Run at | Campaign | Inherited | Other results |
|---|---|---|---|---|---|---|
| `image.health` | auto, core | PASS | 2026-12-22T01:08:35Z | `c-20261222010831-0698` | no | - |
| `kernel.latch-locked-idle` | auto, core | PASS | 2026-12-22T01:08:36Z | `c-20261222010831-0698` | no | - |
| `kernel.k1-k2` | auto, core, takeover | PASS | 2026-12-22T01:09:02Z | `c-20261222010831-0698` | no | - |
| `kernel.deadman-close` | auto, core, takeover | PASS | 2026-12-22T01:09:15Z | `c-20261222010831-0698` | no | - |
| `kernel.backtrack-bounds` | auto, core, takeover | PASS | 2026-12-22T01:09:37Z | `c-20261222010831-0698` | no | - |
| `kernel.fire-line` | operator, core, takeover | PASS | 2026-12-22T01:22:15Z | `c-20261222010831-0698` | no | - |
| `kernel.resume-lead` | operator, takeover | PASS | 2026-12-12T16:22:05Z | `c-20261212160545-0175` | yes | - |
| `kernel.pic-soc-load` | auto | PASS | 2026-12-12T16:06:52Z | `c-20261212160545-0175` | yes | - |
| `forgectrl.auth` | auto | PASS | 2026-12-22T01:09:43Z | `c-20261222010831-0698` | no | - |
| `setup.check-switches` | operator | PASS | 2026-12-22T01:09:51Z | `c-20261222010831-0698` | no | - |
| `setup.check-airflow` | auto | PASS | 2026-12-22T01:10:33Z | `c-20261222010831-0698` | no | - |
| `setup.check-motion` | auto | PASS | 2026-12-22T01:11:13Z | `c-20261222010831-0698` | no | - |
| `setup.check-lens` | auto | PASS | 2026-12-22T01:11:47Z | `c-20261222010831-0698` | no | - |
| `setup.cloud-header-capture` | operator | PASS | 2026-12-22T01:23:35Z | `c-20261222010831-0698` | no | - |
| `setup.focus` | live | PASS | 2026-12-22T01:25:52Z | `c-20261222010831-0698` | no | - |
| `motion.pacing` | auto | PASS | 2026-12-22T01:10:49Z | `c-20261222010831-0698` | no | - |
| `motion.sound-gate` | auto | PASS | 2026-12-22T01:11:56Z | `c-20261222010831-0698` | no | - |
| `motion.jog-roundtrip` | auto | PASS | 2026-12-22T01:12:15Z | `c-20261222010831-0698` | no | - |
| `motion.microstep-modes` | auto | PASS | 2026-12-22T01:12:40Z | `c-20261222010831-0698` | no | - |
| `motion.liveness-probe` | auto | PASS | 2026-12-12T16:10:08Z | `c-20261212160545-0175` | yes | - |
| `motion.deadman` | auto | PASS | 2026-12-22T01:13:26Z | `c-20261222010831-0698` | no | - |
| `motion.step-timing-under-load` | auto | PASS | 2026-12-22T01:13:55Z | `c-20261222010831-0698` | no | - |
| `motion.release` | auto | PASS | 2026-12-22T01:14:29Z | `c-20261222010831-0698` | no | - |
| `cooling.aa-offset-calibrate` | auto | PASS | 2026-12-22T01:16:03Z | `c-20261222010831-0698` | no | - |
| `cooling.fail-tier-stop` | live | PASS | 2026-12-22T01:26:17Z | `c-20261222010831-0698` | no | - |
| `laser.emission-witness` | live, core | PASS | 2026-12-22T01:24:23Z | `c-20261222010831-0698` | no | - |
| `laser.armed-kill` | live | PASS | 2026-12-22T01:27:05Z | `c-20261222010831-0698` | no | - |
| `laser.pause-resume-lid-cancel` | live | PASS | 2026-12-22T01:27:41Z | `c-20261222010831-0698` | no | - |
| `camera.snapshot` | auto | PASS | 2026-12-22T01:16:27Z | `c-20261222010831-0698` | no | - |
| `camera.sensor-profile` | auto | PASS | 2026-12-22T01:16:41Z | `c-20261222010831-0698` | no | - |
| `camera.h264-stream` | auto | PASS | 2026-12-22T01:16:54Z | `c-20261222010831-0698` | no | - |
| `camera.frame-health` | auto | PASS | 2026-12-22T01:17:13Z | `c-20261222010831-0698` | no | - |
| `camera.lid-privacy` | operator | PASS | 2026-12-22T01:17:29Z | `c-20261222010831-0698` | no | - |
| `update.slots-and-signature` | auto | PASS | 2026-12-12T16:15:00Z | `c-20261212160545-0175` | yes | - |
| `cloud.mode-switch` | operator | PASS | 2026-12-22T01:19:57Z | `c-20261222010831-0698` | no | - |
| `cloud.service-protocol` | operator | PASS | 2026-12-22T01:29:36Z | `c-20261222010831-0698` | no | - |
| `cloud.lid-interlock-abort` | live | PASS | 2026-12-22T01:32:02Z | `c-20261222010831-0698` | no | - |
| `cloud.pause-resume` | live | PASS | 2026-12-22T01:34:57Z | `c-20261222010831-0698` | no | - |
| `cloud.oversize-stream` | live | PASS | 2026-12-22T01:38:40Z | `c-20261222010831-0698` | no | - |
| `cloud.button-latch` | live | PASS | 2026-12-22T01:40:07Z | `c-20261222010831-0698` | no | - |
| `exthost.platform` | auto | PASS | 2026-12-12T16:17:41Z | `c-20261212160545-0175` | yes | - |
| `exthost.armed-freeze` | live, takeover | PASS | 2026-12-22T01:41:31Z | `c-20261222010831-0698` | no | - |
| `forgectrl.tls-records` | auto | PASS | 2026-12-22T01:20:01Z | `c-20261222010831-0698` | no | - |

Artifact sha256: `31ffd17df34eeeae6a4753dbac2571967396b39bb9c3a380bbcf1bd6c3ec8810`
Signed by the bench key `SHA256:vscmskmKcLiA6LTIDfqkn+QOAAPFggDR7of90hAY+mQ`
