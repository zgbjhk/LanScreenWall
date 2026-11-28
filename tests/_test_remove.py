"""验证删除离线设备：服务端接口 + 界面逻辑 + 防止被名册复活。"""
import os
import sys
import time

ROOT = r"C:\Users\HP\Downloads\LanScreenWall"
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import tkinter as tk  # noqa: E402
import monitor_gui as M  # noqa: E402

fail = []


def sh(sid, name, online, connected=None):
    return {"id": sid, "name": name, "online": online,
            "connected": online if connected is None else connected,
            "addr": "10.0.0.1", "fps": 8 if online else 0,
            "kbps": 100 if online else 0, "ageMs": 30 if online else 9000,
            "w": 1280, "h": 800, "since": 10, "frames": 100}


root = tk.Tk()
root.geometry("1280x800")
app = M.MonitorApp(root)
app._ask_on_start = False


class FakeWS:
    def __init__(self):
        self.sent = []

    def send_json(self, obj):
        self.sent.append(obj)


app.ws = FakeWS()


def settle(n=6):
    for _ in range(n):
        root.update()
        time.sleep(0.1)


def roster(*items):
    return {"type": "roster", "viewers": 1, "uptime": 10, "password": False,
            "sharers": list(items)}


# 1) 两台在线 + 两台离线
app.apply_roster(roster(
    sh("a", "甲机", True), sh("b", "乙机", True),
    sh("c", "丙机", False), sh("d", "丁机", False)))
settle()
print("初始 tiles:", sorted(app.tiles), " 在线计数:", app.lbl_stat.cget("text"))
if len(app.tiles) != 4:
    fail.append("初始应有4台")
if "清除离线" not in app.btn_clean.cget("text"):
    fail.append("按钮未显示离线数量")
print("按钮文案:", app.btn_clean.cget("text"))

# 2) 删除单台离线（丙机）
app.remove_device("c")
settle()
print("\n删除丙机后 tiles:", sorted(app.tiles))
if "c" in app.tiles:
    fail.append("单台删除失败")
if {"type": "remove", "id": "c"} not in app.ws.sent:
    fail.append("未向服务端发送删除请求")

# 3) 名册再次推送（服务端还没删掉），不应复活
app.apply_roster(roster(
    sh("a", "甲机", True), sh("b", "乙机", True),
    sh("c", "丙机", False), sh("d", "丁机", False)))
settle()
print("名册重推后 tiles:", sorted(app.tiles))
if "c" in app.tiles:
    fail.append("已删除设备被名册复活")
if "d" not in app.tiles:
    fail.append("未删除的丁机丢失")

# 4) 一键清除所有离线（丁机）
app.remove_all_offline()
settle()
print("\n清除全部离线后 tiles:", sorted(app.tiles))
if "d" in app.tiles:
    fail.append("全部清除失败")
if {"type": "remove_offline"} not in app.ws.sent:
    fail.append("未发送批量清除请求")
if sorted(app.tiles) != ["a", "b"]:
    fail.append(f"在线设备被误删 {sorted(app.tiles)}")

# 5) 清除后名册重推，离线不复活
app.apply_roster(roster(
    sh("a", "甲机", True), sh("b", "乙机", True),
    sh("c", "丙机", False), sh("d", "丁机", False)))
settle()
if "c" in app.tiles or "d" in app.tiles:
    fail.append("批量清除后仍被复活")

# 6) 设备重新上线应自动恢复显示
app.apply_roster(roster(
    sh("a", "甲机", True), sh("b", "乙机", True),
    sh("c", "丙机", True), sh("d", "丁机", False)))
settle()
print("\n丙机重新上线后 tiles:", sorted(app.tiles))
if "c" not in app.tiles:
    fail.append("重新上线的设备没有恢复显示")

# 7) 在线设备不允许删除
app.remove_device("a")
settle()
print("\n尝试删除在线设备 a:", "a" in app.tiles, "|", app.lbl_hint.cget("text"))
if "a" not in app.tiles:
    fail.append("在线设备被误删！")

# 8) 清空所有设备后 empty 提示应出现
app.apply_roster(roster())
settle()
print("\n全部离线后 tiles:", sorted(app.tiles))
if app.tiles:
    fail.append("清空后仍有残留")

app.stop_flag = True
root.destroy()

print("\n结果:", "PASS" if not fail else "FAIL: " + "; ".join(fail))
sys.exit(0 if not fail else 1)
