# Copyright 2026 514 LLC d/b/a OpenGlow
# Written by Scott Wiederhold
# https://community.openglow.org
# SPDX-License-Identifier:    MIT

"""forgectrl.auth's proof that the running controller's own reports reach
the cooling engine, against a scripted daemon: the engine's report age read
a few report periods apart must stay fresh, which only the controller's
secret-bearing reports keep it. A controller whose reports the route
refuses leaves no report since its start (-1), or an age that grows."""
import unittest

import helpers
from forgetest import hw
from forgetest.runner import Failed
from forgetest.suite import forgectrl


class ReportsArrivingTests(unittest.TestCase):
    def setUp(self):
        self.fake = helpers.FakeForgectrl().start()
        self.addCleanup(self.fake.stop)
        self.ages = []

        def on_get(path, q):
            if path == "/cool/status":
                return 200, dict(self.fake.state["cool"], report_age_s=self.ages.pop(0))
            return None
        self.fake.on_get = on_get
        self.ctx = helpers.JudgeCtx(forgectrl=hw.Forgectrl())

    def test_the_controllers_reports_keep_the_engines_report_age_fresh(self):
        self.ages = [0.4, 0.7, 0.2]
        self.assertEqual(forgectrl.reports_arriving(self.ctx, self.ctx.forgectrl), [0.4, 0.7, 0.2])
        for refused in ([-1, -1, -1], [0.9, 2.9, 4.9]):         # none since the start; one that stopped
            self.ages = list(refused)
            with self.assertRaises(Failed):
                forgectrl.reports_arriving(self.ctx, self.ctx.forgectrl)


class _ScriptedDaemon:
    """forgectrl as forgectrl.auth's oversize step sees it: the post's
    outcome and the status after it."""

    def __init__(self, post, status=200):
        self.post_outcome = post
        self.status = status

    def post(self, path, **kw):
        if isinstance(self.post_outcome, Exception):
            raise self.post_outcome
        return self.post_outcome, {}

    def get(self, path, **kw):
        if isinstance(self.status, Exception):
            raise self.status
        return self.status, {}


class OversizeRefusedTests(unittest.TestCase):
    """The oversize step passes a 403 or a request ended unanswered, with
    the daemon serving after it, and nothing else."""

    def run_step(self, post, status=200):
        return forgectrl.oversize_refused(helpers.JudgeCtx(), _ScriptedDaemon(post, status), size=16)

    def test_a_refusal_or_a_request_ended_unanswered_passes(self):
        self.assertEqual(self.run_step(403), 403)
        ended = hw.HwError("forgectrl POST /settings: <urlopen error [Errno 32] Broken pipe>")
        self.assertEqual(self.run_step(ended), "ended")
        reset = hw.HwError("forgectrl POST /settings: <urlopen error [Errno 104] Connection reset by peer>")
        self.assertEqual(self.run_step(reset), "ended")

    def test_an_accepted_body_a_dead_daemon_or_one_not_serving_after_fails(self):
        ended = hw.HwError("forgectrl POST /settings: <urlopen error [Errno 32] Broken pipe>")
        refused = hw.HwError("forgectrl POST /settings: <urlopen error [Errno 111] Connection refused>")
        for post, status in ((200, 200), (refused, 200), (ended, 500), (403, 502)):
            with self.assertRaises(Failed, msg="post %r, status %r" % (post, status)):
                self.run_step(post, status)


if __name__ == "__main__":
    unittest.main()
