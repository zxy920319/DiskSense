"""Read local metadata only. Never invoke a discovered program or follow config URLs."""

import hashlib
import json
import os
import re
import sqlite3
import stat
import time
import tomllib
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from .DiskCare import unsafe


# Locations are discovery hints. Presence alone says nothing about effective runtime access.
@dataclass(frozen=True)
class Connector:
    name: str
    base: str
    settings: tuple
    local: tuple
    skills: str = "skills"


CONNECTORS = (
    Connector("Codex", ".codex", ("config.toml",), (".codex/config.toml",)),
    Connector(
        "Claude Code",
        ".claude",
        ("../.claude.json", "settings.json"),
        (".mcp.json", ".claude/settings.json"),
    ),
    Connector("Cursor", ".cursor", ("mcp.json",), (".cursor/mcp.json",)),
    Connector("Gemini CLI", ".gemini", ("settings.json",), (".gemini/settings.json",)),
    Connector("Antigravity", ".gemini/antigravity", ("mcp_config.json",), (".agent/mcp_config.json",)),
    Connector(
        "OpenCode", ".config/opencode", ("opencode.json",), ("opencode.json", ".opencode/opencode.json")
    ),
    Connector("Hermes", ".hermes", ("config.yaml",), ()),
    Connector("Windsurf", ".codeium/windsurf", ("mcp_config.json",), (".windsurf/mcp_config.json",)),
    Connector("Claude Desktop", "AppData/Roaming/Claude", ("claude_desktop_config.json",), (), ""),
)
SHARED = "用户共享"
ON = "启用"
OFF = "禁用"
UNKNOWN = "未声明"


@dataclass
class Entry:
    kind: str
    agent: str
    name: str
    path: Path
    scope: str
    state: str = UNKNOWN
    note: str = ""
    digest: str = ""
    ref: str = ""
    project: str = ""
    flags: list = field(default_factory=list)


def local(p):
    return (
        p.is_absolute() and not p.drive.startswith("\\") and ".." not in p.parts and ":" not in str(p)[2:]
    )


def clean(p):
    try:
        return local(p) and all(
            not unsafe(st := q.lstat()) and not stat.S_ISLNK(st.st_mode) for q in (*reversed(p.parents), p)
        )
    except (OSError, ValueError):
        return False


def bounded(p, limit=4194304):
    if not clean(p) or not p.is_file():
        raise ValueError()
    with p.open("rb") as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise ValueError()
    return data


def folder_list(p):
    if not clean(p) or not p.is_dir():
        return []
    try:
        return list(p.iterdir())
    except OSError:
        return []


def label(value):
    s = str(value)
    if re.search(r"(?i)://|[?=&\r\n]|(?:sk-|ghp_|github_pat_|hf_)\w{8,}|[A-Za-z0-9_-]{64,}", s):
        return "名称已隐藏"
    return s[:120]


def switch(obj):
    states = []
    for k in ("enabled", "disabled"):
        if k in obj and type(obj[k]) is bool:
            states.append(obj[k] == (k == "enabled"))
    return UNKNOWN if not states else "开关冲突" if len(set(states)) > 1 else ON if states[0] else OFF


def risks(obj):
    flags = set()

    def visit(d, depth=0):
        if depth > 8:
            return
        if isinstance(d, dict):
            for k, v in d.items():
                if (
                    isinstance(v, str)
                    and v
                    and re.search(r"(?i)token|api.?key|secret|password|authorization|bearer", str(k))
                    and not re.search(r"(?i)env|_var$", str(k))
                    and not v.startswith(("$", "{", "%"))
                ):
                    flags.add("疑似明文凭据")
                visit(v, depth + 1)
        elif isinstance(d, list):
            for v in d:
                visit(v, depth + 1)
        elif isinstance(d, str):
            if re.search(
                r"(?i)(?:--(?:token|api-key|password)|[?&](?:key|token|api_key)=|://[^/]+:[^/]+@|bearer\s+|sk-\w{12})",
                d,
            ):
                flags.add("核对凭据参数")
            if "@latest" in d:
                flags.add("浮动版本")
            if re.fullmatch(r"(?i)[a-z]:[\\/]*|/|~|%userprofile%", d):
                flags.add("核对宽泛路径")

    visit(obj)
    return sorted(flags)


def digest(folder):
    """Fingerprint only complete, bounded trees. No links, partial hashes or executables run."""
    h = hashlib.sha256()
    todo = [folder]
    total = count = 0
    while todo:
        d = todo.pop()
        for p in sorted(d.iterdir()):
            count += 1
            if count > 512 or unsafe(p.lstat()) or p.is_symlink():
                raise ValueError()
            if p.is_dir():
                todo.append(p)
                continue
            before = p.stat()
            total += before.st_size
            if total > 16 * 1024**2:
                raise ValueError()
            with p.open("rb") as f:
                data = f.read(before.st_size + 1)
            after = p.stat()
            if (before.st_ino, before.st_mtime_ns, before.st_size) != (
                after.st_ino,
                after.st_mtime_ns,
                len(data),
            ):
                raise ValueError()
            h.update(str(p.relative_to(folder)).encode() + b"\0" + hashlib.sha256(data).digest())
    return h.hexdigest()


class Inventory:
    def __init__(self, home):
        self.home = Path(home)
        self.items = []
        self.agents = {}
        self.projects = {}
        self.issues = []
        self.overrides = {}
        self.plugins = {}
        self.seen = set()
        self.now = time.time()

    def issue(self, p, why="格式异常、无权限或超过读取上限"):
        self.issues.append((str(p), why))

    def config(self, p):
        try:
            if not clean(p.parent):
                return {}
            p.lstat()
            s = bounded(p).decode("utf-8-sig")
            if p.suffix == ".toml":
                x = tomllib.loads(s)
            elif p.suffix == ".yaml":
                import yaml

                if any(isinstance(t, yaml.tokens.AliasToken) for t in yaml.scan(s)):
                    raise ValueError()
                x = yaml.safe_load(s)
            else:
                x = json.loads(s)
            if not isinstance(x, dict):
                raise ValueError()
            return x
        except FileNotFoundError:
            return {}
        except Exception:
            self.issue(p)
            return {}

    def project(self, path, agent, source, t=0):
        if not isinstance(path, str) or not path or "\0" in path:
            return
        p = Path(path.removeprefix("\\\\?\\"))
        if not local(p) or not p.name or p == self.home:
            return
        row = self.projects.setdefault(p, dict(agents=set(), sources=set(), count=0, last=0))
        row["agents"].add(agent)
        row["sources"].add(source)
        if source == "会话索引":
            row["count"] += 1
            if isinstance(t, (float, int)) and 0 < t < self.now + 86400:
                row["last"] = max(row["last"], t)

    def codex(self, base):
        dbs = [p for p in folder_list(base) if re.fullmatch(r"state_\d+\.sqlite", p.name) and clean(p)]
        if not dbs:
            return
        db = max(dbs, key=lambda p: int(p.stem.split("_")[1]))
        try:
            with closing(sqlite3.connect(db.as_uri() + "?mode=ro&immutable=1", uri=True)) as con:
                con.execute("pragma trusted_schema=off")
                for path, t in con.execute(
                    "select cwd,updated_at from threads order by updated_at desc limit 20001"
                ):
                    self.project(path, "Codex", "会话索引", t)
        except sqlite3.Error:
            self.issue(db, "会话索引不可用")

    def read(self, agent, p, scope, proj="", parent=UNKNOWN):
        obj = self.config(p)
        if not obj:
            return
        if scope == "用户级":
            projects = obj.get("projects", {})
            if agent in ("Codex", "Claude Code") and isinstance(projects, dict):
                for path, info in projects.items():
                    self.project(path, agent, "配置")
                    if isinstance(info, dict) and isinstance(path, str) and Path(path) in self.projects:
                        self.servers(info, agent, p, "项目级", path)
            plugs = obj.get("plugins", obj.get("enabledPlugins", {}))
            if isinstance(plugs, dict):
                for k, v in plugs.items():
                    state = (
                        switch(v)
                        if isinstance(v, dict)
                        else ON
                        if v is True
                        else OFF
                        if v is False
                        else UNKNOWN
                    )
                    self.plugins[agent, k] = state
                    self.items.append(Entry("插件", agent, label(k), p, "用户级", state))
        skills = obj.get("skills", {})
        if isinstance(skills, dict):
            configs = skills.get("config")
            if isinstance(configs, list):
                for c in configs:
                    if isinstance(c, dict) and isinstance(c.get("path"), str):
                        path = c["path"]
                        if path.startswith("~/"):
                            path = str(self.home / path[2:])
                        self.overrides[agent, proj, Path(path)] = switch(c)
            disabled = skills.get("disabled", [])
            if isinstance(disabled, list):
                for name in disabled:
                    if isinstance(name, str):
                        self.overrides[agent, proj, name] = OFF
        self.servers(obj, agent, p, scope, proj, parent)

    def servers(self, obj, agent, p, scope, proj, parent=UNKNOWN):
        servers = obj.get("mcp_servers", obj.get("mcpServers", obj.get("mcp", {})))
        if not isinstance(servers, dict):
            return
        for name, c in servers.items():
            if not isinstance(c, dict):
                continue
            state = switch(c)
            if parent == OFF:
                state = "插件禁用"
            if isinstance(obj.get("disabledMcpServers"), list) and name in obj["disabledMcpServers"]:
                state = OFF
            kind = (
                "远程配置" if "url" in c or "httpUrl" in c else "命令配置" if "command" in c else "类型未知"
            )
            flags = risks(c)
            if state == "开关冲突":
                flags.append(state)
            self.items.append(
                Entry(
                    "MCP",
                    agent,
                    label(name),
                    p,
                    scope,
                    state,
                    kind + " · 运行和连接状态未知",
                    project=proj,
                    flags=flags,
                )
            )

    def skills(self, agent, base, scope, proj="", parent=UNKNOWN):
        todo = [(base, 0)]
        while todo:
            d, depth = todo.pop()
            if not clean(d) or not d.is_dir():
                continue
            if (agent, d) in self.seen:
                continue
            self.seen.add((agent, d))
            f = d / "SKILL.md"
            if depth and clean(f) and f.is_file():
                try:
                    raw = bounded(f, 1048576).decode("utf-8-sig")
                    header = raw.split("---", 2)
                    match = (
                        re.search(r"(?m)^name:\s*([^\r\n]+)", header[1])
                        if len(header) == 3 and not header[0].strip()
                        else None
                    )
                    name = label(match[1].strip(" '\"") if match else d.name)
                    state = next(
                        (
                            self.overrides[agent, proj, k]
                            for k in (f, d, name)
                            if (agent, proj, k) in self.overrides
                        ),
                        UNKNOWN,
                    )
                    if parent == OFF:
                        state = "插件禁用"
                    item = Entry("Skill", agent, name, d, scope, state, project=proj)
                    self.items.append(item)
                    try:
                        item.digest = digest(d)
                    except (ValueError, OSError):
                        item.note = "未完成全目录比对"
                except (OSError, ValueError):
                    self.issue(f)
                if depth < 6:
                    todo.append((d / "skills", depth + 1))
                continue
            if depth >= 6:
                continue
            for child in folder_list(d):
                if child.name in (".git", "node_modules", ".venv", "__pycache__"):
                    continue
                try:
                    if child.is_symlink() or child.is_junction():
                        target = Path(os.readlink(child).removeprefix("\\\\?\\"))
                        if not target.is_absolute():
                            target = Path(os.path.normpath(d / target))
                        self.items.append(
                            Entry(
                                "Skill",
                                agent,
                                label(child.name),
                                child,
                                scope,
                                self.overrides.get((agent, proj, child / "SKILL.md"), UNKNOWN),
                                "链接，未跟随",
                                ref=str(target),
                                project=proj,
                            )
                        )
                    elif child.is_dir():
                        todo.append((child, depth + 1))
                except OSError:
                    self.issue(child)

    def cached(self, agent, base):
        for market in folder_list(base / "plugins/cache"):
            for plugin in folder_list(market):
                name = plugin.name + "@" + market.name
                state = self.plugins.get((agent, name), UNKNOWN)
                for v in folder_list(plugin):
                    if not clean(v) or not v.is_dir():
                        continue
                    scope = f"插件缓存 · {plugin.name} {v.name}"
                    self.items.append(
                        Entry(
                            "插件",
                            agent,
                            label(name),
                            v,
                            "缓存版本",
                            state,
                            "缓存 " + v.name + " · 开关来自插件配置，实际版本未知",
                        )
                    )
                    self.skills(agent, v / "skills", scope, parent=state)
                    self.read(agent, v / ".mcp.json", scope, parent=state)

    def workspaces(self):
        from urllib.parse import urlsplit, unquote

        for app in ("Cursor", "Windsurf"):
            storage = self.home / "AppData/Roaming" / app / "User/workspaceStorage"
            for entry in folder_list(storage):
                data = self.config(entry / "workspace.json")
                folder = data.get("folder")
                if not isinstance(folder, str):
                    continue
                try:
                    uri = urlsplit(folder)
                    if uri.scheme != "file" or uri.netloc:
                        continue
                    path = unquote(uri.path)
                    if re.match(r"^/[a-zA-Z]:/", path):
                        path = path[1:]
                    if local(Path(path)):
                        self.project(path, app, "工作区记录")
                        self.agents.setdefault(app, storage)
                except ValueError:
                    self.issue(entry, "工作区地址异常")
        for entry in folder_list(self.home / ".claude/projects"):
            index = self.config(entry / "sessions-index.json")
            self.project(index.get("originalPath"), "Claude Code", "项目索引")
            if isinstance(index.get("entries"), list):
                for item in index["entries"]:
                    if isinstance(item, dict):
                        self.project(item.get("projectPath"), "Claude Code", "项目索引")
        roots = self.config(self.home / ".gemini/projects.json").get("projects")
        if isinstance(roots, dict):
            for path in roots:
                self.project(path, "Gemini CLI", "项目索引")

    def discover(self, projects=()):
        self.workspaces()
        for c in CONNECTORS:
            base = self.home / c.base
            if c.name == "Claude Code" and clean(self.home / ".claude.json"):
                self.agents[c.name] = base
            if clean(base):
                self.agents[c.name] = base
            if c.name not in self.agents:
                continue
            for file in c.settings:
                self.read(c.name, Path(os.path.normpath(base / file)), "用户级")
            if c.name == "Codex":
                self.codex(base)
            if c.skills:
                self.skills(c.name, base / c.skills, "用户级")
            if c.name in ("Codex", "Claude Code"):
                self.cached(c.name, base)
            if c.name == "Antigravity":
                for child in folder_list(base / "mcp"):
                    if clean(child) and child.is_dir():
                        self.items.append(
                            Entry(
                                "MCP",
                                c.name,
                                label(child.name),
                                child,
                                "工具缓存",
                                UNKNOWN,
                                "仅发现工具描述，无法确认已配置或运行",
                            )
                        )
        self.skills(SHARED, self.home / ".agents/skills", SHARED)
        for p in projects:
            self.project(str(p), "手动", "手动添加")
        for p, meta in self.projects.items():
            meta["available"] = clean(p) and p.is_dir()
            if not meta["available"]:
                continue
            for c in CONNECTORS:
                before = len(self.items)
                for path in c.local:
                    self.read(c.name, p / path, "项目级", str(p))
                if c.skills:
                    folder = {
                        "Antigravity": ".agent",
                        "OpenCode": ".opencode",
                        "Windsurf": ".windsurf",
                    }.get(c.name, c.base)
                    self.skills(c.name, p / folder / "skills", "项目级", str(p))
                if len(self.items) > before:
                    self.agents.setdefault(c.name, None)
                    meta["agents"].add(c.name)
            self.skills(SHARED, p / ".agents/skills", "项目级", str(p))
        for (agent, proj, path), state in self.overrides.items():
            if not isinstance(path, Path) or not local(path):
                continue
            folder = path.parent if path.name.lower() == "skill.md" else path
            hits = [r for r in self.items if r.kind == "Skill" and r.path == folder]
            if any(r.agent == agent and r.project == proj for r in hits):
                continue
            self.items.append(
                Entry(
                    "Skill",
                    agent,
                    hits[0].name if hits else label(folder.name),
                    folder,
                    "配置覆盖",
                    state,
                    "关联已有技能" if hits else "仅发现配置记录，安装未核实",
                    project=proj,
                )
            )
        self.compare()
        return self

    def compare(self):
        groups = {}
        by_path = {r.path: r for r in self.items if r.digest}
        for r in self.items:
            if r.ref:
                target = by_path.get(Path(r.ref))
                if target:
                    r.name = target.name
                    r.note = "引用已发现的技能目录"
                else:
                    r.flags.append("链接目标未核实")
            groups.setdefault((r.kind, r.name.casefold()), []).append(r)
        for (kind, _), rows in groups.items():
            if kind == "Skill":
                hashes = {r.digest for r in rows if r.digest}
                for r in rows:
                    if not r.digest:
                        continue
                    if len(hashes) > 1:
                        r.flags.append("同名内容不同")
                    if sum(x.digest == r.digest for x in rows) > 1:
                        r.flags.append("内容相同")
            if kind == "MCP":
                for r in rows:
                    if any(
                        x.agent == r.agent
                        and x is not r
                        and x.scope != "工具缓存"
                        and r.scope != "工具缓存"
                        and (not x.project or not r.project or x.project == r.project)
                        for x in rows
                    ):
                        r.flags.append("同名多处配置")
        self.groups = groups


def scan(home=None, projects=()):
    return Inventory(home or Path.home()).discover(projects)
