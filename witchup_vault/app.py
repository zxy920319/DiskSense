from .background import gui_scan, snapshot
"""Single-window Windows client. No local HTTP server or web view."""

import json
import queue
import subprocess
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from . import Review, Studio, controls, models
from .actions import Actions
from .advice import workshop
from .core import load, save, stats
from .engine import safe
from .report_ui import ReportViews
from .theme import empty_hint, FIELD, INK, MUTED, TEAL, PANEL, WARN


class Desktop(Actions, ReportViews):
    def __init__(self, w):
        self.w = w
        from .theme import install, scale

        w.title("Witchup Vault · 本机设备与 AI 协作")
        w.geometry("1200x790")
        w.minsize(round(910 * scale(w)), round(640 * scale(w)))
        self.ui_scale = scale(w)
        install(w)
        self.jobs = queue.Queue()
        self.busy = False
        self.cancel = threading.Event()
        self.snapshot = snapshot()
        self.page = "空间总览"
        self.session_scan = False
        self.a = load("settings.json", {})
        self.fresh = False
        self.primary = [
            "空间总览",
            "AI 环境",
            "目录与小文件",
            "文件复核",
            "增长与趋势",
            "重复文件",
            "应用与缓存",
            "后台运行",
            "安装清单",
            "Codex 会话",
            "模型与精度",
            "工作流依赖",
            "本地 AI",
            "扫描设置",
        ]
        self.message = tk.StringVar(
            value=f"上次快照 · {max(0,int((time.time()-self.snapshot['now'])/60))} 分钟前 · 操作前请更新"
            if self.snapshot
            else "尚未扫描 · 选择扫描范围后可开始分析。"
        )
        bottom = ttk.Frame(w, padding=(16, 8))
        bottom.pack(side="bottom", fill="x")
        self.pbar = ttk.Progressbar(bottom, length=92, mode="indeterminate")

        ttk.Button(bottom, text="快捷键  F1", style="Tab.TButton", command=self.help_keys).pack(
            side="right"
        )
        self.status_label = ttk.Label(bottom, textvariable=self.message, foreground=MUTED)
        self.status_label.pack(side="left", fill="x", expand=True)
        self.shell()
        self.drive = {d: tk.BooleanVar(value=d == "C:\\") for d in Studio.drives()}
        self.extra = []
        self.opts = {
            k: tk.BooleanVar(value=v)
            for k, v in dict(
                session=True, models=True, deep=False, hash_models=True, online=self.a.get("online", False)
            ).items()
        }
        self.mb = tk.StringVar(value="16")
        self.backend = tk.StringVar(value=self.a.get("backend", "自动"))
        self.roots = self.a.get("roots", list(map(str, Studio.defaults())))
        self.flows = self.a.get("flows", list(map(str, Studio.unique(Studio.flowdirs()))))
        self.searchjob = None
        self.ai_text = (
            "仅发送汇总数字至本机回环地址。不会发送文件名、路径、提示词历史或对话。模型只提供建议。"
        )
        self.w.bind("<Control-f>", self.focus_filter)
        self.w.bind("<F1>", self.help_keys)
        self.poll()

    def help_keys(self, event=None):
        messagebox.showinfo(
            "键盘操作",
            "Alt+Home    设备收件箱\nCtrl+Shift+E    执行与权限\nCtrl+F    筛选当前表格\nEsc    清空筛选或收起权限窗口\nEnter    打开所选项的处理入口或定位\n空间地图    方向键选择，Enter 进入，退格返回",
            parent=self.w,
        )

    def focus_filter(self, event):
        entry = getattr(self, "filter_entry", None)
        if entry and entry.winfo_exists():
            entry.focus_set()
            entry.selection_range(0, "end")
            return "break"

    def worker(self, func, done, scan=False):
        if self.busy:
            return messagebox.showinfo("请稍候", "已有任务在运行。")
        self.busy = True
        self.session_scan = scan
        self.cancel.clear()
        self.pbar.pack(side="right", before=self.status_label)
        self.pbar.start()
        self.go.configure(text="取消扫描" if scan else "处理中", state="normal" if scan else "disabled")

        def work():
            try:
                self.jobs.put(("done", done, func()))
            except InterruptedError:
                self.jobs.put(("cancel", None, "已取消扫描。上次快照保持不变。"))
            except Exception as e:
                self.jobs.put(("err", None, str(e)))

        threading.Thread(target=work, daemon=True).start()

    def poll(self):
        while not self.jobs.empty():
            k, f, v = self.jobs.get()
            if k == "tree_batch":
                f(v)
                continue
            if k == "msg":
                self.message.set(v)
                continue
            self.busy = False
            self.session_scan = False
            self.pbar.stop()
            self.pbar.pack_forget()
            self.go.configure(state="normal", text="扫描磁盘")
            if k == "cancel":
                self.message.set(v)
            elif k == "err":
                self.message.set(v[:90])
                messagebox.showwarning("任务未完成", v[:850])
            else:
                f(v)
        self.w.after(180, self.poll)

    def start(self):
        if self.busy:
            if self.session_scan:
                self.cancel.set()
                self.go.configure(text="正在取消", state="disabled")
                self.message.set("正在结束当前检查…")
            return
        roots = [Path(d) for d, v in self.drive.items() if v.get()] + list(map(Path, self.extra))
        if not roots and not self.opts["session"].get() and not self.opts["models"].get():
            return self.show("扫描设置")
        if any(not safe(p) or not p.is_dir() for p in roots):
            return messagebox.showwarning("路径不可用", "请检查扫描路径。")
        opts = {k: v.get() for k, v in self.opts.items()}
        opts.update(
            disks=list(map(str, Studio.unique(roots))),
            mb=int(self.mb.get()),
            roots=list(self.roots),
            flows=list(self.flows),
        )
        self.fresh = False
        self.message.set("准备扫描…")

        def done(data):
            self.snapshot = data
            self.fresh = True
            self.ai_text = "仅向本机模型发送下方汇总数字，不发送路径或会话内容。"
            self.message.set("磁盘扫描完成。选择一行查看证据，双击查看处理入口。")
            self.show("空间总览")

        self.worker(
            lambda: gui_scan(opts, lambda s: self.jobs.put(("msg", None, s)), self.cancel.is_set), done, True
        )

    def saveopts(self):
        save(
            "settings.json",
            dict(
                roots=self.roots,
                flows=self.flows,
                backend=self.backend.get(),
                online=self.opts["online"].get(),
            ),
        )
        self.message.set("已记住模型与工作流路径、推理接口。下次默认扫描 C 盘。")

    def settings(self):
        b = self.body
        self.subtitle.configure(text="盘符和额外目录决定文件扫描范围。模型库与 Codex 会话独立选择。")
        top = ttk.Frame(b)
        top.pack(fill="x")
        for i, (d, v) in enumerate(self.drive.items()):
            ttk.Checkbutton(top, text=d, variable=v).grid(row=i // 9, column=i % 9, padx=5)
        top = ttk.Frame(b)
        top.pack(fill="x")
        for k, t in [("session", "Codex 会话"), ("models", "跨盘模型库"), ("hash_models", "模型查重")]:
            ttk.Checkbutton(top, text=t, variable=self.opts[k]).pack(side="left", padx=10)
        bar = ttk.Frame(b)
        bar.pack(fill="x", pady=8)
        ttk.Checkbutton(bar, text="对所选磁盘和目录完整查重，最小文件", variable=self.opts["deep"]).pack(
            side="left"
        )
        ttk.Combobox(
            bar,
            textvariable=self.mb,
            state="readonly",
            width=6,
            values=["0", "1", "4", "16", "64", "100", "512"],
        ).pack(side="left", padx=8)
        ttk.Label(bar, text="MiB · 0 包含所有非空文件，索引可能较大。").pack(side="left")
        ttk.Checkbutton(
            b,
            text="每天首次扫描时从 Hugging Face 更新公开模型目录，不发送本机清单",
            variable=self.opts["online"],
        ).pack(anchor="w")

        def paths(title, values, h):
            group = ttk.Frame(b)
            group.pack(fill="both", expand=True, pady=2)
            head = ttk.Frame(group)
            head.pack(fill="x")
            ttk.Label(head, text=title, font=("Microsoft YaHei UI", 10, "bold")).pack(side="left")
            box = tk.Listbox(group, height=h, exportselection=False, relief="flat", bg=PANEL, fg=INK)

            def refresh():
                box.delete(0, "end")
                for x in values:
                    box.insert("end", x)

            def add():
                p = filedialog.askdirectory()
                if p and str(Path(p)) not in values:
                    values.append(str(Path(p)))
                    refresh()

            def remove():
                if box.curselection():
                    values.pop(box.curselection()[0])
                    refresh()

            ttk.Button(head, text="添加目录", command=add).pack(side="right")
            ttk.Button(head, text="移出范围", command=remove).pack(side="right", padx=6)
            scroll = ttk.Scrollbar(group, command=box.yview)
            scroll.pack(side="right", fill="y")
            box.configure(yscrollcommand=scroll.set)
            box.pack(fill="both", expand=True, pady=2)
            refresh()

        paths("额外目录   /   可取消盘符，只扫描指定文件夹", self.extra, 1)
        paths("模型库   /   不受上方盘符限制", self.roots, 1)
        paths("ComfyUI 工作流   /   JSON 与 API 格式", self.flows, 1)
        bottom = ttk.Frame(b)
        bottom.pack(side="bottom", fill="x", pady=3)
        ttk.Button(bottom, text="记住目录", command=self.saveopts).pack(side="left")
        ttk.Button(bottom, text="导入模型对照表", command=self.catalog).pack(side="left", padx=8)
        ttk.Label(bottom, text="重新扫描时自动读取目录与对照表。").pack(side="left")

    def catalog(self):
        path = filedialog.askopenfilename(filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            obj = models.check_catalog(json.loads(Path(path).read_text(encoding="utf-8-sig")))
            old = load("catalog.json", {})
            old.update({k.lower(): v for k, v in obj.items()})
            save("catalog.json", old)
            self.message.set("已导入对照规则，重扫后生效。")
        except Exception as e:
            messagebox.showerror("格式错误", str(e))

    def info(self, text):
        ttk.Label(
            self.body, text=text, foreground=MUTED, wraplength=max(490, self.w.winfo_width() - 250)
        ).pack(fill="x", pady=(0, 7))

    def cards(self, metrics):
        f = ttk.Frame(self.body)
        f.pack(fill="x", pady=(0, 6))
        for j, (k, v) in enumerate(metrics):
            c = tk.Frame(f, bg=PANEL, padx=13, pady=6)
            c.grid(row=0, column=j, sticky="nsew", padx=(0, 8 if j + 1 < len(metrics) else 0))
            f.columnconfigure(j, weight=1, uniform="cards")
            tk.Label(c, text=k, fg=MUTED, bg=PANEL).pack(anchor="w")
            tk.Label(c, text=v, bg=PANEL, fg=TEAL, font=("Segoe UI", 16, "bold")).pack(anchor="w")

    def table(self, fields, rows, actions=()):
        """Rows contain display, detail, path, item, optional numeric keys."""
        risk = self.page != "AI 环境" and self.page in self.primary
        self.risk_bar(risk)
        bar = ttk.Frame(self.body)
        bar.pack(fill="x", pady=(0, 7))
        ttk.Label(bar, text="筛选", foreground=MUTED).pack(side="left", padx=(0, 8))
        q = tk.StringVar()
        self.filter_entry = ttk.Entry(bar, textvariable=q, width=8)
        self.filter_entry.pack(side="left", fill="x", expand=True)
        self.filter_entry.bind("<Escape>", lambda event: q.set(""))
        self.filter_entry.bind("<Down>", lambda event: tree.focus_set())

        count = ttk.Label(bar, foreground=MUTED)
        count.pack(side="left", padx=8)
        for title, fn in actions:
            ttk.Button(bar, text=title, command=fn).pack(side="left", padx=3)
        if not risk and self.page != "AI 环境":
            ttk.Button(bar, text="定位", command=self.locate).pack(side="left")
        area = ttk.Frame(self.body)
        area.pack(fill="both", expand=True)
        cols = list(map(str, range(len(fields))))
        tree = ttk.Treeview(area, show="headings", columns=cols, selectmode="browse")
        self.tree = tree
        sb = ttk.Scrollbar(area, command=tree.yview)
        sb.pack(side="right", fill="y")
        h = ttk.Scrollbar(area, orient="horizontal", command=tree.xview)
        h.pack(side="bottom", fill="x")

        def scroll_x(start, end):
            h.set(start, end)
            if float(start) <= 0 and float(end) >= 1:
                h.pack_forget()
            elif not h.winfo_manager():
                h.pack(side="bottom", fill="x", before=tree)

        tree.configure(yscrollcommand=sb.set, xscrollcommand=scroll_x)
        tree.pack(fill="both", expand=True)
        base = ttk.Frame(self.body)
        base.pack(side="bottom", before=area, fill="x", pady=(6, 0))
        detail = tk.Text(base, height=2, bg=FIELD, relief="flat", fg=INK, wrap="word", padx=10, pady=6)
        detail_scroll = ttk.Scrollbar(base, command=detail.yview)
        detail_scroll.pack(side="right", fill="y")
        detail.configure(yscrollcommand=detail_scroll.set)
        detail.pack(fill="both", expand=True)

        def resize_detail(event):
            n = 4 if self.w.winfo_height() >= 760 * self.ui_scale else 2
            if int(detail["height"]) != n:
                detail.configure(height=n)

        detail.configure(height=4 if self.w.winfo_height() >= 760 * self.ui_scale else 2)
        area.bind("<Configure>", resize_detail)
        blank = tk.Label(tree, bg=PANEL, fg=MUTED, justify="center", wraplength=460, padx=10, pady=3)

        def explain(text):
            detail.config(state="normal")
            detail.delete("1.0", "end")
            detail.tag_configure("estimate", foreground=WARN)
            detail.tag_configure("measured", foreground=TEAL)
            for line in text.splitlines(True):
                detail.insert(
                    "end",
                    line,
                    "measured"
                    if "实测" in line and "未实测" not in line
                    else "estimate"
                    if "估" in line
                    else "plain",
                )
            detail.yview_moveto(0)
            detail.config(state="disabled")

        self.rows = rows

        def select(*_):
            r = self.selected()
            if r:
                explain((self.describe(r) if risk else "") + (str(r[2]) + "\n" if r[2] else "") + r[1])

        tree.bind("<<TreeviewSelect>>", select)
        if self.page != "AI 环境":

            def activate(event):
                if event.keysym == "Return" or tree.identify_row(event.y):
                    if tree.selection():
                        self.guarded() if risk else self.locate()

            tree.bind("<Double-1>", activate)
            tree.bind("<Return>", activate)
        state = [None, False]
        tree.tag_configure("alt", background=FIELD)

        batch_job = None

        def append_rows(ids, start):
            nonlocal batch_job
            batch_job = None
            for j in range(start, min(start + 400, len(ids))):
                i = ids[j]
                tree.insert("", "end", iid=str(i), values=rows[i][0], tags=("alt",) if j % 2 else ())
            if start + 400 < len(ids):
                batch_job = tree.after(8, append_rows, ids, start + 400)

        def cancel_batch(event=None):
            nonlocal batch_job
            if batch_job:
                tree.after_cancel(batch_job)
                batch_job = None

        tree.bind("<Destroy>", cancel_batch)

        def fill(preserve=False):
            cancel_batch()
            self.searchjob = None
            if not tree.winfo_exists():
                return
            text = q.get().casefold().strip()
            ids = [
                i
                for i, r in enumerate(rows)
                if not text or text in (" ".join(map(str, r[0])) + " " + str(r[2]) + " " + r[1]).casefold()
            ]
            col, desc = state
            if col is not None:
                ids.sort(key=lambda i: rows[i][4].get(col, str(rows[i][0][col]).casefold()), reverse=desc)
            count.configure(text=(f"{len(ids)} / {len(rows)} 项" if text else f"{len(ids)} 项"))
            previous = tree.selection() if preserve else ()
            blank.place_forget()
            tree.delete(*tree.get_children())
            # Sorting and selection-sensitive scans must keep every row addressable.
            if len(ids) > 2000 and not preserve and self.page not in ("空间总览", "清理预览"):
                append_rows(ids, 0)
            else:
                for j, i in enumerate(ids):
                    tree.insert("", "end", iid=str(i), values=rows[i][0], tags=("alt",) if j % 2 else ())
            if ids:
                first = (
                    next((i for i in ids if rows[i][2] and workshop(rows[i][2])), ids[0])
                    if self.page == "空间总览"
                    else ids[0]
                )
                if previous and tree.exists(previous[0]):
                    first = int(previous[0])
                tree.focus(str(first))
                tree.selection_set(str(first))
                tree.see(str(first))
                select()
            else:
                if risk:
                    self.describe(None)
                blank.configure(text=empty_hint(self.page, bool(text)))
                blank.place(relx=0.5, rely=0.60, anchor="center")
                explain("按 Ctrl+F 筛选，按 Esc 清空。" if rows else "暂无选中项")

        def sort(i):
            if self.searchjob:
                self.w.after_cancel(self.searchjob)
            state[:] = [i, not state[1] if state[0] == i else True]
            for idx, (heading, _) in enumerate(fields):
                suffix = ("  ↓" if state[1] else "  ↑") if i == idx else ""
                tree.heading(str(idx), text=heading + suffix)
            fill(True)

        for i, (name, width) in enumerate(fields):
            align = (
                "e"
                if name
                in {
                    "大小",
                    "文件数",
                    "数量",
                    "小文件",
                    "较上次",
                    "会话数",
                    "占用",
                    "释放空间",
                    "逻辑大小",
                    "已分配",
                    "变化量",
                    "净变化",
                    "恢复成本（天）",
                }
                else "w"
            )
            tree.heading(str(i), text=name, anchor=align, command=lambda i=i: sort(i))
            tree.column(str(i), width=width, minwidth=60, stretch=i == 0, anchor=align)

        def search(*_):
            if self.searchjob:
                self.w.after_cancel(self.searchjob)
            self.searchjob = self.w.after(220, fill)

        q.trace_add("write", search)
        fill()

    def selected(self):
        ids = self.tree.selection()
        return self.rows[int(ids[0])] if ids else None

    def usage(self):
        row = self.selected()
        if not row or not row[2]:
            return
        path = Path(row[2])
        self.message.set("查询当前文件占用…")

        def done(msg):
            self.message.set("占用查询完成。")
            messagebox.showinfo("Windows 当前占用", str(path) + "\n" + msg)

        self.worker(lambda: controls.consumers(path), done)

    def locate(self):
        row = self.selected()
        if not row or not row[2]:
            return
        p = Path(row[2])
        if workshop(p):
            return self.guarded()
        if not safe(p):
            return messagebox.showinfo("无法定位", "路径已变化、受保护或不可访问。")
        subprocess.Popen([str(controls.SYSTEM.parent / "explorer.exe"), "/select,", str(p)])

    def analyze_stats(self):
        backend = self.backend.get()
        v = stats(self.snapshot)

        def done(s):
            self.ai_text = s
            self.message.set("本地推理完成，仅供复核。")
            self.show("本地 AI")

        self.message.set("等待本机模型…")
        self.worker(lambda: controls.infer(v, backend), done)

    def cache(self, k):
        self.message.set("只读核对进程、目录和重解析点…")

        def done(plan):
            msg = (
                " ".join(plan[0])
                + "\n\n"
                + str(plan[1])
                + "\n仅对以上工具的默认缓存操作。清理不能撤销，部分依赖需重新下载。"
            )
            self.message.set("准备完毕。")
            if not messagebox.askokcancel("确认缓存范围", msg):
                return
            if simpledialog.askstring("确认执行", "输入 " + k.upper() + " 确认执行以上命令") != k.upper():
                return
            self.message.set("运行缓存工具…")

            def finish(result):
                self.message.set("工具执行结束，请重新扫描。")
                messagebox.showinfo("工具结果", result[-1200:] or "命令执行成功。")

            self.worker(lambda: controls.apply(k, plan), finish)

        self.worker(lambda: controls.plan(k), done)

    def benchmark(self):
        row = self.selected()
        if not row:
            return
        entry = simpledialog.askstring(
            "实测记录", "记录同工作流下的显存峰值、用时、效果和兼容情况。仅存本机。"
        )
        if entry:
            bench = load("bench.json", {})
            bench[row[2]] = entry
            save("bench.json", bench)
            row[3]["analysis"] += "\n本项实测 " + entry
            self.show(self.page)

    def toggle(self):
        from witchup_vault import ops

        row = self.selected()
        if not row or self.busy:
            return
        if not self.fresh:
            return messagebox.showwarning("保护", "本次启动后请先重新扫描模型库。")
        a = self.snapshot["model"]
        r = row[3]
        restore = r.get("disabled")
        if not Review.eligible(r) or (
            not restore and (a["parse_errors"] or a["bad"] or a["graph_count"] == 0 or r["graph"])
        ):
            return messagebox.showwarning(
                "保护", "已检测引用、仓库对象、不支持的文件类型或工作流检查不完整。"
            )
        if not messagebox.askokcancel(
            "恢复原名" if restore else "停用模型",
            row[2] + "\n只变更文件后缀，不释放空间。外部应用可能受影响。",
        ):
            return
        try:
            if not restore and Studio.check_flows(r, list(map(Path, self.snapshot["locations"]))):
                raise ValueError("发现引用或工作流不可用。")
            if not restore:
                _, ev, unknown, problems = models.graph_info(
                    list(map(Path, self.snapshot["locations"])), [r]
                )
                if problems or ev[r["path"]]:
                    raise ValueError("工作流检查不完整或有新引用。")
            if not restore and ops.protected(Path(r["path"])):
                raise ValueError("受保护的目录")
            target = Review.toggle(r)
            ops.audit("恢复原名" if restore else "停用模型", target)
            r.update(
                path=str(target),
                name=target.name,
                disabled=not restore,
                tags=["已恢复" if restore else "已停用"],
                notes=["已变更文件名，建议重新扫描。"],
            )
            save("latest.json", self.snapshot)
            self.show(self.page)
            self.message.set("已更名为 " + target.name)
        except Exception as e:
            messagebox.showwarning("已阻止", str(e))


if __name__ == "__main__":
    root = tk.Tk()
    from .hub import WitchupVault

    WitchupVault(root)
    root.mainloop()
