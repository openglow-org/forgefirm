ForgeFIRM v0.0.14 is a beta release.

This release gives extensions what they need to focus the lens for a job, and fixes a setup step that failed on some machines after a good burn.

Setup:

- The Focus and Laser floor steps no longer fail with "no laser output" on a machine whose tube current reads 0 although its laser cuts. The steps now go by the machine's own laser signal, and the step's log says when the tube current did not rise.
- When the Focus step asks which line is best, you can answer None if the card has no marks. The step then ends and sets nothing.

GRBL mode:

- A job that starts at the edge of the bed no longer stops with alarm 2 because your Grbl sender's rounding put a move a few thousandths of a millimeter past the edge. The move stops at the edge and the job runs on. A move that is really past the edge still raises the alarm.

Extensions ([issue #8](https://github.com/openglow-org/forgefirm/issues/8)):

- An extension that can use the head camera can now light the small red measuring laser in the head while it takes a picture. The lid must be closed, and the machine must be in GRBL mode.
- An extension that answers an M-code in your job (`M160` to `M179`) can now move the lens before the job goes on, if you also let it move the head. It can measure your material and set the focus. The laser is off while the lens moves. Put the M-code before the job's first laser line.
- Watching a camera on the control panel no longer stops an extension from taking a picture. Your view may pause for a few seconds.
- A line with one of these M-codes can't also move the head: a line such as `M160 X5` answers error 31. Put the move on its own line.

This release does not add autofocus by itself. That takes an extension that measures the material.

After you update:

- The two new abilities apply to extensions you have already installed, and the machine does not ask you again. An extension you let use the head camera can light the measuring laser, and an extension you let move the head can move the lens from its M-code. The Extensions advisory now says so. If you don't want that for an extension, remove it.

For extension authors:

- `POST /v0/camera` takes `"measure": true` with the head camera, and the Python SDK's `camera()` takes `measure`.
- The answer to an M-code can carry `z`, the height in millimeters the lens goes to. It needs `motion.jog`.
- `GET /status` carries `travel`: how far the head and the lens can go.

The release key, which the installer prints when it starts: `7c7c3f37 91ffe6db 81c63441 4b6fabed 1465fb29 25b6b163 b21d38cb fb859175`

Expect bugs. When you find one, open an issue in this repository or report it on the community forum at https://community.openglow.org so it can be fixed.

Every release below 0.1.0 is a beta release. Installation, usage, and safety are documented at https://docs.forgefirm.org/.
