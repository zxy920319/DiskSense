from unittest import TestCase
from unittest.mock import patch
from pathlib import Path
import tempfile
from witchup_vault import advice, ops, report, projects


class Tests(TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.enterContext(patch.object(ops, "ROOT", self.root / "data"))

    def test_workshop(self):
        p = Path("D:/SteamApps/Workshop/content/431960/42/file.tmp")
        self.assertEqual(advice.advice(p)["action"], "steam")
        self.assertTrue(ops.protected(p, []))
        self.assertFalse(advice.workshop(str(p).replace("431960", "4319601")))

    def test_memory(self):
        p = Path("D:/sample/cache")
        ops.remember_choice(p, "30 天后提醒")
        self.assertTrue(ops.protected(p / "x"))
        self.assertTrue(ops.protected(p.parent, recursive=True))
        with patch("time.time", return_value=10**11):
            self.assertFalse(ops.protected(p))
        ops.remember_choice(p, "撤销偏好")
        self.assertFalse(ops.protected(p))

    def test_export(self):
        d = dict(
            now=100,
            disks=[
                dict(
                    root="D:",
                    summary=[0] * 9,
                    free=0,
                    rows=[
                        [
                            "D:/Workshop/content/431960/<script>",
                            1,
                            0,
                            0,
                            0,
                            0,
                            0,
                            0,
                            "Steam",
                            "保护",
                            "提示",
                        ]
                    ],
                )
            ],
            history={"D:": [[1, 4], [2, 1]]},
        )
        f = self.root / "report.html"
        report.export(d, f)
        s = f.read_text("utf8")
        self.assertIn("-3 B", s)
        self.assertNotIn("<script>", s)
        self.assertIn("&lt;script&gt;", s)

    def test_remote(self):
        with (
            patch.object(projects, "inspect_tree", return_value=dict(head="a" * 40, remote="origin")),
            patch.object(projects, "git", side_effect=["a" * 40 + "\tHEAD", ""]),
        ):
            self.assertIn("默认分支已包含", projects.report_tree("example"))
        with patch.object(projects, "inspect_tree", side_effect=ValueError()):
            self.assertIn("保留", projects.report_tree("example"))
