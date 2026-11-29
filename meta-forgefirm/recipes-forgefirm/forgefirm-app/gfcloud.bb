# Copyright 2026 514 LLC d/b/a OpenGlow
# Written by Scott Wiederhold
# SPDX-License-Identifier: MIT

DESCRIPTION = "Full Glowforge web-service controller daemon for ForgeFIRM (cloud mode)"

require forgefirm-app.inc

inherit update-rc.d

INITSCRIPT_NAME = "gfcloud"
# Stop links only. forgectrl's supervisor starts the selected controller
# at boot, so no runlevel starts this script. stop 80 < forgectrl's 90: at
# runlevel 0/6 the controller goes down BEFORE the daemon that carries the
# cooling engine, fire gates, and broker - never the other way around.
INITSCRIPT_PARAMS = "stop 80 0 1 6 ."

do_install() {
    install -Dm 0755 ${S}/forgefirm-app/gfcloud.py ${D}${sbindir}/gfcloud.py
    install -d ${D}${sysconfdir}/init.d
    install -m 0755 ${S}/forgefirm-app/gfcloud.init ${D}${sysconfdir}/init.d/gfcloud
}

# Shares the Glowforge web-service config with gfhome (SERVICE section,
# camera captures via forgectrl), and seeds its configuration from the
# sample gfhome installs; pulls the shared machine glue.
RDEPENDS:${PN} += "gfhome python3-core python3-ffmachine python3-gfhardware python3-gfutilities"
