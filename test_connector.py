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
from witchup_vault.connector import ACTIONS, Connector
from witchup_vault.device import Device, Project
from witchup_vault.execution import Run


def spawn(run):
    run.spawn([sys._base_executable, "-c", "import time;time.sleep(60)"], "")


def legacy_fixture(c, origin, project, root):
    # Simulate a pre-P13 installation without exposing a pairing command.
    p = Project.select(project, root)
    d = Device(origin)
    payload = json.dumps([d.origin, d.id, p.key, str(p.root), p.identity]).encode()
    c.config.write_bytes(win32crypt.CryptProtectData(payload, None, None, None, None, 1))
    d._token = "z" * 43
    d.remember(c.pairing)
    c.configure(d, p)
    return d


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
        d = legacy_fixture(c, "https://hub.example", p, str(root))
        d.post = Mock()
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

    def test_legacy_session_never_proves_trust(self):
        req = dict(self.r, session=str(uuid.uuid4()))
        self.c.accept({"request": req, "trusted_execution": req["id"]})
        self.assertFalse(self.c.live())
        self.assertEqual(
            self.c.dispatch("hub_review", {"id": req["id"], "seconds": 900})["code"],
            "session_scope_unavailable",
        )
        self.c.dispatch("hub_revoke", {})
        self.assertFalse(self.c.policy.pending)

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
                        "session_id": str(uuid.uuid4()),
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
        self.original_post = Device.post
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

    def test_no_pairing_commands(self):
        self.assertTrue({"hub_prepare", "hub_pair"}.isdisjoint(ACTIONS))
        self.assertFalse(hasattr(Device, "pair"))

    def test_old_config_and_mismatch(self):
        self.write(Native=str(uuid.uuid4()))
        self.assertFalse(self.connect()["ok"])
        self.write(Origin="https://other.example")
        self.assertFalse(self.connect()["ok"])
        legacy_fixture(self.c, **self.args)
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

    def prepare_scope(self, temporary=False):
        self.write()
        self.assertTrue(self.connect()["online"])
        self.enterContext(patch.object(Run, "launch", spawn))
        self.enterContext(patch("witchup_vault.connector.codex"))
        self.verify = self.enterContext(patch.object(business, "verify_person", return_value=True))
        root = Path(self.args["root"])
        docs = root / "docs"
        docs.mkdir()
        (docs / "a.txt").write_text("a")
        (docs / "b.txt").write_text("b")
        (docs / "unsafe.txt").write_text("password=example")
        (root / "outside.txt").write_text("outside")
        self.session = str(uuid.uuid4())
        args = {"directory": str(docs), "mode": "device"}
        if temporary:
            args.update(mode="session", seconds=900, session=self.session)
        self.assertTrue(self.c.dispatch("hub_scope", args)["ok"])
        self.req = {
            "device": self.key,
            "project": self.args["project"],
            "session": self.session,
            "actor": "actor",
            "task": "review",
            "agent": "codex",
            "action": "read",
            "file": "docs/a.txt",
            "prompt": "read",
            "expires": int(time.time()) + 1800,
        }

    def send(self, marker=True, **changes):
        request = dict(self.req, id=str(uuid.uuid4()))
        request.update(changes)
        result = {"device": self.key, "request": request, "ack": []}
        if marker:
            result["trusted_execution"] = request["id"] if marker is True else marker

        def sync(endpoint, body):
            result["ack"] = [row["event"] for row in body["events"]]
            return result

        self.post.side_effect = sync
        self.c.exchange()
        return request

    def test_scope_and_cross_chat(self):
        self.prepare_scope()
        for marker in (False, "wrong"):
            self.send(marker)
            self.assertFalse(self.c.live())
        for fields in (
            {"session": None},
            {"file": "outside.txt"},
            {"file": "docs/unsafe.txt"},
            {"file": "../a.txt"},
            {"prompt": "password=example"},
        ):
            self.send(**fields)
            self.assertFalse(self.c.live())
        first = self.send()
        self.assertTrue(self.c.live())
        self.c.run.stop()
        self.send(**first)
        self.assertFalse(self.c.live())
        self.c.shutdown()
        self.c = Connector(self.c.home)
        self.addCleanup(self.c.shutdown)
        self.assertFalse(self.c.status()["online"])
        self.send(session=str(uuid.uuid4()), file="docs/b.txt", prompt="summarize", task="other")
        self.assertTrue(self.c.live())
        self.assertIn("device_scope", self.c.audit.history())
        self.verify.assert_called_once()
        self.c.dispatch("hub_revoke", {})
        self.assertFalse(self.c.live())
        self.assertFalse(self.c.scope_file.exists())

    def test_temporary(self):
        self.prepare_scope(True)
        self.assertFalse(self.c.scope_file.exists())
        self.send(session=str(uuid.uuid4()))
        self.assertFalse(self.c.live())
        self.send(session=None)
        self.assertFalse(self.c.live())
        deadline = self.c.lease[1]
        self.send()
        self.assertTrue(self.c.live())
        self.assertEqual(self.c.policy.grants[self.c.run.r.id].until, deadline)
        with patch.object(time, "time", return_value=deadline + 1):
            self.c.tick()
        self.assertFalse(self.c.live())
        self.send()
        self.assertFalse(self.c.live())

    def test_interruption_and_revocation(self):
        self.prepare_scope()
        self.send()
        self.post.side_effect = ConnectionError
        with self.assertRaises(ConnectionError):
            self.c.exchange()
        self.assertFalse(self.c.live())
        self.assertFalse(self.c.status()["online"])
        self.send(False)
        self.assertFalse(self.c.live())
        self.send()
        self.assertTrue(self.c.live())
        self.post.side_effect = PermissionError
        self.c.exchange()
        self.assertEqual(self.c.state, "revoked")
        self.assertFalse(self.c.live())
        self.assertFalse(self.c.scope_file.exists())

    def test_scope_denies_wrong_identity(self):
        self.prepare_scope()
        for change in (
            {"device": str(uuid.uuid4())},
            {"project": str(uuid.uuid4())},
            {"agent": "other"},
            {"action": "write"},
            {"expires": 1},
        ):
            with self.assertRaises(PermissionError):
                self.send(**change)
            self.assertFalse(self.c.live())

    def test_owner_denial_and_explicit_scope(self):
        self.write()
        self.connect()
        self.enterContext(patch("witchup_vault.connector.codex"))
        args = {"directory": self.args["root"], "mode": "session", "seconds": 900}
        self.assertEqual(self.c.dispatch("hub_scope", args)["code"], "invalid_scope")
        with patch.object(business, "verify_person", return_value=False):
            args.update(mode="device", seconds=0)
            self.assertEqual(self.c.dispatch("hub_scope", args)["code"], "denied")
        self.assertFalse(self.c.scope_file.exists())
        self.assertFalse(self.c.policy.enabled)

    def test_http_loss_stops_work(self):
        for status in (401, 403, 410):
            with self.subTest(status=status), patch("witchup_vault.device.HTTPSConnection") as conn:
                conn.return_value.getresponse.return_value.status = status
                with self.assertRaises(PermissionError):
                    self.original_post(Device(self.args["origin"]), "sync", {})
