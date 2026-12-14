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
