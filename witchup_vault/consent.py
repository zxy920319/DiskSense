"""Hub owns consent. Only its Windows broker can redeem a challenge."""

import json
import msvcrt
import os
import re
import subprocess
import sys
import tempfile
import uuid
from http.client import HTTPSConnection
from pathlib import Path
from urllib.parse import urlsplit

import win32crypt

from .business import reply
from .device import Device, canonical


def uid(value):
    parsed = uuid.UUID(value)
    if not parsed.int or str(parsed) != value:
        raise ValueError
    return value


def origin(value):
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?", value):
        raise ValueError
    if urlsplit(value).port == 0:
        raise ValueError
    return Device(value).origin


def store():
    return Path(os.environ["APPDATA"]) / "Witchup"


def product(device, separate):
    base = store()
    if separate:
        base = base / "devices" / uid(device) / "Witchup"
    return base / "products" / "vault" / (uid(device) + ".dpapi")


def restore(address, device, separate):
    path = canonical(product(device, separate))
    if path.stat().st_size > 1 << 20:
        raise ValueError
    data = json.loads(win32crypt.CryptUnprotectData(path.read_bytes(), None, None, None, 1)[1])
    d = Device(origin(address))
    if (
        data["Origin"] != d.origin
        or data["Native"] != device
        or data["Project"] != str(uuid.UUID(int=0))
        or data.get("Roots")
        or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", data["Token"])
    ):
        raise ValueError
    d.id, d._token = device, data["Token"]
    d.separate = separate
    return d


def candidates():
    base = store()
    for path in (base / "products/vault").glob("*.dpapi"):
        yield uid(path.stem), False
    for folder in (base / "devices").glob("*"):
        if (folder / "Witchup/products/vault" / (folder.name + ".dpapi")).is_file():
            yield uid(folder.name), True


def broker(*args):
    exe = Path.home() / ".local/bin/witchup.exe"
    return subprocess.run(
        [exe, *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        timeout=25,
        check=True,
    ).stdout


def scope(device, separate, project):
    flags = ["--device", device] if separate else []
    result = json.loads(broker(*flags, "--project", project, "status"))
    ctx = result["context"]
    if (
        result["device_id"] != device
        or ctx["project_id"] != project
        or ctx.get("unified_device") is not True
        or not ctx["project_scopes"].get("vault:manage")
    ):
        raise ValueError
    return {
        "session": uid(result["session_id"]),
        "expires_at": ctx["expires_at"],
        "project_scopes": ctx["project_scopes"],
    }


def supported(address):
    conn = HTTPSConnection(urlsplit(address).netloc, timeout=6)
    try:
        conn.request("GET", "/owner/app.js")
        response = conn.getresponse()
        return response.status == 200 and b"#connect=" in response.read(1 << 20)
    finally:
        conn.close()


def initiate(address):
    uid(os.environ.get("CODEX_THREAD_ID", ""))
    branch = (
        subprocess.check_output(
            ["git", "symbolic-ref", "--short", "HEAD"], stderr=subprocess.DEVNULL, timeout=8
        )
        .decode()
        .strip()
    )
    if not branch:
        raise ValueError
    if not supported(address):
        return reply("hub_connect_unavailable", required="/remote/v1/connect + /owner/#connect")
    try:
        broker("projects")
    except (OSError, subprocess.SubprocessError):
        return reply("cli_connect_unavailable", required="witchup projects + connect")
    exe = Path.home() / ".local/bin/witchup.exe"
    with subprocess.Popen(
        [exe, "connect", address, branch],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
    ) as proc:
        try:
            line = proc.stdout.readline().decode().strip()
            if not re.fullmatch(r"Codex · " + re.escape(address) + r" · [0-9a-f]{12}", line):
                return reply("cli_connect_unavailable")
            print(line, file=sys.stderr, flush=True)
            out, err = proc.communicate(timeout=325)
            if proc.returncode:
                return reply("consent_timeout" if b"timed out" in err else "check_owner_devices")
            result = json.loads(out)
            return uid(result["device_id"]), result["use_device_flag"]
        except (KeyboardInterrupt, subprocess.TimeoutExpired):
            return reply("cancelled_check_owner_devices")
        finally:
            if proc.poll() is None:
                proc.kill()


def connect(call, origin, project, root, device=None, authorize=False):
    # Serialize discovery and redemption across concurrent CLI invocations.
    try:
        with (Path(tempfile.gettempdir()) / "witchup-vault-connect.lock").open("a+b") as lock:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            return discover(call, origin, project, root, device, authorize)
    except OSError:
        return reply("connect_busy")


def discover(call, origin_url, project, root, device, authorize):
    address = origin(origin_url)
    project = uid(project)
    if device is not None:
        uid(device)
    args = {"origin": address, "root": root, "project": project}
    status = call("hub_check", **args)
    if not status["ok"]:
        return status
    selected = status.get("device")
    if selected and device and selected != device:
        return reply("wrong_device")
    device = selected or device
    matches = []
    try:
        for key, separate in candidates():
            if device and key != device:
                continue
            try:
                restore(address, key, separate)
            except ValueError:
                continue
            matches.append((key, separate))
        if not matches:
            if device:
                return reply("vault_device_unavailable")
            if authorize is not True:
                return reply("consent_required", manage=address + "/owner/")
            decision = initiate(address)
            if isinstance(decision, dict):
                return decision
            matches.append(decision)
        if len(matches) != 1:
            return reply("select_device", devices=[key for key, _ in matches])
        key, separate = matches[0]
        if type(separate) is not bool or not product(key, separate).is_file():
            return reply("vault_not_granted")
        details = scope(key, separate, project)
        result = call("hub_attach", **args, device=key, separate=separate)
        if result["ok"]:
            result.update(details)
        return result
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, win32crypt.error):
        return reply("check_cli_project_and_session", required="witchup --project status + unified_device")
