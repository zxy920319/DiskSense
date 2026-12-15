"""Outbound Hub v1 client owned by the background service, independent of Tk."""

import json
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import win32crypt

from . import business, consent, edits
from .device import Device, Project, codex
from .execution import Run
from .permissions import Permissions, Request
from .sync import Audit

ACTIONS = (
    "hub_check",
    "hub_attach",
    "hub_prepare",
    "hub_pair",
    "hub_status",
    "hub_enable",
    "hub_review",
    "hub_deny",
    "hub_control",
    "hub_revoke",
    "hub_disconnect",
    "hub_result",
)


class Connector:
    def __init__(self, home):
        self.home = Path(home)
        self.home.mkdir(exist_ok=True, parents=True)
        self.config = self.home / "connector.dpapi"
        self.pairing = self.home / "pair.dpapi"
        self.audit = Audit(self.home / "events.sqlite")
        self.lock = threading.RLock()
        self.closed = threading.Event()
        self.device = self.policy = self.project = self.run = None
        self.online_until = 0
        self.state = "unpaired"
        self.lease = None
        self.sessions = {}
        self.hashes = {}
        if self.config.exists():
            try:
                origin, device, key, path, identity, *bundle = json.loads(
                    win32crypt.CryptUnprotectData(self.config.read_bytes(), None, None, None, 1)[1]
                )
                project = Project.select(key, path)
                if [list(v) for v in project.identity] != identity:
                    raise ValueError
                d = Device(origin)
                d.id = device
                if bundle:
                    if len(bundle) != 1 or type(bundle[0]) is not bool or self.pairing.exists():
                        raise ValueError
                    d = consent.restore(origin, device, bundle[0])
                elif self.pairing.exists():
                    d = Device.restore(self.pairing)
                    if d.id != device or d.origin != origin:
                        raise ValueError
                self.configure(d, project)
                self.recover()
            except Exception:
                self.state = "recovery_required"

    def configure(self, d, p):
        self.device = d
        self.project = p
        self.policy = Permissions(d, p, self.audit)
        self.state = "connecting" if d._token else "prepared"

    def recover(self):
        # A previous Job Object closes with its service. Never relaunch old requests.
        with self.audit.db() as db:
            rows = db.execute(
                """SELECT execution,task,project,action,state FROM events WHERE device=?
                AND rowid IN (SELECT max(rowid) FROM events GROUP BY device,execution)""",
                (self.device.id,),
            ).fetchall()
        for execution, task, project, action, state in rows:
            if state in (
                "requested",
                "once",
                "timed",
                "starting",
                "running",
                "paused",
                "control_failed",
                "residual",
            ):
                r = SimpleNamespace(
                    device=self.device.id, id=execution, task=task, project=project, action=action
                )
                self.audit.record(r, "failed", "vault")

    def live(self):
        return bool(self.run and self.run.process and self.run.process.poll() is None)

    def shutdown(self):
        with self.lock:
            self.closed.set()
            if self.live():
                self.run.stop()
            self.lease = None

    def forget(self):
        self.lease = None
        self.sessions.clear()
        self.hashes.clear()
        if self.policy:
            self.policy.enabled = False
            for key in list(self.policy.pending):
                self.policy.decide(key, None)
            for key in list(self.policy.grants):
                self.policy.revoke(key)
        if self.live():
            self.run.stop()
        self.run = None

    def status(self):
        return business.reply(
            state=self.state,
            unified=hasattr(self.device, "separate"),
            use_device_flag=getattr(self.device, "separate", False),
            manage=self.device.origin + "/owner/" if self.device else None,
            device=self.device.id if self.device else None,
            project=self.project.key if self.project else None,
            online=time.monotonic() < self.online_until,
            enabled=bool(self.policy and self.policy.enabled),
            pending=[
                dict(vars(r), fingerprint=business.digest(vars(r))) for r in self.policy.pending.values()
            ]
            if self.policy
            else [],
            execution=self.run.r.id if self.run else None,
            execution_state=self.run.state if self.run else None,
            lease_until=self.lease[1] if self.lease else None,
        )

    def attach(self, action, a):
        p = Project.select(consent.uid(a["project"]), a["root"])
        address = consent.origin(a["origin"])
        if self.pairing.exists() or (
            self.config.exists()
            and (self.project != p or not hasattr(self.device, "separate") or self.device.origin != address)
        ):
            return business.reply("already_configured")
        if action == "hub_check":
            return self.status()
        key, separate = a["device"], a["separate"]
        if type(separate) is not bool:
            return business.reply("wrong_device")
        if self.device:
            if self.device.id != key or self.device.separate != separate:
                return business.reply("wrong_device")
            if not self.device._token:
                return business.reply("revoked")
            d = self.device
        else:
            try:
                d = consent.restore(address, key, separate)
            except Exception:
                return business.reply("vault_device_unavailable")
        try:
            if self.device:
                self.exchange()
                if not d._token:
                    return business.reply("revoked")
            else:
                result = d.post("sync", {"device": key, "project": p.key, "agents": [], "events": []})
                if result.get("device") != key or result.get("ack") != []:
                    return business.reply("sync_mismatch")
        except PermissionError:
            return business.reply("revoked")
        except Exception:
            return business.reply("sync_unavailable", required="/api/vault/v1/sync")
        if not self.device:
            payload = json.dumps([address, key, p.key, str(p.root), p.identity, separate]).encode()
            with self.config.open("xb") as f:
                f.write(win32crypt.CryptProtectData(payload, None, None, None, None, 1))
            self.configure(d, p)
            self.recover()
            self.online_until = time.monotonic() + 12
            self.state = "online"
        return self.status()

    def dispatch(self, action, a):
        with self.lock:
            if action == "hub_status":
                return self.status()
            if action in ("hub_check", "hub_attach"):
                return self.attach(action, a)
            if action == "hub_prepare":
                p = Project.select(str(uuid.UUID(a["project"])), a["root"])
                d = Device(a["origin"])
                if self.config.exists():
                    if self.project == p and self.device.origin == d.origin:
                        return self.status()
                    return business.reply("already_configured")
                payload = json.dumps([d.origin, d.id, p.key, str(p.root), p.identity]).encode()
                with self.config.open("xb") as f:
                    f.write(win32crypt.CryptProtectData(payload, None, None, None, None, 1))
                self.configure(d, p)
                return self.status()
            if action == "hub_disconnect":
                self.forget()
                self.pairing.unlink(missing_ok=True)
                self.config.unlink(missing_ok=True)
                self.device = self.project = self.policy = self.run = None
                self.state = "unpaired"
                self.online_until = 0
                return self.status()
            if not self.device:
                return business.reply("unpaired")
            if action == "hub_pair":
                if hasattr(self.device, "separate") or self.device._token or self.pairing.exists():
                    return business.reply("already_paired")
                if a["origin"] != self.device.origin or a["device"] != self.device.id:
                    return business.reply("wrong_device")
                self.device.pair(a["code"])
                self.device.remember(self.pairing)
                self.state = "connecting"
                return self.status()
            if action == "hub_revoke":
                self.forget()
                return self.status()
            if action == "hub_result":
                if not self.run or self.run.r.id != a["id"]:
                    return business.reply("not_found")
                return business.reply(state=self.run.state, answer=self.run.answer)
            if action == "hub_control":
                if not self.live() or self.run.r.id != a["id"]:
                    return business.reply("not_running")
                cmd = a["command"]
                if cmd == "stop":
                    self.run.stop()
                elif cmd in ("pause", "resume"):
                    self.run.control(cmd == "pause")
                    self.run.local_paused = cmd == "pause"
                    self.run.remote_paused = False
                else:
                    return business.reply("invalid_command")
                return self.status()
            if not self.device._token or time.monotonic() >= self.online_until:
                return business.reply("offline")
            if action == "hub_enable":
                codex()
                if Project.select(self.project.key, self.project.root) != self.project:
                    return business.reply("conflict")
                self.policy.enabled = True
                return self.status()
            r = self.policy.pending.get(a["id"])
            if not r:
                return business.reply("not_pending")
            if action == "hub_deny":
                self.policy.decide(r.id, None)
                return self.status()
            if action != "hub_review" or self.live():
                return business.reply("busy")
            seconds = a.get("seconds", 0)
            if seconds not in (0, 300, 900):
                return business.reply("invalid_duration")
            if seconds and not self.sessions.get(r.id):
                return business.reply("session_scope_unavailable")
            # Verify outside this lock so that revocation and stop remain effective.
            policy = self.policy
            self.hashes[r.id] = edits.read(self.project.root, r.file)["sha256"]
            message = f"Vault → Codex · {self.device.origin} · {r.project} · {r.file} · {seconds}s · {business.digest(vars(r))[:12]}"
        approved = business.verify_person(message)
        with self.lock:
            if (
                self.policy is not policy
                or policy.pending.get(r.id) != r
                or time.monotonic() >= self.online_until
            ):
                return business.reply("stale_request")
            if not approved:
                policy.decide(r.id, None)
                return business.reply("denied")
            self.launch(r, seconds)
            return self.status()

    def scope(self, r):
        return (
            self.device.origin,
            r.device,
            r.project,
            r.actor,
            self.sessions.get(r.id),
            r.task,
            r.agent,
            r.action,
            r.file,
            r.prompt,
            self.hashes.get(r.id),
        )

    def launch(self, r, seconds):
        try:
            if r.action != "read" or not self.policy.enabled:
                raise PermissionError
            # Reuse the local sensitive text policy before invoking the Codex sandbox.
            if edits.read(self.project.root, r.file)["sha256"] != self.hashes[r.id]:
                raise PermissionError
            self.policy.decide(r.id, seconds)
            if seconds:
                self.lease = (self.scope(r), self.policy.grants[r.id].until)
            self.run = Run(self.policy, r)
            self.run.approved_hash = self.hashes[r.id]
            self.run.launch()
        except Exception:
            self.lease = None
            self.policy.pending.pop(r.id, None)
            self.policy.grants.pop(r.id, None)
            self.audit.record(r, "failed", "vault")
            raise

    def accept(self, response):
        stop = response.get("stop")
        if stop in self.policy.pending:
            self.policy.decide(stop, None)
        if self.live():
            run = self.run
            if stop == run.r.id:
                run.stop()
            elif response.get("pause") == run.r.id:
                if run.local_paused:
                    run.event("control_failed")
                elif not run.remote_paused:
                    run.control(True)
                    run.remote_paused = True
            elif response.get("resume") == run.r.id:
                if run.remote_paused and not run.local_paused:
                    run.control(False)
                    run.remote_paused = False
                else:
                    run.event("control_failed")
        payload = response.get("request")
        if payload and self.policy.enabled and payload.get("id") != stop:
            payload = dict(payload)
            session = payload.pop("session", None)
            if session:
                session = str(uuid.UUID(session))
            r = Request(**payload)
            if r.action != "read":
                raise PermissionError
            self.policy.offer(r)
            if self.policy.pending.get(r.id) != r:
                return
            self.sessions[r.id] = session
            if session and self.lease:
                self.hashes[r.id] = edits.read(self.project.root, r.file)["sha256"]
            if (
                session
                and not self.live()
                and self.lease
                and self.scope(r) == self.lease[0]
                and time.time() < self.lease[1]
            ):
                deadline = self.lease[1]
                self.launch(r, 0)
                self.policy.grants[r.id].until = min(self.policy.grants[r.id].until, deadline)

    def tick(self):
        with self.lock:
            if self.run and self.run.process and self.run.state not in ("stopped", "finished", "failed"):
                self.run.poll()
            if self.lease and time.time() >= self.lease[1]:
                self.lease = None
            if self.policy:
                for k, g in list(self.policy.grants.items()):
                    if g.until <= time.time():
                        self.policy.grants.pop(k, None)
                for k in list(self.sessions):
                    if k not in self.policy.pending and k not in self.policy.grants:
                        self.sessions.pop(k, None)
                        self.hashes.pop(k, None)
                for r in list(self.policy.pending.values()):
                    if time.time() >= r.expires:
                        self.policy.expire(r)
            if self.online_until and time.monotonic() >= self.online_until:
                self.lease = None
                if self.live():
                    self.run.stop()

    def exchange(self):
        with self.lock:
            d, p = self.device, self.policy
            if not d or not d._token:
                return
        try:
            response = self.audit.exchange(d, p)
        except PermissionError:
            with self.lock:
                if d is self.device:
                    self.forget()
                    d._token = None
                    self.online_until = 0
                    self.pairing.unlink(missing_ok=True)
                    self.state = "revoked"
            return
        with self.lock:
            if self.closed.is_set() or d is not self.device:
                return
            self.online_until = time.monotonic() + 12
            self.state = "online"
            self.accept(response)

    def loop(self):
        delay = 1
        while not self.closed.is_set():
            try:
                self.exchange()
                delay = 3
            except Exception:
                with self.lock:
                    self.state = "offline"
                delay = min(30, delay * 2)
            self.closed.wait(delay)

    def supervise(self):
        while not self.closed.wait(0.4):
            try:
                self.tick()
            except Exception:
                with self.lock:
                    self.lease = None
                    self.state = "control_error"
                    if self.policy:
                        self.policy.enabled = False

    def start(self):
        for task in (self.loop, self.supervise):
            threading.Thread(target=task, daemon=True).start()
