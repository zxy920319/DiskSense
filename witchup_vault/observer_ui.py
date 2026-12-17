"""On-demand local reports. No data is read on opening a window."""
from datetime import datetime
import json
import os
from pathlib import Path
from queue import Queue, Empty
import subprocess
from threading import Thread
import time
import tkinter as tk
from tkinter import ttk

from .assistant_settings import HOME

ACTIONS = ("vault.summary", "home.cpu")


def fetch(action):
    if action not in ACTIONS:
        raise ValueError
    config = json.loads((HOME / "installation.json").read_text(encoding="utf-8-sig"))
    env = dict(os.environ, WITCHUP_ASSISTANT_HOME=str(HOME))
    for key in ("NODE_OPTIONS", "NODE_TLS_REJECT_UNAUTHORIZED", "NODE_USE_ENV_PROXY"):
        env.pop(key, None)
    run = subprocess.run([config["node"], "assistant.ts", "observe", action],
                         cwd=HOME / config["app"], env=env, stdin=subprocess.DEVNULL,
                         capture_output=True, check=True, timeout=100,
                         creationflags=subprocess.CREATE_NO_WINDOW)
    result = json.loads(run.stdout)
    if result["data"]["source"] != ("Vault" if action == ACTIONS[0] else "Home"):
        raise ValueError
    return result


def display_time(value):
    return datetime.fromtimestamp(value).strftime("%m-%d %H:%M:%S")


def summary(index, result):
    d = result["data"]
    if index == 0:
        values = (str(d["worktrees"]), f'{d["files"]:,}', f'{d["bytes"]/1024:,.1f} KiB')
        labels = {"available": "可用", "missing": "未找到", "unknown": "未知"}
        tools = "     ".join(f'{name}  {labels[d["tools"][key]]}' for key, name in
                             (("git", "Git"), ("node", "Node.js"), ("python", "Python")))
        note = "部分目录未统计" if d["partial"] else "统计完成"
        return values, d["repository"], tools + "\n" + note + " · 不包含点文件、隐藏点目录和链接"
    if d["count"] < 3 or not 0 <= time.time()-d["updated"] <= 900:
        return ("—",)*3, "暂无近期观测", "数据不足或已过期，请检查 Home 采样状态。"
    values = tuple(f'{d[k]:.1f}%' for k in ("latest", "median", "peak"))
    return values, f'最新采样 {display_time(d["updated"])}   ·   峰值 {display_time(d["when"])}', (
        f'过去 24 小时内最近 {d["count"]:,} 条有效记录。' + result["report"].splitlines()[-1])


def open_observer(parent):
    win = tk.Toplevel(parent)
    win.title("Assistant 分析 · Witchup Vault")
    win.resizable(True, False)
    body = ttk.Frame(win, padding=22)
    body.pack(fill="both", expand=True)
    head = ttk.Frame(body)
    head.pack(fill="x")
    ttk.Label(head, text="Assistant 分析", font=("Microsoft YaHei UI", 15, "bold")).pack(side="left")
    ttk.Label(head, text="本机只读   ·   不发送给 AI 模型").pack(side="right")
    tabs = ttk.Notebook(body)
    tabs.pack(fill="x", pady=(18, 12))
    panels = []
    for title, caption, names in (
        ("  项目分析  ", "Vault    /    当前绑定的本机项目", ("Git 工作树", "文件数量", "文件大小")),
        ("  RP4 CPU  ", "Home    /    RP4 主机 CPU 使用率", ("最近一次", "中位数", "峰值"))):
        page = ttk.Frame(tabs, padding=18)
        tabs.add(page, text=title)
        ttk.Label(page, text=caption).pack(anchor="w")
        row = ttk.Frame(page)
        row.pack(fill="x", pady=16)
        cards = []
        for name in names:
            card = tk.Frame(row, bg="#e7f3f0", padx=14, pady=10)
            card.pack(side="left", fill="both", expand=True, padx=3)
            tk.Label(card, text=name, bg="#e7f3f0", fg="#355c58").pack(anchor="w")
            value = tk.Label(card, text="—", bg="#e7f3f0", fg="#10574e", font=("Segoe UI", 15, "bold"))
            value.pack(anchor="w")
            cards.append(value)
        line = ttk.Label(page, font=("Microsoft YaHei UI", 10, "bold"))
        line.pack(anchor="w")
        detail = ttk.Label(page, wraplength=485, width=68, justify="left")
        detail.pack(fill="x", pady=(8, 0))
        panels.append((cards, line, detail))
    status = ttk.Label(body)
    status.pack(anchor="w")
    buttons = ttk.Frame(body)
    buttons.pack(fill="x", pady=(15, 0))
    repeat = tk.BooleanVar(win)
    follow = ttk.Checkbutton(buttons, text="每 30 秒刷新，持续 2 分钟", variable=repeat)
    follow.pack(side="left")
    generation = 0
    deadline = 0

    def stop():
        nonlocal generation
        generation += 1
        repeat.set(False)
        follow.configure(state="normal")
        cancel.configure(state="disabled")
        run.configure(state="normal")
        status.configure(text="已停止刷新。正在读取的结果将被丢弃。")

    def change(event=None):
        stop()
        index = tabs.index("current")
        cards, line, detail = panels[index]
        for label in cards:
            label.configure(text="—")
        line.configure(text="等待读取")
        detail.configure(text=("核验项目权限后，仅统计仓库、工作树、目录规模和开发工具。" if not index else
                               "仅读取 RP4 CPU 历史记录，不会更改家庭设备或自动化。"))
        run.configure(text="读取项目摘要" if not index else "读取 CPU 历史")
        status.configure(text="按需读取 · 关闭或切换页面即停止刷新")

    def begin():
        nonlocal deadline, generation
        generation += 1
        deadline = time.monotonic() + 120 if repeat.get() else 0
        follow.configure(state="disabled")
        cancel.configure(state="normal")
        run.configure(state="disabled")
        query(generation, tabs.index("current"))

    def query(token, index):
        if token != generation:
            return
        if deadline and time.monotonic() >= deadline:
            stop()
            return
        status.configure(text="正在核验授权并读取…")
        output = Queue()

        def worker():
            try:
                result = fetch(ACTIONS[index])
                output.put((summary(index, result), display_time(result["data"]["captured"])))
            except Exception:
                output.put(None)

        def poll():
            if token != generation:
                return
            try:
                answer = output.get_nowait()
            except Empty:
                win.after(100, poll)
                return
            cards, line, detail = panels[index]
            if answer is None:
                change()
                line.configure(text="未取得报告")
                detail.configure(text="请核对本机 Assistant 安装、Hub 授权和" +
                                 ("项目目录。" if not index else "RP4 连接。"))
                status.configure(text="读取失败，已停止刷新。")
                return
            (values, title, note), stamp = answer
            for card, value in zip(cards, values):
                card.configure(text=value)
            line.configure(text=title)
            detail.configure(text=note)
            again = time.monotonic()+30 < deadline
            if again:
                win.after(30000, lambda: query(token, index))
            else:
                stop()
            status.configure(text="采集于 " + stamp + "  ·  本地时间" + ("  ·  自动刷新中" if again else ""))

        Thread(target=worker, daemon=True).start()
        win.after(100, poll)

    cancel = ttk.Button(buttons, text="停止", command=stop)
    run = ttk.Button(buttons, command=begin)
    run.pack(side="right")
    cancel.pack(side="right", padx=8)
    tabs.bind("<<NotebookTabChanged>>", change)
    change()
    return win
