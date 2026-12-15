import json
import os
import sys
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

from witchup_vault.device import Device, Project
from witchup_vault.execution import Run, snapshot, source
from witchup_vault.permissions import Permissions, Request
from witchup_vault.sync import Audit


class CollaborationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = self.root = Path(tmp.name)
        (root / ".git").mkdir()
        (root / "test.txt").write_text("private contents")
        d = self.d = Device("https://hub.example")
        d.post = Mock(return_value={"device": d.id, "token": "a" * 32})
        d._token = "a" * 32
        self.r = Request(
            "one",
            d.id,
            "project",
            "task",
            "actor",
            "codex",
            "read",
            "test.txt",
            "secret prompt",
            int(time.time()) + 60,
        )
        self.audit = Audit(root / "events.db")
        self.p = Permissions(d, Project.select("project", root), self.audit)

    def grant(self):
        self.p.enabled = True
        self.p.offer(self.r)
        self.p.decide("one", 300)

    def test_scope(self):
        with self.assertRaises(PermissionError):
            self.p.offer(self.r)
        self.grant()
        self.assertEqual(snapshot(self.p, self.r), "private contents")
        for field, value in dict(
            project="other",
            task="foreign",
            actor="x",
            file="other",
            agent="other",
            device="x",
            action="command",
            expires=1,
        ).items():
            with self.assertRaises(PermissionError):
                self.p.check(replace(self.r, **{field: value}))
        self.p.check(self.r, True)
        with self.assertRaises(PermissionError):
            self.p.check(self.r, True)
        self.p.revoke("one")
        with self.assertRaises(PermissionError):
            snapshot(self.p, self.r)

    def test_escape(self):
        os.link(self.root / "test.txt", self.root / "hard")
        for name in (
            "../escape",
            ".git/config",
            "hard",
            "C:relative",
            "test.txt:stream",
            "CON",
            "\\\\server\\share",
        ):
            with self.assertRaises((ValueError, PermissionError)):
                source(self.root, name)

    def test_replay_sync(self):
        self.grant()
        self.p.offer(self.r)
        self.assertFalse(self.p.pending)
        self.d.post.return_value = {"device": self.d.id, "ack": []}
        with self.assertRaises(ConnectionError):
            self.audit.exchange(self.d, self.p)
        first = self.d.post.call_args.args[1]
        for secret in ("secret", "private", "test.txt", str(self.root), "actor", "token"):
            self.assertNotIn(secret, json.dumps(first))
        self.d.post.return_value["ack"] = [e["event"] for e in first["events"]]
        Audit(self.audit.path).exchange(self.d, self.p)
        self.assertEqual(first, self.d.post.call_args.args[1])
        self.assertNotIn("待同步", self.audit.history())

    def test_process(self):
        self.grant()
        run = Run(self.p, self.r)
        run.spawn([sys._base_executable, "-c", "import time;time.sleep(30)"], "")
        self.addCleanup(run.stop)
        run.control(True)
        self.assertEqual(run.state, "paused")
        run.control(False)
        self.p.revoke("one")
        run.poll()
        self.assertIsNotNone(run.process.poll())
        self.assertEqual(run.state, "stopped")

    def test_remote_controls(self):
        from witchup_vault.collaboration import Collaboration

        self.grant()
        run = Run(self.p, self.r)
        run.spawn([sys._base_executable, "-c", "import time;time.sleep(30)"], "")
        self.addCleanup(run.stop)
        window = Collaboration.__new__(Collaboration)
        window.run = run
        window.remote_control({"pause": "wrong"})
        self.assertEqual(run.state, "running")
        window.remote_control({"pause": "one"})
        self.assertEqual(run.state, "paused")
        window.remote_control({"resume": "one"})
        self.assertEqual(run.state, "running")
        window.control(True)
        window.remote_control({"resume": "one"})
        self.assertEqual(run.state, "control_failed")
        self.assertTrue(window.paused())
        self.assertIn("本机已暂停",window.execution_label())
        window.control(False)
        self.assertFalse(window.paused())
        window.remote_control({"stop": "one"})
        self.assertEqual(run.state, "stopped")

    def test_device_recovery(self):
        path = self.root / "pair"
        self.d.remember(path)
        self.assertNotIn(self.d._token.encode(), path.read_bytes())
        d = Device.restore(path)
        self.assertEqual((self.d.origin, self.d.id, self.d._token), (d.origin, d.id, d._token))
        self.assertFalse(Permissions(d, self.p.project, self.audit).enabled)

    def test_expired_and_unconfined(self):
        self.p.enabled = True
        with self.assertRaises(PermissionError):
            self.p.offer(replace(self.r, expires=1))
        for action in ("write", "command", "push"):
            r = replace(self.r, id=action, action=action)
            self.p.offer(r)
            self.p.decide(r.id, 0)
            with self.assertRaises(PermissionError):
                snapshot(self.p, r)

    def test_roundtrip(self):
        from dataclasses import asdict

        events = []

        def hub(endpoint, body):
            self.assertEqual(endpoint, "sync")
            events.extend(body["events"])
            return {
                "device": self.d.id,
                "ack": [e["event"] for e in body["events"]],
                "request": asdict(self.r),
            }

        self.d.post.side_effect = hub
        self.p.enabled = True
        reply = self.audit.exchange(self.d, self.p)
        self.p.offer(Request(**reply["request"]))
        self.assertFalse(self.p.grants)
        r = self.p.decide("one", 0)
        run = Run(self.p, r)
        run.spawn(
            [
                sys._base_executable,
                "-c",
                "import sys,pathlib;pathlib.Path('answer.txt').write_text(sys.stdin.read())",
            ],
            snapshot(self.p, r),
        )
        self.addCleanup(run.stop)
        run.process.wait(timeout=5)
        run.poll()
        self.assertEqual(run.answer, "private contents")
        reply = self.audit.exchange(self.d, self.p)
        self.p.offer(Request(**reply["request"]))
        self.assertFalse(self.p.pending)
        self.assertEqual(events[-1]["state"], "finished")
        self.assertNotIn(run.answer, json.dumps(events))
        self.assertNotIn("待同步", self.audit.history())
