import json
import os
import sys
import tempfile
import time
import uuid
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

import win32crypt

from witchup_vault import business, consent
from witchup_vault.connector import Connector
from witchup_vault.device import Device
from witchup_vault.execution import Run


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
        c.dispatch("hub_prepare", {"origin": "https://hub.example", "root": str(root), "project": p})
        d = c.device
        d.post = Mock(return_value={"device": d.id, "token": "z" * 43})
        c.dispatch("hub_pair", {"origin": d.origin, "device": d.id, "code": "x" * 43})
        c.online_until = time.monotonic() + 60
        c.policy.enabled = True
        self.r = {
            "id": str(uuid.uuid4()),
            "device": d.id,
            "project": p,
            "task": "task",
            "actor": "actor",
            "agent": "codex",
            "action": "read",
            "file": "sample.txt",
            "prompt": "summarize",
            "expires": int(time.time()) + 600,
        }
        self.enterContext(patch.object(Run, "launch", spawn))

    def test_denial_and_restart(self):
        self.c.accept({"request": self.r})
        with patch.object(business, "verify_person", return_value=False):
            self.assertEqual(self.c.dispatch("hub_review", {"id": self.r["id"]})["code"], "denied")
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
            c.dispatch("hub_review", {"id": key, "seconds": 300})["code"], "session_scope_unavailable"
        )
        with patch.object(business, "verify_person", return_value=True):
            c.dispatch("hub_review", {"id": key})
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
            c.dispatch("hub_review", {"id": req["id"], "seconds": 300})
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


class Unified(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        (root / ".git").mkdir()
        self.enterContext(patch.dict(os.environ, APPDATA=str(root), CODEX_THREAD_ID=str(uuid.uuid4())))
        self.key = str(uuid.uuid4())
        self.args = {"project": str(uuid.uuid4()), "root": str(root), "origin": "https://hub.example"}
        self.c = Connector(root / "private")
        self.addCleanup(self.c.shutdown)
        self.cli = self.enterContext(
            patch.object(
                consent,
                "broker",
                return_value=json.dumps(
                    {
                        "device_id": self.key,
                        "context": {
                            "project_id": self.args["project"],
                            "unified_device": True,
                            "expires_at": "2099-01-01T00:00:00Z",
                            "project_scopes": {"vault:manage": True},
                        },
                    }
                ),
            )
        )
        self.post = self.enterContext(
            patch.object(Device, "post", return_value={"device": self.key, "ack": []})
        )

    def write(self, separate=False, **changes):
        path = consent.product(self.key, separate)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "Origin": self.args["origin"],
            "Native": self.key,
            "Project": str(uuid.UUID(int=0)),
            "Roots": None,
            "Token": "x" * 43,
        }
        data.update(changes)
        path.write_bytes(win32crypt.CryptProtectData(json.dumps(data).encode(), None, None, None, None, 1))

    def connect(self, **kw):
        return consent.connect(lambda action, **args: self.c.dispatch(action, args), **self.args, **kw)

    def test_device_slot_restart_and_reuse(self):
        self.write(True)
        with patch.object(consent, "initiate") as start:
            for _ in range(2):
                result = self.connect(authorize=True)
                self.assertTrue(result["online"])
                self.assertNotIn("x" * 43, json.dumps(result))
                self.assertTrue(result["use_device_flag"])
                self.assertEqual(self.cli.call_args.args[:2], ("--device", self.key))
                self.c.shutdown()
                self.c = Connector(self.c.home)
                self.addCleanup(self.c.shutdown)
                self.assertFalse(self.c.status()["online"])
            start.assert_not_called()
        self.assertEqual(self.connect(device=str(uuid.uuid4()))["code"], "wrong_device")
        self.assertFalse(self.c.pairing.exists())

    def test_old_config_and_mismatch(self):
        self.write(Native=str(uuid.uuid4()))
        self.assertFalse(self.connect()["ok"])
        self.write(Origin="https://other.example")
        self.assertFalse(self.connect()["ok"])
        self.c.dispatch("hub_prepare", self.args)
        before = self.c.config.read_bytes()
        self.write()
        self.assertEqual(self.connect(authorize=True)["code"], "already_configured")
        self.assertEqual(self.c.config.read_bytes(), before)
        self.post.assert_not_called()

    def test_deny_disconnect_recover(self):
        self.write()
        for error in (PermissionError, ConnectionError):
            self.post.side_effect = error
            self.assertFalse(self.connect()["ok"])
            self.assertFalse(self.c.config.exists())
        self.post.side_effect = None
        self.assertTrue(self.connect()["online"])
        self.post.side_effect = PermissionError
        self.assertFalse(self.connect()["ok"])
        self.assertEqual(self.c.state, "revoked")

    def test_first_consent(self):
        self.assertEqual(self.connect()["code"], "consent_required")
        self.enterContext(patch.object(consent.subprocess, "check_output", return_value=b"main"))
        support = self.enterContext(patch.object(consent, "supported", return_value=False))
        self.assertEqual(self.connect(authorize=True)["code"], "hub_connect_unavailable")
        support.return_value = True
        proc = self.enterContext(
            patch.object(consent.subprocess, "Popen")
        ).return_value.__enter__.return_value
        proc.stdout.readline.return_value = "Codex · https://hub.example · 0123456789ab".encode()
        proc.returncode = 1
        proc.communicate.return_value = (b"", b"timed out")
        self.assertEqual(self.connect(authorize=True)["code"], "consent_timeout")
        proc.communicate.side_effect = KeyboardInterrupt
        self.assertEqual(self.connect(authorize=True)["code"], "cancelled_check_owner_devices")
        proc.communicate.side_effect = None
        proc.communicate.return_value = (b"", b"rejected")
        self.assertEqual(self.connect(authorize=True)["code"], "check_owner_devices")
        self.assertFalse(self.c.config.exists())
        proc.returncode = 0

        def approve(**kw):
            self.write()
            return json.dumps({"device_id": self.key, "use_device_flag": False}), b""

        proc.communicate.side_effect = approve
        self.assertTrue(self.connect(authorize=True)["online"])
        self.assertTrue(self.connect(authorize=True)["online"])
        self.assertEqual(proc.communicate.call_count, 4)
