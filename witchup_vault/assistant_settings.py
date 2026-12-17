"""Local desktop settings. Assistant owns provider credentials and pairing."""
import json
import os
from pathlib import Path
import subprocess
from threading import Thread
from queue import Queue, Empty
import tkinter as tk
from tkinter import ttk

HOME = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Witchup Assistant"
OPTIONS = {"Codex · OpenAI": "codex", "OpenAI 兼容": "openai", "Ollama": "ollama"}
DEFAULTS = {"openai": "http://localhost:8080/v1", "ollama": "http://127.0.0.1:11434"}


def invoke(action, data):
    config = json.loads((HOME / "installation.json").read_text(encoding="utf-8-sig"))
    env = dict(os.environ, WITCHUP_ASSISTANT_HOME=str(HOME))
    for key in ("NODE_OPTIONS", "NODE_TLS_REJECT_UNAUTHORIZED", "NODE_USE_ENV_PROXY"):
        env.pop(key, None)
    if action in ("启动", "停止", "连接 Hub"):
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        args = {"启动": [], "停止": ["-Stop"], "连接 Hub": ["-Pair"]}[action]
        subprocess.Popen([str(shell), "-NoProfile", "-File", str(HOME / "Assistant.ps1"), *args],
                         cwd=HOME, env=env, creationflags=subprocess.CREATE_NO_WINDOW,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {}
    result = subprocess.run([config["node"], "assistant.ts", action], cwd=HOME / config["app"],
                            input=json.dumps(data).encode(), env=env, capture_output=True,
                            timeout=15, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    response = json.loads(result.stdout)
    if "error" in response:
        raise ValueError()
    return response


def open_settings(parent):
    win = tk.Toplevel(parent)
    win.title("Assistant 设置 · Witchup Vault")
    win.resizable(True, False)
    panel = ttk.Frame(win, padding=22)
    panel.pack(fill="both", expand=True)
    panel.columnconfigure(1, weight=1)
    ttk.Label(panel, text="本机 Assistant", font=("Microsoft YaHei UI", 14, "bold")).grid(
        row=0, columnspan=3, sticky="w", pady=(0, 12))
    from .analysis_ui import open_observer
    ttk.Button(panel, text='AI 分析', command=lambda: open_observer(win)).grid(row=0, column=2, sticky='e', pady=(0, 12))
    provider = ttk.Combobox(panel, values=list(OPTIONS), state="readonly", width=42)
    provider.current(0)
    base = ttk.Entry(panel, width=42)
    model = ttk.Combobox(panel, width=42)
    key = ttk.Entry(panel, show="*")
    clear = tk.BooleanVar(win)
    erase = ttk.Checkbutton(panel, text="清除已存密钥", variable=clear)
    erase.grid(row=4, column=2, padx=(8, 0))
    for i, (name, widget) in enumerate(
            [("服务类型", provider), ("接口地址", base), ("模型 ID", model), ("API 密钥", key)], 1):
        ttk.Label(panel, text=name).grid(row=i, column=0, sticky="w", padx=(0, 14))
        widget.grid(row=i, column=1, sticky="ew", pady=5)
    tip = ttk.Label(panel, wraplength=480)
    tip.grid(row=5, columnspan=3, sticky="w", pady=(8, 14))
    status = ttk.Label(panel, text="读取本机配置…", wraplength=480)
    status.grid(row=6, columnspan=3, sticky="w")
    actions = ttk.Frame(panel)
    actions.grid(row=7, columnspan=3, sticky="ew", pady=(18, 0))
    results = Queue()
    busy = False

    def change(saved=None):
        saved = saved or {}
        kind = OPTIONS[provider.get()]
        for entry in (base, model, key):
            entry.configure(state="normal")
            entry.delete(0, "end")
        model.configure(values=())
        clear.set(False)
        base.insert(0, saved.get("base", DEFAULTS.get(kind, "")))
        model.set(saved.get("model", ""))
        for control in (base, model, key, read, erase):
            control.configure(state="disabled" if kind == "codex" else "normal")
        tip.configure(text="每次确认审核后，新建独立 Codex 会话，将选定的任务字段发送给 OpenAI。"
                      if kind == "codex" else
                      ("已保存密钥。同一地址留空沿用。" if saved.get("hasKey") else "本机服务可留空密钥。")
                      + "更换地址或服务需重新填写。请确认接口可信，审核内容会发往该服务。")
        status.configure(text="保存后请停止再启动 Assistant。切换服务将替换旧配置。")

    def poll(action):
        nonlocal busy
        try:
            response = results.get_nowait()
        except Empty:
            win.after(80, poll, action)
            return
        busy = False
        provider.configure(state="readonly")
        for control in (base, model, key, erase, read):
            control.configure(state="disabled" if OPTIONS[provider.get()] == "codex" else "normal")
        if response is None:
            status.configure(text={"settings": "无法读取配置，请检查本机 Assistant 是否已安装。",
                                   "models": "读取失败。请检查服务是否已启动、地址和密钥是否正确。"
                                   }.get(action, "操作失败，请检查本机安装、模型 ID 和接口地址。"))
        elif action == "settings":
            provider.set(next(k for k, v in OPTIONS.items() if v == response["provider"]))
            change(response)
        elif action == "models":
            names = response["models"]
            model.configure(values=names)
            if names and model.get() not in names:
                model.current(0)
            status.configure(text=f"找到 {len(names)} 个模型。选择模型并保存后生效。")
        elif action == "configure":
            key.delete(0, "end")
            clear.set(False)
            if OPTIONS[provider.get()] != "codex":
                tip.configure(text="同一服务和地址留空沿用已有密钥。更换地址需重新填写。")
            status.configure(text="已保存。若 Assistant 正在运行，请停止后再启动。")
        else:
            status.configure(text="请在 Hub 核对短码并确认。" if action == "连接 Hub"
                             else f"已请求{action}，请在 Hub 查看连接状态。")

    def submit(action):
        nonlocal busy
        if busy:
            return
        data = {}
        if action in ("models", "configure"):
            data = dict(provider=OPTIONS[provider.get()], base=base.get().strip(),
                        secret=key.get(), model=model.get().strip(), clear=clear.get())
            if data["secret"] and clear.get():
                status.configure(text="请先取消清除密钥，或删除新填入的密钥。")
                return
        busy = True
        for control in (provider, base, model, key, erase, read):
            control.configure(state="disabled")
        status.configure(text="正在处理…")

        def worker():
            try:
                results.put(invoke(action, data))
            except Exception:
                results.put(None)

        Thread(target=worker, daemon=True).start()
        win.after(80, poll, action)

    read = ttk.Button(panel, text="读取模型列表", command=lambda: submit("models"))
    read.grid(row=3, column=2, padx=(8, 0))
    for name in ("连接 Hub", "启动", "停止"):
        ttk.Button(actions, text=name, command=lambda a=name: submit(a)).pack(side="left", padx=(0, 5))
    ttk.Button(actions, text="保存设置", command=lambda: submit("configure")).pack(side="right")
    provider.bind("<<ComboboxSelected>>", lambda e: change())
    submit("settings")
    return win
