from unittest import TestCase
from unittest.mock import patch
import time
import test_business
from witchup_vault import business, edits, core


class TestEdits(TestCase):
    def setUp(self):
        test_business.TestBusiness.setUp(self)
        self.names = ["a.txt", "b.txt"]
        self.old = b"hello\r\n"
        for name in self.names:
            (self.folder / name).write_bytes(self.old)
        self.changes = {"a.txt": "new\n", "b.txt": "second\n"}

    def call(self, action, **kw):
        return self.send(action, project="example", **kw)

    def plan(self):
        analysis = self.call("analyze", files=self.names)
        with patch.object(business, "verify_person", return_value=True):
            result = self.call("edit_preview", id=analysis["analysis"], changes=self.changes)
        self.assertIn("-hello", result["diffs"]["a.txt"])
        return result["plan"]

    def test_select(self):
        with patch.object(core, "history", return_value=([], [])), patch.object(core, "migrate"):
            self.call("scan")
            self.service.worker.join(10)
        page = self.call("analyze", directory=".", type="txt", limit=1)
        self.assertEqual(page["next_offset"], 1)
        self.assertNotIn("text", page["items"][0])
        self.assertEqual(self.call("analyze", type="txt")["duplicate_groups"], 1)
        self.assertEqual(self.call("analyze", type="txt", offset=1)["lines"], 1)
        with patch.object(business, "verify_person", return_value=False):
            self.assertEqual(self.call("analyze", files=self.names, contents=True)["code"], "denied")
        (self.folder / "large.txt").write_bytes(b"x" * 65537)
        self.assertFalse(self.call("analyze", files=["large.txt"])["ok"])

    def test_guards(self):
        (self.root / "outside.txt").write_bytes(self.old)
        (self.folder / "secrets.json").write_text("{}")
        (self.folder / "example.txt").write_text("password=forbidden")
        (self.folder / ".env").write_text("x")
        for name in [
            "../outside.txt",
            "secrets.json",
            "example.txt",
            ".env",
            str(self.root / "outside.txt"),
            "a.txt:stream",
        ]:
            self.assertFalse(self.call("analyze", files=[name])["ok"], name)
        key = self.plan()
        with patch.object(business, "verify_person", return_value=False):
            self.assertEqual(self.call("edit_apply", id=key)["code"], "denied")
        with patch.object(edits.time, "time", return_value=time.time() + 1800):
            self.assertEqual(self.call("edit_apply", id=key)["code"], "expired_or_invalid")
        (self.folder / "b.txt").write_text("user change")
        self.assertEqual(self.call("edit_apply", id=key)["code"], "conflict")
        self.assertEqual((self.folder / "a.txt").read_bytes(), self.old)

    def test_partial(self):
        key = self.plan()
        original = edits.replace

        def fail(root, item, undo):
            if item["name"] == "b.txt" and not undo:
                raise OSError("injected failure")
            original(root, item, undo)

        with (
            patch.object(business, "verify_person", return_value=True),
            patch.object(edits, "replace", fail),
        ):
            self.assertEqual(self.call("edit_apply", id=key)["state"], "rolled_back")
        for name in self.names:
            self.assertEqual((self.folder / name).read_bytes(), self.old)

    def test_roundtrip(self):
        key = self.plan()
        with patch.object(business, "verify_person", return_value=True):
            for _ in range(2):
                self.assertEqual(self.call("edit_apply", id=key)["state"], "applied")
            self.assertEqual(self.call("edit_status", id=key)["state"], "applied")
            for name in self.names:
                self.assertEqual((self.folder / name).read_bytes(), self.changes[name].encode())
            self.assertEqual(self.call("edit_rollback", id=key)["state"], "rolled_back")
        for name in self.names:
            self.assertEqual((self.folder / name).read_bytes(), self.old)
        self.assertNotIn(self.old, edits.journal(key).read_bytes())

    def test_interrupted_recovery(self):
        key = self.plan()
        record = edits.load(key)
        record["state"] = "applying"
        edits.persist(record)
        edits.replace(self.folder, record["files"][0], False)
        with patch.object(business, "verify_person", return_value=True):
            self.assertEqual(self.call("edit_rollback", id=key)["state"], "rolled_back")
        self.assertEqual((self.folder / "a.txt").read_bytes(), self.old)
