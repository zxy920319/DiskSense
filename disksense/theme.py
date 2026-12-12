import time

INK = "#163346"
TEAL = "#087967"
MUTED = "#526976"
BG = "#f1f5f6"


def stamp(t):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t))


def number(v):
    return f"{v:,}"


def empty(msg):
    return ("提示", msg)
