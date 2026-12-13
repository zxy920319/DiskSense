import ctypes


def exclusive(p):
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    f = api.CreateFileW
    f.restype = ctypes.c_void_p
    h = f(str(p), 0x80000000, 0, None, 3, 0, None)
    if h in (None, ctypes.c_void_p(-1).value):
        raise OSError("文件被占用或无法独占读取，操作已取消")
    api.CloseHandle(ctypes.c_void_p(h))
