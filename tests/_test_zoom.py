"""真实场景验证放大：1 台被控端 + 监控端，对比宫格与放大后的画面清晰度。"""
import os
import subprocess
import sys
import time

ROOT = r"C:\Users\HP\Downloads\LanScreenWall"
sys.path.insert(0, os.path.join(ROOT, "tools"))
import wincap  # noqa: E402

PORT = 8080


def kill():
    for n in ("局域网屏幕墙-监控端.exe", "局域网屏幕墙-被控端.exe"):
        subprocess.run(["taskkill", "/F", "/IM", n], capture_output=True)


def main():
    kill()
    time.sleep(1)
    mon = subprocess.Popen(
        [sys.executable, os.path.join(ROOT, "monitor_gui.py"),
         "--autostart", "--allow-multi", "--port", str(PORT)],
        cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(7)
    ag = subprocess.Popen(
        [sys.executable, os.path.join(ROOT, "agent_gui.py"),
         "--autostart", "--allow-multi", "--host", "127.0.0.1", "--port", str(PORT + 1),
         "--fps", "15", "--width", "1920"],
        cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(9)

    wins = wincap.get_hwnd_by_title("监控端")
    if not wins:
        print("FAIL 窗口未找到")
        ag.kill()
        mon.kill()
        return 1
    hwnd = wins[0][0]

    import ctypes
    from ctypes import wintypes
    u = ctypes.WinDLL("user32")
    u.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    u.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    u.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
    u.SetForegroundWindow.argtypes = [wintypes.HWND]
    u.mouse_event.argtypes = [wintypes.DWORD] * 4 + [ctypes.c_void_p]

    r = wintypes.RECT()
    u.GetClientRect(hwnd, ctypes.byref(r))
    pt = wintypes.POINT(0, 0)
    u.ClientToScreen(hwnd, ctypes.byref(pt))
    cw, ch = r.right, r.bottom

    o1 = os.path.join(ROOT, "_r_grid.png")
    wincap.capture_window(hwnd, o1)

    # 单击画面中心
    u.SetForegroundWindow(hwnd)
    time.sleep(0.4)
    u.SetCursorPos(int(pt.x + cw * 0.5), int(pt.y + ch * 0.45))
    time.sleep(0.2)
    u.mouse_event(0x02, 0, 0, 0, None)
    time.sleep(0.08)
    u.mouse_event(0x04, 0, 0, 0, None)
    time.sleep(3)

    o2 = os.path.join(ROOT, "_r_focus.png")
    wincap.capture_window(hwnd, o2)
    print("已截:", o1, o2)

    ag.kill()
    mon.kill()
    kill()
    return 0


if __name__ == "__main__":
    sys.exit(main())
