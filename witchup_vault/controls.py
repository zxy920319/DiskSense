"""Loopback-only inference and narrow, explicit cache operations."""

import collections
import csv
import ctypes
import http.client
import io
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from .engine import H, L, safe, unsafe

SYSTEM = Path(os.environ["SystemRoot"]) / "System32"


def invoke(cmd, timeout=12):
    result = subprocess.run(
        list(map(str, cmd)),
        shell=False,
        cwd=SYSTEM,
        capture_output=True,
        timeout=timeout,
        creationflags=0x08000000,
    )
    out = (result.stdout + result.stderr).decode("utf8", "replace").strip()
    if result.returncode:
        raise RuntimeError(out[:450] or "未能执行工具")
    return out


def running():
    try:
        return process_snapshot()
    except OSError:
        pass
    data = invoke([SYSTEM / "tasklist.exe", "/fo", "csv", "/nh"])
    result = collections.defaultdict(list)
    for row in csv.reader(io.StringIO(data)):
        if len(row) > 1:
            name = re.sub("[^a-z0-9]", "", Path(row[0]).stem.lower())
            result[name].append(row[0] + " PID " + row[1])
    if not result:
        raise RuntimeError("无法读取进程列表")
    return result


def cache_cmd(kind):
    if kind == "pip":
        exe = (
            Path(sys.executable).with_name("python.exe")
            if not getattr(sys, "frozen", False)
            else Path(shutil.which("python.exe") or "python.exe")
        )
        return [str(exe), "-I", "-m", "pip", "cache"], L / "pip/Cache", "purge", ("pip", "pip3", "uv")
    if kind == "uv":
        exe = H / ".local/bin/uv.exe"
        if not exe.is_file():
            raise RuntimeError("未找到用户目录下的 uv.exe")
        return [str(exe), "cache"], L / "uv/cache", "prune", ("uv", "uvx", "pip")
    if kind == "npm":
        exe = Path("C:/Program Files/nodejs/node.exe")
        js = exe.parent / "node_modules/npm/bin/npm-cli.js"
        if not exe.is_file() or not js.is_file():
            raise RuntimeError("未找到标准 Node.js 安装")
        return [str(exe), str(js), "cache"], L / "npm-cache", "verify", ("node", "npm", "npx")
    raise ValueError("不支持的命令")


def plan(kind):
    cmd, path, action, names = cache_cmd(kind)
    from witchup_vault import ops

    if ops.protected(path, recursive=True):
        raise ValueError("缓存目录受保护")
    if not safe(path) or not path.is_dir() or not safe(Path(cmd[0])):
        raise ValueError("默认缓存不可用或存在链接，已阻止。")
    if kind == "npm" and not safe(Path(cmd[1])):
        raise ValueError("npm 脚本位置不可信")
    if kind != "npm":
        if Path(invoke(cmd + ["dir"])) != path:
            raise ValueError("缓存重定向，请在原软件中检查")
    else:
        cmd += ["--cache", str(path)]
    if {"uv": "UV_CACHE_DIR", "npm": "NPM_CONFIG_CACHE", "pip": "PIP_CACHE_DIR"}[kind] in os.environ:
        raise ValueError("缓存环境变量有重定向，需手动检查。")
    procs = running()
    if len(procs) < 8:
        raise ValueError("进程列表可能不完整，已阻止缓存操作。")
    blocked = [p for name in names for p in procs.get(name, [])]
    if blocked:
        raise ValueError("发现相关进程，请关闭相关任务后重试：" + "、".join(blocked[:5]))
    for d, dirs, files in os.walk(path, onerror=lambda e: (_ for _ in ()).throw(e)):
        if any(unsafe((Path(d) / x).lstat()) for x in dirs + files):
            raise ValueError("缓存含链接或云文件，已阻止。")
    return cmd + [action], path, path.stat().st_ino


def apply(kind, approved):
    current = plan(kind)
    if current != approved:
        raise ValueError("缓存目标发生变化")
    from witchup_vault import ops

    ops.audit("开始缓存工具", current[1], kind)
    result = invoke(current[0], 600)
    ops.audit("缓存工具完成", current[1], kind)
    return result


def rpc(port, endpoint, obj=None):
    con = http.client.HTTPConnection("127.0.0.1", port, timeout=105 if obj else 3)
    try:
        con.request(
            "GET" if obj is None else "POST",
            endpoint,
            None if obj is None else json.dumps(obj).encode(),
            {"Content-Type": "application/json"},
        )
        r = con.getresponse()
        if r.status != 200:
            raise RuntimeError("HTTP " + str(r.status))
        return json.loads(r.read(2**20))
    finally:
        con.close()


def infer(stats, backend="自动"):
    prompt = (
        "你是本机磁盘审查助手。下方仅有统计数据。请用简体中文给出两条简短复核建议，说明不确定性，不输出删除命令，不将目录总量等同可释放空间。仅基于提供的证据，不推断硬盘故障、原因或建议提升权限。\\n"
        + json.dumps(stats, ensure_ascii=False)
    )
    errors = []
    for port in (11434, 8080):
        if backend != "自动" and str(port) not in backend:
            continue
        try:
            if port == 11434:
                ms = [
                    m
                    for m in rpc(port, "/api/tags")["models"]
                    if not m.get("remote_host") and not re.search("embed|cloud", m["name"], re.I)
                ]
                model = min(ms, key=lambda m: m.get("size", 0))["name"]
                answer = rpc(
                    port,
                    "/api/generate",
                    dict(
                        model=model, prompt=prompt, stream=False, think=False, options=dict(num_predict=420)
                    ),
                )["response"]
            else:
                data = rpc(port, "/v1/models")
                model = (data.get("data") or data["models"])[0]
                model = model.get("id") or model["name"]
                reply = rpc(
                    port,
                    "/v1/chat/completions",
                    dict(
                        model=model,
                        messages=[dict(role="user", content=prompt)],
                        temperature=0.1,
                        max_tokens=650,
                        stream=False,
                        chat_template_kwargs=dict(enable_thinking=False),
                    ),
                )
                answer = reply["choices"][0]["message"]["content"]
            answer = re.sub(r"<think>.*?</think>", "", answer or "", flags=re.S).strip()
            if answer:
                return f"127.0.0.1:{port} · {model}\n\n" + answer
            raise ValueError("模型没有返回正文")
        except Exception as e:
            errors.append(str(port) + " " + str(e)[:95])
    raise RuntimeError("本地模型不可用。" + " / ".join(errors))


def gpu():
    try:
        return (
            invoke(
                [
                    SYSTEM / "nvidia-smi.exe",
                    "--query-gpu=name,memory.total,memory.free",
                    "--format=csv,noheader,nounits",
                ]
            )
            .splitlines()[0]
            .rsplit(",", 2)
        )
    except Exception:
        return []


def process_snapshot():
    from ctypes import wintypes as w

    class ENTRY(ctypes.Structure):
        _fields_ = [
            ("size", w.DWORD),
            ("usage", w.DWORD),
            ("pid", w.DWORD),
            ("heap", ctypes.c_size_t),
            ("module", w.DWORD),
            ("threads", w.DWORD),
            ("ppid", w.DWORD),
            ("priority", w.LONG),
            ("flags", w.DWORD),
            ("name", w.WCHAR * 260),
        ]

    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    h = api.CreateToolhelp32Snapshot(2, 0)
    if h in (None, ctypes.c_void_p(-1).value):
        raise OSError("进程列表不可用")
    result = collections.defaultdict(list)
    e = ENTRY()
    e.size = ctypes.sizeof(e)
    h = ctypes.c_void_p(h)
    try:
        ok = api.Process32FirstW(h, ctypes.byref(e))
        while ok:
            result[re.sub("[^a-z0-9]", "", Path(e.name).stem.lower())].append(e.name + " PID " + str(e.pid))
            ok = api.Process32NextW(h, ctypes.byref(e))
    finally:
        api.CloseHandle(h)
    if not result:
        raise OSError("进程列表为空")
    return result


def installed():
    import winreg

    rows = {}
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for subdir in ("SOFTWARE\\", "SOFTWARE\\WOW6432Node\\"):
            try:
                with winreg.OpenKey(hive, subdir + r"Microsoft\Windows\CurrentVersion\Uninstall") as root:
                    for i in range(winreg.QueryInfoKey(root)[0]):
                        try:
                            with winreg.OpenKey(root, winreg.EnumKey(root, i)) as k:

                                def read(n):
                                    try:
                                        return str(winreg.QueryValueEx(k, n)[0])
                                    except OSError:
                                        return ""

                                name = read("DisplayName")
                                path = read("InstallLocation").strip('"')
                                if name and read("SystemComponent") != "1":
                                    rows[(name, read("DisplayVersion"))] = (
                                        path,
                                        read("Publisher"),
                                        int(read("EstimatedSize") or 0) * 1024,
                                    )
                        except (OSError, ValueError):
                            pass
            except OSError:
                pass
    return sorted([(n, v, *d) for (n, v), d in rows.items()])


def consumers(target):
    """Query Windows Restart Manager for a bounded set of recent files. Never stops apps."""
    import heapq
    from ctypes import wintypes as w

    if not safe(target):
        raise ValueError("该位置不可访问或已变化")
    paths = []
    if target.is_file():
        paths = [str(target)]
    else:
        latest = []
        n = 0
        for d, dirs, files in os.walk(target):
            dirs[:] = [k for k in dirs if safe(Path(d) / k)]
            for name in files:
                n += 1
                try:
                    p = Path(d) / name
                    s = p.lstat()
                    if not unsafe(s):
                        heapq.heappush(latest, (s.st_mtime, str(p)))
                        if len(latest) > 32:
                            heapq.heappop(latest)
                except OSError:
                    pass
                if n >= 4000:
                    break
            if n >= 4000:
                break
        paths = [v for t, v in latest]
    if not paths:
        return "没有可核验文件。"

    class PROC(ctypes.Structure):
        _fields_ = [("pid", w.DWORD), ("started", w.FILETIME)]

    class INFO(ctypes.Structure):
        _fields_ = [
            ("process", PROC),
            ("name", w.WCHAR * 256),
            ("svc", w.WCHAR * 64),
            ("type", w.DWORD),
            ("status", w.DWORD),
            ("session", w.DWORD),
            ("restart", w.BOOL),
        ]

    api = ctypes.WinDLL("rstrtmgr")
    handle = w.DWORD()
    buf = ctypes.create_unicode_buffer(33)
    rc = api.RmStartSession(ctypes.byref(handle), 0, buf)
    if rc:
        raise OSError("Windows 占用查询不可用 " + str(rc))
    try:
        files = (w.LPCWSTR * len(paths))(*paths)
        rc = api.RmRegisterResources(handle, len(paths), files, 0, None, 0, None)
        if rc:
            raise OSError("无法注册只读查询 " + str(rc))
        needed = w.UINT()
        count = w.UINT(256)
        flags = w.DWORD()
        values = (INFO * 256)()
        rc = api.RmGetList(handle, ctypes.byref(needed), ctypes.byref(count), values, ctypes.byref(flags))
        if rc:
            raise OSError("进程查询未完成 " + str(rc))
        details = "\n".join(f"{v.name} · PID {v.process.pid}" for v in values[: count.value])
        return (
            f"检查 {len(paths)} 个文件。目录模式仅抽样前 4,000 个文件中最近修改的 32 个。当前占用不能证明历史写入者。\n\n"
            + (details or "样本未报告占用，仍可能有其他引用。")
        )
    finally:
        api.RmEndSession(handle)
