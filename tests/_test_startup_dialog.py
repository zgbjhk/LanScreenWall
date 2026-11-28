"""模拟用户真实操作：打开启动对话框 -> 点【开始监控】。

验证 go() 里先取值再 destroy，不会抛 TclError。
"""
import os
import sys
import tkinter as tk

sys.path.insert(0, r"C:\Users\HP\Downloads\LanScreenWall")
os.chdir(r"C:\Users\HP\Downloads\LanScreenWall")

import monitor_gui as M

root = tk.Tk()
app = M.MonitorApp(root)
app._ask_on_start = False

# 弹出启动框
app.ask_start()
root.update()

# 找到 Toplevel 及其控件
tops = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
print("Toplevel 数量:", len(tops))
win = tops[0]
root.update()

# 收集所有 Entry
entries = []


def walk(w):
    for c in w.winfo_children():
        if isinstance(c, tk.Entry):
            entries.append(c)
        walk(c)


walk(win)
print("找到 Entry 数量:", len(entries))
for e in entries:
    try:
        print("  值:", repr(e.get()))
    except Exception as ex:
        print("  读取失败:", ex)

# 把所有 Button 找出来，找到「开始监控」
buttons = []


def walkb(w):
    for c in w.winfo_children():
        if isinstance(c, tk.Button):
            buttons.append(c)
        walkb(c)


walkb(win)
labels = []
for b in buttons:
    try:
        labels.append(b.cget("text"))
    except Exception:
        labels.append("?")
print("按钮:", labels)

target = None
for b in buttons:
    if b.cget("text") == "开始监控":
        target = b
        break

if target is None:
    print("FAIL 找不到开始监控按钮")
    root.destroy()
    sys.exit(1)

# 设置端口为 8090 避免占用
if len(entries) >= 2:
    entries[1].delete(0, "end")
    entries[1].insert(0, "8090")

err = None
try:
    target.invoke()
    root.update()
except Exception as e:
    err = e

if err:
    print("FAIL 点击后异常:", repr(err))
    root.destroy()
    sys.exit(1)

print("OK 点击无异常")

# 等一会儿看服务是否起来
import socket
import time

ok = False
for _ in range(40):
    s = socket.socket()
    s.settimeout(0.3)
    try:
        s.connect(("127.0.0.1", 8090))
        ok = True
        break
    except Exception:
        time.sleep(0.3)
    finally:
        s.close()

print("服务监听 8090:", "OK" if ok else "FAIL")
try:
    app.on_close()
except Exception:
    pass
sys.exit(0 if ok else 1)
