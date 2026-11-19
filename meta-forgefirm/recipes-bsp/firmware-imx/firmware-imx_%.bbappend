# Copyright 2026 514 LLC d/b/a OpenGlow
# Written by Scott Wiederhold
# SPDX-License-Identifier: MIT

# NXP distributes the i.MX6 Solo's VPU blob (vpu_fw_imx6d.bin), the one
# NXP firmware the image carries, under its firmware EULA (accepted with
# ACCEPT_FSL_EULA), so the image has to carry the license text with it.
#
# LICENSE_CREATE_PACKAGE builds the license package, but license.bbclass adds
# it to PACKAGES during do_package - too late for an image to depend on the
# name. Declaring it here makes it resolvable at parse time; the class then
# logs one "package already existed" note for this recipe, which is why FILES
# is set here as well.
LICENSE_CREATE_PACKAGE = "1"

PACKAGES:prepend = "${PN}-lic "
FILES:${PN}-lic = "${datadir}/licenses/${PN}"
