import collections
import ctypes
import hashlib
import os
import re
import time
from pathlib import Path

from witchup_vault import Review
from witchup_vault.DiskCare import unsafe

HISTORY = Path(__file__).resolve().parent / "history"
H = Path.home()
BASE = Path(__file__).resolve().parent
M = 1024**2
U = H / "AppData/Local/Comfy-Desktop/ComfyUI-Installs/ComfyUI/ComfyUI/user"


def defaults():
    paths = [
        H / ".cache/huggingface",
        H / ".hermes/models",
        H / ".lmstudio/models",
        H / ".ollama/models",
        U.parent / "models",
        H / "Documents/ComfyUI/models",
    ]
    for d in drives():
        paths.extend(
            Path(d) / x
            for x in ("AI", "hf-tmp", "ComfyUI/models", "huggingface", "ComfyUI/models/checkpoints")
        )
    for d in drives():
        try:
            paths.extend(
                p for p in Path(d).glob("Comfy*") if p.is_dir() and (p / "diffusion_models").is_dir()
            )
        except OSError:
            pass
    paths.extend(
        Path(os.environ[k]) for k in ("HF_HOME", "HF_HUB_CACHE", "OLLAMA_MODELS") if os.environ.get(k)
    )
    return unique(paths)


def drives():
    return [
        s + ":\\"
        for s in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        if ctypes.windll.kernel32.GetDriveTypeW(s + ":\\") == 3
    ]


def unique(paths):
    out = []
    for p in sorted(set(paths), key=lambda p: len(p.parts)):
        if p.is_dir() and not any(p.is_relative_to(x) for x in out):
            out.append(p)
    return out


def inventory(roots, wdirs, deep=True):
    skipped = 0
    bad = 0
    items = []
    workflows = []

    def walk(folder):
        nonlocal skipped, bad
        try:
            if any(unsafe(x.lstat()) for x in (folder, *folder.parents)):
                skipped += 1
                return
            stack = [folder]
            while stack:
                try:
                    with os.scandir(stack.pop()) as es:
                        for e in es:
                            try:
                                s = e.stat(follow_symlinks=False)
                                if e.name.lower() in (".witchup-vault-hold", ".disksense-hold") or unsafe(
                                    s
                                ):
                                    skipped += 1
                                elif e.is_dir(follow_symlinks=False):
                                    stack.append(e.path)
                                elif e.is_file(follow_symlinks=False):
                                    yield Path(e.path), s
                            except OSError:
                                bad += 1
                except OSError:
                    bad += 1
        except OSError:
            bad += 1

    for folder in unique(wdirs):
        for p, s in walk(folder):
            if p.suffix.lower() == ".json" and s.st_size < 16 * M:
                try:
                    workflows.append((p.name, p.read_text(encoding="utf-8-sig").lower()))
                except (OSError, UnicodeError):
                    bad += 1
    for folder in unique(roots):
        for p, s in walk(folder):
            n = s.st_size
            ext = p.suffix.lower()
            part = ext in (".downloadinprogress", ".incomplete", ".part", ".crdownload")
            blob = "blobs" in p.parts
            disabled = p.name.endswith(Review.SUFFIXES)
            if not (
                disabled
                or part
                or (blob and n > M)
                or ext in (".gguf", ".safetensors", ".ckpt", ".onnx", ".pth", ".pt", ".ggml", ".sft")
                or (ext == ".bin" and n >= 10 * M)
            ):
                continue
            repo = next((x[8:].replace("--", "/") for x in p.parts if x.startswith("models--")), "")
            kind = (
                "未完成下载"
                if part
                else "Ollama"
                if ".ollama" in p.parts
                else "HF 仓库"
                if repo or blob
                else p.parent.name
            )
            refs = (
                [f for f, txt in workflows if p.name.lower() in txt]
                if not blob and p.stem.lower() not in ("model", "weights", "pytorch_model")
                else []
            )
            try:
                ident = p.lstat()
            except OSError:
                bad += 1
                continue
            items.append(
                dict(
                    disabled=disabled,
                    mtime_ns=ident.st_mtime_ns,
                    ino=ident.st_ino,
                    path=str(p),
                    name=p.name,
                    size=n,
                    time=s.st_mtime,
                    repo=repo,
                    kind=kind,
                    refs=refs,
                    blob=blob,
                    part=part,
                    hash="",
                )
            )
    groups = collections.defaultdict(list)
    for r in items:
        if not r["part"] and r["size"] >= M:
            groups[r["size"]].append(r)
    if deep:
        for batch in groups.values():
            if len(batch) < 2:
                continue
            for r in batch:
                try:
                    p = Path(r["path"])
                    s = p.lstat()
                    if unsafe(s) or s.st_nlink != 1:
                        continue
                    with p.open("rb") as f:
                        h = hashlib.file_digest(f, "sha256").hexdigest()
                    if p.stat().st_mtime == s.st_mtime == r["time"] and p.stat().st_size == r["size"]:
                        r["hash"] = h
                except OSError:
                    bad += 1
    return dict(
        items=sorted(items, key=lambda r: -r["size"]),
        roots=list(map(str, roots)),
        flows=len(workflows),
        bad=bad,
        skip=skipped,
        deep=deep,
        now=time.time(),
    )


def flowdirs():
    return [*U.glob("*/workflows"), H / "Documents/ComfyUI/user/default/workflows"]


def assess(a):
    rows = a["items"]

    def variant(r):
        return re.sub(
            r"_(int8_convrot|nvfp4_awq|w4a8_mixed|fp16|bf16|fp8_scaled|fp32)$",
            "",
            Path(r["name"]).stem.lower(),
        )

    hashes = collections.defaultdict(list)
    for i, r in enumerate(rows, 1):
        r.update(id=i, tags=[], notes=[], url="")
        if r["hash"]:
            hashes[r["hash"]].append(r)
    a["extra"] = sum((len(v) - 1) * v[0]["size"] for v in hashes.values())
    for r in rows:

        def add(tag, note):
            r["tags"].append(tag)
            r["notes"].append(note)

        name = r["name"].lower()
        if r.get("disabled"):
            add("已停用", "文件留在原位置，可从模型管理窗口恢复原名。")
            continue
        copies = [x for x in hashes.get(r["hash"], []) if x != r]
        if copies:
            add(
                "相同内容",
                "完整 SHA-256 匹配 "
                + ", ".join("#" + str(x["id"]) for x in copies)
                + "。保留工作流使用的路径，优先检查临时副本。",
            )
        if r["part"]:
            add("下载残片", "先核实下载队列与续传需求。扩展名只能证明它像未完成下载。")
        if r["blob"] or r["repo"]:
            add("仓库管理", "按仓库检查快照与共享依赖，不要单独删除 blobs。")
        peers = [
            x
            for x in rows
            if x["kind"] == r["kind"]
            and x["name"].lower() != name
            and variant(x) == variant(r)
            and len(variant(r)) > 5
            and not r["blob"]
            and not r["part"]
        ]
        if peers:
            msg = (
                "同名主体的其他精度候选 "
                + ", ".join("#%s（%s 份工作流）" % (x["id"], len(x["refs"])) for x in peers)
                + "。对比显存、画质及节点支持。"
            )
            add("优先试换" if not r["refs"] and any(x["refs"] for x in peers) else "精度对比", msg)
        if name == "flux1-dev.safetensors":
            add(
                "换代提醒",
                "图像生成可试 FLUX.2 [klein] 4B。先用相同提示词对比，并单独验证旧 LoRA、ControlNet 和工作流。",
            )
            r["url"] = "https://huggingface.co/black-forest-labs/FLUX.2-klein-4B"
        if name.startswith("wan2.1_t2v_") and "hf-tmp" not in r["path"].lower():
            add(
                "换代提醒",
                "文生视频可试 Wan2.2 T2V-A14B。本机 I2V 是图生视频，不直接替代 T2V。先验证新工作流和显存。",
            )
            r["url"] = "https://huggingface.co/Wan-AI/Wan2.2-T2V-A14B"
        if "high_noise" in name or "low_noise" in name:
            add("配套组件", "高、低噪声权重分别用于不同阶段，请按工作流成组保留。")
        if r["refs"]:
            add("工作流命中", "已匹配文件名，可能有同名路径。先验证替代流程。")
        if not r["tags"] and r["size"] >= M * 1024 and a["now"] - r["time"] >= 30 * 86400:
            add(
                "定期复核",
                "大于等于 1 GiB、至少 30 天未修改且未匹配所查工作流。检查是否还有同用途的新权重，勿仅凭日期删除。",
            )
        if not r["tags"]:
            add("待核实", "缺少使用证据。外部应用、脚本或其他工作流仍可能需要它。")


def check_flows(r, folders):
    for folder in folders:
        if not folder.is_dir():
            return True

        def fail(exc):
            raise exc

        for d, subs, files in os.walk(folder, onerror=fail):
            if unsafe(Path(d).lstat()):
                return True
            for name in files:
                if not name.lower().endswith(".json"):
                    continue
                p = Path(d) / name
                if unsafe(p.lstat()) or p.stat().st_size >= 16 * M:
                    return True
                if r["name"].lower() in p.read_text(encoding="utf-8-sig").lower():
                    return True
    return not folders
