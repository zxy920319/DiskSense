"""On-demand inventory and explicitly confirmed manual removal."""

import json
import os
import re
import subprocess
import shutil
import uuid
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import projects as pj
from .engine import W, key, safe, sessions, task_row, worktrees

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


def scan(extra=(), progress=None, session_view=None):
    refs, mode, errors = sessions()
    discovered = set(worktrees(W))
    paths = discovered.union(extra)

    def inspect(p):
        try:
            if not safe(p) or not (p / ".git").is_file():
                raise ValueError("非链接工作树")
            total, deps, last, links = measure(p)
            t = refs.get(key(W / p.relative_to(W).parts[0]), {}) if p.is_relative_to(W) else {}
            modified = last
            status, last = expiry(last, t, mode == "索引" and not errors, time.time())
            head = pj.git(p, "log", "-1", "--format=%h %cs")
            branch = pj.git(p, "branch", "--show-current") or "Detached HEAD"
            changes = pj.git(p, "status", "--porcelain", "--ignored=matching", "-unormal", raw=True)
            codes = [line[:2] for line in changes.splitlines()]
            ignored, unknown = codes.count(b"!!"), codes.count(b"??")
            reason = "待核验交付" if status == "已过期" else "保留 · " + status
            if branch == "Detached HEAD":
                reason = "游离提交 · 需核验合并"
            if len(codes) > ignored:
                reason = "保护 · 未提交或未跟踪"
            elif ignored or links:
                reason = "待核验 · 忽略项或链接"
            detail = (
                f"{branch} · {head}\n会话 {len(t)} · {mode} · 索引错误 {errors}\n"
                f"最近活动 {time.strftime('%Y-%m-%d %H:%M', time.localtime(last))}\n"
                f"修改 {len(codes) - ignored - unknown} · 未跟踪 {unknown} · 忽略 {ignored} · 链接 {links}\n"
                f"依赖及缓存 {deps:,} 字节，仅估算，未验证可重建。\n{reason}"
            )
            return p, (status, total, deps, reason, detail), modified
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            return p, ("未知", 0, 0, "保护 · 扫描失败", str(exc)), 0

    with ThreadPoolExecutor(4) as pool:
        result = {}
        jobs = []
        for path, item, modified in pool.map(inspect, sorted(paths)):
            result[path] = item
            if session_view is not None and path in discovered:
                jobs.append(task_row(path, item[1], modified, refs))
            if progress and (len(result) % 20 == 0 or len(result) == len(paths)):
                progress(result.copy(), len(paths))
        if session_view is not None:
            session_view.update(jobs=jobs, index=mode, session_errors=errors)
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


def dependency_plan(p, ignored):
    if "node_modules" not in ignored:
        return "无", False
    root = p / "node_modules"
    if not root.is_dir():
        return "同名文件，保留", False
    for name in ("package.json", "package-lock.json"):
        if not safe(p / name) or not pj.git(p, "ls-files", "--", name):
            return f"缺少受控 {name}，保留", False
    try:
        lock = json.loads((p / "package-lock.json").read_text(encoding="utf8"))
        if not isinstance(lock, dict) or not lock.get("packages"):
            return "锁文件不完整，保留", False
    except (OSError, ValueError):
        return "锁文件不可读，保留", False
    installed = root / ".package-lock.json"
    if not safe(installed):
        return "未找到 npm 安装清单，保留", False
    try:
        index = json.loads(installed.read_text(encoding="utf8"))["packages"]
        if not index or not isinstance(index, dict):
            return "安装清单为空，保留", False
        for item in root.iterdir():
            if item.name not in {".bin", ".package-lock.json"} and not any(
                k == "node_modules/" + item.name or k.startswith("node_modules/" + item.name + "/")
                for k in index
            ):
                return f"发现清单外项目 {item.name}，保留", False
    except (OSError, ValueError, KeyError, TypeError):
        return "无法核对 npm 安装清单，保留", False
    stack = [root]
    links = 0
    size = 0
    while stack:
        with os.scandir(stack.pop()) as entries:
            for e in entries:
                name = e.name.lower()
                if (
                    name.startswith(".env")
                    or name in {".git", ".npmrc", ".ssh"}
                    or name.endswith((".key", ".db", ".sqlite", ".pem", ".pfx"))
                ):
                    return f"发现需保护的 {name}，保留整个依赖目录", False
                if e.is_junction() or e.is_symlink():
                    if not Path(e.path).resolve(strict=True).is_relative_to(p):
                        return "依赖包含外部链接，保留", False
                    links += 1
                elif e.stat().st_file_attributes & 0x400:
                    return "特殊文件，保留", False
                elif e.is_dir():
                    stack.append(e.path)
                else:
                    size += e.stat().st_size
    return (
        f"node_modules {size / 2**30:.2f} GiB · npm ci 可重建候选，移除含 {links} 个链接的目录（不跟随链接）",
        True,
    )


def preview(p, abandon):
    state = pj.local_tree(p, manual=not abandon)
    if abandon:
        pj.latest(p)
        evidence = "主动放弃 · 未要求合并"
    else:
        try:
            evidence = delivery(p, state["head"])
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise ValueError(
                f"不能回收 · 无法证实 {state['head'][:10]} 已合并。请检查 origin 和 PR 权限。{exc}"
            ) from exc
        note, rebuild = dependency_plan(p, state["ignored"])
        state.update(rebuild=rebuild, note=note)
    held = pj.busy(p)
    if held:
        raise ValueError(f"工作树正在使用 · {held}，请先关闭占用程序")
    return state, evidence


def description(state):
    if "ignored" not in state:
        return "移除工作树，保留本地分支及提交。"
    keep = [x for x in state["ignored"] if x != "node_modules" or not state["rebuild"]]
    names = "、".join(keep[:12])[:350] or "无"
    retention = "游离提交将创建本地恢复分支" if state["detached"] else "保留本地分支"
    return (
        f"依赖 · {state['note']}\n保留 {len(keep)} 项 · {names}\n"
        f"保留项移至工作树同级 Vault-kept-… 目录，路径记入操作日志。\n{retention}，原会话路径失效。"
    )


def remove(approved, abandon):
    state, evidence = approved
    p = Path(state["path"])
    action = "手动放弃" if abandon else "移除已交付工作树"
    if preview(p, abandon) != approved:
        raise ValueError("工作树或交付状态变化，请重新确认")
    token = uuid.uuid4().hex[:12]
    backup = p.with_name("Vault-kept-" + token)
    moved = []
    pj.o.audit("准备" + action, p, state["head"] + " " + evidence)
    if state.get("detached"):
        branch = "vault/recovered-" + token
        pj.git(p, "branch", branch, state["head"])
        pj.o.audit("保留游离提交", p, branch)
    try:
        if state.get("ignored"):
            backup.mkdir()
            pj.o.audit("保留忽略项", p, str(backup))
            for name in state["ignored"]:
                src, dst = p / name, backup / name
                dst.parent.mkdir(parents=True, exist_ok=True)
                if not safe(src) or not safe(dst.parent):
                    raise ValueError(f"路径变化 · {name}")
                src.rename(dst)
                moved.append((src, dst))
        current = pj.local_tree(p, manual=not abandon)
        if (
            current.get("ignored")
            or any(current[k] != state[k] for k in current if k != "ignored")
            or pj.busy(p)
        ):
            raise ValueError("确认后目录、占用或提交发生变化，已中止")
        pj.git(state["main"], "worktree", "remove", "--", str(p))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        for src, dst in reversed(moved):
            if safe(src.parent) and not os.path.lexists(src):
                dst.rename(src)
        raise ValueError(f"移除中止 · {exc}。如有未恢复文件请查看 {backup}") from exc
    pj.o.audit("完成" + action, p, state["head"])
    pj.forget(p)
    if state.get("rebuild"):
        deps = backup / "node_modules"
        if safe(deps):
            try:
                shutil.rmtree(deps)
            except OSError as exc:
                raise ValueError(f"工作树已移除，残余依赖保留在 {deps}") from exc
