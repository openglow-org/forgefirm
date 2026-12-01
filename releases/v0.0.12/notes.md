ForgeFIRM v0.0.12 is a beta release.

This release carries the fixes from a full review of every part of ForgeFIRM. Most of them change nothing you will see at the machine. The ones you may notice are below. It also fixes the setup on newer Glowforge Basics: their control board and print head report newer IDs, and the setup's Sensors check stopped on them ([issue #6](https://github.com/openglow-org/forgefirm/issues/6)).

The machine button now takes one press everywhere. The control panel actions that asked you to hold the button (Reset all settings, adding a key on the Keys you trust card, installing unsigned firmware or an unverified extension, and View fuse identity) now ask you to press it once when the dialog says so. Installing the same or an older release, and Go back to the factory firmware, now ask for that press too. A press made for one of these dialogs never starts a job.

GRBL mode:

- One Grbl sender at a time. A second connection takes over only from a sender that is idle. While a job is running, paused or waiting for the button, the second connection is refused and its console says why. If your sender's connection drops, the machine notices within about 11 seconds and holds the job where it stopped, a job that only moves included.
- A test fire or a frame at zero power no longer counts as the next job's button press: the next job asks for its own. Your sender's Stop, and opening the lid between jobs, also make the next job ask for a new press.
- A fan failure or coolant at the critical line now stops the motion and locks the laser at once. The job ends with alarm 3, or with alarm 17: home again after alarm 17.
- Homing stays off whatever your sender writes to `$22`, and `$HX`, `$HY` and `$HZ` are refused. A sender that hides its Home button while `$22` is 0 keeps it hidden: send `$H` from its console.
- A tool change (`M6`) no longer pauses a job. `M1` pauses only while optional stop is on (`$O`, off at every start); `M0` still pauses. `G73` and `G83` no longer pause for a quarter second at the bottom of each peck.
- You can't raise the rates (`$110` to `$112`) above their defaults, or lower the accelerations (`$120` to `$122`) below half of theirs. The controller answers `error:52` and says the limit.
- After a home, a jog past the edge of the bed stops at the edge instead of being refused. After a refused `$` command, the next lines no longer get the same error. While the head returns after a lid-open cancel, your sender's lines get error 9: wait for the head to stop.
- Smaller changes your sender may show: a job line can't change a setting (`G65 P1` with an `S` word answers error 20), a bare `$RST` answers error 3, `G49.1` and any other `G49` with a decimal other than `.0` answer error 23, and `^F` no longer shuts the controller down. Some setting group numbers that `$EG` and `$ES` report are one higher (Stepper, MPG/Pendant, Axis, and the X, Y and Z axis groups); setting numbers and values are unchanged.
- Your sender now shows the cooling warnings, such as a warm-up that stalled or the crash watch being off, once each.

Cloud mode:

- A print left paused for longer than Disarm after idle (the GRBL tab, 60 seconds by default) locks its laser, and the button goes dark. Press once to wake it. When the button breathes white again, press to resume.
- A fan failure or coolant at the critical line now ends a running print, as a fire or a crash does.
- After a pause, the stretch that is cut again when the beam comes back on now runs at the print's own power throughout. A pause in the first moments of a print, or right after a power change that followed a long stretch at one power, cancels the print instead.
- A pause pressed while the head moves fast no longer ends the print with a head crash.
- A button press or a lid opening during a print is never missed. A pause press could go unseen and the print ran on, and a lid opening stopped the print without the Glowforge app being told.

Extensions:

- The extension catalog is signed with a new key. Machines on v0.0.11 or older can no longer fetch a new catalog; after this update they can.
- Packages are no longer told when you press the machine button. A package that needs a press asks the machine for one, which takes your permission, and no laser job starts while it asks.
- Visual alignment 0.2.3: after a calibration burn, the page keeps telling the tool that the mark was burned until the tool takes it, and tries again when the machine is busy.
- Package authors: update `tools/ffx`. An older `ffx` can't install a package on this firmware.

Also new and fixed:

- If the laser fires while no job is ready to fire, the machine stops the motion, locks the laser and restarts the motion controller. The laser stays blocked until you press Acknowledge on the control panel or restart the machine. Home again before the next job.
- A coolant sensor that is unplugged, open or shorted, or that keeps dropping out, now holds the job (SENSOR) instead of passing as a temperature, and a print in cloud mode won't start on it. A shorted sensor while a job cuts ends the job.
- A fan that comes up to speed and then drops under its floor in the job's first seconds (15 seconds by default) holds the job until it is back up to speed (FANS). Later in the job, a fan under its floor still ends it (AIRFLOW).
- After a head crash or a fire, the button keeps flashing red through the controller's restart until you press Acknowledge.
- If the machine's control software restarts during a job, the job ends with the laser locked; it no longer runs on.
- When the motion check finds the motors not moving, it now turns their power off for 20 seconds before it tries again, then 25 and 30 seconds, before it reports a motion fault. A shorter wait did not always bring the motors back.
- The machine starts no update and does not restart while a job waits, runs or is paused, or while a Grbl sender is connected.
- Each release now has its own installer, which installs that release only, checks your control board before it writes anything, and prints the release key when it starts. The install command on the docs site has changed.
- A password reset now asks for one press of the machine button before the new account is made. It signs every browser out, revokes your API tokens and changes the camera key, and offers to remove the last owner's signing keys, ticked, whether or not an extension package is installed.
- A login now belongs to the network address you logged in from: a computer that changes its address logs in again. When the machine stops answering, a banner on the control panel says since when, and the cards gray out.
- Over IPv6, the machine now answers only devices on your own network. Your control panel account can change anything in the machine's software, root access included, without another password. Keep its password to people you would trust with the machine, and run the first setup and any password reset on a network you trust.

After you update:

- The Safety and Privacy advisories have changed. The control panel asks you to read and accept them again, with one press of the machine button, and jobs wait until you do.
- An extension package that listens on a network port must be installed again, with your permission to listen.
- If you typed a serial number in the Cloud step of setup, run the Cloud step again to take it out of your setup record.

For developers (development image only):

- No acceptance test asks for a manual home: a campaign starts from home. A switch from GRBL mode waits out the cloud client's hunt, up to about three minutes, and `cloud.pause-resume` watches from its start, so print as soon as the app is ready.
- A FAIL holds its test until a newer PASS, and a rerun that passes is that PASS. The release record now lists every FAIL, ERROR and aborted run beside the PASS that counts.

The release key, which the installer prints when it starts: `7c7c3f37 91ffe6db 81c63441 4b6fabed 1465fb29 25b6b163 b21d38cb fb859175`

Expect bugs. When you find one, open an issue in this repository or report it on the community forum at https://community.openglow.org so it can be fixed.

Every release below 0.1.0 is a beta release. Installation, usage, and safety are documented at https://docs.forgefirm.org/.
