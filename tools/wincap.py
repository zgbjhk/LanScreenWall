# -*- coding: utf-8 -*-
"""窗口截图工具：把 Tk 窗口真实渲染结果存成 PNG，用于验证 GUI 外观。

用 Windows 的 PrintWindow API（含子控件），不依赖屏幕是否可见。
"""
import ctypes
import os
from ctypes import wintypes


def capture_window(hwnd, path):
    """截取指定窗口（含客户区）保存为 PNG。返回 True 表示成功。"""
    from PIL import Image

    user32 = ctypes.WinDLL("user32")
    gdi32 = ctypes.WinDLL("gdi32")

    rect = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        return False
    w, h = rect.right - rect.left, rect.bottom - rect.top
    if w <= 0 or h <= 0:
        return False

    hdc = user32.GetDC(hwnd)
    if not hdc:
        return False
    mem_dc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(mem_dc, bmp)

    # PW_CLIENTONLY = 1
    ok = user32.PrintWindow(hwnd, mem_dc, 1)

    class BMIH(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long),
                    ("biHeight", ctypes.c_long), ("biPlanes", wintypes.WORD),
                    ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", ctypes.c_long),
                    ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wintypes.DWORD),
                    ("biClrImportant", wintypes.DWORD)]

    bih = BMIH()
    bih.biSize = ctypes.sizeof(BMIH)
    bih.biWidth = w
    bih.biHeight = -h
    bih.biPlanes = 1
    bih.biBitCount = 32
    bih.biCompression = 0
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(mem_dc, bmp, 0, h, buf, ctypes.byref(bih), 0)

    im = Image.frombuffer("RGB", (w, h), buf.raw, "raw", "BGRX", 0, 1)
    im.save(path)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mem_dc)
    user32.ReleaseDC(hwnd, hdc)
    return bool(ok)


def capture_screen(path, bbox=None):
    """整屏截图（Pillow ImageGrab）。"""
    from PIL import ImageGrab
    im = ImageGrab.grab(bbox=bbox)
    im.save(path)
    return True


def capture_screen_region_for(tk_window, path):
    """按 Tk 窗口在屏幕上的位置截取该区域（能抓到 Canvas 位图）。"""
    try:
        from PIL import ImageGrab
        tk_window.update_idletasks()
        x = tk_window.winfo_rootx()
        y = tk_window.winfo_rooty()
        w = tk_window.winfo_width()
        h = tk_window.winfo_height()
        if w < 10 or h < 10:
            return False
        im = ImageGrab.grab(bbox=(x, y, x + w, y + h))
        im.save(path)
        return True
    except Exception:
        return False


def get_hwnd_by_title(substr):
    """按标题模糊查找窗口句柄。"""
    user32 = ctypes.WinDLL("user32")
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n == 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        if substr in buf.value:
            found.append((hwnd, buf.value))
        return True

    user32.EnumWindows(cb, 0)
    return found
