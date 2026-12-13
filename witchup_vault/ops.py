"""Same-volume quarantine. The manifest is committed before moving anything."""

import ctypes
import hashlib
import json
import os
import sqlite3
import stat
import threading
import time
import uuid
from pathlib import Path

from witchup_vault import engine, locking
from witchup_vault.engine import D, H, L, W, key, safe, sub

ROOT = engine.DATA
VAULT = ".witchup-vault-hold"
HOLDS = (VAULT, ".disksense-hold")
LOCK = threading.RLock()
DAY = 86400


def db():
    ROOT.mkdir(exist_ok=True, parents=True)
    conn = sqlite3.connect(ROOT / "actions.db", timeout=12)
    conn.row_factory = sqlite3.Row
    conn.executescript("""create table if not exists log(t real,act text,path text,note text);
    create table if not exists vault(id text primary key,t real,path text,location text,bytes int,allocated int,hash text,state text,kind text,source text);
    create table if not exists rules(path text primary key,rule text);
    create table if not exists prefs(k text primary key,v text);""")
    return conn


def sql(stmt, *args):
    c = db()
    try:
        with c:
            return [dict(x) for x in c.execute(stmt, args)]
    finally:
        c.close()


def audit(a, p, n=""):
    sql("insert into log values(?,?,?,?)", time.time(), a, str(p), str(n)[:3000])


def pref(k, default=None):
    rows = sql("select v from prefs where k=?", k)
    return json.loads(rows[0]["v"]) if rows else default


def setting(k, v):
    sql("insert or replace into prefs values(?,?)", k, json.dumps(v, ensure_ascii=False))


def preferences():
    return {k: v for k, v in pref("choices", {}).items() if v["until"] > time.time()}


def remember_choice(p, choice):
    with LOCK:
        data = preferences()
        if choice == "撤销偏好":
            data.pop(key(p), None)
        else:
            data[key(p)] = dict(
                path=str(p),
                choice=choice,
                until=time.time() + DAY * {"30 天后提醒": 30, "90 天后提醒": 90}.get(choice, 36500),
            )
        setting("choices", data)


def rules():
    return sql("select * from rules order by path") + [
        dict(path=v["path"], rule=v["choice"]) for v in preferences().values()
    ]


def rule(p, how):
    p = Path(p).absolute()
    if how == "移除":
        sql("delete from rules where path=?", str(p))
    elif how in ("保护", "白名单", "排除"):
        if how == "白名单" and (not p.parent.name or p == H or not safe(p) or not p.is_dir()):
            raise ValueError("仅允许具体且无链接的子目录")
        sql("insert or replace into rules values(?,?)", str(p), how)
    else:
        raise ValueError(how)
    audit("规则", p, how)


def protected(p, rs=None, recursive=False):
    p = Path(p)
    from .advice import workshop

    if workshop(p):
        return True
    parts = {v.lower() for v in p.parts}
    if not p.is_absolute() or ".." in parts or p.drive.startswith("\\") or ":" in str(p)[2:]:
        return True
    if parts & {
        "windows",
        "program files",
        "program files (x86)",
        "programdata",
        "system volume information",
        "$recycle.bin",
        ".git",
        "outputs",
        "inputs",
        ".ssh",
        ".aws",
        "desktop",
        "pictures",
        "xwechat_files",
        "tencent files",
        "onedrive",
        "blobs",
        "snapshots",
    }:
        return True
    if sub(p, ROOT) or sub(p, H / ".codex") and not sub(p, W) or sub(p, H / "Documents") and not sub(p, D):
        return True
    return any(
        r["rule"] != "白名单" and (sub(p, r["path"]) or recursive and sub(r["path"], p))
        for r in (rs if rs is not None else rules())
    )


def allowed(p, rs):
    return any(r["rule"] == "白名单" and sub(p, r["path"]) for r in rs)


def diskbytes(p):
    hi = ctypes.c_ulong()
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    f = api.GetCompressedFileSizeW
    f.restype = ctypes.c_ulong
    ctypes.set_last_error(0)
    lo = f(str(p), ctypes.byref(hi))
    if lo == 0xFFFFFFFF and ctypes.get_last_error():
        raise ctypes.WinError(ctypes.get_last_error())
    return hi.value * 2**32 + lo


def proof(p):
    p = Path(p)
    s = p.lstat()
    if not safe(p) or not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
        raise ValueError("跳过链接、目录及共享文件")
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns)


def sha(p):
    with open(p, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def category(p, rs, now, session=False):
    if protected(p, rs) or any(v.lower() in HOLDS for v in p.parts):
        return ""
    if sub(p, W) or sub(p, D):
        if not session:
            return ""
        if (
            p.suffix.lower() == ".pyc"
            and p.parent.name == "__pycache__"
            and (p.parent.parent / (p.name.split(".")[0] + ".py")).is_file()
            and now - p.stat().st_mtime >= 7 * DAY
        ):
            return "会话缓存"
        return ""
    if not (sub(p, L / "Temp") or allowed(p, rs)):
        return ""
    if p.suffix.lower() not in (".tmp", ".dmp", ".log", ".crdownload", ".part", ".incomplete", ".pyc"):
        return ""
    age = now - p.stat().st_mtime
    if age < 14 * DAY:
        return ""
    if p.suffix.lower() == ".tmp" and age >= 30 * DAY:
        return "低风险"
    return "人工复核"


def walk_files(p):
    if not safe(p):
        return
    for d, dirs, files in os.walk(p):
        dirs[:] = [
            v
            for v in dirs
            if v.lower() not in (*HOLDS, ".git", "outputs", "inputs", "snapshots", "blobs")
            and safe(Path(d) / v)
        ]
        for f in files:
            yield Path(d) / f


def ticket(p, kind, source=""):
    p = Path(p)
    sig = proof(p)
    return dict(p=str(p), kind=kind, sig=sig, bytes=sig[2], allocated=diskbytes(p), source=source)


def candidates(extra=(), session=False):
    rs = rules()
    now = time.time()
    result = {}
    dirs = extra if session else [L / "Temp"] + [Path(v["path"]) for v in rs if v["rule"] == "白名单"]
    for root in dirs:
        for p in walk_files(root):
            try:
                cat = category(p, rs, now, session)
                if cat:
                    result[key(p)] = ticket(p, cat)
            except (OSError, ValueError):
                continue
    return sorted(result.values(), key=lambda x: -x["allocated"])


def check_ticket(t):
    p = Path(t["p"])
    kind = t["kind"]
    rs = rules()
    if protected(p, rs) or proof(p) != tuple(t["sig"]):
        raise ValueError("文件已改变或受保护")
    if kind == "模型":
        if (
            not t["source"]
            or p.suffix.lower() not in (".safetensors", ".gguf", ".onnx", ".pth", ".pt", ".ckpt")
            or sub(p, W)
            or sub(p, D)
        ):
            raise ValueError("需要单文件模型和可恢复来源")
    elif category(p, rs, time.time(), kind == "会话缓存") != kind:
        raise ValueError("规则或时间门槛已改变")
    locking.exclusive(p)
    return p


def hold(t):
    with LOCK:
        p = check_ticket(t)
        digest = sha(p)
        if t["kind"] == "模型" and digest != t["source"]["sha"]:
            raise ValueError("来源校验值与本地不匹配")
        folder = p.parent / VAULT
        folder.mkdir(exist_ok=True)
        if not safe(folder):
            raise ValueError("隔离区不可用")
        uid = uuid.uuid4().hex
        dst = folder / (uid + ".hold")
        sql(
            "insert into vault values(?,?,?,?,?,?,?,?,?,?)",
            uid,
            time.time(),
            str(p),
            str(dst),
            t["bytes"],
            t["allocated"],
            digest,
            "准备",
            t["kind"],
            json.dumps(t.get("source", "")),
        )
        try:
            check_ticket(t)
            p.rename(dst)
        except Exception:
            sql("update vault set state='未移动' where id=?", uid)
            raise
        sql("update vault set state='隔离' where id=?", uid)
        audit("隔离", p, uid)
        return uid


def batch(items):
    ok = 0
    bad = []
    for t in items:
        try:
            hold(t)
            ok += 1
        except Exception as e:
            bad.append(t["p"] + " · " + str(e))
            audit("跳过", t["p"], e)
    return f"已隔离 {ok} 个，跳过 {len(bad)} 个。隔离期间不释放空间。\n" + "\n".join(bad[:6])


def vault():
    for r in sql("select * from vault where state='准备'"):
        if Path(r["location"]).is_file():
            sql("update vault set state='隔离' where id=?", r["id"])
    return sql("select * from vault order by t desc")


def release(uid, purge=False, expired=False):
    with LOCK:
        rows = sql("select * from vault where id=? and state='隔离'", uid)
        if not rows:
            raise ValueError("不是隔离状态")
        r = rows[0]
        dst = Path(r["path"])
        p = Path(r["location"])
        if (
            p not in {dst.parent / name / (uid + ".hold") for name in HOLDS}
            or len(uid) != 32
            or not uid.isalnum()
        ):
            raise ValueError("清单异常")
        if expired and time.time() - r["t"] < 30 * DAY:
            raise ValueError("尚未到期")
        if purge and protected(dst):
            raise ValueError("原目录已受保护")
        sig = proof(p)
        if sha(p) != r["hash"] or sig != proof(p):
            raise ValueError("内容已改变")
        locking.exclusive(p)
        if purge:
            p.unlink()
            state = "已清除"
        else:
            if os.path.lexists(dst):
                raise FileExistsError("已存在同名文件，未覆盖")
            p.rename(dst)
            state = "已恢复"
        sql("update vault set state=? where id=?", state, uid)
        audit(state, dst, uid)


def expire():
    for r in vault():
        if r["state"] == "隔离" and time.time() - r["t"] >= 30 * DAY:
            try:
                release(r["id"], True, True)
            except Exception as exc:
                audit("到期跳过", r["path"], exc)


def verified_purge(t):
    if t["kind"] != "低风险":
        raise ValueError("仅限低风险")
    uid = hold(t)
    release(uid, True)


def low_cleanup(items):
    ok = 0
    bad = []
    for item in items:
        try:
            verified_purge(item)
            ok += 1
        except Exception as exc:
            bad.append(str(exc))
            audit("清理跳过", item["p"], exc)
    return f"已清理 {ok} 个，未完成 {len(bad)} 个。" + "\n" + "\n".join(bad[:5])
