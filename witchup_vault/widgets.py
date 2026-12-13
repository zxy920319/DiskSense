from tkinter import simpledialog

from PIL import Image
from pathlib import Path


def row(vals, detail="", path="", item=None, order=None):
    return vals, detail, str(path), item, order or {}


def confirm(title, text, word="确认"):
    return simpledialog.askstring(title, text + "\n\n输入「" + word + "」继续，取消则不执行。") == word


def brand():
    with Image.open(Path(__file__).with_name("brand.png")) as image:
        return image.convert("RGBA")


def icon():
    return brand().crop((0, 0, 384, 384)).resize((256, 256), Image.Resampling.LANCZOS)
