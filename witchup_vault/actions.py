from .theme import MUTED, WARN
import os
import time
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import ops, projects, report
from .advice import ROUTES, advice, workshop
from .core import save
from .engine import W, key, sub


class Actions:
    def export_report(self):
        dst = filedialog.asksaveasfilename(
            defaultextension=".html",
            filetypes=[("HTML", "*.html")],
            initialfile="Witchup Vault-" + time.strftime("%Y%m%d-%H%M%S") + ".html",
        )
        if dst:
            if Path(dst).suffix.lower() != ".html":
                return messagebox.showwarning("无法导出", "请选择 HTML 文件")
            try:
                report.export(self.snapshot, dst)
                self.message.set("已导出本地报告，含私人路径，请勿上传。")
            except OSError as e:
                messagebox.showerror("导出失败", str(e))

    def decision(self, choice):
        r = self.selected()
        if not r or not r[2]:
            return
        path = Path(r[2])
        if path == Path(path.anchor):
            return messagebox.showwarning("范围过大", "请选择具体文件或目录")
        if messagebox.askokcancel(
            "保存本地偏好", choice + "\n" + str(path) + "\n保留或暂缓期间，该路径会从清理候选中排除。"
        ):
            ops.remember_choice(path, choice)
            self.show(self.page)
            self.message.set("已保存，可在清理与恢复的保护规则中查看或撤销。")

    def guarded(self):
        r = self.selected()
        if not r or not r[2]:
            return
        p = Path(r[2])
        route = (
            "steam"
            if workshop(p)
            else "git"
            if sub(p, W)
            else "models"
            if self.page in ("模型与精度", "工作流依赖")
            else advice(p)["action"]
        )
        if route == "steam":
            if messagebox.askokcancel(
                "Steam 工坊", advice(p)["danger"] + "\n打开 Wallpaper Engine 创意工坊，在已订阅项目中管理。"
            ):
                webbrowser.open("https://steamcommunity.com/app/431960/workshop/")
            return
        if route in ("uv", "pip", "npm"):
            from .DiskCare import L

            expected = L / {"uv": "uv/cache", "pip": "pip/cache", "npm": "npm-cache/_cacache"}[route]
            if key(p) == key(expected):
                return self.cache(route)
            return messagebox.showwarning("非默认位置", "无法确认目标对应的缓存工具，请在原软件中核对。")
        if route == "storage":
            return os.startfile("ms-settings:storagesense")
        if route == "recycle":
            return os.startfile("shell:RecycleBinFolder")
        if route == "git":
            if key(p) == key(W):
                return self.show("工作树")
            matches = projects.linked(p)
            if len(matches) == 1:
                return self.check_remote(matches[0])
            return self.show("工作树")
        if route == "review":

            def loaded(items):
                self.todo = [x for x in items if sub(x["p"], p)]
                self.mark.clear()
                self.show("清理预览")
                self.message.set("仅列出该范围通过条件的项目 · " + str(p))

            return self.task("创建只读候选清单", ops.candidates, loaded)
        if route == "protect":
            return self.decision("永久保留")
        target = {
            "models": "模型管理",
            "apps": "应用复核",
            "migration": "迁移与依赖",
            "docker": "Docker",
        }.get(route, "保护规则")
        self.show(target)
        if target in ("模型管理", "应用复核", "迁移与依赖"):
            for idx, item in enumerate(self.rows):
                if item[2] and sub(item[2], p):
                    self.tree.selection_set(str(idx))
                    self.tree.see(str(idx))
                    break

    def check_remote(self, p):
        if not messagebox.askokcancel(
            "核验可信工作树", str(p) + "\n将只读查询已配置的 Git 远端并核对本地文件。不会拉取、合并或删除。"
        ):
            return

        def done(msg):
            self.statuses[str(p)] = msg
            if self.snapshot:
                self.snapshot.setdefault("git_checks", {})[str(p)] = msg
                save("latest.json", self.snapshot)
            self.show("Codex 会话")
            messagebox.showinfo("远端核验", str(p) + "\n" + msg)

        self.task("Git 只读核验", lambda: projects.report_tree(p), done, p)

    def risk_bar(self, enabled):
        if not enabled:
            return
        bar = ttk.Frame(self.body)
        bar.pack(fill="x", pady=(0, 5))
        self.next_btn = ttk.Button(bar, text="安全处理", style="Go.TButton", command=self.guarded)
        self.next_btn.pack(side="right")
        choices = ["永久保留", "重要资料", "30 天后提醒", "90 天后提醒", "不再推荐", "撤销偏好"]
        choice = ttk.Combobox(bar, values=choices, width=12, state="readonly")
        choice.set("记住决定")
        choice.pack(side="right", padx=7)
        choice.bind("<<ComboboxSelected>>", lambda _: self.decision(choice.get()))

        self.warning = ttk.Label(
            bar, foreground=WARN, wraplength=550, font=("Microsoft YaHei UI", 10, "bold")
        )
        self.warning.pack(side="left", fill="x", expand=True)

    def describe(self, r):
        if not r or not r[2]:
            self.warning.configure(text="选择项目可查看影响和处理方式。", foreground=MUTED)
            self.next_btn.configure(state="disabled")
            return ""
        p = r[2]
        state = "保护" if "保护" in r[1] else "待核实"
        item = advice(p, state)
        if self.page in ("模型与精度", "工作流依赖") and not workshop(p):
            item.update(
                action="models",
                danger="直接移除可能导致工作流加载失败。",
                cost="高",
                action_required="先核对引用和恢复来源",
            )
        if sub(p, W) and not workshop(p):
            item.update(action="git")
        self.warning.configure(text=item["danger"], foreground=WARN)
        action = item["action"]
        self.next_btn.configure(text="永久保护" if action == "protect" else ROUTES[action], state="normal")
        memory = self.mem.get(key(p), {})
        return (
            "置信度 "
            + item["confidence"]
            + "（规则匹配） · 恢复成本 "
            + item["cost"]
            + " · "
            + item["action_required"]
            + "  "
            + memory.get("choice", "")
            + "\n"
        )
