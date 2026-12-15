"""Exercise the actual Windows service, CLI and Tk windows in a disposable checkout."""

import json
import os
import uuid
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil


def exercise(base):
    def cli(action, **args):
        process = subprocess.run(
            [sys.executable, "-m", "witchup_vault.background", action, json.dumps(args)],
            cwd=base,
            capture_output=True,
            timeout=25,
        )
        if not process.stdout:
            raise RuntimeError(process.stderr.decode(errors="replace"))
        return json.loads(process.stdout)

    def finish(jid):
        for _ in range(60):
            item = cli("job", id=jid)["job"]
            if item["state"] != "running":
                return item
        raise TimeoutError(jid)

    def stop():
        assert cli("stop")["ok"]
        for _ in range(100):
            if not (base / "data/endpoint.json").exists():
                time.sleep(0.2)
                return
            time.sleep(0.05)
        raise TimeoutError("shutdown")

    root = base / "sample"
    root.mkdir()
    (root / "sub").mkdir()
    for name in ("delete", "move", "sub/edit"):
        (root / name).write_text("a")
    roots = [str(root)]
    try:
        initial = cli("start")
        assert initial["ok"] and not initial["snapshot"]["available"], initial
        assert cli("start")["pid"] == initial["pid"]
        repo = base / "isolated"
        (repo / ".git").mkdir(parents=True)
        binding = dict(origin="https://hub.example", root=str(repo), project=str(uuid.uuid4()))
        assert "hub_scope" in cli("capabilities")["actions"]
        assert cli("hub_connect", **binding)["code"] == "consent_required"
        assert cli("hub_scope", mode="device", directory=str(repo))["code"] == "unified_device_required"
        assert cli("hub_status")["state"] == "unpaired"
        assert cli("scan", roots=["relative"])["code"] == "invalid_scope"
        assert cli("scan", roots=roots, id="one", mode="full")["ok"]
        job = finish("one")
        assert job["state"] == "done", job
        assert cli("scan", roots=roots, id="one", mode="full")["job"] == job
        assert cli("scan", roots=roots, id="one")["code"] == "id_conflict"
        counts = [cli("health")["full_scans"]]
        for _ in range(3):
            subprocess.run(
                [
                    sys.executable,
                    "-c",
                    """from witchup_vault import hub
import start
original=hub.WitchupVault
def window(root,**kw):
    ui=original(root,**kw)
    assert ui.snapshot and ui.snapshot["disks"]
    root.after(350,ui.close_window)
    return ui
hub.WitchupVault=window
start.main()""",
                ],
                cwd=base,
                check=True,
                timeout=20,
            )
            counts.append(cli("health")["full_scans"])
        endpoint = base / "data/endpoint.json"
        old = endpoint.read_bytes()
        assert cli("hub_status")["state"] == "unpaired"
        assert cli("device")["disks"]
        assert cli("snapshot")["snapshot"]["id"] == job["snapshot"]["id"]
        assert len(cli("files", sort="added", min_size=1)["items"]) == 3
        assert cli("history")["items"][0]["mode"] == "full"
        sample = base / "review"
        sample.mkdir()
        for name in ("one.txt", "two.txt"):
            (sample / name).write_text("sample")
        assert cli("project_save", project="example", root=str(sample))["ok"]
        analysis = cli("analyze", project="example", files=["one.txt", "two.txt"])
        assert analysis["duplicate_groups"] == 1 and analysis["lines"] == 2, analysis
        assert cli("revoke")["ok"]
        fresh = endpoint.read_bytes()
        assert fresh != old
        try:
            endpoint.write_bytes(old)
            assert not cli("health")["ok"]
        finally:
            endpoint.write_bytes(fresh)
        assert cli("health")["ok"]
        stop()
        (root / "delete").unlink()
        (root / "move").rename(root / "moved")
        (root / "added").write_text("new")
        (root / "sub/edit").write_text("changed")
        state = cli("start")
        counts.append(state["full_scans"])
        assert counts == [1] * 5 and state["snapshot"]["id"] == job["snapshot"]["id"], counts
        print("full scan counts (baseline, GUI x3, restart)", counts)
        assert cli("scan", roots=roots, id="delta")["ok"]
        delta = finish("delta")
        print("offline delta", delta["metrics"])
        assert delta["state"] == "done" and delta["metrics"]["reused_dirs"] >= 1, delta
        db = sqlite3.connect(base / "data/inventory.sqlite")
        files = {Path(p).name: n for p, n in db.execute("SELECT path,size FROM files WHERE directory=0")}
        db.close()
        assert files == {"added": 3, "moved": 1, "edit": 7}, files
        proc = psutil.Process(state["pid"])
        print(
            "idle CPU percent", proc.cpu_percent(0.5), "RSS MiB", round(proc.memory_info().rss / 2**20, 1)
        )
        stop()
        (base / "data/latest.json").write_text("{")
        (base / "data/inventory.sqlite").write_bytes(b"bad database" * 500)
        recovered = cli("start")
        assert recovered["snapshot"]["id"] == delta["snapshot"]["id"], recovered
        assert list((base / "data").glob("inventory.sqlite.damaged-*"))
        assert cli("scan", roots=roots, id="recover")["ok"]
        assert finish("recover")["state"] == "done"
        for i in range(5000):
            (root / str(i)).touch()
        subprocess.run(
            [
                sys.executable,
                "-c",
                """from witchup_vault.background import call
import sys
assert call("scan",roots=[sys.argv[1]],id="cancel",mode="full")["ok"]
assert call("job",id="cancel")["job"]["state"]=="running"
assert call("cancel",id="cancel")["ok"]""",
                str(root),
            ],
            cwd=base,
            check=True,
            timeout=10,
        )
        assert finish("cancel")["state"] == "cancelled"
        assert cli("restart")["snapshot"]["id"] == finish("recover")["snapshot"]["id"]
        print("snapshot recovery, cancellation and restart passed")
    finally:
        cli("stop")
        time.sleep(0.5)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder)
        shutil.copytree(
            "witchup_vault", base / "witchup_vault", ignore=shutil.ignore_patterns("__pycache__")
        )
        shutil.copy("start.py", base)
        os.environ["APPDATA"] = str(base / "isolated-appdata")
        exercise(base)
