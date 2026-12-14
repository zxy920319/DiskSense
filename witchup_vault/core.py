import json
import os
import shutil
import time
import uuid
from pathlib import Path

from . import CDrive, Review, Studio, controls, models
from .engine import (
    DATA,
    Duplicates,
    G,
    M,
    classify,
    file_review,
    history,
    migrate,
    owner,
    safe,
    sessions,
    tasks,
)


def load(name, default):
    try:
        return json.loads((DATA / name).read_text(encoding="utf8"))
    except (OSError, ValueError):
        return default


def save(name, data):
    DATA.mkdir(exist_ok=True)
    t = DATA / (name + uuid.uuid4().hex + ".tmp")
    t.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
    os.replace(t, DATA / name)


def assemble(
    scans,
    groups,
    models_raw,
    folders,
    scope,
    dupe_note,
    status=lambda s: None,
    session=True,
    stop=lambda: False,
):
    migrate()
    status("匹配工作树附件与会话元数据")
    refs, mode, errors = sessions() if session else ({}, "未启用", 0)
    jobs = tasks(scans, refs) if session else []
    try:
        processes = controls.running()
        proc = f"同名进程复核已启用（{len(processes)} 类）"
    except Exception:
        processes = {}
        proc = "无进程权限，无法排除占用"
    data = dict(
        scan_id=uuid.uuid4().hex[:12],
        files=[],
        apps=controls.installed(),
        now=time.time(),
        jobs=jobs,
        index=mode,
        session_errors=errors,
        proc=proc,
        disks=[],
        dupes=groups,
        dupnote=dupe_note,
        model=None,
        locations=list(map(str, folders)),
        history={},
        growth=[],
        gpu=controls.gpu(),
    )
    for scan in scans:
        root = scan["rows"][-1][0]
        status("建立目录归属与变化记录 " + root)
        rows = []
        values = {}
        for r in scan["rows"]:
            path = r[0]
            values[path] = r[1]
            label, state, note = classify(r, refs, processes)
            rows.append([path, r[1], r[2], r[3], r[4], r[7], r[8], r[9], label, state, note])
        data["disks"].append(
            dict(
                root=root,
                rows=sorted(rows, key=lambda x: -x[1]),
                summary=scan["summary"],
                free=shutil.disk_usage(root).free,
            )
        )
        points, changes = history(root, scan["now"], values)
        data["history"][root] = [[t, v.get(root, 0)] for t, v in reversed(points)]
        for path, n, mtime in scan.get("large", []):
            typ, state, reason = file_review(path, mtime, refs, processes)
            data["files"].append((path, n, mtime, typ, state, reason))
        lookup = {r[0]: r for r in rows}
        for path, delta, both in changes:
            if path == root:
                continue
            label = owner(path, refs)
            active = lookup.get(path)
            reason = (
                "两次均可见"
                if both
                else "本次新增或进入展示范围"
                if delta > 0
                else "本次未见或低于统计阈值"
            )
            if active and active[9] == "程序运行中":
                reason += " · 当前同名进程"
            data["growth"].append([root, path, delta, label, reason])
    if models_raw is not None:
        status("解析 ComfyUI 节点、张量头与同系列版本")
        a = models_raw
        count, missing, bad = models.evaluate(a, folders, data["gpu"], load("bench.json", {}))
        public = load("public.json", {})
        for item in a["items"]:
            links = models.public_matches(item, public.get("sources", {}))
            if links:
                if "换代提醒" not in item["tags"]:
                    item["tags"].append("换代提醒")
                item["analysis"] += "\n" + "\n".join(links)
        a["covered"] = list(public.get("sources", {}))
        a["public"] = public.get("stamp", 0)
        a["source_errors"] = public.get("errors", [])
        a.update(graph_count=count, missing=sorted(missing), parse_errors=bad)
        values = {Review.original(r["path"]): r["size"] for r in a["items"]}
        channel = "模型库"
        points, changes = history("models:" + json.dumps(sorted(a["roots"])), a["now"], values)
        data["history"][channel] = [[t, sum(v.values())] for t, v in reversed(points)]
        for p, n, both in changes:
            data["growth"].append(
                [
                    channel,
                    p,
                    n,
                    owner(p, refs),
                    "原路径大小变化" if both else "新增记录" if n > 0 else "不在本次清单",
                ]
            )
        data["model"] = a
    data["growth"].sort(key=lambda x: -abs(x[2]))
    if stop():
        raise InterruptedError("已取消扫描")
    save("latest.json", data)
    return data


def scan(opts, status, stop, listing=os.scandir):
    disks = []
    groups = []
    a = None
    dup = Duplicates(opts["mb"]) if opts["deep"] else None
    note = "未启用全盘查重"
    large = []
    last = time.monotonic()

    def observe(path, s):
        nonlocal last
        if stop():
            raise KeyboardInterrupt
        if s.st_size >= 100 * M or (
            s.st_size >= M
            and path.lower().endswith(
                (
                    ".tmp",
                    ".part",
                    ".crdownload",
                    ".downloadinprogress",
                    ".incomplete",
                    ".dmp",
                    ".log",
                    ".bak",
                    ".old",
                )
            )
        ):
            large.append((path, s.st_size, int(s.st_mtime)))
        if dup:
            dup.add(path, s)
        if time.monotonic() - last > 3:
            status("扫描中  " + str(Path(path).parent)[:88])
            last = time.monotonic()

    try:
        for root in opts["disks"]:
            if not safe(Path(root)):
                raise ValueError("不可访问或重定向目录 " + root)
            large = []
            snap = CDrive.collect(root, observe, listing)
            snap["large"] = large
            disks.append(snap)
        if dup:
            status("按大小筛选候选，完成后校验 SHA-256")
            groups = dup.finish(status, stop)
            note = (
                f"≥ {opts['mb']} MiB · {dup.count:,} 个文件 · 另跳过 {dup.skipped} · 读取失败 {dup.errors}"
            )
    except KeyboardInterrupt:
        raise InterruptedError("已取消扫描")
    finally:
        if dup:
            dup.close()
    if stop():
        raise InterruptedError("已取消扫描")
    folders = list(map(Path, opts["flows"]))
    if opts["models"]:
        status("盘点模型库并验证同大小权重")
        roots = Studio.unique(list(map(Path, opts["roots"])))
        if not roots:
            raise ValueError("没有可用模型目录")
        a = Studio.inventory(roots, folders, opts["hash_models"])
        if opts.get("online"):
            cached = load("public.json", {})
            if time.time() - cached.get("stamp", 0) >= 86400:
                status("更新公开发布目录…")
                sources, errs = models.update_sources()
                cached.setdefault("sources", {}).update(sources)
                if sources:
                    cached["stamp"] = time.time()
                cached["errors"] = errs
                save("public.json", cached)
    if stop():
        raise InterruptedError("已取消扫描")
    return assemble(disks, groups, a, folders, opts["disks"], note, status, opts["session"], stop)


def stats(data):
    a = data.get("model") or {}
    return {
        "扫描": [
            dict(
                盘符=d["root"][:2],
                文件=d["summary"][1],
                逻辑GiB=round(d["summary"][0] / G, 2),
                读取失败=d["summary"][7],
                空闲GiB=round(d["free"] / G, 1),
            )
            for d in data["disks"]
        ],
        "模型文件": len(a.get("items", [])),
        "工作流": a.get("graph_count", 0),
        "疑似旧缓存目录": sum(r[9] == "旧缓存候选" for d in data["disks"] for r in d["rows"]),
        "任务目录": len(data["jobs"]),
        "关联会话的目录": sum(bool(j[3]) for j in data["jobs"]),
        "重复内容组": len(data["dupes"]),
        "模型替代复核": sum("优先试换" in r["tags"] for r in a.get("items", [])),
    }
