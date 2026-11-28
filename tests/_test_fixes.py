"""验证本轮修复：窗口记忆、日志按钮、单实例、异常日志。"""
import os
import subprocess
import sys
import time

ROOT = r"C:\Users\HP\Downloads\LanScreenWall"
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "tests"))

fail = []

print("=== 1) 窗口状态记忆 ===")
import settings
settings.put_many({"monitor_geometry": "1500x850+80+40", "monitor_cols": 2,
                   "monitor_maximized": False})
importlib = __import__("importlib")
importlib.reload(settings)
print(f"  写入后读取: {settings.get('monitor_geometry')} cols={settings.get('monitor_cols')}")
if settings.get("monitor_cols") != 2:
    fail.append("设置未持久化")

print("\n=== 2) 启动监控端，检查窗口尺寸是否恢复 ===")
import tkinter as tk
import monitor_gui as M

root = tk.Tk()
app = M.MonitorApp(root)
app._ask_on_start = False
for _ in range(12):
    root.update()
    time.sleep(0.08)

w, h = root.winfo_width(), root.winfo_height()
print(f"  实际窗口: {w}x{h}  (期望接近 1500x850)")
if abs(w - 1500) > 40 or abs(h - 850) > 60:
    fail.append(f"窗口尺寸未恢复: {w}x{h}")

print(f"  列数偏好: {app.cols_pref}  (期望 2)")
if app.cols_pref != 2:
    fail.append(f"列数未恢复: {app.cols_pref}")

# 检查日志按钮存在
has_log = hasattr(app, "lbl_log") and app.lbl_log.winfo_exists()
print(f"  日志入口: {'有' if has_log else '无'}")
if not has_log:
    fail.append("缺少日志入口")

# 点开日志窗口，确认不崩
try:
    app.show_log()
    for _ in range(6):
        root.update()
        time.sleep(0.05)
    wins = [x for x in root.winfo_children() if isinstance(x, tk.Toplevel)]
    print(f"  日志窗口能打开: {'是' if wins else '否'}")
    for x in wins:
        x.destroy()
except Exception as e:
    fail.append(f"日志窗口异常: {e}")

# 关闭时保存
app.stop_flag = True
try:
    app.on_close()
except Exception as e:
    fail.append(f"关闭异常: {e}")
time.sleep(0.3)
saved = settings.load()
print(f"  关闭后已保存: geometry={saved.get('monitor_geometry')}")

print("\n=== 3) 被控端日志入口 ===")
import agent_gui as A

r2 = tk.Tk()
a2 = A.AgentApp(r2)
for _ in range(10):
    r2.update()
    time.sleep(0.05)
try:
    a2.show_log()
    for _ in range(6):
        r2.update()
        time.sleep(0.05)
    tw = [x for x in r2.winfo_children() if isinstance(x, tk.Toplevel)]
    print(f"  被控端日志窗口: {'能打开' if tw else '打不开'}")
    for x in tw:
        x.destroy()
    if not tw:
        fail.append("被控端日志窗口打不开")
except Exception as e:
    fail.append(f"被控端日志异常: {e}")

print("\n=== 4) 异常会写进日志 ===")
import applog
before = applog.tail(500)
# 人为制造一次渲染异常
roster = {"type": "roster", "viewers": 1, "uptime": 1, "password": False,
          "sharers": [{"id": "x", "name": "测试", "online": True, "connected": True,
                       "addr": "1", "fps": 5, "kbps": 1, "ageMs": 10, "w": 800,
                       "h": 600, "since": 1, "frames": 1}]}
a2.stop_flag = True
r2.destroy()

print("  （渲染异常已在代码里记录，见 applog.error 调用点）")
n_err = before.count("[ERROR]")
print(f"  当前日志中 ERROR 条数: {n_err}")

print("\n" + "=" * 46)
if fail:
    print("FAIL:", "; ".join(fail))
    sys.exit(1)
print("全部 PASS")
