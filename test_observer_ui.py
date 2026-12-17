import time
import unittest
from unittest.mock import patch
from witchup_vault.observer_ui import summary, fetch


class ObserverDisplay(unittest.TestCase):
    def test_reject(self):
        with patch("subprocess.run") as run:
            self.assertRaises(ValueError, fetch, "delete")
            run.assert_not_called()

    def test_stale(self):
        data = {"count": 200, "updated": 1}
        self.assertEqual(summary(1, {"data":data})[0], ("—",)*3)

    def test_cpu(self):
        now = int(time.time())
        data = dict(count=100, updated=now, when=now, latest=15, peak=25, median=10)
        values, _, _ = summary(1, dict(data=data, report="ok"))
        self.assertEqual(values, ("15.0%", "10.0%", "25.0%"))
