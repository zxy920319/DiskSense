"""Read the same per-user Hub state as the CLI without opening a second sync loop."""

import queue
import threading
import time
from types import SimpleNamespace
from tkinter import messagebox

from . import background


class DesktopStatus:
    service = None

    def init_status(self):
        self.updates = queue.Queue()
        self.polling = False
        self.poll_started = 0
        self.next_status = 0
        self.command_pending = False
        self.revision = 0
        if not self.app.testing:
            self.service = {"state": "checking"}
            self.status = "正在读取后台"
            self.app.w.after(0, self.poll_status)

    def poll_status(self):
        self.app.w.after(200, self.poll_status)
        while not self.updates.empty():
            rev, action, result = self.updates.get_nowait()
            if action == "hub_status":
                self.polling = False
                if rev == self.revision:
                    self.apply_status(result)
            else:
                self.command_pending = False
                self.next_status = 0
                if not result.get("ok"):
                    messagebox.showerror(
                        "本机协作", "后台操作未完成 · " + result.get("code", "offline"), parent=self.app.w
                    )
                elif action == "hub_result":
                    self.dialog("Codex 输出 · 仅本机可见", result.get("answer", ""))
                elif action == "hub_history":
                    self.dialog("本机活动 · 最近 500 条", result["history"])
        if self.polling and time.monotonic() - self.poll_started > 5 and self.status != "后台不可用":
            self.apply_status({"ok": False})
        if not self.polling and time.monotonic() >= self.next_status:
            self.polling = True
            self.poll_started = time.monotonic()
            self.next_status = time.monotonic() + 1.5
            self.query("hub_status")

    def query(self, action, **args):
        if action != "hub_status":
            if self.command_pending:
                raise ValueError("正在等待后台响应")
            self.command_pending = True
            self.revision += 1
        rev = self.revision

        def worker():
            result = background.call(action, **args)
            self.updates.put((rev, action, result))

        threading.Thread(target=worker, daemon=True).start()

    def apply_status(self, data):
        # A manually restored legacy desktop connection owns its own lifecycle.
        if self.service is None and (self.device or self.waiting):
            return
        if not data.get("ok"):
            data = {"state": "unavailable"}
        if data.get("state") == "unpaired":
            self.online_until = 0
            self.service = None
            self.device = self.policy = self.run = None
            self.status = "未连接"
            self.refresh()
            return
        self.service = data
        self.device = self.policy = self.run = None
        self.online_until = 0
        self.status = {
            "unavailable": "后台不可用",
            "connecting": "正在连接",
            "recovery_required": "连接需要检查",
            "revoked": "授权已失效",
            "control_error": "控制异常",
            "prepared": "等待连接",
        }.get(data["state"], "在线" if data.get("online") else "离线")
        if data.get("device"):
            scope = data.get("read_scope") or {}
            self.device = SimpleNamespace(
                id=data["device"],
                origin=(data.get("manage") or "").removesuffix("/owner/"),
                name="统一设备" if data.get("unified") else "后台设备",
            )
            project = SimpleNamespace(
                key=data.get("project"), root=data.get("root") or scope.get("checkout", "")
            )
            self.policy = SimpleNamespace(
                enabled=data.get("enabled", False),
                project=project,
                grants={},
                pending={r["id"]: SimpleNamespace(**r) for r in data.get("pending", [])},
            )
            if self.status == "在线":
                self.online_until = time.monotonic() + 5
            if data.get("execution"):
                self.run = SimpleNamespace(
                    r=SimpleNamespace(
                        id=data["execution"],
                        task=data.get("task") or data["execution"],
                        file=data.get("file") or "",
                        actor="Codex",
                    ),
                    state=data.get("execution_state"),
                    local_paused=data.get("local_paused", False),
                    remote_paused=data.get("remote_paused", False),
                    process=None,
                    answer=data.get("execution_state") == "finished",
                    policy=SimpleNamespace(device=self.device, project=project),
                )
        self.refresh()

    def hub_info(self):
        if self.service is None:
            if not self.device:
                return "未连接", "通过 Codex 检查已有统一设备，无需配对码。"
            return (
                "已启用 · 仍需逐次审批" if self.policy and self.policy.enabled else "关闭",
                "旧版桌面连接仅支持 Codex 单文件只读分析。",
            )
        if not self.device:
            return "未知", "请检查 Vault 后台。恢复连接后会自动更新状态。"
        if self.status != "在线":
            return "暂不可用", "当前无法复用授权。" + self.status
        scope = self.service.get("read_scope")
        if not self.policy.enabled:
            return "未启用", "设备已连接，尚未启用 Codex 请求。"
        if not scope:
            return "已启用 · 单次确认", "尚未设置可复用的只读目录。"
        mode = "当前会话" if scope.get("session") else "设备授权"
        return f"已启用 · {mode}", "只读目录：" + scope["directory"] + "。范围内的可信请求可复用授权。"

    def service_lines(self):
        mode, detail = self.hub_info()
        lines = ["设备连接", self.status]
        if self.device:
            lines += [
                f"{self.device.name}  ·  {self.device.id}",
                f"Hub  ·  {self.device.origin}",
                f"项目  ·  {self.policy.project.key}",
            ]
        lines += ["", "本机 Agent", "Codex  ·  " + mode, detail]
        if self.service.get("lease_until"):
            lines.append(
                "会话授权截止  ·  "
                + time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.service["lease_until"]))
            )
        return lines

    def service_controls(self, add, request):
        top = self.connect_bar
        if not self.device:
            return
        if self.status == "在线" and not self.policy.enabled:
            add(top, "启用 Codex", lambda: self.query("hub_enable"), "Go.TButton")
        add(top, "AI 活动记录", self.history)
        if self.policy.enabled:
            add(top, "撤销本机执行权限", self.revoke_service, "Danger.TButton")
        if request and self.status == "在线":
            add(self.decision_bar, "拒绝", lambda: self.review(request, None))
            if self.can_approve(request):
                add(self.decision_bar, "仅批准本次", lambda: self.review(request, 0), "Go.TButton")
        if self.alive():
            if self.run.state != "residual":
                paused = self.paused()
                add(self.control_bar, "恢复" if paused else "暂停", lambda: self.control(not paused))
            add(self.control_bar, "停止执行", self.stop, "Danger.TButton")
        if self.run and self.run.answer:
            add(self.control_bar, "查看本机结果", self.answer)

    def revoke_service(self):
        if messagebox.askyesno(
            "撤销本机执行权限", "停止本机执行并清除目录授权？Hub 设备连接将保留。", parent=self.window
        ):
            self.query("hub_revoke")
