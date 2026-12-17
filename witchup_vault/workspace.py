"""Native navigation and device inbox. No simulated tasks or inferred grants."""

import shutil
import time
import tkinter as tk
from tkinter import ttk
from PIL import ImageTk
from .theme import BG, PANEL, RAIL, FIELD, INK, MUTED, TEAL, ACCENT, SELECT, WARN, FONT, stamp
from .assistant_settings import open_settings
from .widgets import icon
from .permissions import ACTIONS

HOME = "设备收件箱"
GROUPS = {
    HOME: [HOME],
    "磁盘与文件": ["空间总览", "空间地图", "目录与小文件", "文件复核", "增长与趋势", "重复文件"],
    "应用与缓存": ["应用与缓存", "后台运行", "安装清单", "应用复核", "Docker"],
    "清理与恢复": ["清理预览", "隔离与恢复", "保护规则"],
    "模型与依赖": ["模型与精度", "工作流依赖", "模型管理", "本地 AI"],
    "开发环境": ["Codex 会话", "工作树", "迁移与依赖"],
    "AI 环境": ["AI 环境"],
    "操作记录": ["操作记录"],
    "设置": ["扫描设置", "巡检与告警"],
}


def label(parent, text, fg=INK, size=10, bold=False, **kw):
    return tk.Label(
        parent,
        text=text,
        fg=fg,
        bg=parent["bg"],
        font=(FONT, size, "bold" if bold else "normal"),
        anchor="w",
        justify="left",
        bd=0,
        **kw,
    )


def tile(parent, bg=PANEL, **kw):
    return tk.Frame(parent, bg=bg, bd=0, **kw)


def button(parent, text, command, style="TButton"):
    return ttk.Button(parent, text=text, command=command, style=style)


def glyph(name):
    """16px rail pictograms, drawn at 3x for Windows scaling."""
    from PIL import Image, ImageDraw

    im = Image.new("RGBA", (60, 60))
    draw = ImageDraw.Draw(im)

    def line(*points):
        draw.line([v * 3 for v in points], fill=MUTED, width=4, joint="curve")

    def rect(x, y, r, b):
        draw.rounded_rectangle((x * 3, y * 3, r * 3, b * 3), radius=5, outline=MUTED, width=4)

    if name == HOME:
        line(2, 11, 5, 4, 15, 4, 18, 11, 18, 16, 2, 16, 2, 11, 7, 11, 8, 13, 12, 13, 13, 11, 18, 11)
    elif name == "磁盘与文件":
        rect(2, 4, 18, 16)
        line(2, 11, 18, 11)
        line(5, 14, 8, 14)
    elif name == "应用与缓存":
        for x in (3, 11):
            for y in (3, 11):
                rect(x, y, x + 6, y + 6)
    elif name == "清理与恢复":
        line(3, 8, 3, 3, 3, 8, 8, 8)
        draw.arc((9, 9, 51, 51), 200, 510, fill=MUTED, width=4)
    elif name == "模型与依赖":
        line(2, 6, 10, 2, 18, 6, 18, 14, 10, 18, 2, 14, 2, 6, 10, 10, 18, 6)
        line(10, 10, 10, 18)
    elif name == "本地项目":
        line(2, 4, 8, 4, 10, 6, 18, 6, 18, 16, 2, 16, 2, 4)
    elif name == "开发环境":
        line(2, 5, 7, 10, 2, 15)
        line(9, 15, 17, 15)
    elif name == "AI 环境":
        rect(3, 6, 17, 16)
        line(10, 2, 10, 6)
        for x in (7, 13):
            line(x, 10, x, 13)
    elif name == "执行与权限":
        line(10, 2, 17, 5, 17, 11, 15, 15, 10, 18, 5, 15, 3, 11, 3, 5, 10, 2)
        line(7, 10, 9, 12, 13, 8)
    elif name == "操作记录":
        rect(3, 3, 17, 17)
        for y in (7, 10, 13):
            line(6, y, 14, y)
    else:
        for x, y in [(6, 6), (14, 14)]:
            line(2, y, x - 2, y)
            rect(x - 2, y - 2, x + 2, y + 2)
            line(x + 2, y, 18, y)
    return ImageTk.PhotoImage(im.resize((18, 18), Image.Resampling.LANCZOS))


def rail_button(parent, text, fn):
    picture = glyph(text)
    b = tk.Button(
        parent,
        image=picture,
        compound="left",
        text=text,
        anchor="w",
        command=fn,
        bg=RAIL,
        fg=INK,
        activebackground=FIELD,
        activeforeground=INK,
        relief="flat",
        bd=0,
        padx=10,
        pady=5,
        cursor="hand2",
        highlightthickness=0,
    )
    b.image = picture
    b.bind("<Enter>", lambda e: b.configure(bg=FIELD) if b["bg"] == RAIL else None)
    b.bind("<Leave>", lambda e: b.configure(bg=RAIL) if b["bg"] == FIELD else None)
    b.bind("<FocusIn>", lambda e: b.configure(fg=TEAL))
    b.bind("<FocusOut>", lambda e: b.configure(fg=ACCENT if b["bg"] == SELECT else INK))
    b.pack(fill="x", pady=1)
    return b


class Workspace:
    def shell(self):
        w = self.w
        w.bind("<Control-Shift-E>", lambda e: self.ai.open())
        w.bind("<Alt-Home>", lambda e: self.show(HOME))
        self.header = tile(w, PANEL, padx=16, pady=10)
        self.header.pack(fill="x")
        self.mark_image = ImageTk.PhotoImage(icon().resize((32, 32)))
        tk.Label(self.header, image=self.mark_image, bg=PANEL).pack(side="left")
        label(self.header, "Witchup Vault", size=13, bold=True).pack(side="left", padx=(6, 22))
        button(self.header, "托盘", self.minimize).pack(side="right")
        button(self.header, 'Assistant', lambda: open_settings(w)).pack(side='right', padx=8)
        self.stop_button = button(
            self.header, "停止执行", lambda: self.ai.safe(self.ai.stop), "Danger.TButton"
        )
        self.nav = tile(w, RAIL, width=round(174 * self.ui_scale))
        self.nav.pack(side="left", fill="y")
        self.nav.pack_propagate(False)
        col = tile(self.nav, RAIL, padx=10, pady=10)
        col.pack(fill="both", expand=True)
        self.rails = {}

        def add(name, fn):
            self.rails[name] = rail_button(col, name, fn)

        for group, pages in GROUPS.items():
            caption = {"磁盘与文件": "本机资源", "开发环境": "项目与执行", "操作记录": "维护"}.get(group)
            if caption:
                label(col, caption, MUTED, 9).pack(anchor="w", padx=12, pady=(12, 4))
            if group == "AI 环境":
                add("本地项目", lambda: self.environment("项目"))
                add("AI 环境", lambda: self.environment("Agent"))
                add("执行与权限", lambda: self.ai.open())
            else:
                add(group, lambda p=pages[0]: self.show(p))
        self.top = ttk.Frame(w, padding=(20, 14, 20, 8))
        self.top.pack(fill="x")
        self.title = ttk.Label(self.top, font=(FONT, 16, "bold"))
        self.title.pack(side="left")
        self.go = button(self.top, "扫描磁盘", self.start, "Go.TButton")
        self.go.pack(side="right")
        self.scope_button = button(self.top, "扫描设置", lambda: self.show("扫描设置"))
        self.scope_button.pack(side="right", padx=8)
        self.tabs = ttk.Frame(w, padding=(18, 0))
        self.tabs.pack(fill="x")
        self.tabs.configure(height=1)
        self.subtitle = ttk.Label(w, foreground=MUTED, padding=(20, 4))
        self.subtitle.pack(fill="x")
        self.body = ttk.Frame(w, padding=(20, 6, 20, 10))
        self.body.pack(fill="both", expand=True)

    def environment(self, tab):
        self.agent_tab = tab
        self.show("AI 环境")

    def navigate(self, page):
        if page == "扫描设置":
            self.scope_button.pack_forget()
        elif not self.scope_button.winfo_manager():
            self.scope_button.pack(side="right", padx=8)
        group = next(k for k, v in GROUPS.items() if page in v)
        selected = "本地项目" if group == "AI 环境" and self.agent_tab == "项目" else group
        for name, b in self.rails.items():
            b.configure(bg=SELECT if name == selected else RAIL, fg=ACCENT if name == selected else INK)
        for child in self.tabs.winfo_children():
            child.destroy()
        if len(GROUPS[group]) > 1:
            if not self.tabs.winfo_manager():
                self.tabs.pack(fill="x", before=self.subtitle)
            for dest in GROUPS[group]:
                button(
                    self.tabs,
                    "本机统计分析" if dest == "本地 AI" else dest,
                    lambda p=dest: self.show(p),
                    "On.TButton" if dest == page else "Tab.TButton",
                ).pack(side="left", padx=1)

        else:
            self.tabs.pack_forget()

    def inbox(self):
        self.page = HOME
        self.title.configure(text=HOME)
        self.subtitle.configure(text="磁盘已用比例每 30 秒更新   ·   点击盘符调整扫描范围")
        for child in self.body.winfo_children():
            child.destroy()
        self.disks = tile(self.body, BG)
        self.disks.pack(fill="x", pady=(0, 16))
        self.disks.columnconfigure(0, weight=1)
        self.usage_views = []
        for i, path in enumerate(self.drive):
            self.disks.columnconfigure(i, weight=1, uniform="drive")
            block = tile(self.disks, padx=12, pady=10)
            block.grid(row=0, column=i, sticky="nsew", padx=(0, 7 if i < len(self.drive) - 1 else 0))
            head = tile(block)
            head.pack(fill="x")
            button(head, path[:2] + "  盘", lambda d=path: self.drive_scope(d)).pack(side="left")
            pct = label(head, "", INK, 13, True)
            pct.pack(side="right")
            meter = tk.Canvas(block, bg=FIELD, height=6, width=1, highlightthickness=0)
            meter.pack(fill="x", pady=8)
            text = label(block, "读取中", MUTED, 9, width=1)
            text.pack(fill="x")
            self.usage_views.append((path, meter, text, pct))
        self.capacity()
        columns = tile(self.body, BG)
        columns.pack(fill="both", expand=True)
        columns.columnconfigure(0, weight=2, uniform="inbox")
        columns.columnconfigure(1, weight=3, uniform="inbox")
        columns.rowconfigure(0, weight=1)
        self.feed = tile(columns, padx=12, pady=14)
        self.feed.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        self.inspector = tile(columns, padx=18, pady=16)
        self.inspector.grid(row=0, column=1, sticky="nsew")
        self.pick = None
        self.last_items = None
        self.update_inbox()

    def drive_scope(self, path):
        for name, value in self.drive.items():
            value.set(name == path)
        self.show("扫描设置")
        self.message.set(f"已选择 {path}，请核对其他目录和可选模块。")

    def capacity(self):
        for i, (path, meter, text, pct) in enumerate(self.usage_views):
            try:
                total, used, free = shutil.disk_usage(path)
                fraction = used / total
            except (OSError, ZeroDivisionError):
                pct.configure(text="")
                text.configure(text="容量不可用")
                meter.delete("all")
                continue
            pct.configure(text=f"{fraction:.0%}", fg=WARN if fraction > 0.9 else INK)
            text.configure(text=f"可用 {free / 2**30:.0f} / {total / 2**30:.0f} GiB")

            def draw(event=None, c=meter, f=fraction, color=(ACCENT, TEAL, "#ba9ade", "#efb975")[i % 4]):
                c.delete("all")
                c.create_rectangle(
                    0, 0, c.winfo_width() * f, 6, outline="", fill=WARN if f > 0.9 else color
                )

            meter.bind("<Configure>", draw)
            draw()
        self.last_usage = time.monotonic()

    def update_inbox(self):
        if self.page != HOME:
            return
        if time.monotonic() - self.last_usage > 30:
            self.capacity()
        ai = self.ai
        req = ai.pending()
        run = ai.run
        state = ai.execution_label() if run else ""
        token = (
            req,
            ai.summary.get(),
            state,
            self.pick,
            ai.can_approve(req),
            id(self.inventory),
            ai.service,
            run.r.id if run else None,
        )
        if self.last_items == token:
            return
        items = {}
        if req:
            items["request"] = (
                "审批请求",
                req.task + " · " + req.actor,
                "请求详情",
                [
                    ("来自", req.actor + " / " + ai.device.origin),
                    ("项目", ai.policy.project.key),
                    ("任务", req.task),
                    ("执行编号", req.id),
                    ("目录", str(ai.policy.project.root)),
                    ("动作", ACTIONS[req.action] + " · " + repr(req.file)),
                    ("到期", stamp(req.expires)),
                    ("提示词", repr(req.prompt)),
                ],
                "仅支持单文件只读分析。批准后文件全文和提示词会发往 Codex 模型服务。",
                "前往审批",
                ai.open,
            )
        if run:
            items["run"] = (
                "Codex · " + state,
                run.r.task,
                "本机执行",
                [("任务", run.r.task), ("状态", state), ("文件", repr(run.r.file))],
                "停止尚未核实。请重试停止，并在执行与权限中检查活动记录。"
                if run.state == "residual"
                else "执行状态以本机进程核验结果为准。",
                "执行控制",
                ai.open,
            )
        snap = self.snapshot
        items["disk"] = (
            "磁盘分析",
            stamp(snap["now"]) if snap else "尚未扫描",
            "空间与文件" if snap else "选择首次扫描范围",
            [
                ("上次扫描", stamp(snap["now"])),
                ("扫描范围", "、".join(x["root"] for x in snap["disks"]) or "未扫描磁盘"),
            ]
            if snap
            else [("默认范围", "C 盘 · 可更改"), ("可选内容", "模型库、Codex 会话与重复文件")],
            "快照仅用于分析。处理文件前请重新扫描并检查影响。"
            if snap
            else "先确认要分析的磁盘或目录。扫描不会清理文件，也不会授予 AI 执行权限。",
            "查看空间总览" if snap else "设置扫描范围",
            lambda: self.show("空间总览" if snap else "扫描设置"),
        )
        inventory = self.inventory
        items["agent"] = (
            "项目与 Agent",
            "本机只读盘点",
            "本地项目",
            (
                [
                    ("项目目录", str(len(inventory.projects))),
                    ("Agent 痕迹", str(len(inventory.agents))),
                    ("上次盘点", stamp(inventory.now)),
                ]
                if inventory
                else []
            ),
            "读取本地配置与项目索引，查看 Agent、Skills、MCP 和插件。不会调用模型。",
            "查看项目",
            lambda: self.environment("项目"),
        )
        items["hub"] = (
            "执行与权限",
            ai.status,
            "本机协作",
            [
                ("Hub", ai.device.origin if ai.device else ai.status),
                ("执行权限", ai.hub_info()[0]),
            ],
            ai.hub_info()[1],
            "打开权限中心",
            ai.open,
        )
        if self.pick not in items:
            self.pick = next(iter(items))
        self.last_items = (
            req,
            ai.summary.get(),
            state,
            self.pick,
            ai.can_approve(req),
            id(self.inventory),
            ai.service,
            run.r.id if run else None,
        )
        for parent in (self.feed, self.inspector):
            for child in parent.winfo_children():
                child.destroy()
        label(self.feed, "本机事项", size=11, bold=True).pack(fill="x", padx=6, pady=(0, 6))
        for k, (name, desc, *_) in items.items():

            def choose(key=k):
                self.pick = key
                self.update_inbox()

            chosen = k == self.pick
            bg = SELECT if chosen else PANEL
            entry = tile(self.feed, bg, padx=12, pady=5)
            entry.pack(fill="x", pady=1)
            heading = tk.Button(
                entry,
                text=name,
                fg=WARN if k == "request" else INK,
                bg=bg,
                activebackground=FIELD,
                activeforeground=INK,
                anchor="w",
                padx=0,
                pady=0,
                font=(FONT, 10, "bold"),
                relief="flat",
                bd=0,
                highlightthickness=0,
                command=choose,
            )
            heading.pack(fill="x")
            description = label(entry, desc if len(desc) < 31 else desc[:30] + "…", MUTED, 9)
            description.pack(fill="x")
            entry.configure(
                takefocus=False, highlightthickness=1, highlightbackground=bg, highlightcolor=ACCENT
            )

            def paint(color, parts=(entry, heading, description)):
                for part in parts:
                    part.configure(bg=color)
                parts[0].configure(highlightbackground=color)

            for part in (entry, heading, description):
                part.configure(cursor="hand2")
                if part != heading:
                    part.bind("<Button-1>", lambda e, fn=choose: fn())
                part.bind("<Enter>", lambda e, fn=paint, base=bg: fn(FIELD if base == PANEL else base))
                part.bind("<Leave>", lambda e, fn=paint, base=bg: fn(base))

            def key_choose(event, fn=choose, idx=list(items).index(k)):
                fn()
                self.feed.winfo_children()[idx + 1].winfo_children()[0].focus_set()
                return "break"

            heading.bind("<FocusIn>", lambda e, box=entry: box.configure(highlightbackground=ACCENT))
            heading.bind(
                "<FocusOut>", lambda e, box=entry, color=bg: box.configure(highlightbackground=color)
            )
            heading.bind("<Return>", key_choose)
            heading.bind("<space>", key_choose)
        _, _, title, fields, note, cta, fn = items[self.pick]
        area = self.inspector
        label(area, title, size=13, bold=True).pack(fill="x", pady=(0, 14))
        if self.pick == "request":
            from .theme import text_view

            bar = tile(area)
            bar.pack(side="bottom", fill="x", pady=5)
            if ai.can_approve(req):
                button(bar, "仅批准本次", lambda: ai.safe(lambda: ai.review(req, 0)), "Go.TButton").pack(
                    side="left"
                )
            button(bar, "拒绝", lambda: ai.safe(lambda: ai.review(req, None))).pack(side="left", padx=6)
            button(bar, "权限详情", ai.open).pack(side="left")
            warning = label(area, note, WARN, wraplength=310)
            warning.pack(side="bottom", fill="x", pady=6)
            view = text_view(area, height=4, width=1, wrap="word", relief="flat", spacing3=6)

            view.insert("end", "\n".join(f"{key}    {value}" for key, value in fields))
            view.configure(state="disabled")
            return
        if self.pick == "disk" and snap and snap.get("disks"):
            bar = tile(area)
            bar.pack(side="bottom", fill="x", pady=(8, 0))
            button(bar, cta, fn, "Go.TButton").pack(side="left")
            button(bar, "空间地图", lambda: self.show("空间地图")).pack(side="left", padx=8)
            button(bar, "清理预览", lambda: self.show("清理预览")).pack(side="left")
            self.map_page(area)
            return
        if self.pick == "disk" and not snap:
            chosen = [d[:2] for d, v in self.drive.items() if v.get()]
            fields[0] = ("当前磁盘", "、".join(chosen) or "未选择")
        for key, value in fields:
            line = tile(area)
            line.pack(fill="x", pady=7)
            label(line, key, MUTED, width=10).pack(side="left")
            label(line, value, width=1).pack(fill="x", expand=True)
        hint = label(area, note, MUTED, wraplength=310)
        hint.pack(fill="x", pady=14)
        hint.bind("<Configure>", lambda e: hint.configure(wraplength=max(100, e.width - 4)))
        actions = tile(area)
        actions.pack(fill="x", pady=6)
        button(actions, cta, fn, "Go.TButton").pack(side="left")

        if self.pick == "agent":
            button(actions, "查看 Agent", lambda: self.environment("Agent")).pack(side="left", padx=8)
        if self.pick == "run" and ai.alive():
            button(actions, "停止执行", lambda: ai.safe(ai.stop), "Danger.TButton").pack(
                side="left", padx=8
            )
