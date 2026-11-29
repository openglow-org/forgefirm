# forgefixture: the bench actuator

The firmware of the bench actuator: an ESP32-S3 on the bench network that
opens the lid loop, pulls the interlock loop and presses the button on the
acceptance tool's request, so an operator test can run with nobody in the
room.

## Build, flash and test

    ./fixture.sh env              # fixture.env from the example, with a fresh key; fill in the wifi
    ./fixture.sh build            # idf.py if installed, else the espressif/idf container (docker or podman)
    ./fixture.sh flash COM5       # or /dev/ttyUSB0
    ./fixture.sh test             # the host tests

## Documentation

The hardware, the wiring, the API and its authentication, the tool's side
and what keeps it safe:
[The bench](https://docs.forgefirm.org/developers/bench/), "The bench
actuator: forgefixture".
