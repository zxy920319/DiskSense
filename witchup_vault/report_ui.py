import json
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from . import advice, ops, report
from .core import stats
from .engine import W, date, key, size, sub
from .theme import PANEL, INK, MUTED, TEAL, number, stamp


class ReportViews:
    def show(self, page):
        if self.searchjob:
            self.w.after_cancel(self.searchjob)
            self.searchjob = None
        for c in self.body.winfo_children():
            c.destroy()
        self.page = page
        self.title.configure(text="本机统计分析" if page == "本地 AI" else page)
        if page == "后台运行":
            from .runtime_ui import draw

            return draw(self)
        if page == "AI 环境":
            self.draw_agents()
            if not self.testing and not self.busy:
                self.refresh_agents()
            return
        d = self.snapshot
        self.subtitle.configure(text=(report.metadata(d) if d else "首次启动，请设置范围。"))
        if page == "扫描设置":
            return self.settings()
        if page == "Codex 会话" and not d:
            d = dict(disks=[], jobs=[], index="等待工作树扫描", session_errors=0, git_checks=self.statuses)
        if not d:
            self.info("尚无扫描快照。确认磁盘和模块后开始扫描，结果会保存在本机。")
            ttk.Button(self.body, text="选择扫描范围", command=lambda: self.show("扫描设置")).pack(
                anchor="w", pady=8
            )
            return
        self.mem = ops.preferences()
        disks = d["disks"]
        a = d.get("model") or {}
        jobs = d["jobs"]
        rows = []
        acts = []
        dirs = sorted([r for disk in disks for r in disk["rows"]], key=lambda r: -r[1])

        def add(vals, info, path="", obj=None, sort=None):
            rows.append((vals, info, path, obj, sort or {}))

        if page == "空间总览":
            self.cards(
                [
                    ("读取文件", number(sum(x["summary"][1] for x in disks))),
                    ("小文件 < 1 MiB", size(sum(x["summary"][2] for x in disks))),
                    ("重复内容", str(len(d["dupes"])) + " 组"),
                    ("跨盘模型", size(sum(r["size"] for r in a.get("items", [])))),
                ]
            )
            self.info("目录和模型范围可能重叠。逻辑大小包含硬链接，不能相加或视为可释放空间。")
            acts = [("导出总览", self.export_report)]
            fields = [
                ("范围 / 项目", 240),
                ("大小", 104),
                ("较上次", 107),
                ("恢复成本", 88),
                ("置信度", 78),
                ("安全入口", 156),
            ]
            for disk in disks:
                s = disk["summary"]
                add(
                    [
                        disk["root"],
                        size(s[0]),
                        report.delta(d, disk["root"]),
                        "—",
                        "—",
                        "剩余 " + size(disk["free"]),
                    ],
                    f"读取失败 {s[7]}，跳过 {s[8]}，共 {s[1]} 个文件",
                    sort={1: s[0]},
                )
            if a:
                n = sum(r["size"] for r in a["items"])
                add(
                    ["模型库", size(n), report.delta(d, "模型库"), "高", "—", "跨盘"],
                    advice.publishers(a),
                    sort={1: n},
                )
            for p, n, r, label in report.findings(d, self.mem):
                add(
                    [
                        label + " · " + Path(p).name,
                        size(n),
                        "—",
                        r["cost"],
                        r["confidence"],
                        advice.ROUTES[r["action"]],
                    ],
                    advice.detail(r),
                    p,
                    sort={1: n},
                )
        elif page == "目录与小文件":
            self.info("包含顶层和至少 25 MiB 或 1,000 个文件的目录，另列部分缓存。父目录包含子目录。")
            fields = [
                ("路径", 315),
                ("总计", 112),
                ("文件数", 92),
                ("< 1 MiB", 111),
                ("小文件数", 93),
                ("最近修改", 120),
            ]
            for p, n, c, b, k, t, err, skip, label, state, note in dirs:
                add(
                    [p, size(n), number(c), size(b), number(k), date(t)],
                    f"{label} · {state} · 读取失败 {err} · 跳过 {skip}\n{note}",
                    p,
                    sort={1: n, 2: c, 3: b, 4: k, 5: t},
                )
        elif page == "文件复核":
            self.info(
                "展示 ≥100 MiB 的文件及 ≥1 MiB 的下载残片、转储、日志与临时文件。时间只用于排序，检查占用后仍需核实用途。"
            )
            fields = [("文件名", 260), ("大小", 108), ("修改日期", 120), ("位置归属", 156), ("复核", 140)]
            for p, n, t, label, state, reason in sorted(d.get("files", []), key=lambda x: -x[1]):
                add([Path(p).name, size(n), date(t), label, state], reason, p, sort={1: n, 2: t})
        elif page == "增长与趋势":
            self.info(
                "保留历次扫描，曲线显示最近 120 次。表内差额以同范围上次扫描为基准。进程与会话是归属线索，无法证明历史写入者。"
            )
            self.chart(d["history"])
            fields = [("路径", 300), ("变化", 126), ("所属位置 / 任务", 192), ("依据", 180)]
            for scope, p, n, app, reason in d["growth"]:
                match = next((x for x in jobs if sub(p, x[0])), None)
                add(
                    [p, ("+" if n > 0 else "") + size(n), app, reason],
                    scope
                    + " · "
                    + reason
                    + "\n"
                    + (match[5] if match else "目录归属推断，跨阈值及权限变化会造成差额。"),
                    p,
                    sort={1: n},
                )
        elif page == "重复文件":
            self.info(d["dupnote"] + "。相同内容仍可能被不同程序使用。系统与多硬链接文件不参与删除决策。")
            fields = [("文件名", 260), ("组号", 66), ("每份大小", 114), ("份数", 68), ("位置", 285)]
            for i, (n, h, paths) in enumerate(d["dupes"], 1):
                for p in paths:
                    add(
                        [Path(p).name, i, size(n), len(paths), str(Path(p).parent)],
                        "SHA-256  " + h + "\n" + "\n".join(paths),
                        p,
                        sort={1: i, 2: n, 3: len(paths)},
                    )
        elif page == "应用与缓存":
            self.info(
                "仅提供三个固定的官方工具操作，需两次核对目标。目录大小不代表回收量。若发现相关进程、链接或非默认路径，操作会取消。"
            )
            fields = [("所属软件 / 路径", 285), ("大小", 105), ("复核状态", 118), ("判断依据", 340)]
            for p, n, c, b, k, t, err, skip, label, state, note in dirs:
                if not note and state not in ("旧缓存候选", "环境复核"):
                    continue
                add(
                    [label + " / " + Path(p).name, size(n), state, note],
                    note + f"\n最近修改 {date(t)} · 读取失败 {err} · 跳过 {skip}",
                    p,
                    sort={1: n},
                )
            acts = [
                (k + " " + op, lambda k=k: self.cache(k))
                for k, op in [("uv", "prune"), ("pip", "purge"), ("npm", "verify")]
            ]
        elif page == "安装清单":
            self.info(
                "从当前用户与系统卸载注册表读取。注册表估算与扫描值分别展示，未登记路径或所在盘未扫描时显示空缺。"
            )
            fields = [("软件", 244), ("版本", 128), ("发布者", 184), ("登记大小", 105), ("目录实测", 105)]
            lookup = {key(r[0]): r[1] for r in dirs}
            for name, v, p, pub, n in d.get("apps", []):
                total = lookup.get(key(p), 0) if p else 0
                add(
                    [name, v, pub, size(n) if n else "—", size(total) if total else "—"],
                    "共享安装目录可能与其他项目重叠。请使用应用自带管理器。",
                    p,
                    sort={3: n, 4: total},
                )
        elif page == "Codex 会话":
            if d["index"] != "未启用":
                self.prepare_trees()
            view = getattr(self, "tree_sessions", None)
            if view is not None:
                self.subtitle.configure(text=f"工作树只读扫描 · {stamp(self.tree_stamp)}")
                jobs = sorted(view["jobs"] + [j for j in jobs if not sub(j[0], W)], key=lambda j: -j[1])
                d = {**d, "index": view["index"], "session_errors": view["session_errors"]}
            self.buttons([("刷新工作树（只读）", self.refresh_session_trees)])
            self.cards(
                [
                    ("任务目录", len(jobs)),
                    ("关联成功", sum(bool(j[3]) for j in jobs)),
                    ("未关联", sum(not j[3] for j in jobs)),
                    ("解析失败", d["session_errors"]),
                ]
            )
            self.info(
                d["index"]
                + " · 工作树与「工作树」页同步，普通任务目录来自磁盘快照。共享目录按最近活动计算。"
            )
            fields = [
                ("任务目录", 210),
                ("大小", 98),
                ("会话数", 75),
                ("会话活动", 119),
                ("文件修改", 119),
                ("判断", 178),
            ]
            for p, n, t, c, reason, detail, last in jobs:
                reason = report.git_note(p, d) or reason
                add(
                    [
                        str(Path(p).relative_to(W)) if sub(p, W) else Path(p).name,
                        size(n),
                        c,
                        date(t),
                        date(last),
                        reason,
                    ],
                    reason + "\n" + detail,
                    p,
                    sort={1: n, 2: c, 3: t, 4: last},
                )
        elif page in ("模型与精度", "工作流依赖"):
            if not a:
                return self.info("本次未启用模型扫描。")
            self.info(advice.publishers(a))
            if page == "模型与精度":
                gpu = d.get("gpu")
                self.info(
                    (
                        "目录更新 " + stamp(a["public"])
                        if a.get("public")
                        else "使用本地知识库，可在扫描设置开启公开目录更新。"
                    )
                    + ("  失败：" + ", ".join(a["source_errors"]) if a.get("source_errors") else "")
                )
                self.info(
                    (
                        f"{gpu[0]} · 总显存 {gpu[1]} MiB · 扫描时空闲 {gpu[2]} MiB"
                        if gpu
                        else "未检测到 NVIDIA 显存信息"
                    )
                    + "。换代提示来自本机文件及对照表，速度和画质以实测为准。"
                )
                fields = [("权重 / 仓库", 293), ("大小", 107), ("命中", 64), ("标记", 203), ("类型", 135)]
                for r in a["items"]:
                    detail = "\n".join(
                        r["notes"]
                        + [r["analysis"], r["url"], ("SHA-256 " + r["hash"] if r["hash"] else "")]
                        + r["graph"]
                    )
                    add(
                        [
                            r["repo"] or r["name"],
                            size(r["size"]),
                            len(r["refs"]),
                            " · ".join(r["tags"]),
                            r["kind"],
                        ],
                        detail,
                        r["path"],
                        r,
                        {1: r["size"], 2: len(r["refs"])},
                    )
                acts = [("记录实测", self.benchmark), ("停用 / 恢复", self.toggle)]
            else:
                self.info(
                    f"解析 {a['graph_count']} 份工作流，{len(a['parse_errors'])} 项未解析。未匹配可能来自外部目录、节点配置或缺少文件，不代表组件一定缺失。"
                )
                fields = [("权重名称", 277), ("工作流", 232), ("加载节点 / 下游", 315)]
                for r in a["items"]:
                    for line in r["graph"]:
                        parts = line.split(" · ", 1)
                        add([r["name"], parts[0], parts[-1].splitlines()[0]], line, r["path"])
                for file, typ, name in a["missing"]:
                    add([name, file, "未匹配 · " + str(typ)], "在扫描范围未能按文件名匹配。")
        elif page == "本地 AI":
            self.info("仅连接 127.0.0.1。优先使用 Ollama，其次为本机 OpenAI 兼容接口。分析结果仅供参考。")
            bar = ttk.Frame(self.body)
            bar.pack(fill="x")
            ttk.Combobox(
                bar,
                state="readonly",
                values=["自动", "Ollama 11434", "本机 8080"],
                textvariable=self.backend,
                width=20,
            ).pack(side="left")
            ttk.Button(bar, text="发送以下统计并分析", command=self.analyze_stats, style="Go.TButton").pack(
                side="left", padx=10
            )
            from .theme import text_view

            self.text = text_view(
                self.body, gap=10, wrap="word", relief="flat", bg=PANEL, fg=INK, padx=15, pady=12
            )

            self.text.insert(
                "end", self.ai_text + "\n\n输入统计\n" + json.dumps(stats(d), ensure_ascii=False, indent=2)
            )
            self.text.configure(state="disabled")
            return
        if page in ("增长与趋势", "目录与小文件", "文件复核", "Codex 会话", "重复文件", "模型与精度"):
            acts.append(("检查占用", self.usage))
        self.table(fields, rows, acts)

    def chart(self, history):
        if not history:
            return
        f = ttk.Frame(self.body)
        f.pack(fill="x")
        sel = tk.StringVar(value=next(iter(history)))
        ttk.Combobox(f, textvariable=sel, state="readonly", values=list(history), width=16).pack(
            side="left", padx=(0, 8)
        )
        chart = tk.Canvas(f, height=108, bg=PANEL, highlightthickness=0)
        chart.pack(side="left", fill="x", expand=True)

        def draw(*_):
            chart.delete("all")
            pts = history[sel.get()]
            values = [v for t, v in pts]
            w = max(chart.winfo_width() - 48, 100)
            coords = [
                (
                    24 + i * w / max(1, len(pts) - 1),
                    72 - 45 * (v - min(values)) / max(1, max(values) - min(values)),
                )
                for i, v in enumerate(values)
            ]
            if len(coords) > 1:
                chart.create_line(*coords, width=2, fill=TEAL)
            for x, y in coords:
                chart.create_oval(x - 3, y - 3, x + 3, y + 3, fill=TEAL, outline="")
            chart.create_text(
                12,
                11,
                anchor="w",
                text=f"{len(pts)} 次扫描     {size(values[0])}    →    {size(values[-1])}    净变化 {size(values[-1] - values[0])}",
                fill=INK,
            )
            for t, x, anchor in [(pts[0][0], 12, "w"), (pts[-1][0], w + 34, "e")]:
                chart.create_text(x, 92, anchor=anchor, text=stamp(t), fill=MUTED)

        chart.bind("<Configure>", draw)
        sel.trace_add("write", draw)
