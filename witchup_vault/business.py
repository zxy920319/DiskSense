"""Local inventory, project scopes and reversible file operations."""

import hashlib
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import time
from contextlib import closing
from pathlib import Path

from . import ops, core
from .catalog import database
from .engine import DATA, safe

ACTIONS = (
    "device",
    "files",
    "tree",
    "history",
    "growth",
    "duplicates",
    "projects",
    "project_save",
    "project_archive",
    "cleanup_preview",
    "cleanup_apply",
    "quarantine",
    "restore",
    "log",
    "operation",
)


def reply(code="ok", **data):
    return {"ok": code == "ok", "code": code, **data}


def verify_person(message):
    # No CLI flag or caller-supplied boolean constitutes consent.
    script = r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Security.Credentials.UI.UserConsentVerifier,Windows.Security.Credentials.UI,ContentType=WindowsRuntime]
$type=[Windows.Security.Credentials.UI.UserConsentVerificationResult,Windows.Security.Credentials.UI,ContentType=WindowsRuntime]
$op=[Windows.Security.Credentials.UI.UserConsentVerifier]::RequestVerificationAsync($env:VAULT_PROMPT)
$method=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Length -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
$task=$method.MakeGenericMethod($type).Invoke($null,@($op))
if ($task.GetAwaiter().GetResult().ToString() -ne 'Verified') {exit 2}
"""
    try:
        return (
            subprocess.run(
                [
                    str(Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"),
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    script,
                ],
                env={**os.environ, "VAULT_PROMPT": message},
                capture_output=True,
                timeout=60,
                creationflags=subprocess.CREATE_NO_WINDOW,
            ).returncode
            == 0
        )
    except (OSError, subprocess.TimeoutExpired):
        return False


def projects():
    return core.load("scopes.json", {})


def scope(args):
    record = projects().get(args["project"])
    if not record or record["archived"]:
        raise ValueError("project")
    root = Path(record["root"])
    if not safe(root) or not root.is_dir():
        raise ValueError("root")
    return root


def bounds(args):
    return max(1, min(200, int(args.get("limit", 50)))), max(0, int(args.get("offset", 0)))


def page(items, args):
    size, start = bounds(args)
    return reply(items=items[start : start + size], total=len(items))


def search(args, tree=False):
    terms, params = [], []
    if "project" in args:
        prefix = str(scope(args)).rstrip("\\") + "\\"
        terms.append("instr(lower(path),lower(?))=1")
        params.append(prefix)
    for param, expr in (
        ("parent", "parent=? COLLATE NOCASE"),
        ("path", "instr(lower(path),lower(?))>0"),
        ("min_size", "size>=?"),
        ("max_size", "size<=?"),
        ("since", "modified>=?*1000000000"),
        ("before", "modified<?*1000000000"),
        ("added_since", "first_seen>=?"),
    ):
        if param in args:
            terms.append(expr)
            params.append(str(Path(args[param])) if param == "parent" else args[param])
    if not tree:
        terms.append("directory=0")
    if "name" in args:
        terms.append("instr(basename(path),?)>0")
        params.append(args["name"].casefold())
    if "type" in args:
        terms.append("extension(path)=?")
        params.append("." + args["type"].lstrip(".").casefold())
    size, start = bounds(args)
    with closing(database()) as db:
        db.row_factory = sqlite3.Row
        db.create_function("basename", 1, lambda p: Path(p).name.casefold())
        db.create_function("extension", 1, lambda p: Path(p).suffix.casefold())
        where = " AND ".join(terms) or "1"
        order = {"size": "size DESC", "added": "first_seen DESC", "time": "modified DESC"}.get(
            args.get("sort"), "directory DESC"
        )
        rows = db.execute(
            "SELECT * FROM files WHERE " + where + " ORDER BY " + order + ",path LIMIT ? OFFSET ?",
            [*params, size + 1, start],
        ).fetchall()
        return reply(
            items=[dict(r) for r in rows[:size]], next_offset=start + size if len(rows) > size else None
        )


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def preview(args):
    with closing(database()) as db:
        size, start = bounds(args)
        rules = ops.rules()
        items = []
        prefix = str(scope(args)).rstrip("\\") + "\\" if "project" in args else ""
        rows = db.execute(
            """SELECT path FROM files WHERE directory=0 AND instr(lower(path),lower(?))=1
           AND modified<? ORDER BY path LIMIT 500 OFFSET ?""",
            (prefix, (time.time() - 14 * ops.DAY) * 1e9, start),
        ).fetchall()
        for index, (path,) in enumerate(rows, 1):
            try:
                p = Path(path)
                kind = ops.category(p, rules, time.time())
                if kind:
                    items.append(ops.ticket(p, kind))
                    if len(items) == size:
                        break
            except (OSError, ValueError):
                continue
        return reply(
            items=items[:size],
            plans=[digest(t) for t in items[:size]],
            next_offset=start + index if len(items) == size or len(rows) == 500 else None,
        )


def operate(action, args):
    if action == "cleanup_apply":
        ticket = args["ticket"]
        plan = digest(ticket)
        if args.get("plan") != plan or ticket["kind"] not in ("低风险", "人工复核") or ticket.get("source"):
            return reply("invalid_plan")
        check = lambda: ops.check_ticket(ticket)
    else:
        plan = digest({"restore": args["id"]})

        def check():
            row = ops.sql("select path from vault where id=? and state='隔离'", args["id"])
            if not row or ops.protected(row[0]["path"]) or os.path.lexists(row[0]["path"]):
                raise ValueError
            return Path(row[0]["path"])

    records = core.load("operations.json", {})
    if plan in records:
        return records[plan]
    try:
        path = check()
        if not verify_person(f"Vault {action} · {path} · {plan[:12]}"):
            ops.audit("拒绝", path, plan)
            return reply("denied")
        check()
        if action == "cleanup_apply":
            uid = ops.hold(ticket)
        else:
            uid = args["id"]
            ops.release(uid)
        records[plan] = reply(
            id=uid, operation=plan, state="held" if action == "cleanup_apply" else "restored"
        )
        core.save("operations.json", records)
        return records[plan]
    except (ValueError, OSError):
        return reply("conflict")


def dispatch(action, args):
    if action == "device":
        return reply(
            host=platform.node(),
            disks=[
                dict(root=str(d), **shutil.disk_usage(d)._asdict())
                for d in core.Studio.drives()
                if Path(d).is_dir()
            ],
        )
    if action in ("files", "tree"):
        return search(args, action == "tree")
    if action == "history":
        size, start = bounds(args)
        with closing(database()) as db:
            return reply(
                items=[
                    dict(id=i, created=t, scope=json.loads(s), mode=m, metrics=json.loads(v))
                    for i, t, s, m, v in db.execute(
                        "SELECT * FROM snapshots ORDER BY created DESC LIMIT ? OFFSET ?", (size, start)
                    )
                ]
            )
    if action in ("growth", "duplicates"):
        from .background import snapshot

        data = snapshot()
        return page(data.get("growth" if action == "growth" else "dupes", []), args)
    if action == "projects":
        return reply(projects=projects())
    if action in ("project_save", "project_archive"):
        name = args["project"]
        if not isinstance(name, str) or not name.strip() or len(name) > 100:
            return reply("invalid_project")
        records = projects()
        old = records.get(name, {})
        root = Path(args.get("root", old.get("root", "")))
        if not root.drive.endswith(":") or not safe(root) or not root.is_dir():
            return reply("invalid_scope")
        if old.get("version", 0) != args.get("version", 0):
            return reply("conflict")
        record = dict(
            root=str(root), version=old.get("version", 0) + 1, archived=action == "project_archive"
        )
        records[name] = record
        core.save("scopes.json", records)
        ops.audit(action, root, name)
        return reply(project=record)
    if action == "cleanup_preview":
        return preview(args)
    if action in ("cleanup_apply", "restore"):
        return operate(action, args)
    if action == "operation":
        return core.load("operations.json", {}).get(args["id"], reply("not_found"))
    if action == "quarantine":
        return page(ops.vault(), args)
    if action == "log":
        size, start = bounds(args)
        return reply(items=ops.sql("select * from log order by t desc limit ? offset ?", size, start))
    return reply("unknown_action")
