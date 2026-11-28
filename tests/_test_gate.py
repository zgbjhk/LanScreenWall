"""验证：口令开启时，未鉴权的观看端收不到任何画面，且能收到 hello 提示。"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _test_client import WS

fail = 0


def check(name, cond, extra=""):
    global fail
    print(f"  {'OK  ' if cond else 'FAIL'} {name}{'  ' + str(extra) if extra else ''}")
    if not cond:
        fail += 1


print("=== 未鉴权就尝试观看 ===")
ws = WS("127.0.0.1", 8080)
ws.send_json({"type": "sub", "ids": []})   # 未鉴权操作
ws.send_json({"type": "ping"})             # 未鉴权心跳
hello = auth = None
frames = 0
roster = 0
t_end = time.time() + 5
pending = None
while time.time() < t_end:
    try:
        op, data = ws.recv()
    except Exception:
        break
    if op == 1:
        m = json.loads(data)
        if m["type"] == "hello":
            hello = m
        elif m["type"] == "auth":
            auth = m
        elif m["type"] == "roster":
            roster += 1
        elif m["type"] == "frame":
            pending = m
    elif op == 2:
        frames += 1
        pending = None

check("收到 hello 且标明需要口令", hello is not None and hello.get("password") is True, hello)
check("未鉴权时下发 auth(ok=false, need=true)", auth is not None and auth.get("ok") is False
      and auth.get("need") is True, auth)
check("未鉴权时收不到名册", roster == 0, f"roster={roster}")
check("未鉴权时收不到任何画面", frames == 0, f"frames={frames}")

print("\n=== 携带正确口令后 ===")
ws2 = WS("127.0.0.1", 8080)
ws2.send_json({"type": "auth", "password": "test123"})
frames2 = 0
ok2 = None
pending = None
t_end = time.time() + 4
while time.time() < t_end:
    op, data = ws2.recv()
    if op == 1:
        m = json.loads(data)
        if m["type"] == "auth":
            ok2 = m.get("ok")
        elif m["type"] == "frame":
            pending = m
    elif op == 2 and pending:
        frames2 += 1
        pending = None
check("鉴权通过", ok2 is True, ok2)
check("鉴权后能收到画面", frames2 > 10, f"frames={frames2}")

print("\n结果:", "PASS" if fail == 0 else f"FAIL ({fail} 项)")
sys.exit(0 if fail == 0 else 1)
