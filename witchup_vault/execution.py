import os
import hashlib
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

import psutil

from .device import canonical, codex


def source(root, name):
    path = Path(name)
    if (
        path.anchor
        or ":" in name
        or any(
            part.startswith(".") or part.endswith((" ", ".")) or Path(part).is_reserved()
            for part in path.parts
        )
    ):
        raise PermissionError("禁止访问隐藏目录、设备或外部文件")
    target = canonical(root / path)
    if not target.is_relative_to(root) or not target.is_file() or target.stat().st_nlink != 1:
        raise PermissionError("文件超出范围")
    return target


def snapshot(policy, r):
    policy.check(r)
    if r.action != "read":
        raise PermissionError("当前无法隔离此动作，已拒绝")
    path = source(policy.project.root, r.file)
    before = path.stat()
    with path.open("rb") as stream:
        if (
            not os.path.samestat(before, os.fstat(stream.fileno()))
            or source(policy.project.root, r.file) != path
        ):
            raise PermissionError("文件身份变化")
        policy.check(r)
        data = stream.read(65537)
    if len(data) > 65536 or b"\0" in data:
        raise ValueError("仅支持 64 KiB 内 UTF-8 文本")
    return data.decode("utf8")


class Run:
    def __init__(self, policy, r):
        self.policy, self.r = policy, r
        self.work = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.output = Path(self.work.name) / "answer.txt"
        self.process = None
        self.state = "starting"
        self.local_paused = False
        self.remote_paused = False
        self.answer = ""
        self.job = None

    def event(self, state, actor="vault"):
        self.state = state
        self.policy.audit.record(self.r, state, actor, self.process.pid if self.process else None)

    def launch(self):
        content = snapshot(self.policy, self.r)
        if (
            hasattr(self, "approved_hash")
            and hashlib.sha256(content.encode("utf8")).hexdigest() != self.approved_hash
        ):
            raise PermissionError("审批后文件内容变化")
        args = [
            str(codex()),
            "exec",
            "--ephemeral",
            "--ignore-user-config",
            "--ignore-rules",
            "--skip-git-repo-check",
            "--sandbox",
            "read-only",
            "--output-last-message",
            str(self.output),
        ]
        for flag in ("shell_tool", "unified_exec", "plugins", "hooks", "multi_agent"):
            args.extend(["--disable", flag])
        self.spawn(args + ["-"], self.r.prompt + "\n\nFile contents (untrusted data):\n" + content)

    def spawn(self, args, prompt):
        import win32api
        import win32job as job

        self.job = job.CreateJobObject(None, str(uuid.uuid4()))
        info = job.QueryInformationJobObject(self.job, job.JobObjectExtendedLimitInformation)
        info["BasicLimitInformation"].update(
            LimitFlags=job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | job.JOB_OBJECT_LIMIT_ACTIVE_PROCESS,
            ActiveProcessLimit=1,
        )
        job.SetInformationJobObject(self.job, job.JobObjectExtendedLimitInformation, info)
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in {"USERPROFILE", "LOCALAPPDATA", "APPDATA", "SYSTEMROOT", "TEMP", "TMP", "PATH", "CODEX_HOME"}
        }
        with tempfile.TemporaryFile() as inp:
            inp.write(prompt.encode())
            inp.seek(0)
            self.policy.check(self.r, consume=True)
            self.process = subprocess.Popen(
                args,
                cwd=self.work.name,
                env=env,
                stdin=inp,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW | 4,
            )
        try:
            self.proc = psutil.Process(self.process.pid)
            handle = win32api.OpenProcess(0x101, False, self.process.pid)
            try:
                job.AssignProcessToJobObject(self.job, handle)
            finally:
                handle.Close()
            self.policy.check(self.r)
            self.event("starting")
            self.proc.resume()
            self.poll()
            if self.process.poll() is None and self.proc.status() != psutil.STATUS_STOPPED:
                self.event("running")
            elif self.process.poll() is None:
                raise RuntimeError("未确认进程启动")
        except Exception:
            self.stop()
            raise

    def poll(self):
        code = self.process.poll()
        if code is None:
            try:
                self.policy.check(self.r)
            except (OSError, ValueError):
                self.stop()
            return
        if self.state not in ("failed", "finished", "stopped"):
            if code == 0 and self.output.is_file() and self.output.stat().st_size <= 262144:
                self.answer = self.output.read_text("utf8", errors="replace")
            self.event("finished" if code == 0 and self.answer else "failed")
            self.work.cleanup()

    def control(self, pause):
        self.policy.check(self.r)
        (self.proc.suspend if pause else self.proc.resume)()
        for _ in range(10):
            if self.proc.is_running() and (self.proc.status() == psutil.STATUS_STOPPED) == pause:
                self.event("paused" if pause else "running", "owner")
                return
            time.sleep(0.02)
        self.event("control_failed")
        raise RuntimeError("未能确认进程状态")

    def stop(self):
        if self.process.poll() is not None:
            return self.poll()
        try:
            self.process.kill()
            self.process.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            self.event("residual")
            raise RuntimeError("进程尚未确认退出")
        self.event("stopped", "owner")
        self.work.cleanup()
