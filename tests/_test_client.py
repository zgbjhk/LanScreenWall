"""端到端测试客户端：模拟浏览器 —— 走 WebSocket 收名册和帧，统计结果。"""
import base64
import hashlib
import json
import os
import socket
import struct
import sys
import time

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class WS:
    def __init__(self, host, port, path="/ws"):
        self.s = socket.create_connection((host, port), timeout=10)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
               f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
               f"Sec-WebSocket-Version: 13\r\n\r\n")
        self.s.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.s.recv(4096)
        head, self.buf = buf.split(b"\r\n\r\n", 1)
        status = head.split(b"\r\n")[0]
        assert b"101" in status, head
        self.s.settimeout(10)

    def _read(self, n):
        while len(self.buf) < n:
            chunk = self.s.recv(65536)
            if not chunk:
                raise EOFError
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def recv(self):
        h = self._read(2)
        op = h[0] & 0x0F
        n = h[1] & 0x7F
        if n == 126:
            n = struct.unpack("!H", self._read(2))[0]
        elif n == 127:
            n = struct.unpack("!Q", self._read(8))[0]
        return op, self._read(n)

    def send_json(self, obj):
        data = json.dumps(obj).encode()
        mask = os.urandom(4)
        n = len(data)
        head = bytes([0x81])
        if n < 126:
            head += bytes([0x80 | n])
        else:
            head += bytes([0x80 | 126]) + struct.pack("!H", n)
        self.s.sendall(head + mask + bytes(b ^ mask[i & 3] for i, b in enumerate(data)))


def main():
    host = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 8080
    dur = float(sys.argv[3]) if len(sys.argv) > 3 else 8
    ws = WS(host, port)
    print("[test] WebSocket 已连接")
    t_end = time.time() + dur
    frames = {}
    rosters = 0
    last_roster = None
    pending = None
    t0 = time.time()
    while time.time() < t_end:
        op, data = ws.recv()
        if op == 9:
            continue
        if op == 1:
            m = json.loads(data)
            if m["type"] == "roster":
                rosters += 1
                last_roster = m
            elif m["type"] == "frame":
                pending = m
        elif op == 2:
            if pending:
                sid = pending["id"]
                d = frames.setdefault(sid, {"n": 0, "bytes": 0, "w": 0, "h": 0})
                d["n"] += 1
                d["bytes"] += len(data)
                # 校验 JPEG 头与尺寸
                if data[:2] == b"\xff\xd8":
                    d["jpeg"] = True
                pending = None
    dt = time.time() - t0
    print(f"\n[test] 运行 {dt:.1f}s  收到名册 {rosters} 次  在线共享端 "
          f"{len(last_roster['sharers']) if last_roster else 0} 台  观看端数 "
          f"{last_roster['viewers'] if last_roster else '?'}")
    if last_roster:
        for s in last_roster["sharers"]:
            print(f"   - {s['name']:<28} online={s['online']} {s['fps']}fps "
                  f"{s['kbps']}KB/s {s['w']}x{s['h']} age={s['ageMs']}ms")
    print("\n[test] 各画面实测收帧率：")
    ok = True
    for sid, d in sorted(frames.items()):
        fps = d["n"] / dt
        kbs = d["bytes"] / dt / 1024
        name = next((s["name"] for s in (last_roster or {}).get("sharers", []) if s["id"] == sid), sid)
        print(f"   {name:<28} {fps:5.2f} fps  {kbs:7.1f} KB/s  jpeg={d.get('jpeg')}")
        if fps < 0.5 or not d.get("jpeg"):
            ok = False
    if len(frames) == 0:
        print("   ！没有收到任何画面")
        ok = False
    print("\n[test] 结果：", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
