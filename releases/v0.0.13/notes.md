ForgeFIRM v0.0.13 is a beta release.

This release gives the machine button one set of lights for both modes, turns on the machine's speaker, and makes a manual home something you finish at the machine: close the lid or press the button.

The button's lights, the same in GRBL mode and in cloud mode:

- Solid white: the head is moving, and the laser is not armed.
- Breathing green: press the button to arm the laser and start the job, or to carry on with a job paused for more than a minute. The press prompt was breathing white.
- Solid green: the laser is armed. Your press was taken, and the job is running or about to.
- Blinking green: the laser is armed and the job is paused. Press to carry on.
- Solid amber: the job waits on the machine, usually its cooling. It goes on by itself, and pressing does nothing.
- Blinking amber: something away from the button needs you. Close the lid, reconnect your Grbl sender, or look at the control panel, which says what. Pressing does nothing.
- Solid sky blue: a job has ended and the fans are clearing the smoke, for about 15 seconds.
- Blinking magenta: the X and Y motors are released, and the head moves freely by hand.
- Red, flashing slowly: a fault. Red, flashing fast: a dangerous fault, such as a fire or a head crash. Solid red: GRBL mode's alarm.

While a job waits, a banner over every tab of the control panel says what it waits for.

The machine now makes sounds:

- A siren, every 5 seconds: a dangerous fault. It keeps sounding after the fault is over, until you press Acknowledge on the control panel.
- A two-tone alarm, every 15 seconds: a fault that needs a look, such as a flame, a bump of the head, or a coolant sensor.
- A low buzz: a motion fault, or GRBL mode's alarm.
- Two short beeps, up to three times, a minute apart: a held job needs you, or a job that waited on the machine is ready for your press.
- Two falling tones: a job has stopped to wait on the machine.

Press the button to silence the siren or the alarm for the rest of that fault. The red flash stays, and the siren sounds again if another dangerous fault comes up. The new Speaker volume on the control panel's Settings tab sets how loud (0 to 100, 60 to start). At 0 the machine is silent, except the siren, which always plays at full volume.

Manual homing:

- With manual homing, `$H` or the Home button on the Machine tab now releases the X and Y motors, and the button blinks magenta. Push the head to the gantry stops, then close the lid or press the button: the motors energize and that spot becomes home. Energize motors on the panel, `$ME`, and a second `$H` do the same.
- After Release motors on the panel, or `$MD`, closing the lid or pressing the button energizes the motors again. That sets no home.
- The new setting Home releases the motors, on the Machine tab, is Yes to start with. Set it to No and `$H` sets the home at once, where the head stands, as it did.

Pauses and the button:

- One press carries on with a job that was paused long enough for the laser to lock (Disarm after idle, 60 seconds by default), in both modes. In cloud mode this took two presses.
- A press while the head is still slowing down into a pause does nothing. The button asks for the press once the head has stopped.
- A press under the blinking amber leaves the job held, and your sender's console says what the job waits for.
- A cloud print asks for your press as soon as the print is ready, without waiting for the fans to come up to speed first. The laser still waits for the fans before it fires. A print that starts with the machine warming up shows solid amber until the warm-up ends, then asks for the press once.

GRBL mode:

- The machine now keeps six settings at its own values: the laser's on and off delays (`$394`, `$539`) at 0, the override reset at the end of a job (`$60`, bit 0) on, the laser output (`$9`, bit 0) on, and the X and Y travel (`$130`, `$131`) at 495 and 279. A write of another value is answered `ok` with a warning that names the setting, and changes nothing.
- `G80.1` to `G80.9` answer error 23.

Cameras:

- The 8 MP lid camera now runs on a test machine fitted with an 8 MP camera in the lid camera's place: the full picture, with measured exposure and color. It has not run on a factory 8 MP machine, so its mounting and its lens are unconfirmed. If you have one and the lid picture is reversed, two new Lid camera settings on the Settings tab, Left and right and Top and bottom, turn it. Please report what you see.

Also new and fixed:

- At each start the machine brings the copy of its boot switch tool that the factory firmware's console uses up to date, so coming back to ForgeFIRM from the factory firmware uses the tool of the release you run.
- `GET /status` carries `indication`: what the button's light says and why.

On the docs site with this release: a G-code reference that lists every code, `$` command and setting the controller takes; a calculator that turns a speed from the Glowforge app into mm/min, mm/s, in/min and in/s; joining WiFi from the factory console with no Glowforge account, on the install page; and a recovery page that goes by what the machine shows.

After you update:

- If you home by hand, `$H` now releases the motors and waits for the lid or the button. If your routine is Release motors, push the head, then `$H`, it works as it did. To have `$H` set the home at once every time, set Home releases the motors to No.
- The machine is no longer silent. The Speaker volume turns it down or off.

For developers (development image only):

- A new acceptance test, `motion.sound-gate`, checks that a sound plays at its rate and that a move's start silences it. The bench tools for the button and the speaker share both with the machine's own software.

The release key, which the installer prints when it starts: `7c7c3f37 91ffe6db 81c63441 4b6fabed 1465fb29 25b6b163 b21d38cb fb859175`

Expect bugs. When you find one, open an issue in this repository or report it on the community forum at https://community.openglow.org so it can be fixed.

Every release below 0.1.0 is a beta release. Installation, usage, and safety are documented at https://docs.forgefirm.org/.
