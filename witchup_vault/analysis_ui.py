"""Local AI decisions in Vault. The Assistant owns evidence and conversation."""
import json
import os
from queue import Queue, Empty
import subprocess
from threading import Thread
import tkinter as tk
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText

from .assistant_settings import HOME
from .observer_ui import open_metrics, display_time

DEFAULT = "ggml-org/Qwen4-35B-A3B-GGUF:Q4_K_M"
ACTIONS = ("home.cpu", "vault.summary")
ERRORS = {
    "offline": "本机模型没有响应。请确认 llama 服务已在 8080 端口启动。",
    "missing": "所选模型未加载。请刷新模型列表或启动该模型。",
    "denied": "无法核验当前对象或读取授权。请检查设备连接和项目权限。",
    "expired": "本次分析已过期，请重新分析。",
    "stale": "最近的设备采样不足或已过期，请查看原始统计。",
    "format": "模型没有返回完整分析，请重新分析。",
}


def launch(*args):
    config = json.loads((HOME / "installation.json").read_text(encoding="utf-8-sig"))
    env = dict(os.environ, WITCHUP_ASSISTANT_HOME=str(HOME))
    for key in ("NODE_OPTIONS", "NODE_TLS_REJECT_UNAUTHORIZED", "NODE_USE_ENV_PROXY"):
        env.pop(key, None)
    return subprocess.Popen([config["node"], "assistant.ts", *args], cwd=HOME/config["app"],
                            env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)


def evidence(d):
    if d["source"] == "Home":
        return (f"RP4 CPU · 最近 24 小时内 {d['count']:,} 条有效采样\n"
                f"最新 {d['latest']}%（{display_time(d['updated'])}） · 中位数 {d['median']}%\n"
                f"峰值 {d['peak']}%（{display_time(d['when'])}）")
    return (f"{d['repository']} · {d['worktrees']} 个工作树\n"
            f"{d['files']:,} 个文件 · {d['bytes']:,} 字节 · 排除点文件及链接\n"
            + "   ".join(f"{k} {v}" for k,v in d["tools"].items())
            + (" · 统计不完整" if d["partial"] else ""))


def open_observer(parent):
    win = tk.Toplevel(parent)
    win.title("Assistant 分析 · Witchup Vault")
    win.geometry("710x680")
    win.minsize(580, 510)
    body = ttk.Frame(win, padding=20)
    body.pack(fill="both", expand=True)
    top = ttk.Frame(body)
    top.pack(fill="x")
    ttk.Label(top, text="Assistant", font=("Segoe UI", 17, "bold")).pack(side="left")
    ttk.Button(top, text="查看原始统计", command=lambda: open_metrics(win)).pack(side="right")
    ttk.Label(top, text="本机推理  ·  只读").pack(side="right", padx=12)
    tabs = ttk.Notebook(body)
    tabs.pack(fill="x", pady=(14, 8))
    for name in ("  Home  /  RP4 CPU  ", "  Vault  /  绑定项目  "):
        tabs.add(ttk.Frame(tabs), text=name)
    bar = ttk.Frame(body)
    bar.pack(fill="x")
    ttk.Label(bar, text="本机模型").pack(side="left")
    model = ttk.Combobox(bar, state="readonly", width=33)
    model.pack(side="left", fill="x", expand=True, padx=8)
    status = ttk.Label(body, wraplength=535)
    status.pack(anchor="w", pady=8)
    footer = ttk.Frame(body)
    footer.pack(side="bottom", fill="x", pady=(10, 0))
    quick = ttk.Frame(body)
    quick.pack(side="bottom", fill="x", pady=(10, 0))
    text = ScrolledText(body, wrap="word", padx=18, pady=14, font=("Microsoft YaHei UI", 10),
                        relief="flat", bg="#fafbf9", fg="#243831", spacing2=4, spacing3=6)
    text.pack(fill="both", expand=True)
    text.tag_configure("lead", font=("Microsoft YaHei UI", 13, "bold"), foreground="#104e42", spacing3=12)
    text.tag_configure("label", font=("Microsoft YaHei UI", 10, "bold"), foreground="#216557", spacing1=8)
    ttk.Label(footer, text="继续问").pack(side="left", padx=(0, 8))
    entry = ttk.Entry(footer, font=("Microsoft YaHei UI", 11))
    entry.pack(side="left", fill="x", expand=True, ipady=5)
    proc = None
    generation = 0
    data = None
    history = []
    prefs = HOME / "analysis-models.json"
    try:
        selected = json.loads(prefs.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        selected = {}

    def add(value, tag=""):
        text.configure(state="normal")
        text.insert("end", value+"\n", tag)
        text.configure(state="disabled")

    def clear():
        text.configure(state="normal")
        text.delete("1.0", "end")
        text.configure(state="disabled")

    def close_session():
        nonlocal proc, generation
        generation += 1
        if proc and proc.poll() is None:
            proc.kill()
        proc = None

    def busy(active):
        for btn in (analyze, refresh):
            btn.configure(state="disabled" if active else "normal")
        model.configure(state="disabled" if active else "readonly")
        cancel.configure(state="normal" if active else "disabled")
        for control in (entry, send, suggestion):
            control.configure(state="normal" if not active and proc and data else "disabled")
        show.configure(state="normal" if data else "disabled")

    def reset(event=None):
        nonlocal data
        close_session()
        data = None
        history.clear()
        analyze.configure(text="帮我分析")
        entry.configure(state="normal")
        entry.delete(0, "end")
        i = tabs.index("current")
        model.set(selected.get(ACTIONS[i], DEFAULT))
        clear()
        add(("这台设备现在需要处理吗？", "这个项目有哪些开发环境风险？")[i], "lead")
        add(("根据 RP4 最近的 CPU 采样，判断是否需要排查，并说明先查什么。",
             "根据工作树、工具可用性和目录统计，识别可能的阻碍。不读取源码。")[i])
        add("点击「帮我分析」后，仅将当前对象的摘要和你的追问交给所选本机模型。")
        suggestion.configure(text=("峰值可能是什么原因？", "还缺什么证据？")[i])
        status.configure(text="127.0.0.1:8080  ·  不自动切换模型  ·  切换对象清空对话")
        busy(False)

    def choose(event):
        selected[ACTIONS[tabs.index("current")]] = model.get()
        try:
            prefs.write_text(json.dumps(selected), encoding="utf-8")
        except OSError:
            reset()
            status.configure(text="偏好无法保存，本次窗口内有效。")
            return
        reset()

    def details():
        if not data:
            return
        from tkinter.messagebox import showinfo
        showinfo("本次分析依据 · 本地时间", evidence(data), parent=win)

    def start(kind, question=""):
        nonlocal proc, generation, data
        if kind != "ask":
            reset()
        elif not question.strip() or not proc:
            return
        if len(question) > 600:
            status.configure(text="请将问题缩短至 600 字以内。")
            return
        i = tabs.index("current")
        token = generation
        if proc is None:
            try:
                proc = launch("analysis-models") if kind == "models" else launch("analyze", ACTIONS[i], model.get())
            except Exception:
                status.configure(text="Assistant 启动失败，请检查本机安装。")
                return
        child = proc
        busy(True)
        status.configure(text="正在读取模型…" if kind == "models" else "正在核验授权并分析…")
        output = Queue()

        def run():
            try:
                if kind != "models":
                    child.stdin.write((json.dumps({"question":question})+"\n").encode())
                    child.stdin.flush()
                output.put(json.loads(child.stdout.readline()))
            except Exception:
                output.put({"error":"expired" if kind=="ask" else "offline"})

        def poll():
            nonlocal data
            if token != generation:
                return
            try:
                result = output.get_nowait()
            except Empty:
                win.after(90, poll)
                return
            if "error" in result:
                reset()
                status.configure(text=ERRORS.get(result["error"], ERRORS["offline"]))
                return
            if kind == "models":
                close_session()
                model.configure(values=result["models"])
                status.configure(text=f"找到 {len(result['models'])} 个本机模型。选择仅对当前用途生效。")
            else:
                data = result["data"]
                history[:] = history[-2:]
                history.append((question, result["answer"]))
                clear()
                for pos, (q, answer) in enumerate(reversed(history)):
                    if pos:
                        add("之前的分析", "label")
                    if q:
                        add("你问 · "+q, "label")
                    add(answer["decision"], "lead")
                    for key, label in (("next", "建议先做"), ("evidence", "判断依据"), ("limits", "还不能确定")):
                        add(label, "label")
                        add(answer[key])
                text.yview_moveto(0)
                status.configure(text=f"{data['source']}  ·  {display_time(data['captured'])} 快照  ·  追问沿用此快照，10 分钟内有效")
                entry.configure(state="normal")
                entry.delete(0, "end")
                analyze.configure(text="重新分析")
            busy(False)
            if data:
                entry.focus_set()

        Thread(target=run, daemon=True).start()
        win.after(90, poll)

    refresh = ttk.Button(bar, text="刷新模型", command=lambda:start("models"))
    refresh.pack(side="left")
    analyze = tk.Button(bar, text="帮我分析", command=lambda:start("analyze"), bg="#145c4d", fg="white", activebackground="#104e42", activeforeground="white", relief="flat", padx=13, pady=4, cursor="hand2")
    analyze.pack(side="left", padx=(6, 0))
    cancel = ttk.Button(quick, text="停止", command=reset)
    cancel.pack(side="right")
    show = ttk.Button(quick, text="查看采样依据", command=details)
    show.pack(side="left")
    suggestion = ttk.Button(quick, command=lambda:start("ask", suggestion["text"]))
    suggestion.pack(side="left", padx=6)
    send = ttk.Button(footer, text="追问", command=lambda:start("ask", entry.get()))
    send.pack(side="right", padx=(8, 0))
    entry.bind("<Return>", lambda e:send.invoke())
    tabs.bind("<<NotebookTabChanged>>", reset)
    model.bind("<<ComboboxSelected>>", choose)
    win.bind("<Destroy>", lambda event: close_session() if event.widget == win else None)
    reset()
    return win
