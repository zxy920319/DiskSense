"""Data can recommend a route. Only application code can authorize an operation."""

import json
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType

ROUTES = MappingProxyType(
    {
        "steam": "管理壁纸订阅",
        "models": "模型管理",
        "uv": "核验 uv 缓存",
        "pip": "核验 pip 缓存",
        "npm": "核验 npm 缓存",
        "storage": "系统存储",
        "git": "核验工作树",
        "apps": "应用复核",
        "review": "预览候选",
        "protect": "保护规则",
        "migration": "迁移与依赖",
        "recycle": "查看回收站",
    }
)


def slug(p):
    return str(p).replace("\\", "/").lower().rstrip("/") + "/"


def workshop(p):
    return "/workshop/content/431960/" in slug(p)


@lru_cache(maxsize=1)
def library():
    obj = json.loads(Path(__file__).with_name("rules.json").read_text(encoding="utf8"))
    for item in obj:
        if (
            item["action"] not in ROUTES
            or not item["match"].startswith("/")
            or not all(item.get(k) for k in ("danger", "note", "cost", "confidence", "action_required"))
        ):
            raise ValueError("未通过校验的规则")
    return tuple(MappingProxyType(i) for i in sorted(obj, key=lambda i: -len(i["match"])))


def lookup(p):
    s = slug(p)
    if workshop(p):
        return next(r for r in library() if r["match"] == "/workshop/content/431960")
    return next((r for r in library() if r["match"] + "/" in s), None)


def advice(p, state="待核实", note=""):
    r = lookup(p)
    if r:
        return dict(r)
    route = (
        "git"
        if "任务" in state
        else "review"
        if state in ("旧缓存候选", "旧临时文件", "核查下载")
        else "protect"
    )
    protected = state in ("保护", "任务保护", "程序运行中", "运行中")
    return dict(
        note=note or "缺少足够的清理证据。",
        danger="直接删除可能损坏软件或丢失唯一数据。",
        action=route,
        action_required=ROUTES[route],
        cost="未知",
        confidence="高" if protected else "低",
        risk="保护" if protected else "待核实",
    )


def status_text(work, checks):
    path = Path(work)
    if "worktrees" not in str(path).lower():
        return ""
    hits = [v for k, v in checks.items() if Path(k).is_relative_to(path)]
    return " / ".join(hits) if hits else "待核验远端 · 时间不决定回收"


def detail(r):
    return f"{r['danger']}\n置信度 {r['confidence']}（规则匹配）  ·  恢复成本 {r['cost']}  ·  {r['action_required']}\n{r['note']}"


def publishers(a):
    from .models import PUBLISHERS

    known = {n.lower() for n in PUBLISHERS}
    others = sorted(
        {
            r["repo"].split("/")[0]
            for r in a.get("items", [])
            if r.get("repo") and r["repo"].split("/")[0].lower() not in known
        }
    )
    unavailable = [n for n in PUBLISHERS if n not in a.get("covered", [])]
    unknown = sum(not r.get("repo") for r in a.get("items", []))
    return (
        "未更新或未覆盖："
        + ("、".join(others + unavailable) or "无已知遗漏")
        + f"。{unknown} 项没有明确发布方。"
    )
