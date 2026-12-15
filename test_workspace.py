"""Windows desktop regression checks with temporary storage and no network calls."""

import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from witchup_vault import core, hub, inventory, ops
from witchup_vault.agent_ui import TABS
from witchup_vault.workspace import GROUPS, HOME


def descendants(parent):
    for child in parent.winfo_children():
        yield child
        yield from descendants(child)


class InstalledDataTest(unittest.TestCase):
    def test_installed_data_survives_tool_updates(self):
        from witchup_vault.engine import installed_data

        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, LOCALAPPDATA=str(Path(tmp).resolve())):
            root = Path(tmp).resolve()
            base = root / "site-packages"
            home = root / "Witchup Vault"
            home.mkdir()
            self.assertEqual(installed_data(root), root / "data")
            self.assertEqual(installed_data(base), home / "data")
            (base / "data").mkdir(parents=True)
            self.assertEqual(installed_data(base), base / "data")
            binding = home / "desktop-directory.txt"
            binding.write_text(str(root), encoding="utf-8")
            with self.assertRaises(ValueError):
                installed_data(base)
            (root / "Witchup Vault.exe").touch()
            legacy = root / "DiskSense-data"
            legacy.mkdir()
            self.assertEqual(installed_data(base), legacy)
            current = root / "Witchup Vault-data"
            current.mkdir()
            self.assertEqual(installed_data(base), current)


class WorkspaceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for context in (
            patch.object(ops, "ROOT", self.root),
            patch.object(core, "DATA", self.root),
            patch.dict(os.environ, LOCALAPPDATA=tmp.name),
        ):
            context.start()
            self.addCleanup(context.stop)
        self.window = hub.tk.Tk()
        self.window.withdraw()
        self.addCleanup(self.window.destroy)
        self.ui = hub.WitchupVault(self.window, testing=True)
        self.errors = []
        self.window.report_callback_exception = lambda t, v, b: self.errors.append(str(v))
        self.window.geometry("910x640")
        self.window.deiconify()
        self.window.update()

    def tearDown(self):
        for timer in self.window.tk.call("after", "info"):
            self.window.after_cancel(timer)
        self.assertEqual(self.errors, [])

    def test_routes(self):
        ui = self.ui
        self.assertEqual(ui.page, HOME)
        pages = [page for group in GROUPS.values() for page in group]
        self.assertCountEqual(pages, [HOME, *ui.primary, *hub.TOOLS])
        ui.inventory = inventory.scan(self.root)
        for page in [*pages, *TABS]:
            if page in TABS:
                if ui.page != "AI 环境":
                    ui.show("AI 环境")
                ui.draw_agents(page)
            else:
                ui.show(page)
            self.window.update()
            for item in descendants(self.window):
                if item.winfo_class() in ("TButton", "Button") and item.winfo_manager() == "pack":
                    with self.subTest(page=page, label=item.cget("text")):
                        self.assertTrue(item.winfo_ismapped())
                        self.assertGreaterEqual(item.winfo_width(), item.winfo_reqwidth() - 4)
        self.assertTrue(callable(ui.analyze_stats))

    def test_permissions(self):
        ai = self.ui.ai
        ai.open()
        self.assertFalse(ai.decision_bar.winfo_children())
        self.assertFalse(ai.control_bar.winfo_children())
        req = SimpleNamespace(
            id="one",
            file="test.txt",
            prompt="Test",
            task="demo",
            actor="tester",
            action="read",
            expires=time.time() + 120,
        )
        ai.device = SimpleNamespace(origin="https://example.invalid", name="demo", id="local")
        ai.policy = SimpleNamespace(
            project=SimpleNamespace(key="test", root=self.root),
            enabled=True,
            grants={},
            pending={"one": req},
        )
        ai.refresh()
        self.assertFalse(ai.can_approve(req))
        ai.online_until = time.monotonic() + 60
        ai.status = "在线"
        self.ui.pick = "request"
        ai.refresh()
        self.assertTrue(ai.can_approve(req))
        self.assertEqual(len(ai.decision_bar.winfo_children()), 4)
        old_button = next(
            b
            for b in descendants(self.ui.inspector)
            if b.winfo_class() == "TButton" and b.cget("text") == "仅批准本次"
        )
        with patch("witchup_vault.collaboration.messagebox.askyesno", return_value=False) as confirm:
            old_button.invoke()
            confirm.assert_called_once()
        self.assertIs(ai.pending(), req)
        ai.policy.pending.clear()
        with self.assertRaises(ValueError):
            ai.review(req, 0)
        ai.refresh()
        self.assertFalse(ai.decision_bar.winfo_children())

    def test_control_visibility(self):
        ui = self.ui
        ai = ui.ai
        ai.open()
        run = SimpleNamespace(
            process=SimpleNamespace(pid=99, poll=lambda: None),
            r=SimpleNamespace(id="one", task="test", file="readme.md", actor="tester"),
            policy=SimpleNamespace(
                device=SimpleNamespace(origin="https://example.invalid"),
                project=SimpleNamespace(root=self.root),
            ),
            state="control_failed",
            local_paused=True,
            remote_paused=False,
            answer="",
        )
        ai.run = run
        ai.status = "离线"
        for page in [HOME, *ui.primary, *hub.TOOLS]:
            ui.show(page)
            ai.refresh()
            self.window.update()
            self.assertTrue(ui.stop_button.winfo_ismapped(), page)
            self.assertIn("本机已暂停", ai.summary.get())
            self.assertIn("恢复", [b.cget("text") for b in ai.control_bar.winfo_children()])
        run.state = "residual"
        ai.refresh()
        self.assertIn("停止未确认", ai.summary.get())
        self.assertNotIn("恢复", [b.cget("text") for b in ai.control_bar.winfo_children()])
        run.state = "stopped"
        run.process.poll = lambda: 0
        ai.refresh()
        self.assertFalse(ui.stop_button.winfo_manager())
        self.assertIn("已停止", ai.summary.get())

    def test_keyboard_and_filters(self):
        ui = self.ui
        ui.show("操作记录")
        for child in ui.body.winfo_children():
            child.destroy()
        rows = [([str(i)], "test", "", None, {}) for i in range(2500)]
        ui.table([("编号", 120)], rows)
        self.window.update()
        ui.focus_filter(None)
        ui.filter_entry.insert(0, "2301")
        self.window.after(300, self.window.quit)
        self.window.mainloop()
        self.assertEqual(ui.tree.get_children(), ("2301",))
        ui.filter_entry.delete(0, "end")
        self.window.update()
        ui.show(HOME)
        self.window.update()
        self.assertEqual(ui.page, HOME)

    def test_no_manual_pairing_on_unconnected_desktop(self):
        ai = self.ui.ai
        ai.apply_status({"ok": True, "state": "unpaired"})
        ai.open()
        self.window.update()
        self.assertNotIn("配对 Hub", [b.cget("text") for b in ai.connect_bar.winfo_children()])
        self.assertNotIn("重新授权", ai.last)
        self.assertIn("hub_connect", ai.last)

    def test_background_device_drives_desktop(self):
        ai = self.ui.ai
        self.ui.pick = "hub"
        data = dict(
            ok=True,
            state="online",
            online=True,
            unified=True,
            enabled=True,
            manage="https://hub.example/owner/",
            device="demo",
            project="project",
            read_scope={"directory": "D:/sample", "checkout": "D:/repo"},
        )
        ai.apply_status(data)
        ai.open()
        self.window.update()
        self.assertIn("在线", ai.summary.get())
        self.assertIn("统一设备", ai.last)
        self.assertIn("D:/sample", ai.last)
        self.assertNotIn("未配对", ai.last)
        self.assertNotIn("配对 Hub", [b.cget("text") for b in ai.connect_bar.winfo_children()])
        labels = [
            w.cget("text") for w in descendants(self.ui.inspector) if w.winfo_class() in ("Label", "TLabel")
        ]
        self.assertIn("https://hub.example", labels)
        self.assertIn("已启用 · 设备授权", labels)
        ai.apply_status(dict(data, read_scope=None))
        self.assertIn("单次确认", ai.last)
        ai.apply_status(dict(data, online=False, state="offline"))
        self.assertIn("离线", ai.summary.get())
        self.assertNotIn("重新授权", ai.last)
        ai.apply_status(dict(data, state="revoked", online=False, enabled=False))
        self.assertIn("授权已失效", ai.last)
        ai.apply_status(dict(ok=False, code="offline"))
        self.assertIn("后台不可用", ai.last)
        self.assertNotIn("配对 Hub", [b.cget("text") for b in ai.connect_bar.winfo_children()])
        ai.apply_status(data)
        self.assertIn("在线", ai.last)
        with patch.object(ai, "sync") as direct:
            ai.tick()
            direct.assert_not_called()

    def test_service_controls_use_backend_only(self):
        ai = self.ui.ai
        data = dict(
            ok=True,
            state="online",
            online=True,
            unified=True,
            enabled=True,
            manage="https://hub.example/owner/",
            device="demo",
            project="project",
            execution="job",
            execution_state="paused",
            remote_paused=True,
        )
        ai.apply_status(data)
        ai.open()
        with patch.object(ai, "query") as submit:
            ai.control(False)
            submit.assert_called_once_with("hub_control", id="job", command="resume")
            ai.stop()
            submit.assert_called_with("hub_control", id="job", command="stop")
            ai.disconnect(forget=False)
            self.assertEqual(submit.call_count, 2)
            self.assertTrue(ai.policy.enabled)
            r = dict(
                id="one",
                file="one.txt",
                prompt="inspect",
                task="demo",
                actor="tester",
                action="read",
                expires=time.time() + 120,
            )
            ai.apply_status(dict(data, execution=None, pending=[r]))
            self.assertEqual(len(ai.decision_bar.winfo_children()), 2)
            ai.review(ai.pending(), 0)
            submit.assert_called_with("hub_review", id="one")
