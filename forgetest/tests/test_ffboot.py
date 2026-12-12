# Copyright 2026 514 LLC d/b/a OpenGlow
# Written by Scott Wiederhold
# https://community.openglow.org
# SPDX-License-Identifier:    MIT

"""ffboot - the boot selection, on a host.

ffboot's functions (the script without its last two lines, which run
main), run against a saved
environment kept in a file (stand-ins for fw_printenv and fw_setenv) and
slots that are directories (the probe's mount a link to one): the switch
writes the four variables in one transaction and reads them back, or
writes nothing, with ForgeFIRM's fw_setenv and with the factory's, whose
-s takes no -c; the content probe gates a switch and -f overrides it; a
slot an update left marked incomplete is never selected, -f or not, and
-e passes it by; the update lock refuses a switch; the inventory prints
one line per version, whatever the version file holds.

ffboot-sync, the boot step that keeps /data/ffboot the same as the
running slot's ffboot, run the same way against files: a boot from an
eMMC slot replaces a copy that differs, a card boot leaves it, and a
replacement that fails leaves the old copy whole."""
import fcntl
import os
import shutil
import stat
import subprocess
import tempfile
import unittest

import helpers  # noqa: F401  (sys.path)

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FFBOOT = os.path.join(REPO, "meta-forgefirm", "recipes-forgefirm", "ffboot", "files", "ffboot")
FFBOOT_SYNC = os.path.join(os.path.dirname(FFBOOT), "ffboot-sync")
TAIL = 'main "$@"\nexit $?\n'


def functions(path=FFBOOT):
    """A script up to its last two lines, which run main: its functions and
    its constants, which the test then sets again."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    assert text.endswith(TAIL), "%s does not end by running main" % os.path.basename(path)
    return text[:-len(TAIL)]

# The saved environment as name=value lines ($ENV_FILE). fw_setenv is
# ForgeFIRM's libubootenv: -s takes a "name=value" script with the -c it is
# given. With $SETENV_FACTORY standing it is the factory's u-boot-tools: -s
# takes the classic "name value" form and opens the default configuration
# ($FW_DEFAULT_CONFIG) whatever -c names, so it writes only while that file
# names the eMMC (mmcblk2). A single-variable write takes; with
# $SETENV_DEAD standing nothing takes. Every fw_setenv call is recorded.
FAKE_PRINTENV = r"""#!/bin/sh
while [ $# -gt 0 ]; do case $1 in -n) N=$2; shift ;; esac; shift; done
grep -q "^$N=" "$ENV_FILE" || exit 1
sed -n "s/^$N=//p" "$ENV_FILE"
"""
FAKE_SETENV = r"""#!/bin/sh
echo "$*" >> "$SETENV_CALLS"
s=
while [ $# -gt 0 ]; do case $1 in -c) shift 2 ;; -s) s=$2; shift 2 ;; *) break ;; esac; done
put () { grep -v "^$1=" "$ENV_FILE" > "$ENV_FILE.new"; echo "$1=$2" >> "$ENV_FILE.new"; mv "$ENV_FILE.new" "$ENV_FILE"; }
[ ! -e "$SETENV_DEAD" ] || exit 1
if [ -n "$s" ] && [ -e "$SETENV_FACTORY" ]; then
  grep -q mmcblk2 "$FW_DEFAULT_CONFIG" 2>/dev/null || exit 1
  grep -q '=' "$s" && exit 1
  while read -r k v; do put "$k" "$v"; done < "$s"
  exit 0
fi
if [ -n "$s" ]; then
  grep -q '=' "$s" || exit 1
  while IFS== read -r k v; do put "$k" "$v"; done < "$s"
  exit 0
fi
put "$1" "$2"
"""
# mount -o bind over a file: the bound file's content stands at the target
# until the umount puts the target's own back. The umount also ends the
# probe's mount of a slot that stands as a link.
FAKE_MOUNT = "#!/bin/sh\n[ \"$1 $2\" = \"-o bind\" ] || exit 1\ncp \"$4\" \"$4.unbound\" && cp \"$3\" \"$4\"\n"
FAKE_UMOUNT = ("#!/bin/sh\nif [ -f \"$1.unbound\" ]; then mv \"$1.unbound\" \"$1\"; exit 0; fi\n"
               "[ -L \"$1\" ] && rm -f \"$1\"\nexit 0\n")
FAKE_REBOOT = "#!/bin/sh\necho reboot >> \"$REBOOTS\"\n"

# Each slot is the directory $SLOTS/<device name>; the probe's mount puts
# a link to it where the mount point was.
STANDINS = r"""
part_exists () { [ -d "$SLOTS/${1##*/}" ]; }
part_mount () { rmdir "$2" && ln -s "$SLOTS/${1##*/}" "$2"; }
"""


@unittest.skipUnless(shutil.which("sh") and os.name == "posix", "needs a POSIX sh")
class FfbootTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ffboot-test.")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.bin = os.path.join(self.tmp, "bin")
        os.mkdir(self.bin)
        for name, body in (("fw_printenv", FAKE_PRINTENV), ("fw_setenv", FAKE_SETENV),
                           ("mount", FAKE_MOUNT), ("umount", FAKE_UMOUNT), ("reboot", FAKE_REBOOT)):
            path = os.path.join(self.bin, name)
            with open(path, "w", newline="\n") as f:
                f.write(body)
            os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        self.slots = os.path.join(self.tmp, "slots")
        self.data = os.path.join(self.tmp, "data")
        os.makedirs(self.data)
        self.envfile = os.path.join(self.tmp, "uboot.env")
        self.calls = os.path.join(self.tmp, "setenv.calls")
        self.reboots = os.path.join(self.tmp, "reboots")
        # the factory's configurations: the default names a device its kernel
        # does not have, the per-device one the eMMC
        self.conf = os.path.join(self.tmp, "fw_env_mmcblk2.config")
        self.default_conf = os.path.join(self.tmp, "fw_env.config")
        with open(self.conf, "w", newline="\n") as f:
            f.write("/dev/mmcblk2 0x80000 0x2000\n/dev/mmcblk2 0x82000 0x2000\n")
        with open(self.default_conf, "w", newline="\n") as f:
            f.write("/dev/mmcblk1 0x80000 0x2000\n/dev/mmcblk1 0x82000 0x2000\n")
        self.booted = "/dev/mmcblk2p1"
        self.set_env(mmcdev="1", mmchwpart="0", mmcpart="1", mmcroot="/dev/mmcblk2p1")
        # slot a: ForgeFIRM, booted; slot b: the factory image
        self.slot("mmcblk2p1", {"etc/forgefirm-version": "v0.0.11\n", "boot/zImage": "k"})
        self.slot("mmcblk2p2", {"etc/version": "20200101000000\n", "etc/build": "FIRMWARE_VERSION = 2.6.0\n",
                                "boot/zImage": "k"})

    def slot(self, dev, files):
        for p, text in files.items():
            path = os.path.join(self.slots, dev, p)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", newline="\n") as f:
                f.write(text)

    def set_env(self, **values):
        with open(self.envfile, "w", newline="\n") as f:
            f.write("".join("%s=%s\n" % kv for kv in values.items()))

    def env(self):
        with open(self.envfile) as f:
            return dict(ln.rstrip("\n").split("=", 1) for ln in f if "=" in ln)

    def mark(self, name):
        open(os.path.join(self.data, "slot-%s.incomplete" % name), "w").close()

    def ffboot(self, *args):
        open(self.calls, "w").close()
        script = ('%s\n%s\nFWCONFIG="%s"\nFWCONFIG_DEFAULT="%s"\nDATA_DIR="%s"\nBOOTED_ROOT=%s\n'
                  'main "$@"\necho "rc=$?"\n') % (functions(), STANDINS, self.conf, self.default_conf,
                                                 self.data, self.booted)
        env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"],
                   SLOTS=self.slots, ENV_FILE=self.envfile, SETENV_CALLS=self.calls,
                   SETENV_DEAD=os.path.join(self.tmp, "setenv.dead"),
                   SETENV_FACTORY=os.path.join(self.tmp, "setenv.factory"),
                   FW_DEFAULT_CONFIG=self.default_conf, REBOOTS=self.reboots)
        r = subprocess.run(["sh", "-c", script, "ffboot"] + list(args), env=env, capture_output=True,
                           text=True, timeout=60)
        rc = r.stdout.strip().rsplit("rc=", 1)[-1] if "rc=" in r.stdout else None
        return rc, r.stdout + r.stderr

    def test_a_switch_writes_the_four_in_one_transaction_and_reads_them_back(self):
        rc, out = self.ffboot("-e2", "-n")
        self.assertEqual(rc, "0", out)
        self.assertEqual(self.env(), {"mmcdev": "1", "mmchwpart": "0", "mmcpart": "2", "mmcroot": "/dev/mmcblk2p2"})
        with open(self.calls) as f:
            self.assertEqual(len(f.read().splitlines()), 1)
        self.assertFalse(os.path.exists(self.reboots))

    def test_on_the_factory_firmware_the_switch_writes_through_the_default_configuration(self):
        open(os.path.join(self.tmp, "setenv.factory"), "w").close()
        rc, out = self.ffboot("-e2", "-n")
        self.assertEqual(rc, "0", out)
        self.assertEqual(self.env(), {"mmcdev": "1", "mmchwpart": "0", "mmcpart": "2", "mmcroot": "/dev/mmcblk2p2"})
        with open(self.calls) as f:
            self.assertTrue(all("-s" in ln.split() for ln in f), "a variable was written on its own")
        with open(self.default_conf) as f:
            self.assertIn("mmcblk1", f.read(), "the default configuration was left bound")

    def test_a_write_that_does_not_read_back_writes_nothing_one_variable_at_a_time(self):
        open(os.path.join(self.tmp, "setenv.factory"), "w").close()
        open(os.path.join(self.tmp, "setenv.dead"), "w").close()
        rc, out = self.ffboot("-e2", "-n")
        self.assertEqual(rc, "1", out)
        self.assertIn("mmcpart=1", out)                   # the read-back, in the refusal
        self.assertEqual(self.env()["mmcpart"], "1")
        with open(self.calls) as f:
            self.assertTrue(all("-s" in ln.split() for ln in f), "a variable was written on its own")
        with open(self.default_conf) as f:
            self.assertIn("mmcblk1", f.read(), "the default configuration was left bound")

    def test_the_probe_gates_a_switch_and_force_overrides_it(self):
        os.remove(os.path.join(self.slots, "mmcblk2p2", "boot", "zImage"))
        rc, out = self.ffboot("-e2", "-n")
        self.assertEqual(rc, "1", out)
        self.assertIn("does not look bootable", out)
        self.assertEqual(self.env()["mmcpart"], "1")
        rc, out = self.ffboot("-e2", "-n", "-f")
        self.assertEqual(rc, "0", out)
        self.assertEqual(self.env()["mmcpart"], "2")

    def test_a_slot_marked_incomplete_is_never_selected(self):
        self.mark("b")
        for args in (("-e2", "-n"), ("-e2", "-n", "-f"), ("-e", "-n")):
            rc, out = self.ffboot(*args)
            self.assertEqual(rc, "1", (args, out))
            self.assertEqual(self.env()["mmcpart"], "1", args)

    def test_e_picks_the_newest_factory_image(self):
        # booted from the card: both eMMC slots hold a factory image
        self.booted = "/dev/mmcblk1p1"
        self.slot("mmcblk2p1", {"etc/version": "20210101000000\n", "boot/zImage": "k"})
        os.remove(os.path.join(self.slots, "mmcblk2p1", "etc", "forgefirm-version"))
        rc, out = self.ffboot("-e", "-n")
        self.assertEqual((rc, self.env()["mmcpart"]), ("0", "1"), out)
        self.mark("a")
        rc, out = self.ffboot("-e", "-n")
        self.assertEqual((rc, self.env()["mmcpart"]), ("0", "2"), out)

    def test_the_update_lock_refuses_a_switch(self):
        fd = os.open(os.path.join(self.data, "update.lock"), os.O_RDWR | os.O_CREAT, 0o644)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        rc, out = self.ffboot("-e2", "-n")
        self.assertEqual(rc, "1", out)
        self.assertIn("update lock", out)
        self.assertEqual(self.env()["mmcpart"], "1")

    def test_the_inventory_prints_one_line_per_version(self):
        self.slot("mmcblk2p2", {"etc/forgefirm-version": "x\x01y\nslot.a.next=yes\n", "boot/zImage": "k"})
        self.mark("b")
        rc, out = self.ffboot("-l")
        self.assertEqual(rc, "0", out)
        lines = out.splitlines()
        self.assertIn("slot.b.version=xy", lines)
        self.assertIn("slot.b.incomplete=yes", lines)
        self.assertEqual([ln for ln in lines if ln.endswith(".next=yes")], ["slot.a.next=yes"])


@unittest.skipUnless(shutil.which("sh") and os.name == "posix", "needs a POSIX sh")
class FfbootSyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ffboot-sync-test.")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.bin = os.path.join(self.tmp, "bin")
        os.mkdir(self.bin)
        self.src = os.path.join(self.tmp, "ffboot")
        self.dst = os.path.join(self.tmp, "data-ffboot")
        self.cmdline = os.path.join(self.tmp, "cmdline")
        with open(self.src, "w", newline="\n") as f:
            f.write("#!/bin/sh\necho this firmware's ffboot\n")
        with open(self.dst, "w", newline="\n") as f:
            f.write("#!/bin/sh\necho the installer's ffboot\n")
        self.boot("/dev/mmcblk2p2")

    def boot(self, root):
        with open(self.cmdline, "w", newline="\n") as f:
            f.write("console=ttymxc0,115200 root=%s rootwait ro\n" % root)

    def sync(self, arg="start"):
        script = '%s\nSRC="%s"\nDST="%s"\nCMDLINE="%s"\nKMSG=/dev/null\nmain %s\necho "rc=$?"\n' % (
            functions(FFBOOT_SYNC), self.src, self.dst, self.cmdline, arg)
        env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"])
        r = subprocess.run(["sh", "-c", script], env=env, capture_output=True, text=True, timeout=60)
        self.assertIn("rc=0", r.stdout, r.stderr)
        return r.stdout + r.stderr

    def read(self, path):
        with open(path) as f:
            return f.read()

    def test_a_boot_from_an_emmc_slot_replaces_a_copy_that_differs(self):
        out = self.sync()
        self.assertEqual(self.read(self.dst), self.read(self.src), out)
        self.assertTrue(os.stat(self.dst).st_mode & stat.S_IXUSR)
        self.assertFalse(os.path.exists(self.dst + ".new"))

    def test_a_boot_from_the_other_emmc_slot_replaces_it_too(self):
        self.boot("/dev/mmcblk2p1")
        out = self.sync()
        self.assertEqual(self.read(self.dst), self.read(self.src), out)

    def test_an_empty_ffboot_on_the_slot_leaves_the_copy(self):
        open(self.src, "w").close()
        before = self.read(self.dst)
        out = self.sync()
        self.assertEqual(self.read(self.dst), before, out)

    def test_a_copy_that_matches_is_not_written(self):
        shutil.copyfile(self.src, self.dst)
        os.utime(self.dst, ns=(10**18, 10**18))
        out = self.sync()
        self.assertEqual(os.stat(self.dst).st_mtime_ns, 10**18, out)
        self.assertEqual(out.strip(), "rc=0")

    def test_a_stop_writes_nothing(self):
        before = self.read(self.dst)
        out = self.sync("stop")
        self.assertEqual(self.read(self.dst), before, out)

    def test_a_card_boot_leaves_the_copy(self):
        self.boot("/dev/mmcblk1p1")
        before = self.read(self.dst)
        out = self.sync()
        self.assertEqual(self.read(self.dst), before, out)

    def test_a_replacement_that_fails_leaves_the_old_copy_whole(self):
        path = os.path.join(self.bin, "mv")
        with open(path, "w", newline="\n") as f:
            f.write("#!/bin/sh\nexit 1\n")
        os.chmod(path, 0o755)
        before = self.read(self.dst)
        out = self.sync()
        self.assertEqual(self.read(self.dst), before, out)
        self.assertFalse(os.path.exists(self.dst + ".new"))


if __name__ == "__main__":
    unittest.main()
