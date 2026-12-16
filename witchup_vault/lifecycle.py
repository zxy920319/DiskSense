"""On-demand inventory and explicitly confirmed manual removal."""

import json
import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import projects as pj
from .engine import W, key, safe, sessions

WEEK = 7 * 86400
CACHES = {"node_modules", ".venv", ".next", "__pycache__", ".pytest_cache", ".cache"}


def expiry(last, threads, valid, now):
    if not valid or not threads or not all(v[0] for v in threads.values()):
        return "会话未知", last
    last = max(last, max(v[0] for v in threads.values()))
    return ("已过期" if now - last >= WEEK else "活跃"), last


def measure(path):
    total = deps = last = links = 0
    stack = [(r"\\?" + "\\" + str(path) if os.name == "nt" and path.drive.endswith(":") else path, False)]
    while stack:
        root, cached = stack.pop()
        with os.scandir(root) as items:
            for entry in items:
                if entry.is_symlink() or entry.is_junction():
                    links += 1
                    continue
                if entry.name == ".git":
                    continue
                if entry.is_dir():
                    stack.append((entry.path, cached or entry.name in CACHES))
                else:
                    stat = entry.stat()
                    total += stat.st_size
                    if cached:
                        deps += stat.st_size
                    else:
                        last = max(last, stat.st_mtime)
    return total, deps, last, links


def scan(extra=(), progress=None):
    refs, mode, errors = sessions()
    paths = set(extra)
    for folder in W.iterdir() if W.exists() else ():
        if folder.is_dir():
            paths.update(pj.linked(folder))

    def inspect(p):
        try:
            if not safe(p) or not (p / ".git").is_file():
                raise ValueError("非链接工作树")
            total, deps, last, links = measure(p)
            t = refs.get(key(W / p.relative_to(W).parts[0]), {}) if p.is_relative_to(W) else {}
            status, last = expiry(last, t, mode == "索引" and not errors, time.time())
            head = pj.git(p, "log", "-1", "--format=%h %cs")
            branch = pj.git(p, "branch", "--show-current") or "Detached HEAD"
            changes = pj.git(p, "status", "--porcelain", "--ignored=matching", "-unormal", raw=True)
            codes = [line[:2] for line in changes.splitlines()]
            ignored, unknown = codes.count(b"!!"), codes.count(b"??")
            reason = "待核验交付" if status == "已过期" else "保留 · " + status
            if branch == "Detached HEAD":
                reason = "保护 · 无本地分支"
            if codes or links:
                reason = "保护 · 有本地文件或链接"
            detail = (
                f"{branch} · {head}\n会话 {len(t)} · {mode} · 索引错误 {errors}\n"
                f"最近活动 {time.strftime('%Y-%m-%d %H:%M', time.localtime(last))}\n"
                f"修改 {len(codes) - ignored - unknown} · 未跟踪 {unknown} · 忽略 {ignored} · 链接 {links}\n"
                f"依赖及缓存 {deps:,} 字节，仅估算，未验证可重建。\n{reason}"
            )
            return p, (status, total, deps, reason, detail)
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            return p, ("未知", 0, 0, "保护 · 扫描失败", str(exc))

    with ThreadPoolExecutor(4) as pool:
        result = {}
        for path, item in pool.map(inspect, sorted(paths)):
            result[path] = item
            if progress and (len(result) % 20 == 0 or len(result) == len(paths)):
                progress(result.copy(), len(paths))
        return result


CACHE = "worktree-inventory-v1.json"


def restore(snapshot):
    try:
        stamp = snapshot["time"]
        if not isinstance(stamp, int) or not 0 < stamp <= time.time():
            return {}, 0
        data = {}
        for name, item in snapshot["rows"].items():
            path = Path(name)
            if not path.is_relative_to(W) or ".." in path.parts:
                continue
            age, total, deps, reason, detail = item
            if not all(isinstance(s, str) for s in (age, reason, detail)):
                continue
            if isinstance(total, int) and isinstance(deps, int) and 0 <= deps <= total:
                data[path] = tuple(item)
        return data, stamp
    except (AttributeError, TypeError, KeyError, ValueError):
        return {}, 0


def order(data, p):
    age, total, deps, *_ = data.get(p, ("", 0, 0))
    return age != "已过期", -deps, -total, str(p)


def delivery(p, head):
    remote = "origin"
    info = pj.git(p, "ls-remote", "--symref", remote, "HEAD")
    ref = re.search(r"^ref: refs/heads/(.+)\tHEAD$", info, re.MULTILINE)
    tip = re.search(r"^([a-f0-9]{40,64})\tHEAD$", info, re.MULTILINE)
    if not ref or not tip:
        raise ValueError("远端默认分支未知")
    base = ref[1]
    try:
        pj.git(p, "merge-base", "--is-ancestor", head, tip[1])
        return f"已合并 · {base} 包含 {head[:10]}"
    except ValueError:
        pass
    url = pj.git(p, "remote", "get-url", remote)
    repo = re.fullmatch(r"(?:https://github\.com/|git@github\.com:)([\w.-]+/[\w.-]+?)(?:\.git)?", url)
    if repo:
        gh = Path("C:/Program Files/GitHub CLI/gh.exe")
        prs = json.loads(pj.run([gh, "api", f"repos/{repo[1]}/commits/{head}/pulls"]))
        for pr in prs:
            if (
                pr["head"]["sha"] == head
                and pr["base"]["ref"] == base
                and pr["base"]["repo"]["full_name"].lower() == repo[1].lower()
                and pr["merged_at"]
                and pr["merge_commit_sha"]
            ):
                return f"已合并 · PR #{pr['number']} → {base} · {head[:10]}"
    raise ValueError("未证实合并，可能缺少远端对象或 PR 证据")


def preview(p, abandon):
    state = pj.local_tree(p)
    pj.latest(p)  # Reject links and special files before removal.
    evidence = "主动放弃 · 未要求合并" if abandon else delivery(p, state["head"])
    if pj.busy(p):
        raise ValueError("工作树正在使用")
    return state, evidence


def remove(approved, abandon):
    state, evidence = approved
    p = Path(state["path"])
    action = "手动放弃" if abandon else "移除已交付工作树"
    if preview(p, abandon) != approved or pj.local_tree(p) != state:
        raise ValueError("工作树或交付状态变化，请重新确认")
    pj.o.audit("准备" + action, p, state["head"] + " " + evidence)
    pj.git(state["main"], "worktree", "remove", "--", str(p))
    pj.o.audit("完成" + action, p, state["head"])
    pj.forget(p)
