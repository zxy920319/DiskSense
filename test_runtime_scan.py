import subprocess
import sys
import tkinter as tk
import unittest
from dataclasses import replace
from tkinter import ttk
from types import SimpleNamespace
from unittest.mock import Mock, patch

import psutil

from witchup_vault import runtime_scan as runtime
from witchup_vault import runtime_ui


class Scanner(unittest.TestCase):
    def setUp(self):
        self.model = runtime.Task("qwen3:4b", "Ollama", "", 1024, "model:test", True, digest="abc")

    def test_release_and_recheck(self):
        with patch.object(runtime, "ollama", side_effect=[[("qwen3:4b", "abc", 10, 8)], None, []]) as api:
            self.assertEqual(runtime.stop(self.model), "已释放")
            self.assertEqual(
                api.call_args_list[1].args, ({"model": "qwen3:4b", "keep_alive": 0, "stream": False},)
            )
        with patch.object(runtime, "ollama", return_value=[]) as api:
            self.assertIn("未操作", runtime.stop(self.model))
            api.assert_called_once()

    def test_own_process_protected(self):
        me = psutil.Process()
        self.assertTrue(runtime.protection(me, me.exe(), set()))
        self.assertTrue(runtime.protection(me, me.exe(), {me.pid}))
        self.assertTrue(runtime.protection(me, r"C:\Windows\System32\svchost.exe", set()))

    def test_only_disposable_child(self):
        child = subprocess.Popen(
            [sys._base_executable, "-c", "import time; time.sleep(60)"],
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            with (
                patch.object(runtime, "ollama", return_value=[]),
                patch.object(psutil, "net_connections", side_effect=RuntimeError),
            ):
                rows, warnings = runtime.scan()
            self.assertIn("TCP 表不可用", warnings)
            row = next(r for r in rows if r.pid == child.pid)
            self.assertNotIn("sleep", row.detail)
            self.assertIn("未操作", runtime.stop(replace(row, started=0)))
            self.assertIsNone(child.poll())
            results = runtime.stop_selected([replace(row, blocked="保护"), row])
            self.assertIn("保护", results[0])
            self.assertIn("已退出", results[1])
            child.wait(3)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()

    def test_without_snapshot(self):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        app = SimpleNamespace(body=ttk.Frame(root), subtitle=ttk.Label(root), worker=lambda f, cb: cb(f()))
        with (
            patch.object(runtime_ui, "load", return_value=[]),
            patch.object(runtime, "scan", return_value=([self.model], [])),
            patch.object(runtime_ui, "save") as save,
        ):
            runtime_ui.draw(app)
            bar, _, _, tree, _ = app.body.winfo_children()
            buttons = bar.winfo_children()
            buttons[0].invoke()
            tree.selection_set(tree.get_children(tree.get_children()[0])[0])
            root.update()
            with (
                patch.object(runtime_ui.messagebox, "askyesno", return_value=False),
                patch.object(runtime, "stop_selected") as stop,
            ):
                buttons[-2].invoke()
                stop.assert_not_called()
            buttons[-1].invoke()
            save.assert_called_once_with("known_runtime.json", ["model:test"])
            self.assertEqual(len(tree.get_children(tree.get_children()[2])), 1)

    def test_lineage(self):
        p = Mock(pid=12, info={"name": "node.exe", "exe": r"D:\node.exe", "memory_info": None})
        p.cmdline.return_value = ["node", "assistant.js", "--token", "private"]
        p.username.return_value = "me"
        p.create_time.return_value = 5
        a = Mock(pid=15, info={"name": "codex.exe"})
        a.create_time.return_value = 6
        self.assertEqual(runtime.ancestry(p, {15: a}, {12: 15}), [])
        row = runtime.describe(p, set(), "", [(15, "codex")], ("me", set()))
        self.assertTrue(row.priority)
        self.assertEqual(row.name, "assistant.js")
        self.assertNotIn("private", row.detail)
        self.assertIn("codex", row.source)
