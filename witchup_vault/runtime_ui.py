import time
import tkinter as tk
from tkinter import messagebox, ttk

from . import runtime_scan as runtime
from .core import load, save
from .engine import size
from .theme import MUTED, TEAL


def draw(app):
    app.subtitle.configure(text="按窗口和进程链推测来源，无法可靠识别托盘。可用 Ctrl 或 Shift 多选。")
    known = set(load("known_runtime.json", []))
    entries = {}
    data = []
    query = tk.StringVar()
    bar = ttk.Frame(app.body)
    bar.pack(fill="x", pady=6)
    note = ttk.Label(app.body, text="点击扫描后台任务，无需先扫描磁盘。", foreground=MUTED)
    note.pack(fill="x", pady=4)
    detail = ttk.Label(app.body, text="选择任务查看路径、窗口和父进程链。", wraplength=790)
    detail.pack(side="bottom", fill="x", pady=8)
    tree = ttk.Treeview(
        app.body, columns=("pid", "source", "memory", "elapsed", "state"), selectmode="extended"
    )
    for col, text, width in zip(
        ("#0", *tree["columns"]),
        ("任务", "PID", "来源线索", "内存 / 模型", "运行时间", "操作范围"),
        (210, 66, 156, 100, 86, 160),
    ):
        tree.heading(col, text=text)
        tree.column(col, width=width, minwidth=38, stretch=True)
    scroll = ttk.Scrollbar(app.body, command=tree.yview)
    scroll.pack(side="right", fill="y")
    tree.configure(yscrollcommand=scroll.set)
    tree.pack(fill="both", expand=True)
    tree.tag_configure("section", foreground=TEAL)

    def selection():
        return [entries[i] for i in tree.selection() if i in entries]

    def changed(*_):
        rows = selection()
        detail.configure(text=(rows[0].detail if len(rows) == 1 else f"已选 {len(rows)} 项"))
        stop.configure(state="normal" if rows and not any(r.blocked for r in rows) else "disabled")
        mark.configure(
            state="normal" if rows else "disabled",
            text="取消已知" if rows and all(r.identity in known for r in rows) else "标记已知",
        )

    def render(*_):
        tree.delete(*tree.get_children())
        entries.clear()
        q = query.get().strip().casefold()
        groups = [[], [], []]
        for r in data:
            if q in f"{r.name} {r.pid} {r.source} {r.detail}".casefold():
                groups[2 if r.identity in known else 0 if r.priority else 1].append(r)
        for index, (title, rows) in enumerate(zip(("优先查看", "其他进程", "已知任务"), groups)):
            parent = tree.insert(
                "", "end", text=f"{title} · {len(rows)}", open=index == 0 or bool(q), tags=("section",)
            )
            for r in rows:
                minutes = max(0, int((time.time() - r.started) / 60))
                elapsed = f"{minutes // 60}h {minutes % 60}m" if r.started else "—"
                state = r.blocked or ("释放模型" if r.digest else "结束进程")
                key = tree.insert(
                    parent,
                    "end",
                    text=r.name,
                    values=(r.pid or "—", r.source, size(r.memory), elapsed, state),
                )
                entries[key] = r
        changed()

    def scanned(result):
        if not tree.winfo_exists():
            return
        rows, warnings = result
        data[:] = rows
        note.configure(text=" · ".join([f"{time.strftime('%H:%M:%S')}  共 {len(rows)} 项", *warnings]))
        render()

    def refresh():
        app.worker(runtime.scan, scanned)

    def toggle():
        ids = {r.identity for r in selection()}
        updated = known - ids if ids <= known else known | ids
        try:
            save("known_runtime.json", sorted(updated))
        except OSError:
            return messagebox.showwarning("未保存", "无法写入本机已知任务列表。")
        known.clear()
        known.update(updated)
        render()

    def finished(results):
        messagebox.showinfo("停止结果", "\n".join(results))
        if tree.winfo_exists():
            refresh()

    def confirm():
        rows = selection()
        if not rows or any(r.blocked for r in rows):
            return
        if len(rows) > 10:
            return messagebox.showinfo("请分批核对", "每次最多确认 10 项。")
        items = "\n".join(f"结束 PID {r.pid} · {r.name}" if r.pid else f"释放模型 · {r.name}" for r in rows)
        if messagebox.askyesno(
            "确认停止",
            items + "\n\n进程将被强制结束，可能丢失未保存内容或影响多个服务。模型仅释放运行实例。继续吗？",
            default="no",
        ):
            app.worker(lambda: runtime.stop_selected(rows), finished)

    ttk.Button(bar, text="扫描后台任务", command=refresh).pack(side="left")
    ttk.Label(bar, text="  搜索  ").pack(side="left")
    ttk.Entry(bar, textvariable=query, width=22).pack(side="left")
    stop = ttk.Button(bar, text="停止所选", style="Danger.TButton", command=confirm, state="disabled")
    stop.pack(side="right")
    mark = ttk.Button(bar, text="标记已知", command=toggle, state="disabled")
    mark.pack(side="right", padx=8)
    query.trace_add("write", render)
    tree.bind("<<TreeviewSelect>>", changed)
