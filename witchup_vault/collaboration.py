from .theme import BG, FONT, MUTED, ACCENT
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from .desktop_status import DesktopStatus
from .device import Device, Project, codex
from .execution import Run
from .permissions import ACTIONS, Permissions, Request


class Collaboration(DesktopStatus):
    def __init__(self, app):
        self.app = app
        self.window = self.device = self.policy = self.run = self.audit = None
        self.status = "未连接"
        self.results = queue.Queue()
        self.waiting = False
        self.online_until = 0
        self.next = 0
        self.summary = tk.StringVar(value="AI 关闭")
        self.indicator = ttk.Button(
            app.header, textvariable=self.summary, command=self.open, style="On.TButton"
        )
        self.indicator.pack(side="right", padx=8)
        self.init_status()
        if not app.testing:
            app.w.after(500, self.tick)

    def alive(self):
        if self.service is not None:
            return bool(
                self.run
                and self.run.state in ("running", "paused", "starting", "residual", "control_failed")
            )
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
                parent=self.window if self.window and self.window.winfo_viewable() else self.app.w,
            )
        self.refresh()

    def sync_skill(self):
        from .skill import sync_skill

        if not messagebox.askokcancel(
            "Witchup Skill",
            "从本机 Hub CLI 安装或更新 ~/.agents/skills/witchup。"
            "已知旧版将备份并停用，手改文件保留。此操作不改变设备授权。",
            parent=self.window,
        ):
            return
        self.skill_button.state(["disabled"])
        results = queue.Queue()

        def poll():
            try:
                ok, message = results.get_nowait()
            except queue.Empty:
                self.window.after(100, poll)
                return
            self.skill_button.state(["!disabled"])
            show = messagebox.showinfo if ok else messagebox.showwarning
            show("Witchup Skill", message, parent=self.window)

        threading.Thread(target=lambda: results.put(sync_skill()), daemon=True).start()
        poll()

    def open(self):
        if self.window:
            self.window.deiconify()
            self.window.lift()
            self.refresh()
            return
        from .sync import Audit

        if self.service is None and not self.audit:
            self.audit = Audit()
        w = self.window = tk.Toplevel(self.app.w)
        w.title("Witchup Vault · 本机协作与权限中心")
        w.geometry("880x590")
        w.minsize(round(720 * self.app.ui_scale), round(460 * self.app.ui_scale))
        w.bind("<Escape>", lambda event: w.withdraw())
        w.configure(bg=BG)
        w.protocol("WM_DELETE_WINDOW", w.withdraw)
        head = ttk.Frame(w, padding=(20, 16))
        head.pack(fill="x")
        ttk.Label(head, text="执行与权限", font=(FONT, 16, "bold")).pack(side="left")
        self.skill_button = ttk.Button(head, text="安装或更新 Witchup Skill", command=self.sync_skill)
        self.skill_button.pack(side="left", padx=12)
        ttk.Label(head, textvariable=self.summary, foreground=ACCENT).pack(side="right")
        from . import launcher

        integrations = ttk.Frame(w, padding=(20, 0, 20, 10))
        integrations.pack(fill="x")
        label = ttk.Label(integrations)
        label.pack(side="left")

        def refresh():
            state = launcher.status()
            label.configure(text=f"终端启动器 · {state}")
            apply.configure(state="normal" if state == launcher.MISSING and consent.get() else "disabled")

        def register():
            if consent.get():
                result = launcher.register()
                consent.set(False)
                refresh()
                if result != launcher.READY:
                    messagebox.showwarning("终端启动器", f"{result}。请检查 CLI 或手动运行 witchup register-uri。", parent=w)

        consent = tk.BooleanVar(master=w, value=False)
        ttk.Checkbutton(integrations, text="允许当前用户通过链接打开 Witchup", variable=consent,
                        command=refresh).pack(side="left", padx=10)
        apply = ttk.Button(integrations, text="注册启动器", command=register)
        apply.pack(side="left")
        ttk.Button(integrations, text="刷新", command=refresh).pack(side="right")
        refresh()
        self.connect_bar = ttk.Frame(w, padding=(20, 0, 20, 12))
        self.connect_bar.pack(fill="x")
        ttk.Label(
            w,
            text="仅向 Hub 回传必要标识、Agent 可用性、状态与时间。文件和提示词经批准后发送至 Codex 模型服务。",
            foreground=MUTED,
            wraplength=665,
        ).pack(side="bottom", fill="x", padx=20, pady=12)
        self.control_bar = ttk.Frame(w, padding=(20, 6))
        self.control_bar.pack(side="bottom", fill="x")
        self.decision_bar = ttk.Frame(w, padding=(20, 6))
        self.decision_bar.pack(side="bottom", fill="x")
        from .theme import text_view

        self.details = text_view(
            w, margin=20, wrap="word", relief="flat", padx=18, pady=15, spacing3=5, height=6
        )

        self.details.tag_configure("section", foreground=ACCENT, font=(FONT, 11, "bold"), spacing1=8)
        self.actions_key = None
        self.refresh()

    def paused(self):
        return bool(
            self.alive() and (self.run.local_paused or self.run.remote_paused or self.run.state == "paused")
        )

    def execution_label(self):
        if not self.run:
            return "无执行"
        run = self.run
        if run.state == "residual":
            return "停止未确认"
        if self.paused():
            source = "本机" if run.local_paused else "Hub" if run.remote_paused else ""
            return source + "已暂停" + (" · 控制失败" if run.state == "control_failed" else "")
        return {
            "running": "运行中",
            "starting": "启动中",
            "finished": "已完成",
            "failed": "执行失败",
            "control_failed": "控制失败",
            "stopped": "已停止",
        }.get(run.state, run.state)

    def controls_for(self, r):
        policy = self.policy
        run = self.run
        active = bool(self.alive())
        paused = self.paused()
        if self.service is None and not self.audit:
            from .sync import Audit

            self.audit = Audit()
        saved = self.service is None and self.pairing.exists()
        allowed = self.can_approve(r)
        key = (
            self.service is not None,
            self.status,
            bool(self.device),
            saved,
            bool(policy),
            bool(policy and policy.enabled),
            r,
            active,
            paused,
            bool(run and run.state == "residual"),
            bool(run and run.answer),
            bool(policy and policy.grants),
            allowed,
        )
        if self.actions_key == key:
            return
        self.actions_key = key
        top, approval, controls = self.connect_bar, self.decision_bar, self.control_bar
        for bar in (top, approval, controls):
            for child in bar.winfo_children():
                child.destroy()

        def add(bar, name, fn, style="TButton"):
            ttk.Button(bar, text=name, command=lambda: self.safe(fn), style=style).pack(
                side="left", padx=(0, 7)
            )

        if self.service is not None:
            return self.service_controls(add, r)
        if not self.device:
            if saved:
                add(top, "恢复连接", self.restore, "Go.TButton")
        elif not policy:
            add(top, "选择可信仓库", self.bind, "Go.TButton")
        elif not policy.enabled:
            add(top, "启用 Codex", self.enable, "Go.TButton")
        add(top, "AI 活动记录", self.history)
        if self.device or saved:
            add(top, "撤权并解绑", self.confirm_disconnect, "Danger.TButton")
        if r:
            add(approval, "拒绝", lambda: self.review(r, None))
            if allowed:
                for text, seconds in [("仅本次", 0), ("限时 5 分钟", 300), ("限时 15 分钟", 900)]:
                    add(
                        approval,
                        text,
                        lambda t=seconds: self.review(r, t),
                        "Go.TButton" if not seconds else "TButton",
                    )
        if active:
            if run.state != "residual":
                add(controls, "恢复" if paused else "暂停", lambda: self.control(not paused))
            add(controls, "停止执行", self.stop, "Danger.TButton")
        if policy and policy.grants:
            add(controls, "撤销并停止", self.revoke, "Danger.TButton")
        if run and run.answer:
            add(controls, "查看本机结果", self.answer)

    def can_approve(self, r):
        return bool(
            r
            and r.action == "read"
            and not self.alive()
            and self.status == "在线"
            and self.policy
            and self.policy.enabled
            and time.monotonic() < self.online_until
            and time.time() < r.expires
        )

    def review(self, request, seconds):
        if request != self.pending():
            raise ValueError("请求已变化，请重新核对。")
        if self.service is not None:
            if seconds is None:
                return self.query("hub_deny", id=request.id)
            if seconds != 0 or not self.can_approve(request):
                raise ValueError("请求未就绪，请重新核对。")
            return self.query("hub_review", id=request.id)
        self.decide(seconds)

    def confirm_disconnect(self):
        if messagebox.askyesno(
            "撤权并解绑",
            "停止本机执行，拒绝待处理请求并删除保存的配对？未同步记录将仅保留在本机。",
            parent=self.window,
        ):
            self.disconnect()

    def dialog(self, title, body):
        win = tk.Toplevel(self.window)
        win.title(title)
        win.bind("<Escape>", lambda event: win.destroy())
        from .theme import text_view

        box = text_view(win, relief="flat", padx=16, pady=10, wrap="word")

        box.insert("end", body)
        box.configure(state="disabled")

    def history(self):
        if self.service is not None:
            return self.query("hub_history")
        self.dialog("本机活动 · 最近 500 条", self.audit.history())

    def answer(self):
        if self.service is not None and self.run:
            return self.query("hub_result", id=self.run.r.id)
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

    def bind(self):
        if not self.device or self.policy:
            raise ValueError("请先恢复连接，变更仓库需解绑")
        key = simpledialog.askstring("项目", "Hub 项目标识", parent=self.window)
        if not key:
            return
        path = filedialog.askdirectory(
            parent=self.window if self.window and self.window.winfo_viewable() else self.app.w,
            mustexist=True,
        )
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
                parent=self.window if self.window and self.window.winfo_viewable() else self.app.w,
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
                self.app.message.set("Codex 已启动 · " + r.task)

    def control(self, pause):
        if self.service is not None and self.run:
            return self.query("hub_control", id=self.run.r.id, command="pause" if pause else "resume")
        if self.alive():
            self.run.control(pause)
            self.run.remote_paused = False
            self.run.local_paused = pause

    def stop(self):
        if self.service is not None and self.run:
            return self.query("hub_control", id=self.run.r.id, command="stop")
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
        if self.service is not None:
            return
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
        self.status = "未连接"

    def refresh(self):
        p = self.policy
        d = self.device
        r = self.pending()
        run = self.run
        status = self.execution_label() if run else ("AI 已启用" if p and p.enabled else "AI 关闭")
        if self.service is not None and not self.alive():
            status = "Codex 已启用" if p and p.enabled else "Codex 未启用" if p else "状态未知"
        task = f" · {run.r.task[:16]}" if self.alive() else ""
        summary = f"{self.status} · {status}{task} · 待批 {len(p.pending) if p else 0}"
        if len(summary) > 56:
            summary = f"{self.status} · {status} · 待批 {len(p.pending) if p else 0}"
        if self.summary.get() != summary:
            self.summary.set(summary)
            problem = run and run.state in ("failed", "control_failed", "residual")
            self.indicator.configure(
                style="Danger.TButton" if problem else "Go.TButton" if r or self.alive() else "On.TButton"
            )
        stop = self.app.stop_button
        if self.alive():
            if not stop.winfo_manager():
                stop.pack(side="right")
        else:
            stop.pack_forget()
        self.app.update_inbox()
        if self.app.tray and self.app.tray.title != summary:
            self.app.tray.title = summary
        if not self.window or self.window.state() == "withdrawn":
            return
        self.controls_for(r)
        if self.service is not None:
            lines = self.service_lines()
        else:
            lines = self.legacy_lines(d, p)
        if run:
            a = run.r
            lines.extend(
                [
                    "",
                    f"最近执行  ·  {a.actor} / {a.task} / {a.id}  PID {run.process.pid if run.process else '-'}  {self.execution_label()}",
                    f"{run.policy.device.origin} · {run.policy.project.root} · Codex · {a.file!r} · 无文件修改",
                ]
            )
        if run and run.state == "residual":
            lines.append("还未确认进程退出。请重试停止，不要把该任务视为已结束。")
        if run and run.state == "control_failed":
            lines.append("控制请求未生效。请核对本机状态，本机暂停只能在此恢复。")
        if r:
            lines.extend(
                [
                    "",
                    f"待审批  ·  {r.actor} / {r.task} / {r.id}",
                    f"{ACTIONS[r.action]}  {r.file!r}  截止 {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(r.expires))}",
                    f"来自 Hub 的提示  {r.prompt!r}",
                ]
            )
            lines.append("批准仅适用于当前请求。")
            if not self.can_approve(r):
                lines.append(
                    "当前动作不受支持，只能拒绝。"
                    if r.action != "read"
                    else "已有执行，请等待结束或停止。"
                    if self.alive()
                    else "需要有效的在线确认。请检查连接和请求期限。"
                )
        body = "\n".join(lines)
        if body != getattr(self, "last", None):
            self.details.configure(state="normal")
            self.details.delete("1.0", "end")
            for line in lines:
                tag = "section" if line.startswith(("设备连接", "本机 Agent", "待审批", "最近执行")) else ""
                self.details.insert("end", line + "\n", tag)
            if r:
                loc = self.details.search("待审批", "1.0")
                if loc:
                    self.details.yview(loc)
            self.details.configure(state="disabled")
            self.last = body

    def tick(self):
        self.app.w.after(500, self.tick)
        if self.service is not None:
            return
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
                        from .workspace import HOME

                        if self.app.page == HOME:
                            self.app.pick = "request"
                        else:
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

    def legacy_lines(self, d, p):
        try:
            agent = str(codex())
        except ValueError as e:
            agent = str(e)
        lines = [
            "设备连接",
            f"Hub  ·  {d.origin}    {d.name} / {d.id}" if d else "后台尚未连接 Hub。",
        ]
        if not d:
            lines.append("让 Codex 用 vault hub_connect 检查已有统一设备。磁盘管理可独立使用。")
        lines.extend(["", "本机 Agent", f"Codex  ·  {agent}"])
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
        return lines
