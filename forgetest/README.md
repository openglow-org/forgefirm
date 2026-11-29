# forgetest - the ForgeFIRM release acceptance tool

The daemon behind port 8090 on the dev image (every address of the machine): runs the
acceptance catalog against the machine, keeps the append-only result log,
decides which results still apply to the image that is running, exports
the release artifact `scripts/release.sh` gates on, and serves the bench
diagnostics page.

## Run the host tests

    cd forgetest
    python3 -m unittest discover -s tests -v

## Documentation

- The contract (catalog, campaigns, fingerprints, inheritance, the gate):
  [Acceptance](https://docs.forgefirm.org/developers/acceptance/).
- Adding a test, running the daemon on a workstation, its environment, the
  coverage lint and the layout:
  [Test](https://docs.forgefirm.org/developers/testing/), "Work on the
  acceptance tool".
