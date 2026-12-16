"""Read-only evidence gathering. Actions live in controls.py."""

import collections
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import zlib
from pathlib import Path

from witchup_vault import CDrive
from witchup_vault.DiskCare import G, H, L, M, unsafe

BASE = Path(__file__).resolve().parent.parent


def data_dir(root):
    current = root / "Witchup Vault-data"
    legacy = root / "DiskSense-data"
    return legacy if not current.exists() and legacy.is_dir() else current


def installed_data(base):
    local = base / "data"
    if base.name.casefold() != "site-packages":
        return local
    # Tool installers replace site-packages. Keep new state outside that tree.
    home = Path(os.environ["LOCALAPPDATA"]) / "Witchup Vault"
    binding = home / "desktop-directory.txt"
    if binding.exists():
        from .device import canonical

        root = canonical(binding.read_text(encoding="utf-8-sig").strip())
        target = data_dir(root)
        if not (root / "Witchup Vault.exe").is_file() or not target.is_dir():
            raise ValueError("Vault desktop data directory unavailable")
        return canonical(target)
    return local if local.exists() else home / "data"


DATA = data_dir(Path(sys.executable).parent) if getattr(sys, "frozen", False) else installed_data(BASE)

W = H / ".codex/worktrees"
D = H / "Documents/Codex"
from .advice import lookup


def size(n):
    return f"{n / G:,.2f} GiB" if abs(n) >= G else f"{n / M:,.1f} MiB" if abs(n) >= M else f"{n:,} B"


def date(t):
    return time.strftime("%m-%d %H:%M", time.localtime(t)) if t else "未知"


def safe(p):
    try:
        return (
            p.is_absolute() and ".." not in p.parts and not any(unsafe(x.lstat()) for x in (p, *p.parents))
        )
    except OSError:
        return False


def key(p):
    return str(p).replace("/", "\\").removeprefix("\\\\?\\").rstrip("\\").casefold()


def sub(p, root):
    return key(p) == key(root) or key(p).startswith(key(root) + "\\")


def history(scope, now, values, folder=DATA):
    folder.mkdir(exist_ok=True, parents=True)
    db = sqlite3.connect(folder / "timeline.sqlite", timeout=10)
    try:
        db.execute(
            "create table if not exists snapshots(id integer primary key, scope text,t real,payload blob)"
        )
        prev = db.execute(
            "select t,payload from snapshots where scope=? order by t desc limit 1", (scope,)
        ).fetchone()
        if not prev or now > prev[0]:
            db.execute(
                "insert into snapshots(scope,t,payload) values(?,?,?)",
                (scope, now, zlib.compress(json.dumps(values).encode())),
            )
            db.commit()
        points = [
            (t, json.loads(zlib.decompress(b)))
            for t, b in db.execute(
                "select t,payload from snapshots where scope=? order by t desc limit 120", (scope,)
            )
        ]
        old = points[1][1] if len(points) > 1 else {}
        changes = sorted(
            (
                (p, values.get(p, 0) - old.get(p, 0), p in old and p in values)
                for p in set(values) | set(old)
                if old and values.get(p) != old.get(p)
            ),
            key=lambda x: -abs(x[1]),
        )
        return points, changes
    finally:
        db.close()


def migrate(folder=DATA):
    old = folder / "legacy-history"
    if (folder / "timeline.sqlite").exists():
        return
    for p in old.glob("*.json"):
        try:
            a = json.loads(p.read_text(encoding="utf8"))
            files = a["files"]
            for root in files:
                if len(root) == 3 and root.endswith(":\\"):
                    history(root, a["now"], files, folder)
                    break
        except (ValueError, KeyError, OSError):
            pass


class Duplicates:
    """Index by size on disk. Sample then SHA-256, never follow links."""

    def __init__(self, mb=16):
        self.db = sqlite3.connect("")
        self.db.execute("create table files(n integer,p text,t text)")
        self.minimum = max(1, int(mb * M))
        self.errors = 0
        self.skipped = 0
        self.count = 0

    def add(self, p, s):
        if s.st_size >= self.minimum:
            self.db.execute("insert into files values(?,?,?)", (s.st_size, p, str(s.st_mtime_ns)))
            self.count += 1

    def group(self, rows, status, stop):
        seen = set()
        samples = collections.defaultdict(list)
        hashes = collections.defaultdict(list)
        for n, name, t in rows:
            if stop():
                raise InterruptedError
            try:
                t = int(t)
                p = Path(name)
                s = p.lstat()
                if (
                    not safe(p)
                    or s.st_nlink != 1
                    or (s.st_dev, s.st_ino) in seen
                    or s.st_size != n
                    or s.st_mtime_ns != t
                    or p.suffix.lower() in (".sys", ".vhdx", ".vhd", ".vmdk", ".vdi")
                ):
                    self.skipped += 1
                    continue
                seen.add((s.st_dev, s.st_ino))
                with p.open("rb") as f:
                    h = hashlib.sha256(f.read(32768))
                    if n > 32768:
                        f.seek(-32768, 2)
                        h.update(f.read(32768))
                samples[h.digest()].append((p, n, t, s.st_ino))
            except OSError:
                self.errors += 1
        for seq in samples.values():
            if len(seq) < 2:
                continue
            for p, n, t, ino in seq:
                if n >= 64 * M:
                    status("完整查重  " + p.name[:72])
                try:
                    if not safe(p):
                        continue
                    h = hashlib.sha256()
                    with p.open("rb") as f:
                        while block := f.read(4 * M):
                            if stop():
                                raise InterruptedError
                            h.update(block)
                    s = p.lstat()
                    if (s.st_size, s.st_mtime_ns, s.st_ino, s.st_nlink) == (n, t, ino, 1):
                        hashes[h.hexdigest()].append(str(p))
                    else:
                        self.skipped += 1
                except InterruptedError:
                    raise
                except OSError:
                    self.errors += 1
        return [(n, h, v) for h, v in hashes.items() if len(v) > 1]

    def finish(self, status=lambda x: None, stop=lambda: False):
        import itertools

        self.db.execute("create index sizes on files(n)")
        rows = self.db.execute(
            "select n,p,t from files where n in (select n from files group by n having count(*)>1) order by n desc"
        )
        result = []
        for _, batch in itertools.groupby(rows, lambda r: r[0]):
            result.extend(self.group(batch, status, stop))
        return result

    def close(self):
        self.db.close()


def sessions():
    home = H / ".codex"
    refs = collections.defaultdict(dict)
    errors = 0
    mode = "会话头"

    def add(raw, tid, t, src):
        if not isinstance(raw, str) or not tid:
            return
        x = Path(raw.removeprefix("\\\\?\\"))
        for base, k in [(W, 1), (D, 2)]:
            if x.is_relative_to(base):
                parts = x.relative_to(base).parts
                if len(parts) < k:
                    return
                rec = refs[key(base.joinpath(*parts[:k]))].setdefault(tid, [0, set()])
                rec[0] = max(t or 0, rec[0])
                rec[1].add(src)

    try:
        db = max(home.glob("state_*.sqlite"), key=lambda p: p.stat().st_mtime)
        for opt in ("mode=ro", "immutable=1"):
            try:
                con = sqlite3.connect(db.as_uri() + "?" + opt, uri=True, timeout=1)
                threads = dict(
                    (i, (p, t)) for i, p, t in con.execute("select id,cwd,updated_at from threads")
                )
                for i, (p, t) in threads.items():
                    add(p, i, t, "工作目录")
                mode = "索引" + ("快照（可能滞后）" if opt.startswith("immutable") else "")
                for i, payload, stamp in con.execute(
                    "select thread_id,payload,created_at from thread_attachments where attachment_type='worktree'"
                ):
                    a = json.loads(payload)
                    if a.get("hostId", "local") != "local":
                        continue
                    for k in ("root", "workspaceRoot"):
                        add(a.get(k), i, threads.get(i, (None, 0))[1], "附件")
                con.close()
                break
            except sqlite3.Error:
                if opt.startswith("immutable"):
                    errors += 1
    except (ValueError, OSError):
        errors += 1
    for folder in ("sessions", "archived_sessions"):
        for p in (home / folder).rglob("*.jsonl"):
            try:
                if not safe(p):
                    continue
                with p.open("rb") as f:
                    a = json.loads(f.readline(2097152))["payload"]
                for s in [a.get("cwd"), *(a.get("runtime_workspace_roots") or [])]:
                    add(s, a.get("id") or a.get("session_id"), p.stat().st_mtime, "会话头")
            except (OSError, ValueError, KeyError, TypeError):
                errors += 1
    return refs, mode, errors


def linked(parent):
    x = Path(parent)
    if not safe(x):
        return []
    return [
        p
        for p in ([x] if (x / ".git").is_file() else x.iterdir())
        if p.is_dir() and safe(p) and (p / ".git").is_file()
    ]


def worktrees(root):
    if safe(root) and root.is_dir():
        for folder in root.iterdir():
            if folder.is_dir():
                yield from linked(folder)


def task_row(p, total, last, refs, incomplete=False):
    tree = sub(p, W)
    # Codex stores attachments at the workspace level, even for multi-repo tasks.
    workspace = W / p.relative_to(W).parts[0] if tree else p
    rr = refs.get(key(workspace), {})
    stamp = max((v[0] for v in rr.values()), default=0)
    if tree:
        reason = "待核验远端 · 时间不决定回收"
    elif time.time() - max(stamp, last) < 7 * 86400:
        reason = "近 7 天有活动"
    elif not stamp:
        reason = "缺关联，保留"
    elif incomplete:
        reason = "读取不完整，保留"
    else:
        reason = "仅复核依赖与临时文件，未核实 Git 状态"
    detail = "\n".join(f"{i} · {date(t)} · {'/'.join(sorted(src))}" for i, (t, src) in rr.items())
    return str(p), total, stamp, len(rr), reason, detail, last


def tasks(scans, refs):
    rows = {key(r[0]): r for a in scans for r in a["rows"]}
    paths = list(worktrees(W))
    for parent in D.glob("????-??-??"):
        if safe(parent) and parent.is_dir():
            paths.extend(p for p in parent.iterdir() if p.is_dir() and safe(p))
    result = []
    for p in paths:
        r = rows.get(key(p)) or CDrive.collect(str(p))["rows"][-1]
        result.append(task_row(p, r[1], r[7], refs, r[8] or r[9]))
    return sorted(result, key=lambda r: -r[1])


def owner(p, refs):
    for base, k in [(W, 1), (D, 2)]:
        if sub(p, base):
            parts = Path(p).relative_to(base).parts
            if len(parts) >= k:
                x = base.joinpath(*parts[:k])
                ids = refs.get(key(x), {})
                return "Codex / " + x.name + " · " + str(len(ids)) + " 会话"
    x = Path(p)
    for base in (
        L / "Programs",
        L,
        H / "AppData/Roaming",
        H / "AppData/LocalLow",
        H / "Documents",
        H,
        Path("C:/Program Files"),
        Path("C:/Program Files (x86)"),
        Path("C:/ProgramData"),
        Path("C:/Windows"),
    ):
        if x.is_relative_to(base):
            rest = x.relative_to(base).parts
            if rest:
                if base in (L, H / "AppData/Roaming", H / "AppData/LocalLow", L / "Programs"):
                    return " / ".join(rest[:3])
                return rest[0]
    return x.name or x.drive


def classify(r, refs, active):
    p, n, _, _, _, _, _, last, bad, skip = r
    x = Path(p)
    name = x.name.casefold()
    slug = x.as_posix().casefold()
    age = (time.time() - last) / 86400 if last else 0
    label = owner(p, refs)
    if bad or skip:
        status = "检查不全"
    elif any(
        x in slug.split("/")
        for x in (
            "outputs",
            "inputs",
            ".git",
            "windows",
            "documents",
            "xwechat_files",
            "program files",
            "program files (x86)",
        )
    ):
        status = "保护"
    elif (
        name
        in (
            "cache",
            "code cache",
            "gpucache",
            "__pycache__",
            ".pytest_cache",
            ".mypy_cache",
            ".ruff_cache",
            "logs",
            "crashdumps",
            "temp",
            "cachestorage",
            "dxcache",
            "_cacache",
            "shadercache",
            "cache_data",
        )
        and age >= 14
    ):
        status = "旧缓存候选"
    elif name in ("build", "dist", "target", ".venv", "node_modules") and age >= 7:
        status = "环境复核"
    else:
        status = "保留"
    rule = lookup(p)
    note = rule["note"] if rule else ""
    if not note and status == "旧缓存候选":
        note = "目录名称和最后变动符合旧缓存规则。先通过原软件确认能否重建。"
    if not note and status == "环境复核":
        note = "先核对锁文件、源码与交付物，不能依靠时间认定废弃。"
    if not note and name in (
        "cache",
        "gpucache",
        "code cache",
        "cachestorage",
        "shadercache",
        "crashdumps",
        "cache_data",
    ):
        note = "通过所属程序清理，检查离线内容和未发送的故障记录。"
    if not note and name in (
        "service worker",
        "indexeddb",
        "local storage",
        "user data",
        "userdata",
        "database",
        "databases",
        "profiles",
        "backups",
        "saves",
    ):
        note = "包含用户状态、存档或站点数据，需备份。"
        status = "保护"
    if not note and name in (
        "extensions",
        "plugins",
        "packages",
        "sdk",
        "sdks",
        "installer",
        "drivers",
        "models",
    ):
        note = "使用所属程序或插件管理器检查版本，保留共享组件。"
    if sub(p, W) or sub(p, D):
        status = "任务保护"
        if not note and "0 会话" not in label:
            note = "关联任务，需复核所有会话和版本控制状态。"
    matches = active.get(re.sub("[^a-z0-9]", "", label.split(" / ")[0].lower()), [])[:4]
    if matches:
        status = "程序运行中"
        note += " 当前同名进程 " + ", ".join(matches) + "，不证明由它写入。"
    return label, status, note


def file_review(path, t, refs, active):
    label = owner(path, refs)
    p = Path(path)
    parts = {s.lower() for s in p.parts}
    ext = p.suffix.lower()
    age = (time.time() - t) / 86400
    if parts & {
        "documents",
        "windows",
        "program files",
        "program files (x86)",
        "programdata",
        "outputs",
        "inputs",
        ".git",
        "worktrees",
        "blobs",
        "snapshots",
        "xwechat_files",
    } or ext in (
        ".vhdx",
        ".img",
        ".sys",
        ".db",
        ".sqlite",
        ".vmdk",
        ".vdi",
        ".safetensors",
        ".gguf",
        ".ckpt",
        ".pt",
        ".onnx",
        ".pth",
    ):
        return label, "保护", "项目、用户资料、系统文件、模型或虚拟磁盘。使用对应的软件管理。"
    proc = active.get(re.sub("[^a-z0-9]", "", label.split(" / ")[0].lower()))
    if proc:
        return label, "运行中", "相关进程 " + ", ".join(proc[:4]) + "。不能证明它写入该文件。"
    if ext in (".part", ".crdownload", ".incomplete", ".downloadinprogress") and age >= 14:
        return label, "核查下载", "至少 14 天未修改。检查下载器的队列与续传状态。"
    if (
        ext in (".tmp", ".dmp", ".log")
        and age >= 30
        and parts & {"cache", "logs", "temp", "crashdumps", "tmp"}
    ):
        return label, "旧临时文件", "缓存位置、扩展名和 30 天修改时间均命中。请检查占用及调试用途。"
    return label, "保留", "暂无足够证据确认可清理。"
