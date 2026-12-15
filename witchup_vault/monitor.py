from .background import gui_scan
import collections
import datetime
import os
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

import pystray

from . import Studio
from . import ops as o
from . import projects as pj
from . import services as sv
from .core import scan
from .engine import DATA, size
from .theme import PANEL
from .widgets import confirm, icon


class Monitor:
    def map_page(self, parent=None):
        host = parent if parent is not None else self.body
        disks = self.snapshot.get("disks", [])
        if not disks:
            return self.info("请先扫描至少一个磁盘。")
        if parent is None:
            self.info("面积代表逻辑大小。点击色块进入目录，右键返回上层。未展开包含直属文件和小目录。")
        bar = ttk.Frame(host)
        bar.pack(fill="x")
        select = tk.StringVar(value=disks[0]["root"])
        pos = []
        ttk.Combobox(
            bar, textvariable=select, values=[d["root"] for d in disks], state="readonly", width=18
        ).pack(side="left")
        title = tk.StringVar()
        crumb = ttk.Label(bar, textvariable=title, width=1)
        canvas = tk.Canvas(host, width=1, height=1, bg=PANEL, highlightthickness=0)
        canvas.pack(fill="both", expand=True, pady=8)
        tip = tk.StringVar()
        ttk.Label(host, textvariable=tip, width=1).pack(side="bottom", fill="x", before=canvas)
        colors = ["#494fa6", "#236b72", "#775496", "#765332", "#345d88", "#526181", "#326959", "#784569"]

        selection = [0]
        visible = []

        def move(step):
            if not visible:
                return
            canvas.itemconfigure("area", outline="", width=1)
            selection[0] = (selection[0] + step) % len(visible)
            tag, path, n = visible[selection[0]]
            canvas.itemconfigure(tag + "-area", outline="white", width=2)
            tip.set(f"{size(n)}  ·  {path}")

        def enter(p):
            selection[0] = 0
            tip.set("点击或按方向键选择，Enter 进入，退格返回")
            pos.append(p)
            draw()

        def back(*_):
            if len(pos) > 1:
                selection[0] = 0
                pos.pop()
                draw()

        def draw(*_):
            visible.clear()
            canvas.delete("all")
            if not pos:
                return
            p = pos[-1]
            items = next(d["rows"] for d in disks if d["root"] == select.get())
            total = next(r[1] for r in items if r[0] == p)
            groups = collections.Counter()
            for r in items:
                x = Path(r[0])
                if x != Path(p) and x.parent == Path(p) and r[1]:
                    groups[str(x)] = r[1]
            pairs = groups.most_common(65)
            other = total - sum(n for path, n in pairs)
            if other > 0:
                pairs.append(("", other))
            title.set(p[:68] + "    " + size(total))
            if not pairs:
                canvas.create_text(12, 12, anchor="nw", text="该层没有可展示的占用", fill="white")
                return

            def tile(items, x, y, w, h):
                if not items or w <= 2 or h <= 2:
                    return
                if len(items) > 1:
                    n = sum(m for _, m in items)
                    k = 1
                    left = items[0][1]
                    while k < len(items) - 1 and left < n * 0.5:
                        left += items[k][1]
                        k += 1
                    f = left / n
                    if w >= h:
                        tile(items[:k], x, y, w * f, h)
                        tile(items[k:], x + w * f, y, w * (1 - f), h)
                    else:
                        tile(items[:k], x, y, w, h * f)
                        tile(items[k:], x, y + h * f, w, h * (1 - f))
                    return
                path, n = items[0]
                tag = "b" + str(pairs.index(items[0]))
                text = Path(path).name if path else "未展开"
                canvas.create_rectangle(
                    x + 1,
                    y + 1,
                    x + w - 1,
                    y + h - 1,
                    fill=colors[pairs.index(items[0]) % len(colors)] if path else "#50626d",
                    outline="",
                    tags=(tag, "area", tag + "-area"),
                )
                if w > 74 and h > 44:
                    canvas.create_text(
                        x + 9,
                        y + 7,
                        text=text[: max(3, int(w / 14) - 1)] + "\n" + size(n),
                        anchor="nw",
                        fill="white",
                        tags=tag,
                    )
                canvas.tag_bind(
                    tag, "<Enter>", lambda e: tip.set((path or p + " / 未展开") + "  " + size(n))
                )
                if path:
                    visible.append((tag, path, n))
                    canvas.tag_bind(tag, "<Button-1>", lambda e: enter(path))

            tile(pairs, 0, 0, canvas.winfo_width(), canvas.winfo_height())
            if canvas.focus_get() == canvas:
                move(0)

        def reset(*_):
            pos.clear()
            enter(select.get())

        ttk.Button(bar, text="上层", command=back).pack(side="right")
        crumb.pack(side="left", fill="x", expand=True, padx=8)
        canvas.bind("<Configure>", draw)
        canvas.bind("<Button-3>", back)
        canvas.configure(takefocus=True)
        for key, direction in [("Up", -1), ("Down", 1), ("Left", -1), ("Right", 1)]:
            canvas.bind("<" + key + ">", lambda e, d=direction: move(d))
        canvas.bind(
            "<Return>", lambda e: enter(visible[selection[0] % len(visible)][1]) if visible else None
        )
        canvas.bind("<BackSpace>", back)
        canvas.bind("<FocusIn>", lambda e: move(0))
        canvas.bind("<FocusOut>", lambda e: canvas.itemconfigure("area", outline="", width=1))
        select.trace_add("write", reset)
        reset()

    def schedule(self):
        self.info(
            "启用后在本程序运行期间执行。每日巡检会扫描 C 盘、会话和已保存的模型目录，生成日、周、月报。自动回收仅针对已登记并核验的工作树。"
        )
        prefs = {}
        for name, title in [
            ("daily", "每天定时扫描及检查已登记工作树"),
            ("monitor", "每两分钟记录模型文件使用与应用活动"),
            ("alerts", "监测 C 盘可用空间和 24 小时增长"),
            ("auto_sessions", "定时扫描后隔离 7 天闲置会话的可重建 Python 缓存"),
            ("expiry", "每日永久清除已隔离满 30 天的文件"),
            ("startup", "Windows 登录时启动后台服务"),
        ]:
            prefs[name] = tk.BooleanVar(value=o.pref(name, False))
            ttk.Checkbutton(self.body, text=title, variable=prefs[name]).pack(anchor="w", pady=4)
        values = {}
        for k, title, default in [
            ("hour", "每天整点（0–23，本地时间）", 10),
            ("limit", "低于以下可用空间提醒（GiB）", 100),
            ("delta", "一天内空间减少提醒（GiB）", 20),
        ]:
            f = ttk.Frame(self.body)
            f.pack(fill="x", pady=3)
            ttk.Label(f, text=title, width=34).pack(side="left")
            values[k] = tk.StringVar(value=str(o.pref(k, default)))
            ttk.Entry(f, textvariable=values[k], width=9).pack(side="left")

        def apply():
            try:
                opts = {k: int(v.get()) for k, v in values.items()}
                if not 0 <= opts["hour"] <= 23 or min(opts["limit"], opts["delta"]) < 1:
                    raise ValueError("无效时间或容量")
                opts.update({k: v.get() for k, v in prefs.items()})
                if any(
                    opts[k] and not o.pref(k, False)
                    for k in ("expiry", "auto_sessions", "startup", "daily")
                ):
                    if not confirm(
                        "保存巡检",
                        "启用下列选项。请核对上方选择，已过期的隔离文件在启用到期清除后可能立即永久删除。\n"
                        + ", ".join(k for k in prefs if opts[k]),
                        "启用",
                    ):
                        return
                if opts["startup"] != o.pref("startup", False):
                    sv.startup(opts["startup"])
                for k, v in opts.items():
                    o.setting(k, v)
                o.audit("巡检设置", "", opts)
                self.next_alert = 0
                self.message.set("已保存巡检设置。")
            except Exception as e:
                messagebox.showerror("未保存", str(e))

        def reports_dir():
            p = DATA / "reports"
            p.mkdir(parents=True, exist_ok=True)
            os.startfile(str(p))

        self.buttons(
            [
                ("保存设置", apply),
                ("立即生成报表", lambda: self.report()),
                ("打开报表目录", reports_dir),
                ("缩到托盘", self.minimize),
            ]
        )
        self.info("日程错过后在当天首次启动时补跑。关闭窗口后文件服务继续运行，定时巡检仍需托盘。")

    def report(self):
        if not self.snapshot:
            return self.show("扫描设置")
        self.message.set("已生成日、周、月报 " + sv.reports(self.snapshot)[0])

    def notify(self, msg):
        self.message.set(msg)
        o.audit("提醒", "C:", msg)
        if self.tray:
            try:
                self.tray.notify(msg, "Witchup Vault")
            except Exception:
                pass
        else:
            messagebox.showwarning("Witchup Vault", msg)

    def tick(self):
        self.w.after(1200, self.tick)
        while not self.notifications.empty():
            event = self.notifications.get()
            if event == "ai":
                self.w.deiconify()
                self.ai.open()
            elif event == "show":
                self.w.deiconify()
                self.w.lift()
            elif event == "exit":
                self.quit()
                return
            elif event == "scan" and not self.busy:
                self.start()
        if self.busy:
            return
        now = time.time()
        today = str(datetime.date.today())
        if now < self.next_poll:
            return
        self.next_poll = now + 45
        if o.pref("alerts", False) and now >= self.next_alert:
            self.next_alert = now + 600
            notes = sv.checkspace()
            if notes and now - o.pref("last_alert", 0) > 3600:
                o.setting("last_alert", now)
                self.notify("；".join(notes))
        if o.pref("expiry", False) and o.pref("purged") != today:
            self.task("到期复核", o.expire, lambda _: o.setting("purged", today))
            return
        if (
            o.pref("daily", False)
            and time.localtime().tm_hour >= o.pref("hour", 10)
            and o.pref("ran") != today
        ):
            opts = dict(
                disks=["C:\\"],
                models=bool(Studio.unique(list(map(Path, self.roots)))),
                hash_models=False,
                session=True,
                online=self.opts["online"].get(),
                deep=False,
                mb=16,
                flows=list(self.flows),
                roots=list(self.roots),
            )

            def work():
                d = gui_scan(opts, lambda x: None, lambda: False)
                sv.reports(d)
                pj.automatic(d)
                return d

            def done(d):
                self.snapshot = d
                self.fresh = True
                self.show("空间总览")
                o.audit("巡检完成", "C:", today)

            o.setting("ran", today)
            self.task("定时扫描", work, done)
            return
        if o.pref("monitor", False) and now >= self.next_sample and not self.monitoring:
            self.monitoring = True
            self.next_sample = now + 120
            items = (self.snapshot.get("model") or {}).get("items", [])

            def sample():
                try:
                    self.previous, _ = sv.observe(items, self.previous)
                except Exception as e:
                    o.audit("使用观测失败", "", str(e))
                finally:
                    self.monitoring = False

            threading.Thread(target=sample, daemon=True).start()

    def minimize(self):
        if not self.tray:
            menu = pystray.Menu(
                pystray.MenuItem("AI 协作与停止", lambda: self.notifications.put("ai")),
                pystray.MenuItem(
                    "打开 Witchup Vault", lambda: self.notifications.put("show"), default=True
                ),
                pystray.MenuItem("按当前设置扫描", lambda: self.notifications.put("scan")),
                pystray.MenuItem("退出", lambda: self.notifications.put("exit")),
            )
            self.tray = pystray.Icon("Witchup Vault", icon(), self.ai.summary.get(), menu)

            def run():
                try:
                    self.tray.run()
                except Exception:
                    self.notifications.put("show")
                    self.tray = None

            threading.Thread(target=run, daemon=True).start()
        self.w.withdraw()

    def close_window(self):
        if self.ai.device and self.ai.service is None:
            answer = messagebox.askyesnocancel(
                "本机协作", "是否继续在托盘运行？选择否将停止任务并退出，取消则返回。"
            )
            if answer is None:
                return
            if answer:
                return self.minimize()
        self.quit()

    def quit(self):
        if self.busy:
            return messagebox.showinfo("工作进行中", "请等当前操作完成再退出。")
        if (
            self.ai.service is None
            and self.ai.alive()
            and not messagebox.askyesno("退出", "停止运行中的 Codex 并退出？")
        ):
            return
        try:
            self.ai.disconnect(forget=False)
        except Exception:
            return messagebox.showerror("退出失败", "未确认任务已停止，请检查本机协作窗口。")
        if self.tray:
            self.tray.stop()
        self.w.destroy()
