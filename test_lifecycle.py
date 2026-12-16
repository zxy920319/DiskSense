import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from witchup_vault import lifecycle as lc
from witchup_vault import projects as pj


class Lifecycle(unittest.TestCase):
    def test_expiry(self):
        for age, expected in [(lc.WEEK - 1, "活跃"), (lc.WEEK, "已过期")]:
            self.assertEqual(lc.expiry(1, {"a": [2]}, True, 2 + age)[0], expected)
        self.assertEqual(lc.expiry(1, {}, True, lc.WEEK + 2)[0], "会话未知")
        self.assertEqual(lc.expiry(1, {"a": [2]}, False, lc.WEEK + 2)[0], "会话未知")

    @patch.object(pj.o, "audit")
    @patch.object(pj, "forget")
    @patch.object(pj, "busy", return_value="")
    def test_removal(self, busy, forget, audit):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            main, tree = root / "repo", root / "sample"
            g = pj.git
            g(root, "init", "-b", "main", str(main))
            g(main, "config", "user.email", "local@example.invalid")
            g(main, "config", "user.name", "Test")
            g(main, "commit", "--allow-empty", "-m", "base")
            g(main, "remote", "add", "origin", str(main))
            g(main, "worktree", "add", "-b", "feature", str(tree))
            normal = lc.preview(tree, False)
            g(tree, "commit", "--allow-empty", "-m", "unmerged")
            with self.assertRaises(ValueError):
                lc.remove(normal, False)
            with self.assertRaises(ValueError):
                lc.preview(tree, False)
            approved = lc.preview(tree, True)
            busy.return_value = "busy"
            with self.assertRaises(ValueError):
                lc.remove(approved, True)
            busy.return_value = ""
            (tree / "note").write_text("local")
            with self.assertRaises(ValueError):
                lc.remove(approved, True)
            (tree / "note").unlink()
            lc.remove(approved, True)
            self.assertFalse(tree.exists())
            self.assertEqual(g(main, "rev-parse", "feature"), approved[0]["head"])
            self.assertEqual(audit.call_count, 2)
            g(main, "worktree", "add", "-b", "merged", str(tree))
            lc.remove(lc.preview(tree, False), False)
            self.assertFalse(tree.exists())

    @patch.object(pj.o, "audit")
    @patch.object(pj, "forget")
    @patch.object(pj, "busy", return_value="")
    def test_detached(self, *_):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            main, tree = root / "repo", root / "tree"
            g = pj.git
            g(root, "init", "-b", "main", str(main))
            g(main, "config", "user.email", "local@example.invalid")
            g(main, "config", "user.name", "Test")
            (main / ".gitignore").write_text("tmp/\nnode_modules/\n")
            g(main, "add", ".")
            g(main, "commit", "-m", "base")
            g(main, "remote", "add", "origin", str(main))
            g(main, "worktree", "add", "--detach", str(tree))
            (tree / "tmp").mkdir()
            (tree / "tmp" / "notes").write_text("keep")
            (tree / "node_modules").mkdir()
            with self.assertRaisesRegex(ValueError, "游离"):
                lc.preview(tree, True)
            plan = lc.preview(tree, False)
            self.assertFalse(plan[0]["rebuild"])
            g(tree, "commit", "--allow-empty", "-m", "local")
            with self.assertRaisesRegex(ValueError, "无法证实"):
                lc.preview(tree, False)
            g(tree, "switch", "--detach", "main")
            lc.remove(plan, False)
            self.assertEqual(next(root.glob("Vault-kept-*/tmp/notes")).read_text(), "keep")
            self.assertFalse(tree.exists())

    def test_cancel_abandon(self):
        from unittest.mock import Mock

        from witchup_vault import maintenance as ui

        app = Mock()
        p = Path("tree")
        app.selected.return_value = (None, None, None, p)
        app.task.side_effect = lambda title, work, done, path: done(work())
        state = dict(branch="feature", head="a" * 40)
        with (
            patch.object(ui.messagebox, "askokcancel", return_value=True),
            patch.object(ui, "confirm", return_value=False) as confirm,
            patch.object(lc, "preview", return_value=(state, "未合并")),
            patch.object(lc, "remove") as remove,
        ):
            ui.Maintenance.git_action(app, "放弃并移除")
            self.assertIn("feature", confirm.call_args.args[1])
            remove.assert_not_called()

    def test_pr_sha(self):
        import json

        head = "b" * 40
        pr = dict(
            head=dict(sha=head),
            base=dict(ref="main", repo=dict(full_name="a/b")),
            merged_at="2026-01-01",
            merge_commit_sha="c" * 40,
            number=7,
        )
        for sha in [head, "d" * 40]:
            pr["head"]["sha"] = sha
            with (
                patch.object(
                    pj,
                    "git",
                    side_effect=[
                        "ref: refs/heads/main\tHEAD\n" + "a" * 40 + "\tHEAD",
                        ValueError(),
                        "https://github.com/a/b.git",
                    ],
                ),
                patch.object(pj, "run", return_value=json.dumps([pr])),
            ):
                if sha == head:
                    self.assertIn("#7", lc.delivery(Path("."), head))
                else:
                    with self.assertRaises(ValueError):
                        lc.delivery(Path("."), head)

    def test_inventory_restore_and_order(self):
        expired = ["已过期", 50, 20, "保护", "样本"]
        paths = [lc.W / str(i) / "repo" for i in range(3)]
        data, stamp = lc.restore(
            {
                "time": 1,
                "rows": {
                    str(paths[0]): ["活跃", 100, 100, "", ""],
                    str(paths[1]): expired,
                    str(paths[2]): ["已过期", 50, 30, "", ""],
                    str(lc.W.parent / "other"): expired,
                },
            }
        )
        self.assertEqual(stamp, 1)
        self.assertEqual(sorted(data, key=lambda p: lc.order(data, p)), paths[::-1])
        self.assertEqual(lc.restore({"time": 1, "rows": None}), ({}, 0))
