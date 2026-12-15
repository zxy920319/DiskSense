import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from witchup_vault import background as bg, business as api, catalog, core, ops, engine


class TestBusiness(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        data = self.root / "data"
        data.mkdir()
        for module, attr in [
            (ops, "ROOT"),
            (bg, "DATA"),
            (core, "DATA"),
            (catalog, "DATA"),
            (api, "DATA"),
            (engine, "DATA"),
        ]:
            self.enterContext(patch.object(module, attr, data))
        self.folder = self.root / "sample"
        self.folder.mkdir()
        self.service = bg.Service()
        self.send = self.service.dispatch
        self.assertTrue(self.send("project_save", project="example", root=str(self.folder))["ok"])

    def test_inventory(self):
        self.assertTrue(self.send("device")["disks"])
        self.assertEqual(self.send("project_save", project="example")["code"], "conflict")
        self.assertTrue(self.send("project_save", project="example", version=1)["ok"])
        self.assertEqual(self.send("projects")["projects"]["example"]["version"], 2)
        file = self.folder / "Old.tmp"
        file.write_text("demo")
        t = time.time() - 32 * ops.DAY
        os.utime(file, (t, t))
        ops.rule(self.folder, "白名单")
        # Use the real catalog and an isolated snapshot history.
        with patch.object(core, "history", return_value=([], [])), patch.object(core, "migrate"):
            for mode in ("full", "incremental"):
                self.assertTrue(self.send("scan", project="example", mode=mode)["ok"])
                self.service.worker.join(10)
                self.assertEqual(self.service.jobs[next(reversed(self.service.jobs))]["state"], "done")
        self.assertEqual(len(self.send("history")["items"]), 2)
        self.assertEqual(len(self.send("tree", parent=str(self.folder))["items"]), 1)
        self.assertEqual(
            len(
                self.send(
                    "files",
                    project="example",
                    type="TMP",
                    name="old",
                    min_size=4,
                    before=time.time(),
                    added_since=t,
                    path="sample",
                )["items"]
            ),
            1,
        )
        self.assertFalse(self.send("files", min_size=5)["items"])
        self.assertTrue(self.send("growth")["ok"])
        self.assertTrue(self.send("duplicates")["ok"])

        def plan():
            p = self.send("cleanup_preview", project="example")
            return dict(ticket=p["items"][0], plan=p["plans"][0])

        first = plan()
        with patch.object(api, "verify_person", return_value=False):
            self.assertEqual(self.send("cleanup_apply", **first)["code"], "denied")
        self.assertTrue(file.exists())
        file.write_text("changed")
        os.utime(file, (t, t))
        with patch.object(api, "verify_person", return_value=True):
            self.assertEqual(self.send("cleanup_apply", **first)["code"], "conflict")
            current = plan()
            held = self.send("cleanup_apply", **current)
            self.assertEqual(held["state"], "held")
            self.assertEqual(self.send("cleanup_apply", **current), held)
            self.assertEqual(self.send("operation", id=held["operation"]), held)
            self.assertFalse(file.exists())
            self.assertEqual(self.send("quarantine")["items"][0]["id"], held["id"])
            file.write_text("collision")
            self.assertEqual(self.send("restore", id=held["id"])["code"], "conflict")
            file.unlink()
            self.assertEqual(self.send("restore", id=held["id"])["state"], "restored")
            self.assertEqual(file.read_text(), "changed")
        self.assertTrue(self.send("log")["items"])
        self.assertTrue(self.send("project_archive", project="example", version=2)["project"]["archived"])
