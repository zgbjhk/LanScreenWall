"""隔离环境验证放大：不启动 WS 客户端，直接注入 roster，避免被服务端覆盖。"""
import os
import sys
import time

ROOT = r"C:\Users\HP\Downloads\LanScreenWall"
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import tkinter as tk  # noqa: E402
import monitor_gui as M  # noqa: E402
import wincap  # noqa: E402

root = tk.Tk()
root.geometry("1280x800")
app = M.MonitorApp(root)
app._ask_on_start = False
# 关键：不启动服务端、不连 WS，避免 roster 被覆盖
app.lbl_hint.config(text="测试模式")

roster = {
    "type": "roster", "viewers": 1, "uptime": 10, "password": False,
    "sharers": [
        {"id": sid, "name": nm, "online": True, "connected": True,
         "addr": f"10.0.0.{i}", "fps": 10, "kbps": 100, "ageMs": 50,
         "w": 1280, "h": 800, "since": 10, "frames": 100}
        for i, (sid, nm) in enumerate(
            [("a", "甲机"), ("b", "乙机"), ("c", "丙机"), ("d", "丁机")], 1)
    ],
}
app.apply_roster(roster)
for _ in range(6):
    root.update()
    time.sleep(0.15)

print("=== 宫格 ===")
for sid, t in app.tiles.items():
    print(f"  {sid} mapped={t.card.winfo_ismapped()} "
          f"size={t.card.winfo_width()}x{t.card.winfo_height()}")
out1 = os.path.join(ROOT, "_t_grid.png")
wincap.capture_window(root.winfo_toplevel().winfo_id(), out1)

print("\n=== 触发放大 a ===")
app.toggle_focus("a")
for _ in range(8):
    root.update()
    time.sleep(0.15)
print(f"  focused={app.focused}")
fail = []
for sid, t in app.tiles.items():
    print(f"  {sid} mapped={t.card.winfo_ismapped()} "
          f"size={t.card.winfo_width()}x{t.card.winfo_height()}")
out2 = os.path.join(ROOT, "_t_focus.png")
wincap.capture_window(root.winfo_toplevel().winfo_id(), out2)

for sid, t in app.tiles.items():
    if sid != "a" and t.card.winfo_ismapped():
        fail.append(f"{t.name} 仍可见")
aw = app.tiles["a"].card.winfo_width()
if aw < 1100:
    fail.append(f"放大宽度只有 {aw}")

print("\n=== 判定 ===")
print("  其他格子已隐藏:", "OK" if not any("可见" in f for f in fail) else "FAIL")
print(f"  放大后宽度 {aw}px（窗口 1280）:", "OK" if aw >= 1100 else "FAIL")
print("\n结果:", "PASS" if not fail else "FAIL " + str(fail))
app.stop_flag = True
root.destroy()
sys.exit(0 if not fail else 1)
