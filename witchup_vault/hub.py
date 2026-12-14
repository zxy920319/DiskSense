import queue
import tkinter as tk
from tkinter import messagebox, ttk

from witchup_vault import ops as o

from .app import INK, TEAL, Desktop

TOOLS = [
    "清理预览",
    "隔离与恢复",
    "保护规则",
    "操作记录",
    "工作树",
    "迁移与依赖",
    "模型管理",
    "应用复核",
    "Docker",
    "空间地图",
    "巡检与告警",
]
from .maintenance import Maintenance
from .monitor import Monitor
from .widgets import icon
from .agent_ui import AgentPage


class WitchupVault(AgentPage, Maintenance, Monitor, Desktop):
    def __init__(self, w, testing=False):
        self.tray = None
        self.monitoring = False
        self.previous = set()
        self.testing = testing
        self.todo = []
        self.dock = []
        self.dockinfo = "使用本机 Docker Desktop 引擎，点击刷新。"
        self.mark = set()
        self.statuses = {}
        self.model_seen = {}
        self.trees = []
        self.extra_menu = False
        self.tree_rows = []
        super().__init__(w)
        self.w.title("Witchup Vault v0.0.7 · Windows 磁盘管理")
        self.image = __import__("PIL.ImageTk", fromlist=["PhotoImage"]).PhotoImage(icon())
        w.iconphoto(True, self.image)
        self.primary = list(self.pagebuttons)
        for label in TOOLS:
            self.pagebuttons[label] = tk.Button(
                self.nav,
                text=label,
                anchor="w",
                bg=INK,
                fg="#dae9ec",
                activebackground=TEAL,
                activeforeground="white",
                relief="flat",
                bd=0,
                padx=19,
                pady=5,
                command=lambda x=label: self.show(x),
                cursor="hand2",
            )
        self.menu_button = ttk.Button(self.top, text="管理中心", style="Go.TButton", command=self.switch)
        self.menu_button.pack(side="right", padx=5)
        ttk.Button(self.top, text="托盘", command=self.minimize).pack(side="right")
        self.nav_order(False)
        from .collaboration import Collaboration
        self.ai = Collaboration(self)
        self.w.protocol("WM_DELETE_WINDOW", self.close_window)
        self.next_sample = 0
        self.next_alert = 0
        self.next_poll = 0
        self.notifications = queue.Queue()
        if not testing:
            self.w.after(3000, self.tick)

    def nav_order(self, extra):
        self.extra_menu = extra
        for b in self.pagebuttons.values():
            b.pack_forget()
        for k in TOOLS if extra else self.primary:
            self.pagebuttons[k].pack(fill="x")
        self.menu_button.configure(text="返回分析" if extra else "管理中心")

    def switch(self):
        self.show("空间总览" if self.extra_menu else "清理预览")

    def show(self, page):
        if hasattr(self, "primary") and self.extra_menu != (page in TOOLS):
            self.nav_order(page in TOOLS)
        if page not in TOOLS:
            return super().show(page)
        if self.searchjob:
            self.w.after_cancel(self.searchjob)
            self.searchjob = None
        for c in self.body.winfo_children():
            c.destroy()
        self.page = page
        self.title.configure(text=page)
        for k, b in self.pagebuttons.items():
            b.configure(bg=TEAL if k == page else INK)
        self.subtitle.configure(text="管理中心    /    本机操作    ·    修改前核对范围，关键操作写入日志")
        (
            self.clean_page,
            self.vault_page,
            self.rules_page,
            self.log_page,
            self.git_page,
            self.move_page,
            self.model_page,
            self.apps_page,
            self.docker_page,
            self.map_page,
            self.schedule,
        )[TOOLS.index(page)]()

    def task(self, action, func, after=None, subject=""):
        if self.busy:
            return
        self.message.set(action + "…")

        def work():
            try:
                return func()
            except Exception as e:
                o.audit(action + "失败", subject, str(e)[:320])
                raise

        def done(v):
            self.message.set(action + "完成")
            if after:
                after(v)
            elif isinstance(v, str):
                messagebox.showinfo(action, v[:1800])

        self.worker(work, done)

    def buttons(self, actions):
        bar = ttk.Frame(self.body)
        bar.pack(fill="x", pady=5)
        for title, fn in actions:
            ttk.Button(bar, text=title, command=fn).pack(side="left", padx=(0, 5))
