"""On-demand local snapshots. Never persist arguments or process inventories."""

import hashlib
import http.client
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

import psutil
import win32gui
import win32process

RUNTIMES = {
    "node",
    "bun",
    "deno",
    "python",
    "pythonw",
    "uv",
    "uvx",
    "java",
    "javaw",
    "pwsh",
    "powershell",
    "wscript",
    "cscript",
    "llama-server",
}
AGENTS = {"codex", "claude", "hermes", "witchup-assistant"}
HOSTS = {"code", "cursor", "chrome", "msedge", "firefox", "explorer", "windowsterminal"}
PROTECTED = HOSTS | {
    "witchup vault",
    "ollama",
    "ollama app",
    "ollama_llama_server",
    "csrss",
    "wininit",
    "winlogon",
    "lsass",
    "svchost",
    "services",
    "dwm",
}
ERRORS = (OSError, ValueError, TypeError, KeyError, AttributeError, http.client.HTTPException)


@dataclass(frozen=True)
class Task:
    name: str
    source: str
    detail: str
    memory: int
    identity: str
    priority: bool
    blocked: str = ""
    pid: int = 0
    started: float = 0
    digest: str = ""


def ollama(payload=None):
    # Fixed loopback endpoint. No proxy, redirects, model downloads or prompts.
    conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=3)
    try:
        if payload is None:
            conn.request("GET", "/api/ps")
        else:
            conn.request("POST", "/api/generate", json.dumps(payload), {"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("Ollama")
        data = json.loads(response.read(1048576))
        if payload is None:
            return [
                (str(m["name"]), str(m["digest"]), int(m["size"]), int(m.get("size_vram", 0)))
                for m in data["models"]
            ]
    finally:
        conn.close()


def windows():
    visible = set()

    def visit(hwnd, _):
        if win32gui.IsWindowVisible(hwnd) and win32gui.GetWindowTextLength(hwnd):
            visible.add(win32process.GetWindowThreadProcessId(hwnd)[1])

    win32gui.EnumWindows(visit, None)
    return visible


def guard():
    me = psutil.Process()
    return me.username(), {p.pid for p in [me, *me.parents()]}


def protection(proc, exe, visible, context=None):
    if proc.pid in visible:
        return "有可见窗口"
    if (
        not exe
        or Path(exe).stem.lower() in PROTECTED
        or Path(exe).is_relative_to(Path(os.environ["SystemRoot"]))
    ):
        return "系统或宿主程序"
    user, protected = context or guard()
    if proc.pid in protected or proc.username() != user:
        return "非当前用户或 Vault 执行链"
    return ""


def ancestry(proc, procs, ppids):
    chain = []
    seen = {proc.pid}
    while len(chain) < 10:
        parent = procs.get(ppids.get(proc.pid))
        if not parent or parent.pid in seen or parent.create_time() > proc.create_time():
            break
        chain.append((parent.pid, Path(parent.info["name"] or "未知").stem.lower()))
        seen.add(parent.pid)
        proc = parent
    return chain


def describe(proc, visible, ports, chain, context):
    info = proc.info
    exe = info["exe"] or ""
    name = info["name"] or "未知"
    stem = Path(name).stem.lower()
    agent = next((n for _, n in chain if n in AGENTS), None)
    owner = chain[0][1] if chain else "未知"
    attached = any(pid in visible and n != "explorer" for pid, n in chain)
    runtime = stem in RUNTIMES or stem.startswith("python")
    script = cwd = ""
    if runtime:
        try:
            cwd = str(proc.cwd())
        except (psutil.Error, OSError):
            pass
        try:
            args = proc.cmdline()[1:]
            for i, arg in enumerate(args):
                if arg in ("-c", "-e", "-Command", "--eval"):
                    break
                if arg == "-m" and i + 1 < len(args):
                    script = args[i + 1]
                    break
                if not arg.startswith("-") and arg.lower().endswith(
                    (".py", ".js", ".mjs", ".cjs", ".ps1", ".jar")
                ):
                    script = arg
                    break
        except (psutil.Error, OSError):
            pass
    memory = info["memory_info"].rss if info["memory_info"] else 0
    own_window = proc.pid in visible
    blocked = protection(proc, exe, visible, context)
    priority = (
        not blocked
        and (
            not attached or (runtime and agent and (ports or script)) or memory >= 512 * 1024**2 and runtime
        )
        and (runtime or ports or memory >= 512 * 1024**2 or owner == "未知")
    )
    label = Path(script).name if script else name
    detail = f"{exe or name} · {'有可见窗口' if own_window else '未发现有标题的可见窗口'} · TCP {ports or '未检测到'}"
    if cwd:
        detail += f" · 目录 {cwd}"
    if script:
        detail += f" · {script}"
    detail += " · 父链 " + (" ← ".join(n for _, n in chain) or "未知")
    identity = hashlib.sha256(
        repr((exe.lower(), script.lower(), cwd.lower(), owner)).encode("utf8", "replace")
    ).hexdigest()
    return Task(
        label,
        f"疑似 {agent}" if agent else f"父进程 {owner}",
        detail,
        memory,
        identity,
        bool(priority),
        blocked,
        proc.pid,
        proc.create_time(),
    )


def scan():
    rows, warnings = [], []
    visible = windows()
    ports = {}
    try:
        for c in psutil.net_connections("tcp"):
            if c.status == "LISTEN":
                ports.setdefault(c.pid, set()).add(c.laddr.port)
    except (psutil.Error, OSError, RuntimeError):
        warnings.append("TCP 表不可用")
    skipped = 0
    context = guard()
    # On Windows each Process.ppid() rebuilds the entire PID map (psutil 7.2.2).
    ppids = psutil._psplatform.ppid_map()
    psutil.process_iter.cache_clear()
    procs = {p.pid: p for p in psutil.process_iter(["name", "exe", "memory_info"])}
    for p in procs.values():
        if p.pid <= 4:
            continue
        try:
            rows.append(
                describe(
                    p,
                    visible,
                    ",".join(map(str, sorted(ports.get(p.pid, ())))),
                    ancestry(p, procs, ppids),
                    context,
                )
            )
        except (psutil.Error, OSError):
            skipped += 1
    if skipped:
        warnings.append(f"{skipped} 个进程无法访问或已退出")
    try:
        for name, digest, total, vram in ollama():
            rows.append(
                Task(
                    name,
                    "Ollama 已加载",
                    f"模型总占用含显存 {vram / 1024**3:.2f} GiB · 仅释放运行实例，保留文件",
                    total,
                    "model:" + name,
                    True,
                    digest=digest,
                )
            )
    except ERRORS:
        warnings.append("本机 Ollama 未响应或不可用")
    return sorted(rows, key=lambda r: r.memory, reverse=True), warnings


def stop(row):
    if row.blocked:
        return row.blocked
    if not row.pid and not row.digest:
        return "缺少模型标识，未操作"
    if row.digest:
        if not any(n == row.name and d == row.digest for n, d, *_ in ollama()):
            return "模型已变化，未操作"
        ollama({"model": row.name, "keep_alive": 0, "stream": False})
        for _ in range(5):
            if not any(n == row.name for n, *_ in ollama()):
                return "已释放"
            time.sleep(0.4)
        return "仍在加载列表"
    p = psutil.Process(row.pid)
    if p.create_time() != row.started or protection(p, p.exe(), windows()):
        return "进程或窗口已变化，未操作"
    p.kill()
    p.wait(3)
    return "原进程已退出"


def stop_selected(rows):
    results = []
    for row in rows:
        try:
            result = stop(row)
        except (psutil.Error, *ERRORS) as exc:
            result = "未确认停止 · " + type(exc).__name__
        results.append(f"{row.name} {row.pid or ''} · {result}")
    return results
