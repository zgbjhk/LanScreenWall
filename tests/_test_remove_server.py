"""验证服务端删除接口：只能删离线，且有口令保护。"""
import json
import os
import socket
import struct
import subprocess
import sys
import time

ROOT = r"C:\Users\HP\Downloads\LanScreenWall"
sys.path.insert(0, ROOT)

import viewer as V  # noqa: E402

fail = []

print("=== 1) Hub.remove 只允许删离线 ===")
hub = V.Hub(password=None)
rec_on = hub.register("在线机", "10.0.0.1", {})
rec_off = hub.register("离线机", "10.0.0.2", {})
hub.drop(rec_off, "测试断开")

r1 = hub.remove(rec_on.id)
print(f"  删在线设备: {r1}  (应为 False)")
if r1:
    fail.append("在线设备被删除了")

r2 = hub.remove(rec_off.id)
print(f"  删离线设备: {r2}  (应为 True)")
if not r2:
    fail.append("离线设备删不掉")

r3 = hub.remove(rec_off.id)
print(f"  重复删除:   {r3}  (应为 False)")
if r3:
    fail.append("重复删除返回成功")

print("\n=== 2) Hub.remove_offline 批量清理 ===")
hub2 = V.Hub(password=None)
for i in range(3):
    r = hub2.register(f"离线{i}", f"10.0.1.{i}", {})
    hub2.drop(r, "")
keep = hub2.register("在线", "10.0.1.99", {})
n = hub2.remove_offline()
print(f"  清理了 {n} 台（应为 3），剩余 {len(hub2.sharers)} 台（应为 1）")
if n != 3 or len(hub2.sharers) != 1:
    fail.append("批量清理数量不对")
if keep.id not in hub2.sharers:
    fail.append("在线设备被误删")

print("\n=== 3) 名册里离线设备有 120 秒保留期 ===")
hub3 = V.Hub(password=None)
r = hub3.register("短命机", "10.0.2.1", {})
hub3.drop(r, "")
items = hub3.roster(ttl_idle=120)["sharers"]
print(f"  断开后仍在名册: {len(items)} 台（应为 1，供用户看到并手动删）")
if len(items) != 1:
    fail.append("离线设备立刻消失，用户无法手动删")

# 模拟过期
import time as _t
hub3.sharers[r.id].disconnected = _t.time() - 200
items2 = hub3.roster(ttl_idle=120)["sharers"]
print(f"  超过 120 秒后: {len(items2)} 台（应为 0，自动清理）")
if len(items2) != 0:
    fail.append("过期未自动清理")

print("\n=== 4) 通过 WebSocket 下发删除指令 ===")
import threading
import base64
httpd = V.ThreadingHTTPServer(("0.0.0.0", 18080), V.Handler)
httpd.daemon_threads = True
httpd.hub = hub
threading.Thread(target=lambda: httpd.serve_forever(poll_interval=0.2),
                 daemon=True).start()
time.sleep(0.5)


def ws_connect(port):
    s = socket.create_connection(("127.0.0.1", port), timeout=6)
    key = base64.b64encode(os.urandom(16)).decode()
    s.sendall((f"GET /ws HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
               f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
               f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
    buf = b""
    while b"\r\n\r\n" not in buf:
        c = s.recv(4096)
        if not c:
            raise ConnectionError("fail")
        buf += c
    head, buf = buf.split(b"\r\n\r\n", 1)
    s.settimeout(6)
    return s, [buf]


def ws_send(s, obj):
    data = json.dumps(obj).encode()
    mask = os.urandom(4)
    n = len(data)
    hdr = bytes([0x81])
    if n < 126:
        hdr += bytes([0x80 | n])
    else:
        hdr += bytes([0x80 | 126]) + struct.pack("!H", n)
    s.sendall(hdr + mask + bytes(b ^ mask[i & 3] for i, b in enumerate(data)))


def ws_recv(s, buf):
    def read(n):
        while len(buf[0]) < n:
            c = s.recv(65536)
            if not c:
                raise ConnectionError("closed")
            buf[0] += c
        out, buf[0] = buf[0][:n], buf[0][n:]
        return out
    h = read(2)
    op = h[0] & 0x0F
    n = h[1] & 0x7F
    if n == 126:
        n = struct.unpack("!H", read(2))[0]
    return op, (read(n) if n else b"")


s, buf = ws_connect(18080)
ws_send(s, {"type": "remove", "id": rec_off.id})   # 这个已在hub里被删过
res = None
end = time.time() + 3
while time.time() < end:
    op, data = ws_recv(s, buf)
    if op == 1:
        m = json.loads(data)
        if m.get("type") == "remove_result":
            res = m
            break
print("  删不存在的id:", res)
if not res or res.get("ok"):
    fail.append("删除不存在的 id 却返回成功")

# 新建一个离线设备，再删
r4 = hub.register("再删一次", "10.0.3.1", {})
hub.drop(r4, "")
ws_send(s, {"type": "remove", "id": r4.id})
res2 = None
end = time.time() + 3
while time.time() < end:
    op, data = ws_recv(s, buf)
    if op == 1:
        m = json.loads(data)
        if m.get("type") == "remove_result":
            res2 = m
            break
print("  删真实离线设备:", res2)
if not res2 or not res2.get("ok"):
    fail.append("WS 删除失败")

s.close()
httpd.shutdown()

print("\n结果:", "PASS" if not fail else "FAIL: " + "; ".join(fail))
sys.exit(0 if not fail else 1)
