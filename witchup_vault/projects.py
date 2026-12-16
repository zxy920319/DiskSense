"""Opt-in operations for trusted projects only."""

import os
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import psutil

from witchup_vault import ops as o
from witchup_vault.engine import D, H, L, W, key, linked as linked, safe, sessions, sub

GIT = Path("C:/Program Files/Git/cmd/git.exe")
UV = H / ".local/bin/uv.exe"
NODE = Path("C:/Program Files/nodejs/node.exe")
if os.getenv("GITHUB_ACTIONS") == "true":
    UV = Path(shutil.which("uv.exe") or UV)
    NODE = Path(shutil.which("node.exe") or NODE)
PNPM = Path(__file__).parent.parent / "vendor/pnpm/bin/pnpm.cjs"
if not PNPM.exists():
    PNPM = Path(__file__).parent.parent / "node_modules/pnpm/bin/pnpm.cjs"
PS = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"


def run(cmd, cwd=None, env=None, timeout=90, raw=False):
    e = os.environ.copy()
    for k in list(e):
        if k.startswith("GIT_"):
            e.pop(k)
    e.update(
        GIT_TERMINAL_PROMPT="0",
        GCM_INTERACTIVE="Never",
        GIT_OPTIONAL_LOCKS="0",
        GIT_NO_LAZY_FETCH="1",
        GIT_SSH_COMMAND="ssh -o BatchMode=yes -o StrictHostKeyChecking=yes",
        CI="true",
    )
    if env:
        e.update(env)
    proc = subprocess.run(
        [str(x) for x in cmd],
        cwd=cwd,
        env=e,
        capture_output=True,
        timeout=timeout,
        creationflags=0x08000000,
    )
    if proc.returncode:
        msg = (proc.stderr or proc.stdout).decode("utf8", "replace")[:600]
        raise ValueError(re.sub(r"https?://[^/\s]+", "[remote]", msg) or "命令失败 " + str(proc.returncode))
    if "prune" in cmd and "--dry-run" in cmd:
        return (proc.stdout + proc.stderr).decode("utf8", "replace").strip()
    return proc.stdout.decode("utf8", "replace").strip() if not raw else proc.stdout


def git(p, *args, raw=False):
    return run(
        [
            GIT,
            "-c",
            "core.hooksPath=NUL",
            "-c",
            "core.fsmonitor=false",
            "-c",
            "protocol.ext.allow=never",
            "-c",
            "core.untrackedCache=false",
            "-C",
            p,
            *args,
        ],
        raw=raw,
    )


def open_paths():
    seen = {}
    for proc in psutil.process_iter(["pid", "name"]):
        if proc.pid == os.getpid():
            continue
        try:
            seen[proc.cwd()] = proc.name() + " 工作目录"
            for f in proc.open_files():
                seen[f.path] = proc.name() + " 打开文件"
        except (psutil.Error, OSError):
            pass
    return seen


def busy(p, snapshot=None):
    return next(
        (v for path, v in (snapshot if snapshot is not None else open_paths()).items() if sub(path, p)), ""
    )


def local_tree(p, *, manual=False):
    p = Path(p)
    if not safe(p) or not (p / ".git").is_file() or not safe(p / ".git") or o.protected(p, recursive=True):
        raise ValueError("仅允许未保护的独立链接工作树")
    top = git(p, "rev-parse", "--show-toplevel")
    if key(top) != key(p):
        raise ValueError("工作树根目录不匹配")
    records = git(p, "worktree", "list", "--porcelain", "-z", raw=True).decode("utf8").split("\0\0")
    record = next((x for x in records[1:] if key(x.split("\0")[0][9:]) == key(p)), None)
    if not record or "\0locked" in record or "\0prunable" in record:
        raise ValueError("主仓库、锁定或失效的工作树")
    if (p / ".gitmodules").exists():
        raise ValueError("包含子模块，保留")
    branch = git(p, "branch", "--show-current")
    if not branch and not manual:
        raise ValueError("游离提交没有本地分支。请用「立即回收」核验合并，不能放弃或自动回收。")
    head = git(p, "rev-parse", "HEAD")
    rows = git(p, "status", "--porcelain=v1", "-z", "--ignored=matching", "-unormal", raw=True)
    ignored = []
    for line in rows.split(b"\0"):
        if not line:
            continue
        name = line[3:].decode("utf8").rstrip("/")
        if not line.startswith(b"!! ") or not manual:
            why = {b"??": "未跟踪文件", b"!!": "忽略文件"}.get(line[:2], "未提交修改")
            raise ValueError(f"{why} · {name}，请先保存或移出工作树")
        part = Path(name)
        if part.anchor or not part.parts or ".." in part.parts or not safe(p / part):
            raise ValueError(f"忽略项路径不安全或指向链接 · {name}")
        ignored.append(name)
    if any(row[:1] != b"H" for row in git(p, "ls-files", "-v", "-z", raw=True).split(b"\0") if row):
        raise ValueError("存在跳过检查或假定未改的文件")
    if branch and git(p, "rev-parse", "refs/heads/" + branch) != head:
        raise ValueError("必须由本地分支保留提交")
    state = dict(
        path=str(p), branch=branch or "Detached HEAD", head=head, main=records[0].split("\0")[0][9:]
    )
    if manual:
        state.update(ignored=sorted(ignored), detached=not branch)
    return state


def inspect_tree(p, remote=True):
    state = local_tree(p)
    branch, head = state["branch"], state["head"]
    info = git(
        p, "for-each-ref", "--format=%(upstream:remotename)%09%(upstream:remoteref)", "refs/heads/" + branch
    )
    details = info.split("\t")
    if len(details) != 2 or not details[0] or details[0] == "." or not details[1].startswith("refs/heads/"):
        raise ValueError("未配置远端跟踪分支")
    origin, ref = details
    if not re.fullmatch(r"[\w./-]+", origin) or origin.startswith("-"):
        raise ValueError("异常远端名称")
    url = git(p, "remote", "get-url", origin)
    if not (
        url.startswith(("https://", "ssh://", "git@")) or Path(url).is_absolute() and Path(url).is_dir()
    ):
        raise ValueError("不支持的远端协议")
    if remote:
        lines = git(p, "ls-remote", "--exit-code", "--refs", origin, ref).splitlines()
        if not any(x.split() == [head, ref] for x in lines):
            raise ValueError("远端分支尖端与 HEAD 不一致")
    return dict(
        **state, ref=ref, remote=origin, identity=__import__("hashlib").sha256(url.encode()).hexdigest()
    )


def verification_error(exc):
    if isinstance(exc, subprocess.TimeoutExpired):
        return "Git 核验超时，请检查网络和远端连接"
    if isinstance(exc, OSError):
        return "无法访问 Git 或工作树 · " + (exc.strerror or type(exc).__name__)
    if isinstance(exc, ValueError):
        reason = " ".join(str(exc).split()) or "Git 核验失败"
        return re.sub(r"\S+://\S+", "[远端地址]", reason)[:400]
    return "核验异常 · " + type(exc).__name__


def report_tree(p):
    try:
        x = inspect_tree(p)
    except Exception as exc:
        return "保留 · " + verification_error(exc)
    msg = "已推送 " + x["head"][:10]
    try:
        default = next(
            line.split()[0]
            for line in git(p, "ls-remote", x["remote"], "HEAD").splitlines()
            if line.endswith("\tHEAD")
        )
        if not re.fullmatch("[a-f0-9]{40,64}", default):
            raise ValueError()
        git(p, "merge-base", "--is-ancestor", x["head"], default)
        return msg + " · 默认分支已包含"
    except StopIteration:
        return msg + " · 未证实合并 · 未找到远端默认分支"
    except Exception as exc:
        return msg + " · 未证实合并 · " + verification_error(exc)


def enroll(p):
    result = inspect_tree(p)
    result["armed"] = time.time()
    armed = o.pref("armed", {})
    armed[key(p)] = result
    o.setting("armed", armed)
    o.audit("登记回收", p, result["head"])
    return result


def forget(p):
    armed = o.pref("armed", {})
    armed.pop(key(p), None)
    o.setting("armed", armed)
    o.audit("取消回收", p)


def latest(p):
    last = 0

    def fail(e):
        raise e

    for d, dirs, files in os.walk(p, onerror=fail):
        for v in dirs + files:
            x = Path(d) / v
            if not safe(x):
                raise ValueError("存在链接或特殊项")
            last = max(last, x.stat().st_mtime)
    return last


def recycle(approved, automatic=False, refs=None):
    p = Path(approved["path"])
    if automatic:
        if not sub(p, W):
            raise ValueError("自动范围仅限已登记的 Codex 工作树")
        if refs is None:
            refs, mode, errors = sessions()
        else:
            mode, errors = "索引", 0
        if mode != "索引" or errors:
            raise ValueError("实时会话索引不完整")
        t = refs.get(key(W / p.relative_to(W).parts[0]), {})
        if not t or not all(v[0] for v in t.values()):
            raise ValueError("会话归属未知")
        if time.time() - max(latest(p), max(v[0] for v in t.values())) < 30 * o.DAY:
            raise ValueError("观察期未满 30 天")
    held = busy(p)
    if held:
        raise ValueError("项目正在使用 " + held)
    cur = inspect_tree(p)
    if any(cur[k] != approved.get(k) for k in cur):
        raise ValueError("登记后工作树或远端已变化")
    if git(p, "status", "--porcelain", "--ignored", "-uall", raw=True):
        raise ValueError("本地状态已变化")
    o.audit("准备回收", p, cur["head"])
    git(cur["main"], "worktree", "remove", "--", str(p))
    forget(p)
    o.audit("已回收工作树", p, cur["head"])


def session_cleanup(snapshot):
    refs, mode, errors = sessions()
    if errors or mode != "索引":
        raise ValueError("实时会话数据不完整")
    roots = []
    opened = None
    for path, n, t, c, reason, detail, last in snapshot["jobs"]:
        p = Path(path)
        links = refs.get(key(W / p.relative_to(W).parts[0] if sub(p, W) and p != W else p), {})
        if not links or not safe(p) or not (sub(p, W) or sub(p, D)):
            continue
        if (
            not all(v[0] for v in links.values())
            or time.time() - max(last, max(v[0] for v in links.values())) < 7 * o.DAY
        ):
            continue
        if opened is None:
            opened = open_paths()
        if busy(p, opened):
            continue
        roots.append(p)
    items = o.candidates(roots, True)
    clean = []
    for it in items:
        p = Path(it["p"])
        if sub(p, W):
            try:
                if git(p.parent, "ls-files", "--", p.name):
                    continue
            except Exception:
                continue
        clean.append(it)
    return clean


def automatic(data):
    if o.pref("auto_sessions", False):
        try:
            o.audit("闲置会话", "", o.batch(session_cleanup(data)))
        except Exception as e:
            o.audit("跳过会话", "", e)
    for result in list(o.pref("armed", {}).values()):
        try:
            recycle(result, True)
        except Exception as e:
            o.audit("保留工作树", result["path"], e)
    if o.pref("expiry", False):
        o.expire()


def store_root(p):
    base = L if p.anchor.casefold() == H.anchor.casefold() else Path(p.anchor)
    current = base / "WitchupVaultStores"
    legacy = base / "DiskSenseStores"
    return legacy if legacy.exists() and not current.exists() else current


def deps(p, kind, execute=False):
    p = Path(p)
    if not safe(p) or o.protected(p, recursive=True):
        raise ValueError("目录不可用或受保护")
    store = store_root(p) / kind
    if o.protected(store) or not safe(store.parent if store.parent.exists() else Path(p.anchor)):
        raise ValueError("共享目录不可用")
    if store.exists() and not safe(store):
        raise ValueError("存储目录存在链接")
    cmds = []
    if kind == "pnpm":
        if not (p / "package.json").is_file():
            raise ValueError("没有 package.json")
        if not PNPM.is_file() or not NODE.exists():
            raise ValueError("需要 Node.js 及随附 pnpm")
        if (p / "node_modules").exists():
            raise ValueError("检测到现有依赖，使用新的干净工作树导入，保留原环境")
        if not (p / "pnpm-lock.yaml").is_file():
            if not (p / "package-lock.json").is_file():
                raise ValueError("需要 npm 或 pnpm 锁文件")
            cmds.append([NODE, PNPM, "import"])
        cmds.append(
            [
                NODE,
                PNPM,
                "install",
                "--frozen-lockfile",
                "--ignore-scripts",
                "--store-dir",
                store,
                "--package-import-method=hardlink",
            ]
        )
    elif kind == "uv":
        if not UV.is_file():
            raise ValueError("缺少 uv")
        if (p / ".venv").exists():
            raise ValueError("已有环境，保留原环境。请选新的工作树。")
        if (p / "pyproject.toml").exists():
            cmds.append(
                [
                    UV,
                    "sync",
                    "--cache-dir",
                    store,
                    "--link-mode",
                    "hardlink",
                    "--no-install-project",
                    "--no-build",
                ]
                + (["--frozen"] if (p / "uv.lock").exists() else [])
            )
        elif (p / "requirements.txt").exists():
            cmds = [
                [UV, "venv", ".venv"],
                [
                    UV,
                    "pip",
                    "install",
                    "--python",
                    p / ".venv/Scripts/python.exe",
                    "--cache-dir",
                    store,
                    "--link-mode",
                    "hardlink",
                    "--no-build",
                    "-r",
                    "requirements.txt",
                ],
            ]
        else:
            raise ValueError("需要 pyproject.toml 或 requirements.txt")
    else:
        raise ValueError(kind)
    if not execute:
        return "\n".join(subprocess.list2cmdline(list(map(str, c))) for c in cmds)
    store.mkdir(exist_ok=True, parents=True)
    env = {
        "npm_config_store_dir": str(store),
        "npm_config_ignore_scripts": "true",
        "npm_config_manage_package_manager_versions": "false",
        "UV_PROJECT_ENVIRONMENT": str(p / ".venv"),
        "UV_CACHE_DIR": str(store),
    }
    for c in cmds:
        run(c, p, env, 900)
    o.audit("建立共享依赖", p, kind)
    return "已建立独立环境。共享存储 " + str(store) + "。原锁文件保留，安装脚本未启用。"


def migrate_tree(p, dest):
    p = Path(p)
    dest = Path(dest)
    state = inspect_tree(p)
    if not safe(dest.parent) or o.protected(dest) or os.path.lexists(dest) or sub(dest, p) or busy(p):
        raise ValueError("目标已存在、受保护或项目使用中")
    if p.drive.lower() == dest.drive.lower():
        git(state["main"], "worktree", "move", "--", str(p), str(dest))
    else:
        relocate(p, dest, state)
    o.audit("迁移工作树", p, dest)
    if git(dest, "rev-parse", "HEAD") != state["head"]:
        raise ValueError("需手动核对迁移后的 HEAD")
    return "已更新 Git 登记。原会话路径可能需要重新关联。跨盘时保留同名备份，见日志。"


def relocate(p, dest, state):
    # Keep a reversible copy until the caller has verified the new checkout.
    latest(p)
    listing = [(x, o.proof(x)) for x in o.walk_files(p)]
    if not any(x == p / ".git" for x, _ in listing):
        raise ValueError("缺少 Git 指针")
    if any((Path(d) / hold).exists() for d, _, _ in os.walk(p) for hold in o.HOLDS):
        raise ValueError("工作树含隔离文件")
    if shutil.disk_usage(dest.parent).free < sum(sig[2] for _, sig in listing):
        raise ValueError("目标空间不足")
    dest.mkdir()
    for x, sig in listing:
        y = dest / x.relative_to(p)
        y.parent.mkdir(parents=True, exist_ok=True)
        if not safe(y.parent) or os.path.lexists(y):
            raise ValueError("目标目录不安全")
        shutil.copy2(x, y)
        if o.sha(x) != o.sha(y) or o.proof(x) != sig:
            raise ValueError("文件校验失败，原工作树未变")
    if state != inspect_tree(p) or any(o.proof(x) != sig for x, sig in listing):
        raise ValueError("工作树已变化")
    backup = p.with_name(p.name + ".witchup-vault-backup-" + uuid.uuid4().hex[:8])
    o.audit("Git 跨盘准备", p, "备份 " + str(backup))
    p.rename(backup)
    try:
        git(state["main"], "worktree", "repair", str(dest))
        if (
            git(dest, "rev-parse", "HEAD") != state["head"]
            or key(git(dest, "rev-parse", "--show-toplevel")) != key(dest)
            or git(dest, "status", "--porcelain")
        ):
            raise ValueError("新工作树验证失败")
    except Exception:
        if not os.path.lexists(p):
            backup.rename(p)
            git(state["main"], "worktree", "repair", str(p))
        raise
    (backup / ".git").rename(backup / ".witchup-vault-git-pointer")
    forget(p)
    o.audit("Git 跨盘完成", dest, "保留备份 " + str(backup))


def cache_copy(p, dest):
    p = Path(p)
    dest = Path(dest)
    if (
        p not in (L / "uv/cache", L / "pip/Cache", L / "npm-cache", H / ".cache/huggingface")
        or o.protected(p, recursive=True)
        or not safe(p)
        or not safe(dest.parent)
        or o.protected(dest)
        or os.path.lexists(dest)
        or sub(dest, p)
    ):
        raise ValueError("仅支持已知缓存目录和空的新目标")
    if busy(p):
        raise ValueError("缓存仍在使用")
    listing = []

    def fail(e):
        raise e

    for d, dirs, files in os.walk(p, onerror=fail):
        for v in dirs + files:
            if v.lower() in o.HOLDS or not safe(Path(d) / v):
                raise ValueError("存在隔离文件或链接，禁止复制切换")
        for v in files:
            x = Path(d) / v
            if v.lower() in ("token", "stored_tokens", ".env", "credentials"):
                raise ValueError("缓存含凭据，不迁移")
            listing.append((x, o.proof(x)))
    dest.mkdir()
    for x, sig in listing:
        y = dest / x.relative_to(p)
        y.parent.mkdir(parents=True, exist_ok=True)
        if not safe(y.parent) or os.path.lexists(y):
            raise ValueError("目标冲突")
        shutil.copy2(x, y)
        if o.sha(x) != o.sha(y) or o.proof(x) != sig:
            raise ValueError("复制校验失败，源目录保持不变")
    if (
        busy(p)
        or len(list(o.walk_files(p))) != len(listing)
        or any(o.proof(x) != sig for x, sig in listing)
    ):
        raise ValueError("源目录有变化，未切换")
    bak = p.with_name(p.name + ".witchup-vault-backup-" + uuid.uuid4().hex[:8])
    o.audit("缓存切换准备", p, str(dest) + " 备份 " + str(bak))
    p.rename(bak)
    try:
        run(
            [
                PS,
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "New-Item -ItemType Junction -Path $env:GUARD_ORIGIN -Target $env:GUARD_DEST -ErrorAction Stop | Out-Null",
            ],
            env={"GUARD_ORIGIN": str(p), "GUARD_DEST": str(dest)},
        )
    except Exception:
        if not os.path.lexists(p):
            bak.rename(p)
        raise
    o.audit("缓存迁移", p, dest)
    return "新缓存已启用，原目录保留为 " + str(bak) + "。验证后自行处理备份。"


def prune(main, approved=None):
    if not safe(Path(main)) or o.protected(Path(main), recursive=True):
        raise ValueError("主仓库受保护或不可访问")
    result = git(main, "worktree", "prune", "--dry-run", "--verbose", "--expire=30.days.ago")
    if approved is None:
        return result
    if not result or approved != result:
        raise ValueError("失效登记已变化，重新预览")
    git(main, "worktree", "prune", "--verbose", "--expire=30.days.ago")
    o.audit("Git prune", main, result)
    return "已清理失效管理记录。"
