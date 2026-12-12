from tkinter import simpledialog

from PIL import Image, ImageDraw


def row(vals, detail="", path="", item=None, order=None):
    return vals, detail, str(path), item, order or {}


def confirm(title, text, word="确认"):
    return simpledialog.askstring(title, text + "\n\n输入「" + word + "」继续，取消则不执行。") == word


def icon():
    im = Image.new("RGBA", (128, 128), (18, 48, 68, 255))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((14, 14, 114, 114), radius=27, fill="#0a857d")
    d.ellipse((32, 32, 96, 96), outline="white", width=11)
    d.polygon([(57, 18), (74, 18), (66, 66)], fill="#9ce1ca")
    d.ellipse((57, 57, 71, 71), fill="white")
    return im
