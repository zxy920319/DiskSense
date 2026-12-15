"""Local Skill maintenance uses the Hub CLI without opening a device session."""

import subprocess
from pathlib import Path


def sync_skill():
    cli = Path.home() / ".local/bin/witchup.exe"
    try:
        result = subprocess.run(
            [cli, "skill", "sync"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=25,
        )
    except FileNotFoundError:
        return False, "请先将 Hub CLI 安装到 ~/.local/bin/witchup.exe。"
    except (OSError, subprocess.TimeoutExpired):
        return False, "无法确认安装结果，请检查文件权限和 Skill 目录。"
    if result.returncode == 0 and result.stdout.endswith(b"witchup sync complete\n"):
        return True, "Witchup Skill 已同步。请在新会话中使用 witchup。"
    if b"review preserved" in result.stderr:
        return False, "新版已安装。请检查旧 Skill 目录，未识别的文件已保留。"
    if b"unmanaged or modified" in result.stderr:
        return False, "已保留现有文件。请检查 ~/.agents/skills/witchup 下的本地修改。"
    return False, "同步失败，请检查 Hub CLI 是否支持 witchup skill sync。"
