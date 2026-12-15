"""Per-user Vault local JSON API. No pickle, network listener or GUI dependency."""

import base64
import hashlib
import json
import msvcrt
import os
import secrets
import subprocess
import sys
import threading
import time
import uuid
from multiprocessing.connection import Client, Listener
from pathlib import Path

import win32crypt

from . import core, business, edits, connector
from .catalog import Catalog, Cancelled, database
from .engine import DATA, safe

ENDPOINT = DATA / "endpoint.json"
LIMIT = 1024 * 1024


def result(code="ok", **fields):
    return dict(ok=code == "ok", code=code, **fields)


def snapshot():
    for filename in ("latest.json", "last-good.json"):
        data = core.load(filename, {})
        if valid(data):
            return data
    return {}


def valid(data):
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("now"), (float, int))
        or not isinstance(data.get("disks"), list)
        or not all(k in data for k in ("files", "growth", "model", "scan_id", "dupes", "apps", "jobs"))
    ):
        return False
    return all(
        isinstance(d, dict)
        and {"root", "rows", "summary", "free"} <= d.keys()
        and isinstance(d["summary"], list)
        and len(d["summary"]) == 9
        for d in data["disks"]
    )


def summary(data):
    if not data:
        return {"available": False, "message": "尚无可用快照，请指定范围扫描"}
    return dict(
        available=True,
        id=data["scan_id"],
        created=data["now"],
        age_seconds=max(0, int(time.time() - data["now"])),
        roots=[d["root"] for d in data["disks"]],
    )


def audit(action, **info):
    with (DATA / "service.jsonl").open("a", encoding="utf8") as f:
        f.write(json.dumps(dict(at=time.time(), action=action, **info)) + "\n")


def publish(address):
    key = secrets.token_bytes(32)
    blob = win32crypt.CryptProtectData(key, None, None, None, None, 1)
    core.save(ENDPOINT.name, dict(address=address, key=base64.b64encode(blob).decode()))
    return key


def call(action, **args):
    try:
        ep = core.load(ENDPOINT.name, {})
        address = ep["address"]
        if not address.startswith(PIPE):
            return result("invalid_endpoint")
        key = win32crypt.CryptUnprotectData(base64.b64decode(ep["key"]), None, None, None, 1)[1]
        with Client(address, family="AF_PIPE", authkey=key) as conn:
            conn.send_bytes(json.dumps(dict(action=action, **args)).encode())
            if not conn.poll(75):
                return result("timeout")
            return json.loads(conn.recv_bytes(LIMIT))
    except Exception:
        return result("offline")


PIPE = r"\\.\pipe\witchup-vault-" + hashlib.sha256(str(DATA).casefold().encode()).hexdigest()[:20]


class Service:
    def __init__(self):
        self.stopping = False
        self.cancel = threading.Event()
        self.worker = None
        self.jobs = core.load("jobs.json", {})
        if not isinstance(self.jobs, dict):
            self.jobs = {}
        self.lock = threading.RLock()
        self.data = summary(snapshot())
        self.full = core.load("counts.json", {}).get("full", 0)
        for job in self.jobs.values():
            if job["state"] == "running":
                job["state"] = "interrupted"
        db = database()
        db.close()

    def save(self):
        core.save("jobs.json", self.jobs)

    def scan(self, job, opts):
        started = time.monotonic()
        metrics = job["metrics"]
        db = None
        try:
            db = database()
            listing = Catalog(db, job["mode"] == "full", self.cancel, metrics)
            with db:
                data = core.scan(
                    opts, lambda msg: job.update(message=msg), self.cancel.is_set, listing.listing
                )
                db.execute(
                    "INSERT INTO snapshots VALUES(?,?,?,?,?)",
                    (
                        data["scan_id"],
                        data["now"],
                        json.dumps(opts["disks"]),
                        job["mode"],
                        json.dumps(metrics),
                    ),
                )
            core.save("last-good.json", data)
            self.data = summary(data)
            state = "done"
            job["snapshot"] = self.data.copy()
        except (Cancelled, InterruptedError):
            state = "cancelled"
        except Exception as exc:
            state = "failed"
            job["error"] = type(exc).__name__
        finally:
            if db is not None:
                db.close()
        with self.lock:
            job.update(state=state, seconds=round(time.monotonic() - started, 3))
            self.save()
            audit("scan_end", id=job["id"], state=state, metrics=metrics)

    def dispatch(self, action, **args):
        if self.data["available"]:
            self.data["age_seconds"] = max(0, int(time.time() - self.data["created"]))
        active = self.worker and self.worker.is_alive()
        if action in ("health", "status", "capabilities"):
            return result(
                pid=os.getpid(),
                version=1,
                full_scans=self.full,
                snapshot=self.data,
                running=[k for k, j in self.jobs.items() if j["state"] == "running"],
                actions=[
                    *business.ACTIONS,
                    *edits.ACTIONS,
                    *connector.ACTIONS,
                    "hub_connect",  # CLI orchestrates the native session
                    "status",
                    "health",
                    "capabilities",
                    "snapshot",
                    "scan",
                    "job",
                    "cancel",
                    "startup",
                    "revoke",
                    "stop",
                ],
            )
        if action in connector.ACTIONS:
            return self.hub.dispatch(action, args)
        if action in edits.ACTIONS:
            return edits.dispatch(action, args)
        if action in business.ACTIONS:
            return business.dispatch(action, args)
        if action == "snapshot":
            return result(snapshot=self.data)
        if action == "stop":
            if active:
                return result("busy")
            self.stopping = True
            return result()
        if action == "startup":
            if type(args.get("enable")) is not bool:
                return result("invalid_request")
            from .services import startup

            startup(args["enable"])
            audit("startup", enabled=args["enable"])
            return result(enabled=args["enable"])
        jid = args.get("id")
        if action in ("job", "cancel"):
            job = self.jobs.get(jid)
            if not job:
                return result("unknown_job")
            if action == "cancel" and job["state"] == "running":
                self.cancel.set()
                audit("cancel", id=jid)
            return result(job=job)
        if action != "scan":
            return result("unknown_action")
        if "project" in args:
            if "options" in args or "roots" in args:
                return result("invalid_scope")
            args["roots"] = [str(business.scope(args))]
        roots = args.get("roots", [])
        if not isinstance(roots, list) or len(roots) > 32:
            return result("invalid_scope")
        opts = dict(
            disks=roots,
            models=False,
            session=False,
            deep=False,
            mb=16,
            flows=[],
            roots=[],
            hash_models=False,
            online=False,
        )
        opts.update(args.get("options", {}))
        if not opts["disks"] and not (opts["models"] or opts["session"]):
            return result("invalid_scope")
        for root in opts["disks"]:
            if (
                not isinstance(root, str)
                or not Path(root).drive
                or not Path(root).drive.endswith(":")
                or root.startswith(("\\\\", "//"))
                or not safe(Path(root))
                or not Path(root).is_dir()
            ):
                return result("invalid_scope")
        opts["disks"] = [str(Path(r)) for r in opts["disks"]]
        mode = args.get("mode", "incremental")
        if mode not in ("full", "incremental"):
            return result("invalid_mode")
        jid = jid or uuid.uuid4().hex
        if not isinstance(jid, str) or len(jid) > 80:
            return result("invalid_id")
        digest = hashlib.sha256(json.dumps([mode, opts], sort_keys=True).encode()).hexdigest()
        if jid in self.jobs:
            j = self.jobs[jid]
            return result(job=j) if j["digest"] == digest else result("id_conflict")
        if active:
            return result("busy")
        self.cancel.clear()
        if mode == "full":
            self.full += 1
            core.save("counts.json", {"full": self.full})
        metrics = dict(checked=0, enumerated_dirs=0, reused_dirs=0, changed=0, removed=0, unreadable=0)
        job = dict(id=jid, mode=mode, state="running", digest=digest, metrics=metrics)
        self.jobs[jid] = job
        self.save()
        audit("scan_start", id=jid, mode=mode, full=self.full)
        self.worker = threading.Thread(target=self.scan, args=(job, opts))
        self.worker.start()
        return result(job=job)


def serve():
    DATA.mkdir(parents=True, exist_ok=True)
    with (DATA / "writer.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return
        service = Service()
        service.hub = connector.Connector(DATA / "hub")
        service.hub.start()
        address = PIPE + "-" + secrets.token_hex(16)
        with Listener(address, family="AF_PIPE") as listener:
            from multiprocessing.connection import deliver_challenge, answer_challenge

            key = publish(address)
            audit("started", pid=os.getpid())
            while not service.stopping:
                try:
                    with listener.accept() as conn:
                        deadline = threading.Timer(5, conn.close)
                        deadline.start()
                        try:
                            deliver_challenge(conn, key)
                            answer_challenge(conn, key)
                        finally:
                            deadline.cancel()
                        if not conn.poll(5):
                            continue
                        try:
                            req = json.loads(conn.recv_bytes(LIMIT))
                            with service.lock:
                                if req.get("action") == "revoke":
                                    key = publish(address)
                                    audit("revoke")
                                    reply = result()
                                else:
                                    reply = service.dispatch(**req)
                                payload = json.dumps(reply).encode()
                        except Exception:
                            payload = json.dumps(result("invalid_request")).encode()
                        conn.send_bytes(
                            payload if len(payload) <= LIMIT else b'{"ok":false,"code":"too_large"}'
                        )
                except (EOFError, OSError, PermissionError):
                    continue
                except Exception as exc:
                    audit("connection_failed", reason=type(exc).__name__)
        service.hub.shutdown()
        ENDPOINT.unlink(missing_ok=True)
        audit("stopped")


def ensure():
    reply = call("health")
    if reply["ok"]:
        return reply
    cmd = [sys.executable]
    if not getattr(sys, "frozen", False):
        cmd.append(str(Path(__file__).parent.parent / "start.py"))
    subprocess.Popen(
        cmd + ["--service"],
        env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"},
        creationflags=subprocess.CREATE_NO_WINDOW,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(100):
        time.sleep(0.1)
        reply = call("health")
        if reply["ok"]:
            break
    return reply


def gui_scan(opts, status, stop):
    reply = call("scan", options=opts)
    while reply["ok"]:
        job = reply["job"]
        if job["state"] == "done":
            data = snapshot()
            if data.get("scan_id") != job["snapshot"]["id"]:
                raise RuntimeError("快照已更换，请刷新")
            return data
        if job["state"] != "running":
            raise RuntimeError(job.get("error", job["state"]))
        status(job.get("message", "正在扫描") + " · " + str(job["metrics"]["checked"]))
        time.sleep(0.3)
        reply = call("cancel" if stop() else "job", id=job["id"])
    raise RuntimeError(reply["code"])


def main():
    try:
        action = sys.argv[1]
        args = (
            json.loads(sys.stdin.buffer.read(LIMIT + 1) if sys.argv[2] == "-" else sys.argv[2])
            if len(sys.argv) > 2
            else {}
        )
        if action == "hub_pair":
            import getpass

            if "code" in args or not sys.stdin.isatty():
                return 1
            args["code"] = getpass.getpass("Owner pairing code: ")
        if action == "hub_connect":
            from .consent import connect
            reply = connect(call, **args)
        elif action == "hub_scope" and args.get("mode") == "session":
            from .consent import scope
            info = call("hub_status")
            if not info.get("unified") or not info.get("online") or "session" in args:
                return 1
            try:
                current = scope(info["device"], info["use_device_flag"], info["project"])
            except (OSError, KeyError, ValueError, subprocess.SubprocessError):
                reply = result("session_scope_unavailable")
            else:
                reply = call(action, session=current["session"], **args)
        elif action == "restart":
            reply = call("stop")
            if reply["ok"]:
                for _ in range(100):
                    if not ENDPOINT.exists():
                        break
                    time.sleep(0.05)
            if reply["code"] in ("ok", "offline"):
                reply = ensure()
        else:
            reply = ensure() if action == "start" else call(action, **args)
    except (ValueError, TypeError, IndexError):
        reply = result("invalid_request")
    print(json.dumps(reply, ensure_ascii=True))
    return 0 if reply["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
