import time
from tkinter import ttk

BG = "#141923"
PANEL = "#1c2330"
RAIL = "#191f2a"
LINE = "#354056"
FIELD = "#242e40"
INK = "#edf0fb"
MUTED = "#afbdd4"
TEAL = "#89dcca"
ACCENT = "#b8bcff"
PRIMARY = "#5056c3"
SELECT = "#343e62"
WARN = "#ffca88"
DANGER = "#ffaca8"
FONT = "Microsoft YaHei UI"


def install(w):
    w.configure(bg=BG)
    w.option_add("*Font", (FONT, 10))
    for widget in ("Text", "Listbox", "Menu"):
        for key, color in {
            "background": PANEL,
            "foreground": INK,
            "selectBackground": SELECT,
            "selectForeground": INK,
            "insertBackground": INK,
            "highlightBackground": LINE,
            "highlightColor": ACCENT,
        }.items():
            w.option_add(f"*{widget}.{key}", color)
    st = ttk.Style(w)
    st.theme_use("clam")
    st.configure(
        ".",
        font=(FONT, 10),
        foreground=INK,
        background=BG,
        fieldbackground=PANEL,
        bordercolor=LINE,
        lightcolor=LINE,
        darkcolor=LINE,
        arrowcolor=MUTED,
        focuscolor=ACCENT,
        selectbackground=SELECT,
        selectforeground=INK,
        insertcolor=INK,
    )
    st.configure(
        "Treeview", rowheight=round(30 * scale(w)), background=PANEL, fieldbackground=PANEL, borderwidth=0
    )
    st.map("Treeview", background=[("selected", SELECT)], foreground=[("selected", INK)])
    st.configure("Treeview.Heading", font=(FONT, 10, "bold"), padding=5, background=FIELD, borderwidth=0)
    st.map("Treeview.Heading", background=[("active", SELECT)])
    for name, bg, fg, hover in [
        ("TButton", FIELD, INK, SELECT),
        ("Go.TButton", PRIMARY, "white", "#5b61cf"),
        ("Danger.TButton", "#472934", DANGER, "#643440"),
        ("Tab.TButton", BG, MUTED, FIELD),
        ("On.TButton", SELECT, ACCENT, SELECT),
    ]:
        st.configure(
            name, width=0, padding=(10, 6), background=bg, foreground=fg, borderwidth=0, relief="flat"
        )
        st.map(
            name,
            background=[("disabled", PANEL), ("pressed", LINE), ("active", hover)],
            foreground=[("disabled", "#8896ae")],
        )
    st.configure("TEntry", padding=(6, 4))
    st.configure("TCombobox", padding=(5, 3))
    st.configure("Treeview.Heading", foreground=MUTED)
    st.configure("Tab.TButton", padding=(7, 5))
    st.configure("On.TButton", padding=(7, 5))
    for name in ("TCombobox", "TEntry", "TSpinbox"):
        st.map(
            name,
            fieldbackground=[("readonly", FIELD), ("!disabled", PANEL)],
            foreground=[("!disabled", INK)],
            background=[("!disabled", FIELD)],
        )
    st.map(
        "TCheckbutton",
        background=[("active", FIELD)],
        indicatorbackground=[("selected", ACCENT), ("!selected", LINE)],
    )
    st.configure("TScrollbar", background=LINE, troughcolor=PANEL, arrowsize=12, borderwidth=0)
    st.map("TScrollbar", background=[("active", SELECT)])
    st.configure("TProgressbar", background=PRIMARY, troughcolor=PANEL)


def stamp(t):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t))


def number(v):
    return f"{v:,}"


def empty(msg):
    return ("提示", msg)


EMPTY_HINTS = {
    "增长与趋势": "还没有可对比的变化。请在相同范围再次扫描。",
    "文件复核": "本次范围没有待复核的大文件或临时文件。",
    "重复文件": "没有重复组。可在扫描设置中检查查重开关与大小阈值。",
    "工作流依赖": "未列出依赖。请核对工作流目录和模型扫描范围。",
    "Codex 会话": "没有会话记录。请核对扫描范围和 Codex 会话选项。",
    "清理预览": "暂无候选。选择「查找候选」检查缓存，扫描不会移除文件。",
    "隔离与恢复": "暂无隔离记录。隔离文件会保留在原磁盘上。",
    "保护规则": "尚无规则。可选择「保护」添加需要保留的目录。",
    "操作记录": "暂无文件操作记录。AI 任务请查看「AI 活动记录」。",
    "工作树": "未列出工作树。可以添加可信的本地工作树。",
    "模型管理": "暂无模型。请先设置模型目录并扫描。",
    "Docker": "没有容器或镜像记录。请确认 Docker Desktop 已启动并刷新。",
    "AI 环境": "本次盘点没有相关记录。可刷新环境或检查扫描说明。",
}


def empty_hint(page, filtered):
    if filtered:
        return "没有匹配项。按 Esc 清空筛选。"
    return EMPTY_HINTS.get(page, "当前范围暂无记录。请检查扫描设置与上次扫描时间。")


def scale(w):
    """Treat the design minimum as 96-DPI logical pixels, like Tk point fonts."""
    return max(1.0, round(w.winfo_fpixels("1i") / 96, 2))


def text_view(parent, *, margin=0, gap=0, **options):
    """Read-only content with a themed scrollbar and keyboard traversal."""
    from tkinter import Text

    frame = ttk.Frame(parent)
    frame.pack(fill="both", expand=True, padx=margin, pady=gap)
    text = Text(frame, **options)
    scrollbar = ttk.Scrollbar(frame, command=text.yview)
    scrollbar.pack(side="right", fill="y")
    text.configure(yscrollcommand=scrollbar.set)
    text.pack(fill="both", expand=True)
    return text
