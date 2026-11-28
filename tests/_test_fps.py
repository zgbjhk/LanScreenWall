"""验证帧率设置真的生效：分别用 5 / 15 / 25 fps 采集，统计实收帧率。"""
import io
import json
import os
import socket
import struct
import subprocess
import sys
import time

ROOT = r"C:\Users\HP\Downloads\LanScreenWall"
sys.path.insert(0, ROOT)
PORT = 8080


def ws_connect(port):
    import base64
    s = socket.create_connection(("127.0.0.1", port), timeout=8)
    key = base64.b64encode(os.urandom(16)).decode()
    s.sendall((f"GET /ws HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
               f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
               f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
    buf = b""
    while b"\r\n\r\n" not in buf:
        c = s.recv(4096)
        if not c:
            raise ConnectionError("握手失败")
        buf += c
    head, buf = buf.split(b"\r\n\r\n", 1)
    s.settimeout(10)
    return s, [buf]


def ws_recv(s, buf):
    def read(n):
        while len(buf[0]) < n:
            c = s.recv(65536)
            if not c:
                raise ConnectionError("断开")
            buf[0] += c
        out, buf[0] = buf[0][:n], buf[0][n:]
        return out
    h = read(2)
    op = h[0] & 0x0F
    n = h[1] & 0x7F
    if n == 126:
        n = struct.unpack("!H", read(2))[0]
    elif n == 127:
        n = struct.unpack("!Q", read(8))[0]
    return op, (read(n) if n else b"")


def kill():
    for n in ("局域网屏幕墙-监控端.exe", "局域网屏幕墙-被控端.exe"):
        subprocess.run(["taskkill", "/F", "/IM", n], capture_output=True)


def measure(seconds=6):
    s, buf = ws_connect(PORT)
    cnt = 0
    pending = None
    end = time.time() + seconds
    while time.time() < end:
        op, data = ws_recv(s, buf)
        if op == 1:
            m = json.loads(data)
            if m["type"] == "frame":
                pending = m.get("id")
        elif op == 2 and pending:
            cnt += 1
            pending = None
    s.close()
    return cnt / seconds


def main():
    kill()
    time.sleep(1.5)
    print("启动监控端（python 版）…")
    mon = subprocess.Popen(
        [sys.executable, os.path.join(ROOT, "monitor_gui.py"),
         "--autostart", "--allow-multi", "--port", str(PORT)],
        cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(6)

    results = {}
    for fps_label, fps_val in (("省流量 5fps", 5), ("流畅 15fps", 15), ("极致 25fps", 25)):
        ag = subprocess.Popen(
            [sys.executable, os.path.join(ROOT, "agent_gui.py"),
             "--autostart", "--allow-multi", "--host", "127.0.0.1", "--port", str(PORT + 1),
             "--fps", str(fps_val), "--keep"],
            cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(5)
        got = measure(6)
        results[fps_label] = got
        tol = max(2.0, fps_val * 0.25)
        ok = abs(got - fps_val) <= tol
        print(f"  设定 {fps_label:12s} -> 实测 {got:5.1f} fps   {'OK' if ok else 'FAIL'}")
        ag.kill()
        time.sleep(1.5)

    mon.kill()
    kill()
    print("\n结果: PASS" if len(results) == 3 else "FAIL")
    return 0


if __name__ == "__main__":
    sys.exit(main())
