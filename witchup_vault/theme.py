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
PRIMARY = "#565cca"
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
    st.configure("Treeview", rowheight=30, background=PANEL, fieldbackground=PANEL, borderwidth=0)
    st.map("Treeview", background=[("selected", SELECT)], foreground=[("selected", INK)])
    st.configure("Treeview.Heading", font=(FONT, 10, "bold"), padding=5, background=FIELD, borderwidth=0)
    st.map("Treeview.Heading", background=[("active", SELECT)])
    for name, bg, fg, hover in [
        ("TButton", FIELD, INK, SELECT),
        ("Go.TButton", PRIMARY, "white", "#686de2"),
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
    st.configure("TScrollbar", background=LINE, troughcolor=BG)
    st.map("TScrollbar", background=[("active", SELECT)])
    st.configure("TProgressbar", background=PRIMARY, troughcolor=PANEL)


def stamp(t):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t))


def number(v):
    return f"{v:,}"


def empty(msg):
    return ("提示", msg)
