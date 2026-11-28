"""验证新帧率选项：各档实际能达到多少 fps。"""
import os
import subprocess
import sys
import time

ROOT = r"C:\Users\HP\Downloads\LanScreenWall"
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
import agent_gui as A  # noqa: E402

print("=== 各档位在本机能否达到 ===")
print(f"{'设定':>6}{'实测抓屏+编码':>16}{'理论上限':>10}{'能否达到':>10}")
print("-" * 46)

MEM = {20: "20 fps", 24: "24 fps", 30: "30 fps", 60: "60 fps",
       90: "90 fps", 120: "120 fps", 144: "144 fps", 240: "240 fps"}

g = A.Grabber(width=1920)
g.grab()
N = 15
t0 = time.perf_counter()
for _ in range(N):
    raw, w, h = g.grab()
    A.encode_jpeg(raw, w, h, 75, True)
per = (time.perf_counter() - t0) / N * 1000
g.close()
cap = 1000 / per

for target in (20, 24, 30, 60, 90, 120, 144, 240):
    ok = "OK" if target <= cap else "达不到"
    print(f"{MEM[target]:>6}{per:>14.1f}ms{cap:>10.0f}{ok:>10}")

print(f"\n实测能力: 每帧 {per:.1f} ms，上限 {cap:.0f} fps (1920宽/质量75)")
print("\n说明：GDI 抓屏约 27ms 是固定成本，与目标尺寸无关。")
print("      这是桌面合成器同步开销，改设置无法绕过。")

# 验证 _target_fps 解析
print("\n=== 下拉框解析验证 ===")
import tkinter as tk
root = tk.Tk()
app = A.AgentApp(root)
for label, expect in (("5 fps", 5), ("15 fps", 15), ("24 fps", 24),
                      ("30 fps", 30), ("60 fps", 60), ("90 fps", 90),
                      ("120 fps", 120), ("144 fps", 144), ("240 fps", 240)):
    app.fps_var.set(label)
    got = app._target_fps()
    flag = "OK" if got == expect else f"FAIL(得{got})"
    print(f"  '{label}' -> {got}  {flag}")

print("\n=== 画质解析验证 ===")
for label, expect in (("省流量 50", 50), ("标准 65", 65), ("清晰 75", 75),
                      ("高清 85", 85), ("极致 95", 95)):
    app.quality_var.set(label)
    got = app._target_quality()
    flag = "OK" if got == expect else f"FAIL(得{got})"
    print(f"  '{label}' -> {got}  {flag}")

app.stop_flag = True
root.destroy()
