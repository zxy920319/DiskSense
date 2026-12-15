"""Local-only reviewed text batches. Encrypted journals are also rollback backups."""

import ctypes
import difflib
import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path

import win32crypt

from . import business as api, ops
from .device import canonical
from .execution import source

ACTIONS = ("analyze", "edit_preview", "edit_apply", "edit_status", "edit_rollback")
TEXT = {
    ".md",
    ".txt",
    ".py",
    ".js",
    ".ts",
    ".tsx",
    ".jsx",
    ".go",
    ".rs",
    ".css",
    ".html",
    ".csv",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
}
BLOCK = re.compile(
    r"credential|password|passwd|secret|token|keychain|private|id_rsa|id_ed25519|^env$|^config$|^auth$|^cookies?$",
    re.I,
)
SECRET = re.compile(
    r"-----BEGIN [^-]*PRIVATE KEY|(?:password|passwd|token|api[_-]?key|secret)[\"']?\s*[:=]\s*\S|\b(?:ghp_|github_pat_|sk-|wu2_)[\w-]{12,}",
    re.I,
)
MAX = 65536
BATCH = 120000


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def validate(raw):
    if len(raw) > MAX or b"\x00" in raw:
        raise ValueError
    text = raw.decode("utf8")
    if SECRET.search(text):
        raise PermissionError
    return text


def target(root, name):
    path = source(root, name)
    rel = path.relative_to(root)
    if (
        path.suffix.casefold() not in TEXT
        or any(BLOCK.search(Path(part).stem) or part.startswith(".") or "~" in part for part in rel.parts)
        or ops.protected(path)
        or not ops.safe(path)
        or path.stat().st_file_attributes & 6
    ):
        raise PermissionError
    return path


def read(root, name):
    p = target(root, name)
    before = ops.proof(p)
    with p.open("rb") as f:
        if not os.path.samestat(p.stat(), os.fstat(f.fileno())):
            raise PermissionError
        raw = f.read(MAX + 1)
    if ops.proof(target(root, name)) != before:
        raise FileExistsError
    text = validate(raw)
    return dict(
        name=str(p.relative_to(root)),
        sha256=sha(raw),
        size=len(raw),
        lines=len(text.splitlines()),
        text=text,
    )


def journal(key):
    if not re.fullmatch("[a-f0-9]{64}", key):
        raise ValueError
    return ops.ROOT / ("review-" + key + ".dpapi")


def persist(record):
    path = journal(record["id"])
    payload = win32crypt.CryptProtectData(json.dumps(record).encode(), None, None, None, None, 1)
    with tempfile.NamedTemporaryFile(dir=ops.ROOT, delete=False) as f:
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)
    ops.audit(record["state"], record["project"], record["id"])


def load(key):
    blob = journal(key).read_bytes()
    item = json.loads(win32crypt.CryptUnprotectData(blob, None, None, None, 1)[1])
    if item["id"] != key:
        raise ValueError
    return item


def identity(root):
    st = root.stat()
    return [str(root), st.st_dev, st.st_ino]


def analyze(root, args):
    names = args.get("files")
    offset = max(0, int(args.get("offset", 0)))
    limit = min(12, max(1, int(args.get("limit", 12))))
    if names is None:
        opts = {
            k: args[k]
            for k in ("project", "name", "type", "min_size", "max_size", "since", "before", "path")
            if k in args
        }
        if "directory" in args:
            folder = canonical(root / args["directory"])
            if not folder.is_relative_to(root) or not folder.is_dir():
                raise PermissionError
            opts["path"] = str(folder) + "\\"
        page = api.search(dict(opts, offset=offset, limit=limit))
        batch = [str(Path(f["path"]).relative_to(root)) for f in page["items"]]
        more = page["next_offset"]
    else:
        if not isinstance(names, list) or len(names) > 1000:
            raise ValueError
        batch = names[offset : offset + limit]
        more = offset + limit if len(names) > offset + limit else None
    if not batch:
        return api.reply(items=[], next_offset=more)
    result = []
    skipped = 0
    size = 0
    for i, name in enumerate(batch):
        try:
            item = read(root, name)
        except (ValueError, OSError):
            if names is not None:
                raise
            skipped += 1
            continue
        if size + item["size"] > BATCH:
            more = offset + i
            break
        size += item["size"]
        result.append(item)
    record = dict(
        project=args["project"],
        root=identity(root),
        files=result,
        version=api.projects()[args["project"]]["version"],
    )
    record["nonce"] = os.urandom(16).hex()
    key = api.digest(record)
    if (
        args.get("contents")
        and result
        and not api.verify_person(f"Vault read {len(result)} files · {root} · {key[:12]}")
    ):
        raise PermissionError
    record.update(id=key, state="analyzed", created=time.time())
    persist(record)
    from collections import Counter

    counts = Counter(f["sha256"] for f in result)
    for item in result:
        if not args.get("contents"):
            item.pop("text")
    return api.reply(
        analysis=key,
        items=result,
        next_offset=more,
        skipped=skipped,
        bytes=size,
        lines=sum(x["lines"] for x in result),
        duplicate_groups=sum(n > 1 for n in counts.values()),
    )


def preview(root, args, record):
    changes = args["changes"]
    if not changes or not isinstance(changes, dict) or record["state"] != "analyzed":
        raise ValueError
    files = []
    total = 0
    for old in record["files"]:
        name = old["name"]
        if name not in changes:
            continue
        if read(root, name)["sha256"] != old["sha256"]:
            raise FileExistsError
        raw = changes[name].encode("utf8")
        new = validate(raw)
        total += len(raw)
        if total > BATCH or new == old["text"]:
            raise ValueError
        files.append(dict(old, new=new, after=sha(raw)))
    if len(files) != len(changes):
        raise PermissionError
    key = api.digest([record["id"], changes])
    # Avoid exposing previous contents through a diff without read consent.
    if not api.verify_person(f"Vault diff · {root} · {len(files)} files · {key[:12]}"):
        raise PermissionError
    if not journal(key).exists():
        persist(dict(record, id=key, state="preview", files=files, created=time.time()))
    diffs = {
        f["name"]: "".join(
            difflib.unified_diff(
                f["text"].splitlines(True),
                f["new"].splitlines(True),
                fromfile="a/" + f["name"],
                tofile="b/" + f["name"],
            )
        )
        for f in files
    }
    return api.reply(plan=key, diffs=diffs)


def replace(root, item, undo):
    name = item["name"]
    path = target(root, name)
    expected = item["after" if undo else "sha256"]
    wanted = item["sha256" if undo else "after"]
    if read(root, name)["sha256"] != expected:
        raise FileExistsError
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(item["text" if undo else "new"].encode("utf8"))
        f.flush()
        os.fsync(f.fileno())
    try:
        if read(root, name)["sha256"] != expected or target(root, name) != path:
            raise FileExistsError
        # ReplaceFile preserves the destination ACL and fails on metadata errors.
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        if not kernel.ReplaceFileW(str(path), str(tmp), None, 0, None, None):
            raise ctypes.WinError(ctypes.get_last_error())
        if read(root, name)["sha256"] != wanted:
            raise OSError
    finally:
        tmp.unlink(missing_ok=True)


def rollback(root, record):
    record["state"] = "recovering"
    persist(record)
    for item in reversed(record["files"]):
        current = read(root, item["name"])["sha256"]
        if current == item["after"]:
            replace(root, item, True)
        elif current != item["sha256"]:
            raise FileExistsError
    record["state"] = "rolled_back"
    persist(record)


def execute(root, action, record):
    state = record["state"]
    key = record["id"]
    undo = action == "edit_rollback"
    if action == "edit_status" or state == ("rolled_back" if undo else "applied"):
        return api.reply(plan=key, state=state)
    if undo and state not in ("applied", "applying", "recovering"):
        return api.reply("invalid_state")
    if not undo:
        if state != "preview" or time.time() - record["created"] > 900:
            return api.reply("expired_or_invalid")
        for item in record["files"]:
            if read(root, item["name"])["sha256"] != item["sha256"]:
                raise FileExistsError
    if not api.verify_person(f"Vault {action} · {root} · {len(record['files'])} files · {key[:12]}"):
        raise PermissionError
    if undo:
        rollback(root, record)
    else:
        record["state"] = "applying"
        persist(record)
        try:
            for item in record["files"]:
                replace(root, item, False)
                ops.audit("verified", item["name"], key)
        except Exception:
            rollback(root, record)
            return api.reply("write_failed", state=record["state"], plan=key)
        record["state"] = "applied"
        persist(record)
    return api.reply(plan=key, state=record["state"])


def dispatch(action, args):
    try:
        root = canonical(api.scope(args))
        if (
            root.parent == root
            or ops.protected(root)
            or any(part.startswith(".") or BLOCK.search(part) for part in root.parts)
        ):
            raise PermissionError
        if action == "analyze":
            return analyze(root, args)
        record = load(args["id"])
        if (
            record["project"] != args["project"]
            or record["root"] != identity(root)
            or record["version"] != api.projects()[args["project"]]["version"]
        ):
            raise PermissionError
        if action == "edit_preview":
            return preview(root, args, record)
        return execute(root, action, record)
    except FileExistsError:
        code = "conflict"
    except PermissionError:
        code = "denied"
    except (ValueError, TypeError, KeyError, OSError, AttributeError):
        code = "invalid_request"
    ops.audit(action, args.get("project", ""), code)
    return api.reply(code)
