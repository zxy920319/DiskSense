import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from witchup_vault.skill import sync_skill


class SkillTests(unittest.TestCase):
    @patch("witchup_vault.skill.subprocess.run")
    def test_local_only(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, b"witchup sync complete\n", b"")
        self.assertTrue(sync_skill()[0])
        self.assertEqual(run.call_args.args[0], [Path.home() / ".local/bin/witchup.exe", "skill", "sync"])
        self.assertEqual(run.call_args.kwargs["stdin"], subprocess.DEVNULL)

    @patch("witchup_vault.skill.subprocess.run")
    def test_preserve_and_fail_closed(self, run):
        for rc, detail in [(0, b""), (1, b"review preserved"), (1, b"unmanaged or modified")]:
            run.return_value = subprocess.CompletedProcess([], rc, b"", detail + b" private")
            ok, msg = sync_skill()
            self.assertFalse(ok)
            self.assertNotIn("private", msg)
        for error in [FileNotFoundError(), subprocess.TimeoutExpired("cli", 25)]:
            run.side_effect = error
            self.assertFalse(sync_skill()[0])
