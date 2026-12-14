"""Vault owns the outbound connection. No listening port or ambient Hub credentials."""

import json
import os
import platform
import re
import stat
import uuid
from dataclasses import dataclass
from http.client import HTTPSConnection
from pathlib import Path
from urllib.parse import urlsplit


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", value):
        raise ValueError("标识无效")
    return value


def canonical(path):
    path = Path(path)
    if not path.is_absolute() or path.drive.startswith("\\") or ".." in path.parts:
        raise ValueError("请选择本机绝对路径")
    for item in (*reversed(path.parents), path):
        if item.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("不接受链接或联接点")
    return path.resolve(strict=True)


@dataclass(frozen=True)
class Project:
    key: str
    root: Path
    identity: tuple

    @classmethod
    def select(cls, key, path):
        root = canonical(path)
        if not canonical(root / ".git").is_dir():
            raise ValueError("仅支持有独立 .git 目录的仓库")
        identity = tuple((s.st_dev, s.st_ino) for s in (root.stat(), (root / ".git").stat()))
        return cls(identifier(key), root, identity)


def codex():
    exe = Path(os.environ["LOCALAPPDATA"]) / "Programs/OpenAI/Codex/bin/codex.exe"
    if not exe.is_file():
        raise ValueError("未找到本机 Codex 桌面版 CLI，请安装或更新 Codex")
    return exe


class Device:
    def __init__(self, origin):
        url = urlsplit(origin.strip())
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username is not None
            or url.path not in ("", "/")
            or url.query
            or url.fragment
        ):
            raise ValueError("请输入 HTTPS Hub 根地址")
        self.origin = "https://" + url.netloc.lower()
        self.id = str(uuid.uuid4())
        self.name = platform.node()
        self._token = None

    def post(self, endpoint, body):
        conn = HTTPSConnection(urlsplit(self.origin).netloc, timeout=6)
        headers = {"Content-Type": "application/json"}
        if self._token:
            headers["Authorization"] = "Bearer " + self._token
        try:
            conn.request("POST", "/api/vault/v1/" + endpoint, json.dumps(body).encode(), headers)
            res = conn.getresponse()
            if res.status in (401, 403, 410):
                raise PermissionError("设备授权失效")
            if res.status != 200:
                raise ConnectionError(f"Hub HTTP {res.status}")
            data = json.loads(res.read(262145))
            if not isinstance(data, dict):
                raise TypeError("无效回执")
            return data
        finally:
            conn.close()

    def pair(self, code):
        data = self.post("pair", {"device": self.id, "code": identifier(code)})
        if data.get("device") != self.id or not re.fullmatch(
            r"[A-Za-z0-9._~-]{16,2048}", data.get("token", "")
        ):
            raise ValueError("配对回执不匹配")
        self._token = data["token"]

    def remember(self, path):
        import win32crypt

        data = json.dumps([self.origin, self.id, self._token]).encode()
        sealed = win32crypt.CryptProtectData(data, "Witchup Vault", None, None, None, 1)
        with path.open("xb") as f:
            f.write(sealed)

    @classmethod
    def restore(cls, path):
        import win32crypt

        _, data = win32crypt.CryptUnprotectData(path.read_bytes(), None, None, None, 1)
        origin, device, token = json.loads(data)
        d = cls(origin)
        d.id = identifier(device)
        d._token = token
        return d
