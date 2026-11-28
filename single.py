# -*- coding: utf-8 -*-
"""单实例检测：防止重复双击导致多个进程抢同一块屏幕。

原理：进程内创建一个命名 Mutex，Windows 保证同名只能存在一个。
进程退出时系统自动释放，不会留下僵尸锁。
"""
import ctypes
import sys

_ERROR_ALREADY_EXISTS = 183
_mutex_handle = None

IS_WIN = sys.platform.startswith("win")


def acquire(name):
    """尝试独占 name。返回 (成功?, 已有实例?)"""
    global _mutex_handle
    if not IS_WIN:
        return True, False
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.restype = ctypes.c_void_p
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                     ctypes.c_wchar_p]
        k32.GetLastError.restype = ctypes.c_ulong
        handle = k32.CreateMutexW(None, 0, f"Local\\{name}")
        err = ctypes.get_last_error()
        if not handle:
            # 创建失败，当作可以运行（宁可重复也不要完全启动不了）
            return True, False
        if err == _ERROR_ALREADY_EXISTS:
            try:
                k32.CloseHandle(ctypes.c_void_p(handle))
            except Exception:
                pass
            return False, True
        _mutex_handle = handle
        return True, False
    except Exception:
        return True, False


def release():
    global _mutex_handle
    if not IS_WIN or not _mutex_handle:
        return
    try:
        ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(_mutex_handle))
    except Exception:
        pass
    _mutex_handle = None


def bring_to_front(title_part):
    """把已存在的同名窗口叫到前台，让用户知道程序已经在跑。"""
    if not IS_WIN:
        return False
    try:
        u = ctypes.WinDLL("user32")
        found = []

        @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
        def cb(hwnd, _):
            if not u.IsWindowVisible(hwnd):
                return True
            n = u.GetWindowTextLengthW(hwnd)
            if n == 0:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(hwnd, buf, n + 1)
            if title_part in buf.value:
                found.append(hwnd)
            return True

        u.EnumWindows(cb, 0)
        if found:
            u.ShowWindow(found[0], 9)          # SW_RESTORE
            u.SetForegroundWindow(found[0])
            return True
    except Exception:
        pass
    return False
