import time
from dataclasses import dataclass

from .device import Project, identifier

ACTIONS = {
    "read": "将选定文件交给 Codex 分析",
    "write": "修改文件",
    "command": "运行命令",
    "push": "推送 Git 提交",
}


@dataclass(frozen=True)
class Request:
    id: str
    device: str
    project: str
    task: str
    actor: str
    agent: str
    action: str
    file: str
    prompt: str
    expires: int

    def validate(self, device, project):
        for value in (self.id, self.device, self.project, self.task, self.actor):
            identifier(value)
        if (self.device, self.project, self.agent) != (
            device.id,
            project.key,
            "codex",
        ) or self.action not in ACTIONS:
            raise PermissionError("范围不匹配")
        if type(self.expires) != int or not time.time() < self.expires <= time.time() + 3600:
            raise PermissionError("请求已失效")
        if (
            not isinstance(self.prompt, str)
            or not 0 < len(self.prompt) <= 8000
            or not isinstance(self.file, str)
            or not 0 < len(self.file) <= 240
        ):
            raise ValueError("请求格式错误")
        if Project.select(project.key, project.root) != project:
            raise PermissionError("仓库身份变化")


@dataclass
class Grant:
    request: Request
    project: Project
    origin: str
    until: float
    once: bool
    uses: int = 0


class Permissions:
    def __init__(self, device, project, audit):
        self.device = device
        self.project = project
        self.audit = audit
        self.enabled = False
        self.pending = {}
        self.grants = {}

    def offer(self, r):
        if not self.enabled or not self.device._token:
            raise PermissionError("AI 未启用")
        r.validate(self.device, self.project)
        if not self.audit.reserve(r):
            return
        self.pending[r.id] = r

    def expire(self, r):
        self.pending.pop(r.id, None)
        self.audit.record(r, "expired", "vault")

    def decide(self, key, seconds, *, actor="owner"):
        r = self.pending.pop(key)
        if seconds is None:
            self.audit.record(r, "denied", "owner")
            return
        r.validate(self.device, self.project)
        if seconds not in (0, 300, 900):
            raise ValueError("无效期限")
        until = min(r.expires, time.time() + (seconds or 3600))
        grant = Grant(r, self.project, self.device.origin, until, seconds == 0)
        self.audit.record(r, "once" if grant.once else "timed", actor)
        self.grants[key] = grant
        return r

    def check(self, r, consume=False):
        g = self.grants.get(r.id)
        if (
            not self.enabled
            or not self.device._token
            or not g
            or g.request != r
            or g.origin != self.device.origin
            or g.project != self.project
            or time.time() >= g.until
        ):
            raise PermissionError("没有有效本机授权")
        r.validate(self.device, self.project)
        if consume:
            if g.uses:
                raise PermissionError("禁止重放")
            g.uses += 1

    def revoke(self, key):
        g = self.grants.pop(key, None)
        if g:
            self.audit.record(g.request, "revoked", "owner")
