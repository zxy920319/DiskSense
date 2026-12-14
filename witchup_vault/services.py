import datetime as dt
import hashlib
import hmac
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

import psutil

from witchup_vault import controls, projects
from witchup_vault import ops as o
from witchup_vault.engine import DATA, G, H, L, M, key, safe, size, sub

DOCKER = Path("C:/Program Files/Docker/Docker/resources/bin/docker.exe")


def source_url(url):
    u = urllib.parse.urlsplit(url)
    if (
        u.scheme != "https"
        or u.netloc != "huggingface.co"
        or u.query
        or u.fragment
        or not re.fullmatch(r"/[\w.\-]+/[\w.\-]+/resolve/(?:[\w.\-]+)/[\w./\-]+", u.path)
        or ".." in u.path
    ):
        raise ValueError(
            "需填写公开 https://huggingface.co/组织/仓库/resolve/版本/文件 路径，可填写固定提交号。"
        )
    return url


class Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        u = urllib.parse.urlsplit(newurl)
        if (
            u.scheme != "https"
            or not (u.hostname or "").endswith((".huggingface.co", ".hf.co"))
            and u.hostname != "huggingface.co"
        ):
            raise ValueError("拒绝非官方重定向")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(entry, fetch=None):
    if entry["kind"] != "模型" or entry["state"] != "已清除":
        raise ValueError("仅用于已清除的模型文件")
    source = json.loads(entry["source"])
    url = source_url(source["url"])
    dst = Path(entry["path"])
    if (
        dst.suffix.lower() not in (".safetensors", ".gguf", ".onnx")
        or o.protected(dst)
        or not safe(dst.parent)
        or os.path.lexists(dst)
    ):
        raise ValueError("原目录不安全、格式不支持或已存在同名文件")
    if shutil.disk_usage(dst.parent).free < entry["bytes"] + 128 * M:
        raise ValueError("空间不足")
    tmp = dst.with_name(uuid.uuid4().hex + ".witchup-vault-download")
    h = hashlib.sha256()
    length = 0
    if fetch is None:
        fetch = urllib.request.build_opener(Redirect()).open
    try:
        with fetch(url, timeout=60) as f, tmp.open("xb") as w:
            while block := f.read(4 * M):
                length += len(block)
                if length > entry["bytes"]:
                    raise ValueError("下载大小不一致")
                h.update(block)
                w.write(block)
        if length != entry["bytes"] or not hmac.compare_digest(h.hexdigest(), entry["hash"]):
            raise ValueError("SHA-256 不匹配，未安装")
        if not safe(dst.parent) or os.path.lexists(dst):
            raise ValueError("路径发生变化")
        tmp.rename(dst)
        o.sql("update vault set state='已下载' where id=?", entry["id"])
        o.audit("哈希验证下载", dst, h.hexdigest())
        return "已恢复到原路径并核对完整 SHA-256。"
    finally:
        if tmp.is_file() and safe(tmp):
            tmp.unlink()


def note_observed(paths, previous, when=None):
    when = when or time.time()
    seen = {key(x) for x in paths}
    usage = o.pref("usage", {})
    for k in seen:
        item = usage.setdefault(k, dict(last=0, count=0, first=when))
        item["last"] = when
        if k not in previous:
            item["count"] += 1
    o.setting("usage", usage)
    return seen


def observe(items, previous):
    weights = {key(r["path"]) for r in items}
    seen = set()
    apps = set()
    denied = 0
    for p in psutil.process_iter(["pid", "name", "exe"]):
        if p.pid in (0, 4, os.getpid()):
            continue
        if p.info.get("exe"):
            apps.add(key(p.info["exe"]))
        try:
            for x in p.open_files():
                if key(x.path) in weights:
                    seen.add(x.path)
            if re.search(
                "llama|ollama|python|comfy|lm studio|kobold|jan.exe|vllm|torch",
                p.info.get("name") or "",
                re.I,
            ):
                for x in p.memory_maps():
                    if key(x.path) in weights:
                        seen.add(x.path)
        except (OSError, psutil.Error):
            denied += 1
    now = time.time()
    old = o.pref("apps_seen", {})
    old.update({k: now for k in apps})
    o.setting("apps_seen", old)
    o.setting("monitor_start", o.pref("monitor_start", now))
    o.setting("monitor_end", now)
    return note_observed(seen, previous, now), denied


def app_review(snapshot):
    registered = snapshot.get("apps", [])
    seen = o.pref("apps_seen", {})
    begin = o.pref("monitor_start", time.time())
    now = time.time()
    results = []
    for name, v, loc, publisher, n in registered:
        if not loc or not Path(loc).is_absolute():
            continue
        t = max((stamp for exe, stamp in seen.items() if sub(exe, loc)), default=0)
        if not Path(loc).exists():
            reason = "登记路径不存在 · 检查残留"
        elif now - max(t, begin) >= 60 * o.DAY:
            reason = "观察期内 60 天未观测到进程"
        elif t:
            reason = "观测到运行"
        else:
            reason = "观察期不足或无记录"
        results.append((name, loc, n, t, reason))
    names = [re.sub(r"\W", "", x[0] + " " + x[3]).lower() for x in registered]
    for base in (L, H / "AppData/Roaming", H / "AppData/LocalLow"):
        for d in snapshot.get("disks", []):
            for r in d["rows"]:
                p = Path(r[0])
                slug = re.sub(r"\W", "", p.name).lower()
                if (
                    p.parent != base
                    or not slug
                    or len(slug) < 4
                    or r[1] < 50 * M
                    or not r[5]
                    or now - r[5] < 90 * o.DAY
                ):
                    continue
                if (
                    any(slug in n for n in names)
                    or any(sub(exe, p) for exe in seen)
                    or p.name.lower() in ("microsoft", "windows", "programs", "packages", "temp", "cache")
                ):
                    continue
                results.append((p.name, str(p), r[1], r[5], "90 天未改且未匹配安装记录 · 仅供复核"))
    return results


def compatibility(r, gpu=None):
    if not gpu or len(gpu) != 3 or not all(v.strip().isdigit() for v in gpu[1:]):
        return "无可用 GPU 数据"
    name, total, free = gpu
    total = int(total) * M
    free = int(free) * M
    n = r["size"]
    name0 = r["name"].lower()
    cap = (
        "权重超过总显存，需分层或卸载"
        if n > total
        else "当前显存不足以全量加载"
        if n > free
        else "单权重大小低于当前空闲量，需另算工作流开销"
    )
    if "nvfp4" in name0:
        cap += " · NVFP4 需要相应内核或转换支持，检查运行时"
    if re.search(r"000\d+-of-", name0):
        cap += " · 分片不能单独运行"
    if r["part"]:
        cap = "非完整权重"
    return name + " · " + cap


def gpuinfo():
    try:
        return controls.invoke(
            [
                controls.SYSTEM / "nvidia-smi.exe",
                "--query-gpu=name,compute_cap,driver_version,memory.total,memory.free",
                "--format=csv,noheader,nounits",
            ]
        ).strip()
    except Exception:
        return "未取得 CUDA 设备信息"


def docker(*args):
    if not DOCKER.is_file():
        raise ValueError("未找到 Docker Desktop CLI")
    try:
        return projects.run([DOCKER, "--host", "npipe:////./pipe/docker_engine", *args], timeout=120)
    except ValueError as exc:
        if "pipe/docker_engine" in str(exc):
            raise ValueError("Docker Desktop 本机引擎不可用。启动后再点刷新。") from exc
        raise


def docker_rows():
    out = []
    for kind, cmd in [
        ("容器", ["ps", "-a", "--no-trunc", "-s"]),
        ("镜像", ["image", "ls", "--no-trunc"]),
        ("卷", ["volume", "ls"]),
    ]:
        raw = docker(*cmd, "--format", "{{json .}}")
        for line in raw.splitlines():
            r = json.loads(line)
            identity = r.get("ID") or r.get("Name")
            name = r.get("Names") or r.get("Name") or r.get("Repository", "") + ":" + r.get("Tag", "")
            out.append(
                (
                    kind,
                    identity,
                    name,
                    r.get("Size", ""),
                    r.get("State") or r.get("Driver", ""),
                    r.get("Status", ""),
                )
            )
    return out, docker("system", "df")


def docker_remove(row):
    kind, id, name, _, status, _ = row
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:\-]+", id):
        raise ValueError("目标标识无效")
    if kind == "容器":
        if status not in ("exited", "created", "dead"):
            raise ValueError("运行中的容器受保护")
        result = docker("container", "rm", id)
    elif kind == "镜像":
        result = docker("image", "rm", id)
    elif kind == "卷":
        if docker("ps", "-aq", "--filter", "volume=" + id):
            raise ValueError("卷被引用")
        result = docker("volume", "rm", id)
    else:
        raise ValueError("未知类型")
    o.audit("Docker 移除 " + kind, id, result)
    return result


def docker_build():
    result = docker("builder", "prune", "--filter", "until=720h", "--force")
    o.audit("Docker 清理", "30 天未用构建缓存", result)
    return result


def alert(free, old, limit=100, delta=20):
    alerts = []
    if free < limit * G:
        alerts.append(f"C 盘剩余 {size(free)}，低于 {limit} GiB")
    if old and old - free >= delta * G:
        alerts.append(f"C 盘一天内可用空间减少 {size(old - free)}")
    return alerts


def checkspace():
    now = time.time()
    free = shutil.disk_usage("C:\\").free
    rows = [r for r in o.pref("space", []) if now - r[0] < o.DAY]
    alerts = alert(free, rows[0][1] if rows else None, o.pref("limit", 100), o.pref("delta", 20))
    if not rows or now - rows[-1][0] > 600:
        rows.append([now, free])
    o.setting("space", rows)
    return alerts


def reports(d, day=None):
    day = day or dt.date.today()
    folder = DATA / "reports"
    folder.mkdir(exist_ok=True, parents=True)
    total = sum(x["summary"][0] for x in d["disks"])
    model = d.get("model") or {}
    record = dict(
        total=total,
        free=shutil.disk_usage("C:\\").free,
        models=sum(x["size"] for x in model.get("items", [])),
        jobs=len(d["jobs"]),
        errors=sum(x["summary"][7] for x in d["disks"]),
    )
    seq = o.pref("reports", {})
    seq[str(day)] = record
    o.setting("reports", seq)
    paths = []
    for typ, first in [
        ("日", day),
        ("周", day - dt.timedelta(days=day.weekday())),
        ("月", day.replace(day=1)),
    ]:
        days = sorted(k for k in seq if str(first) <= k <= str(day))
        path = folder / f"{first}-{typ}报.md"
        from .report import metadata

        lines = [
            "# 磁盘" + typ + "报",
            "",
            metadata(d) if "now" in d else "范围可能重叠",
            "",
            f"截至 {day}，本期包含 {len(days)} 天有记录的数据。",
            "",
            "| 日期 | C 盘空闲 | 扫描逻辑大小 | 模型 | 任务数 | 失败次数 |",
            "|---|---:|---:|---:|---:|---:|",
        ]
        for k in days:
            row = seq[k]
            lines.append(
                f"| {k} | {size(row['free'])} | {size(row['total'])} | {size(row['models'])} | {row['jobs']} | {row['errors']} |"
            )
        lines += [
            "",
            "## 最近一次扫描的增长位置",
            "",
            "目录包含子目录。统计口径、权限变化也可能产生差额。",
            "",
        ]
        lines += [
            "- " + size(n) + "  " + str(p)
            for _, p, n, *_ in [v for v in d.get("growth", []) if v[2] > 0][:12]
        ]
        path.write_text("\n".join(lines), encoding="utf8")
        paths.append(str(path))
    return paths


def startup(enable):
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
        if enable:
            cmd = (
                [sys.executable]
                if getattr(sys, "frozen", False)
                else [
                    str(Path(sys.executable).with_name("pythonw.exe")),
                    str(Path(__file__).parent.parent / "start.py"),
                ]
            )
            winreg.SetValueEx(
                k, "Witchup Vault", 0, winreg.REG_SZ, subprocess.list2cmdline(cmd + ["--service"])
            )
        else:
            try:
                winreg.DeleteValue(k, "Witchup Vault")
            except FileNotFoundError:
                pass
        try:
            old, _ = winreg.QueryValueEx(k, "DiskSense")
            if (
                isinstance(old, str)
                and old.endswith(" --tray")
                and (
                    "disksense" in old.lower()
                    or old
                    == subprocess.list2cmdline(
                        [
                            str(Path(sys.executable).with_name("pythonw.exe")),
                            str(Path(__file__).parent.parent / "start.py"),
                            "--tray",
                        ]
                    )
                )
            ):
                winreg.DeleteValue(k, "DiskSense")
        except FileNotFoundError:
            pass
    o.setting("startup", enable)
    o.audit("登录启动", "Witchup Vault", enable)
