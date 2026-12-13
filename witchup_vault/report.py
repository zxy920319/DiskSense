from html import escape
from pathlib import Path

from . import ops
from .advice import advice, publishers, status_text, workshop
from .engine import W, key, size, sub
from .theme import stamp


def metadata(d):
    return f"扫描 {d.get('scan_id', int(d['now']))}  ·  {stamp(d['now'])}  ·  同一快照，模型、工作树与目录可能重叠，请勿加总"


def delta(d, scope):
    points = d.get("history", {}).get(scope, [])
    if len(points) < 2:
        return "首次记录"
    n = points[-1][1] - points[-2][1]
    return ("+" if n > 0 else "") + size(n)


def git_note(p, d):
    return status_text(p, d.get("git_checks", {})) if p and sub(p, W) else ""


def findings(d, decisions):
    rows = []
    seen = set()
    for disk in d["disks"]:
        for p, n, c, b, k, t, err, skip, label, state, note in sorted(
            disk["rows"], key=lambda x: len(x[0])
        ):
            if not note:
                continue
            rule = advice(p, state, note)
            if rule["action"] == "git" and key(p) != key(W):
                continue
            if any(sub(p, k) for k in decisions):
                continue
            if any((key(q), rule["action"]) in seen for q in (Path(p), *Path(p).parents)):
                continue
            seen.add((key(p), rule["action"]))
            rows.append((p, n, rule, label))
    return sorted(rows, key=lambda x: (not workshop(x[0]), -x[1]))


def export(d, dst):
    e = lambda x: escape(str(x))
    a = d.get("model") or {}
    text = [
        """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>Witchup Vault · 扫描总览</title>
<style>body{margin:4% auto;max-width:1080px;padding:0 24px;font:16px/1.65 "Segoe UI",sans-serif;color:#153447}h1,h2{color:#006958}section{border-bottom:1px solid #d5e0e1;padding:15px 0;overflow-wrap:anywhere}strong{color:#ab3023}small{display:block;color:#546976}nav{background:#edf5f5;padding:12px}a{color:#106473;margin-right:20px}summary{cursor:pointer}em{color:#187861}i{color:#8e5c00}</style>""",
        "<h1>Witchup Vault · 扫描总览</h1>",
        e(metadata(d)),
        '<p>离线只读副本，包含本机路径，请勿公开。请在桌面总览选择对应行进入受保护的操作流程。</p><nav><a href="#review">处理建议</a><a href="#tasks">工作树</a><a href="#models">模型</a><a href="#dupes">重复文件</a></nav>',
    ]
    for x in d["disks"]:
        s = x["summary"]
        text.append(
            f"<section>{e(x['root'])}　{size(s[0])}　变化 {delta(d, x['root'])}　剩余 {size(x['free'])}<small>读取失败 {s[7]} 次，跳过 {s[8]} 项</small></section>"
        )
    for anchor, title in [
        ("review", "处理建议"),
        ("tasks", "开发任务"),
        ("models", "模型与工作流"),
        ("dupes", "重复内容"),
    ]:
        text.append(f'<h2 id="{anchor}">{title}</h2><small>{e(metadata(d))}</small>')
        if anchor == "review":
            for p, n, r, label in findings(d, ops.preferences()):
                text.append(
                    f"<section><strong>{e(r['danger'])}</strong><br>{e(p)} · {size(n)}<br>{e(r['action_required'])}<small>恢复成本 {e(r['cost'])} · 规则匹配置信度 {e(r['confidence'])}</small></section>"
                )
        if anchor == "tasks":
            for p, n, _, c, reason, *_ in d.get("jobs", []):
                text.append(
                    f"<section>{e(p)} · {size(n)} · {c} 会话<br>{e(git_note(p, d) or reason)}</section>"
                )
        if anchor == "models":
            text.append(e(publishers(a)) + " · " + delta(d, "模型库"))
            for r in a.get("items", []):
                text.append("<section>" + e(r["name"]) + " · " + size(r["size"]))
                for line in r.get("analysis", "").splitlines():
                    tag = (
                        "em"
                        if "实测" in line and "未实测" not in line
                        else "i"
                        if "估" in line
                        else "small"
                    )
                    text.append(f"<br><{tag}>{e(line)}</{tag}>")
                text.append("</section>")
        if anchor == "dupes":
            text.append(e(d.get("dupnote", "")))
            for n, h, paths in d.get("dupes", []):
                text.append(
                    f"<details><summary>{size(n)} × {len(paths)}</summary>"
                    + e(h)
                    + "<br>"
                    + "<br>".join(map(e, paths))
                    + "</details>"
                )
    Path(dst).write_text("".join(text) + "</html>", encoding="utf8")
