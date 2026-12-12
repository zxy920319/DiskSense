import os, time, hashlib, shutil, collections, string
from pathlib import Path
H=Path.home()
L=H/'AppData/Local'
G=1024**3
M=1024**2
def unsafe(s):
    return getattr(s,'st_file_attributes',0)&(0x400|0x1000|0x40000|0x400000)
