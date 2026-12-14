from collections import Counter
from tkinter import filedialog, ttk
from .inventory import scan, SHARED, UNKNOWN
from .theme import stamp
from .widgets import row
from . import ops

TITLE = "AI 环境"
TABS = ["Agent", "项目", "Skills", "MCP", "插件", "安装明细", "重复与风险", "扫描说明"]


def describe(r):
    return "\n".join(
        filter(
            None,
            [
                f"{r.agent} · {r.scope} · {r.state}   {r.name}",
                r.project,
                str(r.path),
                "→ " + r.ref if r.ref else "",
                r.note,
                " / ".join(r.flags),
            ],
        )
    )


def cell(rows):
    if not rows:
        return "—"

    def fmt(r):
        if r.state != UNKNOWN:
            return r.state
        if r.ref:
            return "链接"
        if "缓存" in r.scope:
            return "缓存"
        if r.scope == "项目级":
            return "项目"
        return "发现"

    states = sorted(set(map(fmt, rows)))
    return "/".join(states) + (f" ×{len(rows)}" if len(rows) > 1 else "")


def view(i, tab):
    names = sorted(i.agents)
    rows = []
    if tab == "Agent":
        fields = [
            ("来源", 164),
            ("Skills", 96),
            ("MCP", 80),
            ("插件记录", 110),
            ("项目", 82),
            ("发现位置", 380),
        ]
        for a in [SHARED, *names]:
            items = [r for r in i.items if r.agent == a]
            counts = Counter(r.kind for r in items)
            n = sum(a in p["agents"] for p in i.projects.values())
            path = i.home / ".agents/skills" if a == SHARED else i.agents[a]
            rows.append(
                row(
                    [a, counts["Skill"], counts["MCP"], counts["插件"], n, str(path or "仅项目配置")],
                    "记录数包含缓存和链接。选择 Skills 或 MCP 查看矩阵，安装明细可按项目和路径筛选。\n"
                    + "\n".join(f"{r.kind} · {r.name} · {r.scope}" for r in items),
                )
            )
    elif tab == "项目":
        fields = [
            ("项目目录", 370),
            ("关联来源", 200),
            ("会话数", 80),
            ("索引最近活动", 156),
            ("目录", 108),
        ]
        for p, m in sorted(i.projects.items(), key=lambda x: -x[1]["last"]):
            rows.append(
                row(
                    [
                        str(p),
                        " / ".join(sorted(m["agents"])),
                        m["count"] or "—",
                        stamp(m["last"]) if m["last"] else "未知",
                        "可访问" if m["available"] else "缺失或跳过",
                    ],
                    " / ".join(sorted(m["sources"]))
                    + "\n"
                    + "\n".join(describe(r) for r in i.items if r.project == str(p)),
                    item=str(p),
                )
            )
    elif tab in ("Skills", "MCP"):
        kind = "Skill" if tab == "Skills" else "MCP"
        cols = ([SHARED] if kind == "Skill" else []) + names
        fields = [("名称", 215), ("提示", 148)] + [(a, 134) for a in cols]
        for (k, _), items in sorted(i.groups.items()):
            if k != kind:
                continue
            notes = sorted({f for r in items for f in r.flags})
            rows.append(
                row(
                    [
                        items[0].name,
                        " / ".join(notes) or "—",
                        *[cell([r for r in items if r.agent == a]) for a in cols],
                    ],
                    "\n\n".join(map(describe, items)),
                )
            )
    elif tab == "扫描说明":
        fields = [("位置", 400), ("说明", 490)]
        for p, t in [
            ("配置识别", "仅按已知位置发现，残留目录也可能被列出。"),
            ("项目", "Codex 只读索引快照可能滞后，最多读取最近 20001 条。其他来源依赖项目配置或手动添加。"),
            ("Skills", "仅对不含链接、最多 512 项且不超过 16 MiB 的目录比对内容。"),
            ("MCP", "不启动进程、不探测网络。开关来自配置，实际加载和授权状态未知。"),
            ("扫描范围", "不遍历整盘。链接不跟随，配置限 4 MiB，跳过云占位、非本地路径及不支持的配置。"),
            *i.issues,
        ]:
            rows.append(row([p, t], p + "\n" + t))
    else:
        fields = [
            ("名称", 209),
            ("类型", 78),
            ("来源", 140),
            ("范围", 170),
            ("配置开关", 107),
            ("提示", 225),
        ]
        for r in sorted(i.items, key=lambda x: (x.name.lower(), x.agent)):
            if tab == "插件" and r.kind != "插件":
                continue
            if tab == "重复与风险" and not r.flags:
                continue
            rows.append(
                row([r.name, r.kind, r.agent, r.scope, r.state, " / ".join(r.flags) or r.note], describe(r))
            )
    return fields, rows


class AgentPage:
    inventory = None
    agent_tab = TABS[0]

    def refresh_agents(self):
        if self.busy:
            return
        roots = ops.pref("agent_projects", [])

        def done(i):
            self.inventory = i
            if self.page == TITLE:
                self.draw_agents()
            self.message.set(f"环境扫描完成 · {len(i.issues)} 项读取提示 · 不调用 AI")

        self.task("正在读取本机配置和项目索引", lambda: scan(projects=roots), done)

    def select_project(self, remove=False):
        if self.busy:
            return
        roots = ops.pref("agent_projects", [])
        if remove:
            selected = self.selected()
            if not selected or selected[3] not in roots:
                self.message.set("只能移出手动添加的目录。自动发现的项目随索引更新。")
                return
            roots.remove(selected[3])
        else:
            from pathlib import Path

            d = filedialog.askdirectory(title="选择项目根目录，仅扫描已知配置和技能目录")
            if not d:
                return
            p = str(Path(d))
            if p not in roots:
                roots.append(p)
        ops.setting("agent_projects", roots)
        self.refresh_agents()

    def draw_agents(self, tab=None):
        if self.searchjob:
            self.w.after_cancel(self.searchjob)
            self.searchjob = None
        for c in self.body.winfo_children():
            c.destroy()
        if tab:
            self.agent_tab = tab
        self.navigate("AI 环境")
        self.title.configure(text="本地项目" if self.agent_tab == "项目" else "AI 环境")
        i = self.inventory
        self.subtitle.configure(
            text="只读盘点   ·   不启动 Agent 或 MCP，不调用模型   ·   "
            + (stamp(i.now) if i else "尚未扫描")
        )
        bar = ttk.Frame(self.body)
        bar.pack(fill="x", pady=(0, 10))
        ttk.Button(bar, text="刷新环境", command=self.refresh_agents, style="Go.TButton").pack(side="right")
        if not i:
            self.info(
                "点击「刷新环境」读取本地配置与项目索引。分析结果仅保留在本次运行中，手动添加的目录会保存在本机。"
            )
            return
        for t in TABS:
            ttk.Button(
                bar,
                text=t,
                width=0,
                style="On.TButton" if t == self.agent_tab else "Tab.TButton",
                command=lambda t=t: self.draw_agents(t),
            ).pack(side="left", padx=(0, 3))
        self.cards(
            [
                ("Agent 痕迹", len(i.agents)),
                ("项目目录", len(i.projects)),
                ("Skills 名称", sum(k == "Skill" for k, _ in i.groups)),
                ("MCP 名称", sum(k == "MCP" for k, _ in i.groups)),
            ]
        )
        self.info(
            {
                "Skills": "发现 ≠ 已启用。共享目录不代表每个 Agent 都加载。选择行可查看来源路径和链接目标。",
                "MCP": "启用、禁用仅表示配置声明。发现表示未声明开关，缓存仅表示曾有工具描述。运行状态未知。",
                "项目": "会话数只统计 Codex 索引。移出范围仅取消手动添加，项目文件保持原样。",
                "重复与风险": "同名或内容相同仅供核对。凭据提示来自静态规则，未保留参数值。",
            }.get(self.agent_tab, "按名称、来源、项目或范围筛选。选择行可在下方查看详情。")
        )
        actions = (
            [("添加项目", self.select_project), ("移出范围", lambda: self.select_project(True))]
            if self.agent_tab == "项目"
            else []
        )
        self.table(*view(i, self.agent_tab), actions)
