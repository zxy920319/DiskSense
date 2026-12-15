"""An owner-selected directory can narrow a live Hub read, never authorize one alone."""

import json
import time
from pathlib import Path

import win32crypt

from . import consent, edits
from .device import Project, canonical


def describe(device, project, directory, session):
    root = canonical(Path(directory))
    if (
        not root.is_dir()
        or not root.is_relative_to(project.root)
        or any(part.startswith(".") for part in root.relative_to(project.root).parts)
        or project != Project.select(project.key, project.root)
    ):
        raise ValueError
    st = root.stat()
    return {
        "origin": device.origin,
        "device": device.id,
        "project": project.key,
        "checkout": str(project.root),
        "identity": [list(i) for i in project.identity],
        "directory": str(root),
        "directory_id": [st.st_dev, st.st_ino],
        "session": consent.uid(session) if session is not None else None,
        "agent": "codex",
        "action": "read",
    }


def save(path, scope):
    sealed = win32crypt.CryptProtectData(json.dumps(scope).encode(), None, None, None, None, 1)
    tmp = path.with_suffix(".tmp")
    with tmp.open("xb") as f:
        f.write(sealed)
    tmp.replace(path)


def load(path, device, project):
    if not path.exists():
        return None
    data = json.loads(win32crypt.CryptUnprotectData(path.read_bytes(), None, None, None, 1)[1])
    if data != describe(device, project, data["directory"], None):
        raise ValueError
    return data


def matches(scope, device, project, request, session):
    if not scope or not session or not hasattr(device, "separate"):
        return False
    if scope["session"] and scope["session"] != session:
        return False
    request.validate(device, project)
    if scope != describe(device, project, scope["directory"], scope["session"]):
        return False
    path = edits.target(project.root, request.file)
    return (
        request.action == "read"
        and path.is_relative_to(Path(scope["directory"]))
        and not edits.SECRET.search(request.prompt)
    )


def active(lease):
    return lease and time.time() < lease[1] and time.monotonic() < lease[2]
