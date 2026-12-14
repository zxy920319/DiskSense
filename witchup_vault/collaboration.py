import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from .device import Device, Project, codex
from .execution import Run
from .permissions import ACTIONS, Permissions, Request


class Collaboration:
    def __init__(self, app):
        self.app = app
        self.window = self.device = self.policy = self.run = self.audit = None
        self.status = "未配对"
        self.results = queue.Queue()
        self.waiting = False
        self.online_until = 0
        self.next = 0
        self.summary = tk.StringVar(value="AI 关闭")
        ttk.Button(app.top, textvariable=self.summary, command=self.open).pack(side="right")
        if not app.testing:
            app.w.after(500, self.tick)

    def alive(self):
        return self.run and self.run.process and self.run.process.poll() is None

    def safe(self, fn):
        try:
            fn()
        except Exception as e:
            messagebox.showerror(
                "本机协作",
                str(e)
                if isinstance(e, (ValueError, RuntimeError, PermissionError))
                else "操作失败，请检查本机环境与连接",
                parent=self.window,
            )
        self.refresh()

    def open(self):
        if self.window:
            self.window.deiconify()
            self.window.lift()
            return
        from .sync import Audit

        if not self.audit:
            self.audit = Audit()
        w = self.window = tk.Toplevel(self.app.w)
        w.title("Witchup Vault · 本机协作与权限中心")
        w.geometry("920x660")
        w.protocol("WM_DELETE_WINDOW", w.withdraw)
        ttk.Label(w, textvariable=self.summary, padding=10).pack(anchor="w")

        def row(items):
            bar = ttk.Frame(w, padding=5)
            bar.pack(fill="x")
            for title, fn in items:
                ttk.Button(bar, text=title, command=lambda f=fn: self.safe(f)).pack(side="left", padx=3)

        row(
            [
                ("配对 Hub", self.pair),
                ("恢复连接", self.restore),
                ("选择可信仓库", self.bind),
                ("启用 Codex", self.enable),
                ("撤权并解绑", self.disconnect),
                ("活动记录", self.history),
            ]
        )
        self.details = tk.Text(w, wrap="word", padx=14, pady=12, font=("Microsoft YaHei UI", 10))
        self.details.pack(fill="both", expand=True, padx=10)
        row(
            [
                ("拒绝", lambda: self.decide(None)),
                ("仅本次", lambda: self.decide(0)),
                ("5 分钟", lambda: self.decide(300)),
                ("15 分钟", lambda: self.decide(900)),
                ("撤销并停止", self.revoke),
            ]
        )
        row(
            [
                ("暂停", lambda: self.control(True)),
                ("恢复", lambda: self.control(False)),
                ("停止", self.stop),
                ("查看本机结果", self.answer),
            ]
        )
        ttk.Label(
            w,
            text="仅回传设备与项目标识、Agent 可用性、任务和执行编号、状态与时间。不向 Hub 上传文件、路径或结果。自启见管理中心 → 巡检与告警。",
            wraplength=850,
            padding=8,
        ).pack()
        self.refresh()

    def dialog(self, title, body):
        win = tk.Toplevel(self.window)
        win.title(title)
        from tkinter.scrolledtext import ScrolledText

        box = ScrolledText(win, wrap="word")
        box.pack(expand=True, fill="both")
        box.insert("end", body)
        box.configure(state="disabled")

    def history(self):
        self.dialog("本机活动 · 最近 500 条", self.audit.history())

    def answer(self):
        if self.run and self.run.answer:
            self.dialog("Codex 输出 · 仅本机可见", self.run.answer)

    @property
    def pairing(self):
        return self.audit.path.with_name("device.dpapi")

    def restore(self):
        if self.device or self.waiting:
            raise ValueError("请先断开并等待同步结束")
        if not self.pairing.exists():
            raise ValueError("没有保存的配对")
        d = Device.restore(self.pairing)
        if messagebox.askyesno(
            "恢复配对", f"{d.origin} · {d.id}\n仅恢复状态同步，AI 保持关闭。", parent=self.window
        ):
            self.device = d
            self.status = "正在连接"

    def pair(self):
        if self.device or self.waiting:
            raise ValueError("请先解绑并等待同步结束")
        url = simpledialog.askstring("配对", "Hub HTTPS 地址", parent=self.window)
        if not url:
            return
        if self.pairing.exists():
            raise ValueError("请恢复已有连接或先解绑")
        d = Device(url)
        code = simpledialog.askstring(
            "确认配对",
            f"{d.origin}\n本机 {d.name} · {d.id}\n仅配对，不授权执行。请输入一次性配对码",
            show="*",
            parent=self.window,
        )
        if not code:
            return
        d.pair(code)
        self.device = d
        self.status = "已配对"
        if messagebox.askyesno(
            "记住设备",
            "使用 Windows 用户加密保存配对，以便重启后手动恢复并补报？不保存执行授权。",
            parent=self.window,
        ):
            d.remember(self.pairing)

    def bind(self):
        if not self.device or self.policy:
            raise ValueError("请先配对，变更仓库需解绑")
        key = simpledialog.askstring("项目", "Hub 项目标识", parent=self.window)
        if not key:
            return
        path = filedialog.askdirectory(parent=self.window, mustexist=True)
        if path:
            self.policy = Permissions(self.device, Project.select(key, path), self.audit)

    def enable(self):
        if not self.policy:
            raise ValueError("请先选择仓库")
        codex()
        self.policy.enabled = True

    def pending(self):
        return next(iter(self.policy.pending.values()), None) if self.policy else None

    def decide(self, seconds):
        r = self.pending()
        if not r:
            return
        if seconds is not None:
            if self.alive():
                raise ValueError("已有执行进行中")
            if r.action != "read":
                raise ValueError("当前无法约束此动作，只能拒绝")
            if not messagebox.askyesno(
                "确认本次分析",
                f"{r.actor} · {r.task}\n{self.policy.project.root}\n{r.file!r}\n文件全文和任务提示将发送至已有 Codex 模型服务。请确认不含敏感数据。批准后 Hub 可暂停、恢复或停止本次执行；本机暂停只能在本机恢复。",
                parent=self.window,
            ):
                return
            if self.pending() != r:
                return
            if self.status != "在线" or time.monotonic() >= self.online_until:
                raise ValueError("等待 Hub 重新确认在线状态后再执行")
        if self.policy.decide(r.id, seconds):
            if self.run and self.run.process:
                self.run.poll()
            self.run = Run(self.policy, r)
            try:
                self.run.launch()
            except Exception:
                if not self.alive():
                    self.run.work.cleanup()
                    self.run.event("failed")
                raise
            if self.alive():
                self.app.notify("Codex 已启动 · " + r.task)

    def control(self, pause):
        if self.alive():
            self.run.remote_paused = False
            self.run.control(pause)
            self.run.local_paused = pause

    def stop(self):
        if self.alive():
            self.run.stop()

    def revoke(self):
        if self.policy:
            try:
                for key in list(self.policy.grants):
                    self.policy.revoke(key)
            finally:
                self.stop()

    def disconnect(self, forget=True):
        if self.policy:
            self.policy.enabled = False
            self.revoke()
            for key in list(self.policy.pending):
                self.policy.decide(key, None)
        if forget and self.audit:
            self.pairing.unlink(missing_ok=True)
        if self.device:
            self.device._token = None
        self.device = self.policy = None
        self.status = "未配对"

    def refresh(self):
        p = self.policy
        d = self.device
        r = self.pending()
        run = self.run
        summary = f"AI {'开启' if p and p.enabled else '关闭'} · {self.status} · 运行 {int(bool(self.alive()))} · 待批 {len(p.pending) if p else 0}"
        if self.run and self.run.state in ("failed", "control_failed", "residual"):
            summary += " · 执行异常"
        self.summary.set(summary)
        if self.app.tray:
            self.app.tray.title = summary
        if not self.window:
            return
        try:
            agent = str(codex())
        except ValueError as e:
            agent = str(e)
        lines = [
            f"Codex  ·  {agent}",
            f"Hub  ·  {d.origin}    {d.name} / {d.id}" if d else "尚未连接 Hub，恢复连接后需重新授权。",
        ]
        if p:
            lines.extend(
                [
                    f"项目  ·  {p.project.key}    {p.project.root}",
                    "权限来自本机审批，限原请求使用，期限结束自动停止。",
                ]
            )
            for action, label in ACTIONS.items():
                grants = [
                    g for g in p.grants.values() if g.request.action == action and g.until > time.time()
                ]
                lines.append(
                    label
                    + "  ·  "
                    + (
                        "，".join(
                            f"{g.request.task} {'仅本次' if g.once else '限时'} 至 {time.strftime('%H:%M:%S', time.localtime(g.until))} 已用 {g.uses}"
                            for g in grants
                        )
                        or ("未授权" if action == "read" else "不支持，强制拒绝")
                    )
                )
        if run:
            a = run.r
            lines.extend(
                [
                    "",
                    f"最近执行  ·  {a.actor} / {a.task} / {a.id}  PID {run.process.pid if run.process else '-'}  {run.state}",
                    f"{run.policy.device.origin} · {run.policy.project.root} · Codex · {a.file!r} · 无文件修改",
                ]
            )
        if r:
            lines.extend(
                [
                    "",
                    f"待审批  ·  {r.actor} / {r.task} / {r.id}",
                    f"{ACTIONS[r.action]}  {r.file!r}  截止 {time.ctime(r.expires)}",
                    f"来自 Hub 的提示  {r.prompt!r}",
                ]
            )
        body = "\n".join(lines)
        if body != getattr(self, "last", None):
            self.details.configure(state="normal")
            self.details.delete("1.0", "end")
            self.details.insert("end", body)
            self.details.configure(state="disabled")
            self.last = body

    def tick(self):
        self.app.w.after(500, self.tick)
        try:
            if self.run and self.run.process:
                self.run.poll()
            if self.policy:
                for r in list(self.policy.pending.values()):
                    if time.time() >= r.expires:
                        self.policy.expire(r)
            self.sync()
        except Exception:
            self.status = "异常，请检查活动记录"
        self.refresh()

    def remote_control(self, result):
        if not self.alive():
            return
        run = self.run
        if result.get("stop") == run.r.id:
            self.stop()
            return
        try:
            if result.get("pause") == run.r.id:
                if run.local_paused:
                    run.event("control_failed")
                elif run.state != "paused":
                    run.control(True)
                    run.remote_paused = True
                else:
                    run.event("paused")
            elif result.get("resume") == run.r.id:
                if run.state == "paused" and run.remote_paused:
                    run.control(False)
                    run.remote_paused = False
                else:
                    run.event("control_failed")
        except Exception:
            if run.state != "control_failed":
                run.event("control_failed")
            raise

    def sync(self):
        if not self.results.empty():
            d, p, result = self.results.get()
            self.waiting = False
            if d is not self.device or p is not self.policy:
                return
            if isinstance(result, PermissionError):
                self.disconnect()
                self.status = "Hub 已撤销"
            elif isinstance(result, Exception):
                self.status = "离线"
            else:
                self.status = "在线"
                self.online_until = time.monotonic() + 10
                self.remote_control(result)
                if p and result.get("stop") in p.pending:
                    p.decide(result["stop"], None)
                if (
                    p
                    and p.enabled
                    and result.get("request")
                    and result["request"].get("id") != result.get("stop")
                ):
                    before = self.pending()
                    p.offer(Request(**result["request"]))
                    if not before and self.pending():
                        self.app.w.deiconify()
                        self.open()
        if self.device and not self.waiting and time.monotonic() >= self.next:
            d, p = self.device, self.policy
            self.waiting = True
            self.next = time.monotonic() + 4

            def worker():
                try:
                    result = self.audit.exchange(d, p)
                except Exception as e:
                    result = e
                self.results.put((d, p, result))

            threading.Thread(target=worker, daemon=True).start()
