import queue
import tkinter as tk  # noqa: F401 - start.py uses hub.tk
from tkinter import messagebox, ttk

from witchup_vault import ops as o

from .app import Desktop
from .workspace import Workspace, HOME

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


class WitchupVault(Workspace, AgentPage, Maintenance, Monitor, Desktop):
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
        self.tree_rows = []
        super().__init__(w)
        self.image = __import__("PIL.ImageTk", fromlist=["PhotoImage"]).PhotoImage(icon())
        w.iconphoto(True, self.image)
        from .collaboration import Collaboration

        self.ai = Collaboration(self)
        self.ai.refresh()
        self.show(HOME)
        self.w.protocol("WM_DELETE_WINDOW", self.close_window)
        self.next_sample = 0
        self.next_alert = 0
        self.next_poll = 0
        self.notifications = queue.Queue()
        if not testing:
            self.w.after(3000, self.tick)

    def show(self, page):
        self.navigate(page)
        if page == HOME:
            if self.searchjob:
                self.w.after_cancel(self.searchjob)
                self.searchjob = None
            return self.inbox()
        if page not in TOOLS:
            return super().show(page)
        if self.searchjob:
            self.w.after_cancel(self.searchjob)
            self.searchjob = None
        for c in self.body.winfo_children():
            c.destroy()
        self.page = page
        self.title.configure(text=page)
        self.subtitle.configure(text="本机操作    ·    修改前核对范围，关键操作写入日志")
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
            ttk.Button(
                bar,
                text=title,
                command=fn,
                style="Danger.TButton" if title in {"清理低风险", "立即回收", "永久删除"} else "TButton",
            ).pack(side="left", padx=(0, 5))
