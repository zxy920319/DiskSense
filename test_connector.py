import sys
import time
import tempfile
import uuid
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch, Mock
from witchup_vault.connector import Connector
from witchup_vault.execution import Run
from witchup_vault import business


def spawn(run):
    run.spawn([sys._base_executable, "-c", "import time;time.sleep(60)"], "")


class BackgroundHub(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        (root / ".git").mkdir()
        (root / "sample.txt").write_text("only test data")
        self.home = root / "private"
        self.c = c = Connector(self.home)
        self.addCleanup(c.shutdown)
        p = str(uuid.uuid4())
        c.dispatch("hub_prepare", dict(origin="https://hub.example", root=str(root), project=p))
        d = c.device
        d.post = Mock(return_value={"device": d.id, "token": "z" * 43})
        c.dispatch("hub_pair", dict(origin=d.origin, device=d.id, code="x" * 43))
        c.online_until = time.monotonic() + 60
        c.policy.enabled = True
        self.r = dict(
            id=str(uuid.uuid4()),
            device=d.id,
            project=p,
            task="task",
            actor="actor",
            agent="codex",
            action="read",
            file="sample.txt",
            prompt="summarize",
            expires=int(time.time()) + 600,
        )
        self.enterContext(patch.object(Run, "launch", spawn))

    def test_denial_and_restart(self):
        self.c.accept({"request": self.r})
        with patch.object(business, "verify_person", return_value=False):
            self.assertEqual(self.c.dispatch("hub_review", dict(id=self.r["id"]))["code"], "denied")
        self.assertFalse(self.c.live())
        self.c.accept({"request": dict(self.r, id="another")})
        self.c.shutdown()
        restored = Connector(self.home)
        self.assertEqual(restored.device.id, self.r["device"])
        self.assertFalse(restored.policy.enabled)
        self.assertFalse(restored.policy.pending)
        self.assertIn("failed", restored.audit.history())
        self.assertIn("denied", restored.audit.history())

    def test_controls(self):
        c = self.c
        c.accept({"request": self.r})
        key = self.r["id"]
        self.assertEqual(
            c.dispatch("hub_review", dict(id=key, seconds=300))["code"], "session_scope_unavailable"
        )
        with patch.object(business, "verify_person", return_value=True):
            c.dispatch("hub_review", dict(id=key))
        self.assertTrue(c.live())
        c.accept({"pause": key})
        self.assertEqual(c.run.state, "paused")
        c.accept({"resume": key})
        self.assertEqual(c.run.state, "running")
        c.accept({"stop": key})
        self.assertFalse(c.live())
        self.assertEqual(c.run.state, "stopped")

    def test_session_lease(self):
        c = self.c
        req = dict(self.r, session=str(uuid.uuid4()))
        c.accept({"request": req})
        with patch.object(business, "verify_person", return_value=True):
            c.dispatch("hub_review", dict(id=req["id"], seconds=300))
        c.run.stop()
        deadline = c.lease[1]
        c.accept({"request": dict(req, id="two")})
        self.assertTrue(c.live())
        self.assertEqual(c.lease[1], deadline)
        c.run.stop()
        c.accept({"request": dict(req, id="three", session=str(uuid.uuid4()))})
        self.assertFalse(c.live())
        c.lease = (c.lease[0], time.time() - 1)
        c.tick()
        c.accept({"request": dict(req, id="four")})
        self.assertFalse(c.live())
        c.dispatch("hub_revoke", {})
        self.assertFalse(c.policy.enabled)
        self.assertFalse(c.policy.pending)
        self.assertFalse(c.policy.grants)

    def test_reconnect(self):
        c = self.c
        c.accept({"request": self.r})
        c.device.post.side_effect = ConnectionError()
        with self.assertRaises(ConnectionError):
            c.exchange()
        batch = c.device.post.call_args.args[1]
        self.assertTrue(batch["events"])
        c.device.post.side_effect = None
        c.device.post.return_value = {"device": c.device.id, "ack": [e["event"] for e in batch["events"]]}
        c.exchange()
        self.assertEqual(c.device.post.call_args.args[1], batch)
        self.assertNotIn("待同步", c.audit.history())
        c.device.post.side_effect = PermissionError()
        c.exchange()
        self.assertEqual(c.state, "revoked")
        self.assertFalse(c.pairing.exists())
        self.assertFalse(c.policy.enabled)
