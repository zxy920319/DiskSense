import os
import subprocess
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from . import Review, Studio, lifecycle, models
from . import ops as o
from . import projects as pj
from . import services as sv
from .core import load, save
from .engine import H, L, W, date, key, safe, size, sub
from .theme import TEAL, stamp
from .widgets import confirm, row


class Maintenance:
    def clean_page(self):
        self.info(
            "扫描用户 Temp 和白名单。低风险仅含 30 天未改的 .tmp。单击首列或按空格勾选；隔离保留原盘空间，永久清理才回收空间。"
        )

        def fill(v):
            self.todo = v
            self.mark.clear()
            self.show("清理预览")

        self.buttons(
            [
                ("查找候选", lambda: self.task("扫描缓存", o.candidates, fill)),
                (
                    "闲置会话缓存",
                    lambda: (
                        self.task("核验会话", lambda: pj.session_cleanup(self.snapshot), fill)
                        if self.snapshot.get("jobs")
                        else self.show("扫描设置")
                    ),
                ),
                ("勾选低风险", self.marklow),
                ("隔离所选", lambda: self.execute(False)),
                ("清理低风险", lambda: self.execute(True)),
            ]
        )
        self.summary = tk.StringVar()
        ttk.Label(self.body, textvariable=self.summary, foreground=TEAL).pack(anchor="w", pady=3)
        rows = [
            row(
                [
                    "☑" if t["p"] in self.mark else "☐",
                    t["kind"],
                    size(t["allocated"]),
                    size(t["bytes"]),
                    t["p"],
                ],
                "点击首列切换。操作前将再次比对文件身份、时间和占用。",
                t["p"],
                t,
                {2: t["allocated"], 3: t["bytes"]},
            )
            for t in self.todo
        ]
        self.table([("选择", 70), ("类别", 116), ("磁盘占用", 120), ("逻辑大小", 120), ("路径", 425)], rows)
        self.tree.column("0", stretch=False)
        self.tree.column("4", stretch=True)

        def flip(e):
            if e.keysym == "space":
                iid = next(iter(self.tree.selection()), "")
            else:
                if self.tree.identify_column(e.x) != "#1":
                    return
                iid = self.tree.identify_row(e.y)
            if iid:
                p = self.todo[int(iid)]["p"]
                self.mark.symmetric_difference_update({p})
                self.tree.set(iid, "0", "☑" if p in self.mark else "☐")
                self.rows[int(iid)][0][0] = self.tree.set(iid, "0")
                self.update_preview()

        self.tree.bind("<Button-1>", flip, add="+")
        self.tree.bind("<space>", flip)
        self.update_preview()

    def update_preview(self):
        ts = [x for x in self.todo if x["p"] in self.mark]
        self.summary.set(
            f"已选 {len(ts)} 项    ·    预计永久清除可回收 {size(sum(t['allocated'] for t in ts))}    ·    隔离立即回收 0 B"
        )

    def marklow(self):
        self.mark = {t["p"] for t in self.todo if t["kind"] == "低风险"}
        self.show("清理预览")

    def execute(self, purge):
        ts = [x for x in self.todo if (x["kind"] == "低风险" if purge else x["p"] in self.mark)]
        if not ts:
            return messagebox.showinfo("没有目标", "请先查找候选。")
        if purge:
            self.marklow()
        name = "永久清理全部低风险项" if purge else "隔离所选"
        msg = f"{name}，共 {len(ts)} 个。磁盘占用 {size(sum(x['allocated'] for x in ts))}。\n" + "\n".join(
            x["p"] for x in ts[:5]
        )
        if purge:
            msg += "\n将永久删除，不经过回收站。"
        if not confirm(name, msg, "清理" if purge else "隔离"):
            return

        def done(msg):
            self.todo = []
            self.mark.clear()
            self.show("隔离与恢复")
            messagebox.showinfo(name, msg)

        self.task(name, lambda: o.low_cleanup(ts) if purge else o.batch(ts), done)

    def vault_page(self):
        current = o.vault()
        self.info(
            "隔离文件在原路径旁的 .witchup-vault-hold 目录，默认不自动过期。可恢复到原路径，或在复核后永久清除。已清除模型只有登记了可下载来源才能重下。"
        )
        rows = [
            row(
                [Path(x["path"]).name, x["state"], size(x["allocated"]), stamp(x["t"]), x["kind"]],
                x["hash"] + "\n" + x["source"],
                x["path"],
                x,
                {2: x["allocated"]},
            )
            for x in current
        ]
        self.table(
            [("原名", 248), ("状态", 96), ("占用", 110), ("登记时间", 166), ("类别", 90)],
            rows,
            [
                ("恢复原位", lambda: self.vault_action(0)),
                ("永久清除", lambda: self.vault_action(1)),
                ("重新下载", lambda: self.vault_action(2)),
            ],
        )

    def vault_action(self, mode):
        r = self.selected()
        if not r:
            return
        x = r[3]
        act = ["恢复原位", "永久清除", "重新下载"][mode]
        if mode == 2 and (x["state"] != "已清除" or x["kind"] != "模型"):
            return messagebox.showinfo("提示", "仅支持已清除且登记了来源的模型。")
        if not confirm(
            act,
            act + " " + x["path"] + "\n" + size(x["allocated"]) + ("\n" + x["source"] if mode == 2 else ""),
        ):
            return
        self.task(
            act,
            lambda: sv.download(x) if mode == 2 else o.release(x["id"], bool(mode)),
            lambda _: self.show("隔离与恢复"),
            x["path"],
        )

    def rules_page(self):
        self.info(
            "保护优先。白名单只扩大临时文件检查范围，不放宽类型或年龄限制。排除规则作用于清理候选。原有报告仍显示所有目录。"
        )

        def change(how):
            p = filedialog.askdirectory() if how != "移除" else (self.selected() or [0, 0, ""])[2]
            if p and messagebox.askokcancel(how, p):
                try:
                    if how == "移除" and self.selected()[1] not in ("白名单", "保护", "排除"):
                        o.remember_choice(p, "撤销偏好")
                    else:
                        o.rule(p, how)
                    self.show(self.page)
                except Exception as e:
                    messagebox.showwarning("无法设置", str(e))

        self.table(
            [("目录", 530), ("规则", 150)],
            [row([r["path"], r["rule"]], r["rule"], r["path"]) for r in o.rules()],
            [(k, lambda k=k: change(k)) for k in ("保护", "白名单", "排除", "移除")],
        )

    def log_page(self):
        def activity():
            self.ai.open()
            self.ai.history()

        self.buttons([("AI 活动记录", activity)])
        rows = [
            row([stamp(x["t"]), x["act"], x["path"], x["note"][:90]], x["note"], x["path"])
            for x in o.sql("select * from log order by t desc limit 2000")
        ]
        self.table([("本地时间", 175), ("操作", 140), ("位置", 290), ("记录", 245)], rows)

    def refresh_session_trees(self):
        self.prepare_trees(auto=False)
        self.refresh_trees(manual=False, explicit=True)

    def refresh_trees(self, manual=False, explicit=False):
        if not manual and not explicit and getattr(self, "tree_started", False):
            return
        if self.busy or self.page not in ("工作树", "Codex 会话"):
            if not (manual or explicit) and self.page in ("工作树", "Codex 会话"):
                self.w.after(500, self.refresh_trees)
            elif self.busy:
                messagebox.showinfo("请稍候", "已有任务在运行。")
            return
        self.tree_started = True
        self.tree_phase = "正在发现工作树"
        self.statuses.clear()
        extra = set(self.trees) if manual else set()
        view = {}

        def apply(batch):
            result, count = batch
            self.tree_inventory.update(result)
            self.tree_phase = f"只读刷新 {len(result)}/{count}"
            if self.page in ("工作树", "Codex 会话"):
                self.message.set(self.tree_phase)
                if self.page == "工作树" and not self.filter_entry.get():
                    self.show("工作树")

        def work():
            def progress(partial, count):
                self.jobs.put(("tree_batch", apply, (partial, count)))

            try:
                result = lifecycle.scan(extra, progress, view)
                stamp = int(time.time())
                save(
                    lifecycle.CACHE,
                    {"time": stamp, "rows": {str(p): v for p, v in result.items() if p.is_relative_to(W)}},
                )
                return result, stamp, ""
            except (OSError, ValueError, RuntimeError) as error:
                return None, 0, f"刷新失败 · {error}"

        def finished(outcome):
            result, stamp, error = outcome
            if result is not None:
                self.tree_inventory, self.tree_stamp = result, stamp
                self.tree_sessions = view
            self.tree_phase = error or "工作树扫描完成"
            self.message.set(self.tree_phase)
            if self.page in ("工作树", "Codex 会话"):
                self.show(self.page)

        self.message.set(self.tree_phase)
        self.worker(work, finished)

    def prepare_trees(self, auto=True):
        if not hasattr(self, "tree_stamp"):
            self.tree_inventory, self.tree_stamp = lifecycle.restore(load(lifecycle.CACHE, {}))
            self.tree_phase = "已载入上次结果" if self.tree_stamp else "准备只读扫描"
        if auto and not self.testing and not getattr(self, "tree_started", False):
            self.w.after_idle(self.refresh_trees)

    def git_page(self):
        self.prepare_trees()
        data = self.tree_inventory
        stamp_text = (
            time.strftime("%m-%d %H:%M:%S", time.localtime(self.tree_stamp)) if self.tree_stamp else ""
        )
        label = self.tree_phase + (f" · 快照 {stamp_text}" if stamp_text else "")
        self.message.set(label)
        total = sum(v[1] for v in data.values())
        deps = sum(v[2] for v in data.values())
        expired = sum(v[0] == "已过期" for v in data.values())
        self.info(
            f"{label} · {len(data)} 个 · {size(total)} · 依赖及缓存 {size(deps)} · 满七天 {expired} 个。"
            "过期仅预览，按依赖缓存大小排序。自动回收仍需登记且闲置 30 天。"
        )
        armed = o.pref("armed", {})
        paths = set(self.trees) | {Path(v["path"]) for v in armed.values()}
        paths.update(data)
        rows = []
        for p in sorted(paths, key=lambda path: lifecycle.order(data, path)):
            age, total, deps, reason, detail = data.get(p, ("未扫描", 0, 0, "待核验", ""))
            status = self.statuses.get(str(p), "")
            if reason.startswith("保护") or not status:
                status = (reason + " " + status).strip()
            rows.append(
                row(
                    [
                        p.parent.name + " / " + p.name,
                        age,
                        size(total) if p in data else "—",
                        size(deps) if p in data else "—",
                        "已登记" if key(p) in armed else "未登记",
                        status,
                    ],
                    f"{p}\n{detail}\n{status}",
                    p,
                    p,
                )
            )

        def start_scan():
            if not self.trees or messagebox.askokcancel(
                "只读扫描", "将同时检查手动添加的项目，请确认这些仓库可信。"
            ):
                self.refresh_trees(manual=True)

        self.buttons(
            [("刷新工作树（只读）", start_scan), ("放弃并移除", lambda: self.git_action("放弃并移除"))]
        )
        self.buttons(
            [
                (k, lambda k=k: self.git_action(k))
                for k in (
                    "添加路径",
                    "核验远端",
                    "登记自动回收",
                    "取消登记",
                    "立即回收",
                    "迁移工作树",
                    "检查失效登记",
                )
            ]
        )
        self.table(
            [
                ("工作树", 230),
                ("七天状态", 85),
                ("占用", 80),
                ("依赖缓存", 90),
                ("自动回收", 85),
                ("检查结果", 245),
            ],
            rows,
        )

    def git_action(self, k):
        if k == "添加路径":
            x = filedialog.askdirectory()
            if x:
                self.trees.append(Path(x))
                self.show("工作树")
            return
        r = self.selected()
        if not r:
            return
        p = r[3]
        if k == "取消登记":
            pj.forget(p)
            self.show("工作树")
            return
        if not messagebox.askokcancel(
            "可信项目核验",
            str(p)
            + (
                "\n仅检查本地 Git 状态，跳过合并要求。"
                if k == "放弃并移除"
                else "\n将调用 Git 并查询已配置的远端。只对你信任的仓库继续。"
            ),
        ):
            return
        if k == "核验远端":

            def verify():
                try:
                    return lifecycle.delivery(p, pj.git(p, "rev-parse", "HEAD"))
                except (ValueError, OSError, subprocess.SubprocessError, KeyError, TypeError) as exc:
                    return "未证实合并 · " + pj.verification_error(exc)

            def checked(msg):
                self.statuses[str(p)] = msg
                self.show("工作树")
                messagebox.showinfo("远端核验", f"{p}\n{msg}")

            return self.task("只读核验", verify, checked, p)

        if k in {"立即回收", "放弃并移除"}:
            abandon = k == "放弃并移除"

            def removed(_):
                self.trees = [v for v in self.trees if v != p]
                getattr(self, "tree_inventory", {}).pop(p, None)
                self.statuses.pop(str(p), None)
                if hasattr(self, "tree_sessions"):
                    view = self.tree_sessions
                    view["jobs"] = [j for j in view["jobs"] if Path(j[0]) != p]
                self.show("工作树")

            def review(result):
                state, evidence = result
                text = (
                    f"{p}\n{state['branch']}\n{state['head']}\n{evidence}\n{lifecycle.description(state)}"
                )
                if confirm(k, text, "放弃" if abandon else "确认"):
                    self.task(k, lambda: lifecycle.remove(result, abandon), removed, p)

            return self.task("移除前核验", lambda: lifecycle.preview(p, abandon), review, p)

        def first(x):
            self.statuses[str(p)] = x["branch"] + " · 已推送 " + x["head"][:12]
            self.show("工作树")
            if k == "检查失效登记":
                main = x["main"]

                def dry_done(txt):
                    if not txt:
                        return messagebox.showinfo("Git 清理", "没有超过 30 天的失效登记。")
                    if confirm(
                        "Git worktree prune",
                        main
                        + "\\n确认没有临时离线的工作树。将只清除 30 天前失效的 Git 管理记录。\\n"
                        + txt[:900],
                        "PRUNE",
                    ):
                        self.task("清除失效登记", lambda: pj.prune(main, txt))

                self.task("预览失效记录", lambda: pj.prune(main), dry_done)
                return
            if k == "迁移工作树":
                folder = filedialog.askdirectory()
                if not folder:
                    return
                dest = Path(folder) / p.name
                if confirm(k, str(p) + " → " + str(dest) + "\n更新 Git 工作树登记，Codex 旧路径可能失效。"):
                    self.task(k, lambda: pj.migrate_tree(p, dest))
                return
            if k != "登记自动回收":
                return
            if not sub(p, W):
                return messagebox.showwarning("限制", "自动回收仅限 Codex 目录内已核验的工作树。")
            if confirm(k, f"{p}\n{x['head']}\n之后仅在 30 天无活动且审核仍通过时移除本地工作树。"):
                self.task(k, lambda: pj.enroll(p), lambda _: self.show("工作树"), p)

        self.task("检查工作树", lambda: pj.inspect_tree(p), first, p)

    def move_page(self):
        self.info(
            "依赖导入适用于可信的新工作树。pnpm 复用同盘内容库，uv 用同盘缓存。原锁文件保留，不自动执行安装脚本。缓存迁移会复制、逐文件校验、切换目录联接并保留原目录备份。"
        )
        self.buttons(
            [
                ("导入 pnpm", lambda: self.dep("pnpm")),
                ("建立 uv 环境", lambda: self.dep("uv")),
                ("移动 Git 工作树", lambda: self.show("工作树")),
                ("迁移选中缓存", self.move_cache),
            ]
        )
        paths = [L / "uv/cache", L / "pip/Cache", L / "npm-cache", H / ".cache/huggingface"]
        self.table(
            [("缓存目录", 530), ("状态", 160)],
            [
                row(
                    [str(p), "可检查" if safe(p) else "不存在或已重定向"],
                    "关闭相关任务再继续。共享链接、凭据文件或占用会阻止切换。",
                    p,
                    p,
                )
                for p in paths
            ],
        )

    def dep(self, kind):
        folder = filedialog.askdirectory()
        if not folder:
            return
        try:
            msg = pj.deps(Path(folder), kind)
        except Exception as e:
            return messagebox.showwarning("无法导入", str(e))
        if confirm(
            "可信项目", folder + "\n会联网解析依赖并新建环境或锁文件。只在可信的新工作树运行。\n" + msg
        ):
            self.task("导入依赖", lambda: pj.deps(Path(folder), kind, True))

    def move_cache(self):
        r = self.selected()
        if not r:
            return
        p = r[3]
        x = filedialog.askdirectory()
        if not x:
            return
        dest = Path(x) / (p.parent.name + "-" + p.name)
        if confirm(
            "切换缓存", str(p) + " → " + str(dest) + "\n请先关闭相关软件。保留原目录备份，暂不释放空间。"
        ):
            self.task("迁移缓存", lambda: pj.cache_copy(p, dest))

    def model_page(self):
        a = self.snapshot.get("model") or {}
        self.info(
            "使用计数来自观察期间新增的文件打开或内存映射，短暂加载可能漏记。公开来源只支持可校验的单文件权重。"
            + sv.gpuinfo()
        )
        usage = o.pref("usage", {})
        sources = o.pref("sources", {})
        rows = []
        for r in a.get("items", []):
            hit = usage.get(key(r["path"]), {})
            src = sources.get(key(r["path"]), {})
            detail = (
                sv.compatibility(r, self.snapshot.get("gpu"))
                + "\n"
                + r["analysis"]
                + "\n"
                + src.get("url", "未登记来源")
                + "\n"
                + "\n".join(r["notes"])
            )
            rows.append(
                row(
                    [
                        r["name"],
                        size(r["size"]),
                        hit.get("count", 0),
                        date(hit.get("last")),
                        ("已登记" if src else "—"),
                        " · ".join(r["tags"]),
                    ],
                    detail,
                    r["path"],
                    r,
                    {1: r["size"], 2: hit.get("count", 0), 3: hit.get("last", 0)},
                )
            )
        self.buttons(
            [
                ("观测一次", self.sample),
                ("更新发布目录", self.refresh_models),
                ("登记来源", self.register),
                ("隔离模型", self.hold_model),
                ("恢复中心", lambda: self.show("隔离与恢复")),
            ]
        )
        self.table(
            [
                ("模型文件", 285),
                ("大小", 100),
                ("观测次数", 94),
                ("最近观测", 126),
                ("来源", 84),
                ("建议", 165),
            ],
            rows,
        )

    def refresh_models(self):
        if not messagebox.askokcancel("更新目录", "查询五个公开 Hugging Face 发布方，不提交本机模型名。"):
            return

        def done(v):
            new, errs = v
            data = load("public.json", {})
            data.setdefault("sources", {}).update(new)
            if new:
                data["stamp"] = time.time()
            data["errors"] = errs
            save("public.json", data)
            for r in (self.snapshot.get("model") or {}).get("items", []):
                lines = models.public_matches(r, data["sources"])
                if lines:
                    if "换代提醒" not in r["tags"]:
                        r["tags"].append("换代提醒")
                    for line in lines:
                        if line not in r["analysis"]:
                            r["analysis"] += "\n" + line
            self.message.set(f"已更新 {len(new)} 个发布方，失败 {len(errs)} 个。")
            self.show("模型管理")

        self.task("更新模型目录", models.update_sources, done)

    def sample(self):
        items = (self.snapshot.get("model") or {}).get("items", [])

        def done(v):
            self.previous, denied = v
            self.message.set(f"已观测 {len(self.previous)} 个模型，{denied} 个进程无法完整读取。")
            self.show("模型管理")

        self.task("观测模型", lambda: sv.observe(items, self.previous), done)

    def register(self):
        row = self.selected()
        if not row:
            return
        r = row[3]
        p = Path(r["path"])
        if (
            r["blob"]
            or r["repo"]
            or r["part"]
            or p.suffix.lower() not in (".safetensors", ".gguf", ".onnx")
        ):
            return messagebox.showwarning("保护", "只支持独立权重，仓库与组件请使用原软件管理。")
        url = simpledialog.askstring(
            "登记公开来源",
            "请填写完整直链，建议固定提交号。不可含密钥。\nhttps://huggingface.co/组织/仓库/resolve/提交号/文件",
        )
        if not url:
            return

        def work():
            sv.source_url(url)
            sig = o.proof(p)
            digest = o.sha(p)
            if sig != o.proof(p):
                raise ValueError("校验时文件变化")
            sources = o.pref("sources", {})
            sources[key(p)] = {"sha": digest, "url": url}
            o.setting("sources", sources)
            o.audit("登记模型", p, digest)

        self.task("记录 SHA-256", work, lambda _: self.show("模型管理"))

    def hold_model(self):
        row = self.selected()
        if not row:
            return
        a = self.snapshot["model"]
        r = row[3]
        src = o.pref("sources", {}).get(key(r["path"]))
        if (
            not self.fresh
            or not src
            or not Review.eligible(r)
            or r["disabled"]
            or a["parse_errors"]
            or a["bad"]
            or r["graph"]
            or not a["graph_count"]
        ):
            return messagebox.showwarning(
                "保护", "需要本次新扫描、完整工作流检查、独立未引用的模型及已登记的来源。"
            )
        if not confirm(
            "隔离模型", r["path"] + "\n尚未检查外部脚本。隔离不会立刻释放空间。公开来源以后可能失效。"
        ):
            return

        def work():
            folders = list(map(Path, self.snapshot["locations"]))
            if Studio.check_flows(r, folders) or models.graph_info(folders, [r])[3]:
                raise ValueError("发现潜在引用或无法检查")
            return o.hold(o.ticket(r["path"], "模型", src))

        self.task("模型隔离", work, lambda _: self.show("隔离与恢复"))

    def apps_page(self):
        self.info(
            "安装路径缺失、长期未观测、旧目录未匹配都是复核线索。便携应用和共享数据可能没有卸载登记。此处不直接删除。"
        )
        rows = [
            row([name, size(n), date(t), s], s, p, None, {1: n, 2: t})
            for name, p, n, t, s in sv.app_review(self.snapshot)
        ]
        self.table(
            [("应用 / 目录", 260), ("大小", 120), ("活动证据", 134), ("判断", 308)],
            rows,
            [("系统卸载界面", lambda: os.startfile("ms-settings:appsfeatures"))],
        )

    def docker_page(self):
        self.info(self.dockinfo[:680] + "  ·  不会自动启动 Docker Desktop。")
        rows = [
            row([kind, name, n, s, desc], identity, "", x)
            for x in self.dock
            for kind, identity, name, n, s, desc in [x]
        ]
        self.table(
            [("类型", 96), ("名称", 330), ("大小", 133), ("状态", 120), ("详情", 190)],
            rows,
            [
                ("刷新", self.refresh_docker),
                ("移除所选", self.docker_delete),
                ("旧构建缓存", self.docker_build),
            ],
        )

    def refresh_docker(self):
        def done(result):
            self.dock, self.dockinfo = result
            self.show("Docker")

        self.task("读取 Docker", sv.docker_rows, done)

    def docker_delete(self):
        r = self.selected()
        if not r:
            return
        x = r[3]
        if confirm(
            "永久移除",
            x[0] + " " + x[2] + "\n" + x[1] + "\n不可撤销，卷可能包含数据库。请先备份。",
            "REMOVE",
        ):
            self.task("移除 Docker 对象", lambda: sv.docker_remove(x), lambda _: self.refresh_docker())

    def docker_build(self):
        if confirm("构建缓存", "清理超过 720 小时未使用的 Docker 构建缓存，后续可能重新构建。", "PRUNE"):
            self.task("构建缓存整理", sv.docker_build, lambda _: self.refresh_docker())
