"""Local snapshots and reversible disabling of individual model weights."""

import os
from pathlib import Path

from witchup_vault.DiskCare import unsafe

SUFFIX = ".witchup-vault-disabled"
SUFFIXES = (SUFFIX, ".disksense-disabled")


def original(name):
    return next((name.removesuffix(s) for s in SUFFIXES if name.endswith(s)), name)


WEIGHTS = {".safetensors", ".gguf", ".ckpt", ".onnx", ".pt", ".pth"}


def eligible(r):
    p = Path(r["path"])
    if any(
        x.lower()
        in {
            "windows",
            "program files",
            "program files (x86)",
            "programdata",
            "inputs",
            "outputs",
            ".git",
            ".codex",
            "worktrees",
            "system volume information",
            "$recycle.bin",
        }
        for x in p.parts
    ):
        return False
    if r.get("blob") or r.get("repo") or r.get("part") or r.get("refs"):
        return False
    if r.get("disabled"):
        p = p.with_suffix("")
    return p.suffix.lower() in WEIGHTS and not any(
        x.lower() in ("blobs", "snapshots", ".cache", ".ollama") for x in p.parts
    )


def toggle(r):
    from .ops import protected

    if not r.get("disabled") and protected(r["path"]):
        raise ValueError("已保护")
    if not eligible(r):
        raise ValueError("已检测到引用、仓库管理或不支持的文件类型。")
    p = Path(r["path"])
    restore = r.get("disabled", False)
    if not p.is_absolute() or restore != p.name.endswith(SUFFIXES):
        raise ValueError("路径和状态不一致")
    target = p.with_suffix("") if restore else p.with_name(p.name + SUFFIX)
    s = p.lstat()
    if any(unsafe(x.lstat()) for x in [p, *p.parents]) or not p.is_file() or s.st_nlink != 1:
        raise ValueError("跳过链接、占位文件和共享文件")
    if s.st_size != r["size"] or s.st_mtime_ns != r.get("mtime_ns") or s.st_ino != r.get("ino"):
        raise ValueError("文件已变化，请重新扫描")
    if os.path.lexists(target):
        raise FileExistsError("目标已存在，未覆盖")
    if os.name != "nt":
        raise OSError("仅支持 Windows")
    from witchup_vault.locking import exclusive

    exclusive(p)
    p.rename(target)
    return target
