# Copyright 2026 514 LLC d/b/a OpenGlow
# Written by Scott Wiederhold
# SPDX-License-Identifier: MIT

SUMMARY = "Boot-slot selection and inventory for Glowforge factory hardware"
DESCRIPTION = "Inventories the bootable partitions (ffboot -l) and switches \
the boot target by rewriting the saved U-Boot environment with read-back \
verification. Ships the fw_env.config for the factory eMMC environment \
layout, and a boot step that keeps /data/ffboot, the copy the factory \
firmware's console runs, the same as the running slot's."
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/MIT;md5=0835ade698e0bcf8506ecda2f7b4f302"

# ffboot rewrites the boot environment on every install and slot switch,
# so it is a fingerprinted component like the daemons: the manifest entry
# records its files (the installer copies the tool out of the rootfs it
# just wrote, and ffboot-sync copies it to /data at boot). They are layer
# files as well, so a change to any of them is also a change of the
# layer's content and invalidates every acceptance result, the tests that
# cover ffboot among them.
inherit forgefirm-manifest update-rc.d
FORGEFIRM_MANIFEST_SRC = "${THISDIR}/files"

SRC_URI = " \
    file://ffboot \
    file://ffboot-sync \
    file://fw_env.config \
"

S = "${WORKDIR}"

RDEPENDS:${PN} = "libubootenv-bin"

INITSCRIPT_NAME = "ffboot-sync"
# 05 in rcS: after mountall (S03) has mounted /data.
INITSCRIPT_PARAMS = "start 05 S ."

do_install() {
    install -Dm 0755 ${WORKDIR}/ffboot ${D}${sbindir}/ffboot
    install -Dm 0755 ${WORKDIR}/ffboot-sync ${D}${sysconfdir}/init.d/ffboot-sync
    install -Dm 0644 ${WORKDIR}/fw_env.config ${D}${sysconfdir}/fw_env.config
}
