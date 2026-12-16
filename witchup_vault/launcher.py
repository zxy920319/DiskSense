"""Optional per-user Windows launcher. Only the CLI writes registrations."""

import subprocess
import winreg
from pathlib import Path

CLI = Path.home() / ".local/bin/witchup.exe"
SCHEME = "witchup-core"
MISSING = "未注册"
READY = "已注册"


def status():
    if not CLI.is_file():
        return "请先安装 ~/.local/bin/witchup.exe"
    try:
        try:
            root = winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, SCHEME)
        except FileNotFoundError:
            return MISSING
        with root:
            winreg.QueryValueEx(root, "URL Protocol")
            value = winreg.QueryValue(root, r"shell\open\command")
            if value.casefold() == f'"{CLI}" open-uri "%1"'.casefold():
                return READY
    except OSError:
        return "无法验证现有注册，请检查权限或协议设置"
    return "已有其他处理器，已保留"


def register():
    current = status()
    if current != MISSING:
        return current
    try:
        subprocess.run(
            [str(CLI), "register-uri"], check=True, timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        pass
    return status()
