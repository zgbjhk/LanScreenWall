"""验证放大/还原/全屏交互。"""
import os
import sys
import time

ROOT = r"C:\Users\HP\Downloads\LanScreenWall"
sys.path.insert(0, ROOT)

import tkinter as tk  # noqa: E402
import monitor_gui as M  # noqa: E402

root = tk.Tk()
root.geometry("1280x800")
app = M.MonitorApp(root)
app._ask_on_start = False

roster = {"type": "roster", "viewers": 1, "uptime": 10, "password": False,
          "sharers": [
              {"id": sid, "name": nm, "online": True, "connected": True,
               "addr": f"10.0.0.{i}", "fps": 10, "kbps": 100, "ageMs": 50,
               "w": 1280, "h": 800, "since": 10, "frames": 100}
              for i, (sid, nm) in enumerate(
                  [("a", "甲机"), ("b", "乙机"), ("c", "丙机")], 1)]}
app.apply_roster(roster)


def settle(n=6):
    for _ in range(n):
        root.update()
        time.sleep(0.12)


def state():
    return (app.focused,
            {s: t.card.winfo_width() for s, t in app.tiles.items()},
            {s: bool(t.card.winfo_ismapped()) for s, t in app.tiles.items()})


settle()
f0, w0, m0 = state()
print("初始:", f0, "\n  宽度:", w0, "\n  可见:", m0)

fail = []


def click(sid):
    """模拟单击：直接走 UI 绑定的处理函数，再等延迟任务执行。"""
    app._do_single(sid, app.tiles[sid])


# 1. 点击放大
click("a")
settle(10)
f1, w1, m1 = state()
print("\n单击放大 a:", f1, "\n  宽度:", w1, "\n  可见:", m1)
if f1 != "a":
    fail.append("放大未生效")
if w1["a"] < 1100:
    fail.append(f"放大宽度不足 {w1['a']}")
if m1["b"] or m1["c"]:
    fail.append("其他格子未隐藏")

# 2. 再点一次还原
click("a")
settle(10)
f2, w2, m2 = state()
print("\n再点还原:", f2, "\n  宽度:", w2, "\n  可见:", m2)
if f2 is not None:
    fail.append("还原失败")
if not (m2["b"] and m2["c"]):
    fail.append("还原后其他格子未恢复")

# 3. Esc 还原
click("b")
settle(10)
app._on_esc()
settle()
f3, _, m3 = state()
print("\nEsc 还原:", f3, "可见:", m3)
if f3 is not None:
    fail.append("Esc 还原失败")

# 4. 双击 -> 全屏并聚焦
app.fullscreen_card(app.tiles["c"].card)
settle(10)
fs = bool(root.attributes("-fullscreen"))
f4, w4, m4 = state()
print("\n双击 c: focused=", f4, "fullscreen=", fs, "可见:", m4)
if not fs:
    fail.append("双击未全屏")
if f4 != "c":
    fail.append("双击未聚焦")

root.attributes("-fullscreen", False)
app._on_esc()
settle()
root.destroy()

print("\n结果:", "PASS" if not fail else "FAIL: " + "; ".join(fail))
sys.exit(0 if not fail else 1)
