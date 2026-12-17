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
from .observer_ui import display_time

DEFAULT = "ggml-org/Qwen4-35B-A3B-GGUF:Q4_K_M"
ACTIONS = ("home.sensor", "vault.project")
ERRORS = {
    "unregistered": "此仓库与 Hub 的授权项目不匹配。请核对仓库登记或本机只读映射。",
    "binding_changed": "本机映射与当前目录、设备或 Git 远端不一致。请重新核对映射。",
    "git_failed": "无法读取仓库的提交或暂存状态。请确认主仓有提交且 Git 可用。",
    "no_samples": "该指标最近 24 小时没有有效数字采样，请换一个指标。",
    "selection_changed": "该对象已不在当前列表，请刷新列表后重新选择。",
    "observer_unavailable": "本机读取进程未能返回结果。请确认 Assistant 已安装且可用。",
    "offline": "本机模型没有响应。请确认 llama 服务已在 8080 端口启动。",
    "missing": "所选模型未加载。请刷新模型列表或启动该模型。",
    "denied": "无法读取所选对象。请刷新列表，检查项目是否已登记、Hub 授权或设备采样。",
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
        return (f"{d['metric']} · {d['unit']} · 最近 24 小时内 {d['count']:,} 条有效采样\n"
                f"最新 {d['latest']}（{display_time(d['updated'])}） · 中位数 {d['median']}\n"
                f"最小值 {d['minimum']} · 最大值 {d['peak']}（{display_time(d['when'])}）")
    sync = "无可核验的上游" if d["ahead"] is None else f"领先 {d['ahead']}，落后 {d['behind']}（本地引用）"
    return (f"{d['repository']} · 最近提交 {display_time(d['committed'])}\n"
            f"冲突 {d['conflicts']} · 已暂存 {d['staged']} · {sync}")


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
    ttk.Label(top, text="本机推理  ·  只读").pack(side="right", padx=12)
    tabs = ttk.Notebook(body)
    tabs.pack(fill="x", pady=(14, 8))
    for name in ("  Home  /  家庭设备  ", "  Vault  /  本机项目  "):
        tabs.add(ttk.Frame(tabs), text=name)
    scope = ttk.Frame(body)
    scope.pack(fill="x", pady=(3, 10))
    picker = ttk.Combobox(scope, state="readonly", width=28, font=("Microsoft YaHei UI", 11))
    picker.pack(side="left", fill="x", expand=True)
    metric = ttk.Combobox(scope, state="readonly", width=25)
    reload_list = ttk.Button(scope, text="刷新列表", command=lambda:load())
    reload_list.pack(side="right", padx=(8, 0))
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

    catalog = []
    groups = []
    metrics = []
    def target():
        i = tabs.index("current")
        pos = picker.current()
        if pos < 0 or pos >= len(groups):
            return None
        if i:
            return groups[pos]
        k = metric.current()
        if k < 0 or k >= len(metrics) or metrics[k]["availability"] == "无记录":
            return None
        return metrics[k]

    def pick(event=None):
        metrics.clear()
        if not tabs.index("current") and picker.current() >= 0:
            group = groups[picker.current()]["group"]
            metrics.extend(sorted((r for r in catalog if r["group"] == group),
                                  key=lambda r: (r["availability"] != "近期", r["metric"])))
            names = []
            for row in metrics:
                title = row["metric"]+" · "+row["availability"]
                if sum(t["metric"] == row["metric"] for t in metrics)>1:
                    title += " · "+row["entity"].split(".",1)[-1]
                names.append(title)
            metric.configure(values=names, state="readonly")
            metric.set("选择指标")
            if len(names)==1:
                metric.current(0)
        reset()

    def load(event=None):
        catalog.clear()
        groups.clear()
        metrics.clear()
        i = tabs.index("current")
        picker.set("正在读取项目…" if i else "正在读取设备…")
        picker.configure(values=(), state="disabled")
        metric.set("选择指标")
        metric.configure(values=(), state="disabled")
        if i:
            metric.pack_forget()
        else:
            metric.pack(side="left", padx=(6, 0), before=reload_list)
        reset()
        refresh.configure(state="disabled")
        model.configure(state="disabled")
        token = generation
        results = Queue()

        def read_list():
            try:
                child = launch("observe", ("home.list", "vault.list")[i])
                out, _ = child.communicate(timeout=95)
                results.put(json.loads(out)["items"])
            except Exception:
                results.put([])

        def finish():
            if token != generation:
                return
            try:
                rows = results.get_nowait()
            except Empty:
                win.after(100, finish)
                return
            refresh.configure(state="normal")
            model.configure(state="readonly")
            catalog.extend(rows)
            by_id = {}
            for row in rows:
                by_id.setdefault(row["id"] if i else row["group"], row)
            groups.extend(sorted(by_id.values(), key=lambda r:r["label"].lower()))
            titles = []
            for item in groups:
                label = item["label"]
                if sum(r["label"]==label for r in groups)>1:
                    label += " · "+(item["id"] if i else item["group"])[:6]
                if not i and not any(r["group"]==item["group"] and r["availability"]!="无记录" for r in rows):
                    label += "（无近期记录）"
                titles.append(label)
            picker.configure(values=titles, state="readonly")
            picker.set(("选择本机项目" if i else "选择家庭设备")+f"  ·  {len(titles)}")
            status.configure(text=("来自 Vault 本机项目索引 · 仅独立 Git 主仓，分析时核验 Hub 授权" if i else
                                   "来自 Home · 近期为 15 分钟内，历史为 24 小时内") if rows else "未能读取列表，请检查连接和授权后刷新。")
        Thread(target=read_list, daemon=True).start()
        win.after(100, finish)

    def busy(active):
        for btn in (analyze, refresh):
            btn.configure(state="disabled" if active else "normal")
        if not target():
            analyze.configure(state="disabled")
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
        if target():
            add(picker.get() + ("" if i else "  /  "+target()["metric"]), "lead")
            add("分析冲突、暂存和提交同步风险。不扫描整个目录，不读取源码。" if i else
                "从选定指标的历史采样判断是否值得排查，并说明先查什么。")
        else:
            add("先选一个本机项目" if i else "先选一台设备和要看的指标", "lead")
            add("仅分析你选中的仓库。未登记或未授权的项目无法读取。" if i else
                "没有记录的指标不能分析。选择设备不会调用 AI。")
        add("点击「帮我分析」后，仅将当前对象的摘要和追问交给所选本机模型。")
        suggestion.configure(text=("什么情况下需要处理？", "还缺什么证据？")[i])
        status.configure(text="本机推理 · 切换对象清空对话" if i or metric.current() < 0 else ("该指标过去 24 小时没有有效记录，请换一个指标。" if not target() else "只分析历史记录，不代表当前状态。" if target()["availability"]=="历史" else "最近 15 分钟内有记录 · 切换对象清空对话"))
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
        if kind != "models" and not target():
            return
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
                proc = launch("analysis-models") if kind == "models" else launch("analyze", ACTIONS[i], model.get(), target()["id"])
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
                reason = ERRORS.get(result["error"], "本机分析失败，未生成报告。")
                status.configure(text="分析未完成")
                clear()
                add(picker.get(), "lead")
                add(reason)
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
    show = ttk.Button(quick, text="查看本次依据", command=details)
    show.pack(side="left")
    suggestion = ttk.Button(quick, command=lambda:start("ask", suggestion["text"]))
    suggestion.pack(side="left", padx=6)
    send = ttk.Button(footer, text="追问", command=lambda:start("ask", entry.get()))
    send.pack(side="right", padx=(8, 0))
    entry.bind("<Return>", lambda e:send.invoke())
    tabs.bind("<<NotebookTabChanged>>", load)
    picker.bind("<<ComboboxSelected>>", pick)
    metric.bind("<<ComboboxSelected>>", reset)
    model.bind("<<ComboboxSelected>>", choose)
    win.bind("<Destroy>", lambda event: close_session() if event.widget == win else None)
    return win
