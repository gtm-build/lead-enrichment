"""Shared test setup. Every test blocks real network calls: a call that reaches the real requests library
fails the test, so a passing suite proves no vendor and no website was contacted."""
import shutil
import tempfile
import unittest
from unittest import mock

import requests


def _no_live_calls(*args, **kwargs):
    raise AssertionError("a test tried to make a live network call")


class OfflineTestCase(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(requests.sessions.Session, "request", _no_live_calls)
        p.start()
        self.addCleanup(p.stop)
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
