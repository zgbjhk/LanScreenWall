"""端到端验证：打包后的被控端 exe 默认发送彩色画面。"""
import io
import json
import os
import socket
import struct
import subprocess
import sys
import time

ROOT = r"C:\Users\HP\Downloads\LanScreenWall"
MON = os.path.join(ROOT, "dist", "监控端", "局域网屏幕墙-监控端",
                   "局域网屏幕墙-监控端.exe")
AGT = os.path.join(ROOT, "dist", "被控端", "局域网屏幕墙-被控端",
                   "局域网屏幕墙-被控端.exe")
PORT = 8080


def color_ratio(jpeg_bytes):
    from PIL import Image
    im = Image.open(io.BytesIO(jpeg_bytes)).convert("RGB").resize((120, 68))
    w, h = im.size
    data = im.tobytes()
    colored = 0
    for i in range(0, len(data), 3):
        r, g, b = data[i], data[i + 1], data[i + 2]
        if abs(r - g) > 6 or abs(g - b) > 6:
            colored += 1
    return colored / max(1, w * h)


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


def main():
    kill()
    time.sleep(1.5)
    print("启动 监控端.exe …")
    m = subprocess.Popen([MON, "--autostart", "--port", str(PORT)], cwd=ROOT,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(6)
    print("启动 被控端.exe（默认应为彩色）…")
    a = subprocess.Popen([AGT, "--autostart", "--host", "127.0.0.1",
                          "--port", str(PORT + 1)], cwd=ROOT,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(8)

    s, buf = ws_connect(PORT)
    frames = {}
    pending = None
    end = time.time() + 6
    while time.time() < end:
        op, data = ws_recv(s, buf)
        if op == 1:
            mm = json.loads(data)
            if mm["type"] == "frame":
                pending = mm.get("id")
        elif op == 2 and pending:
            frames.setdefault(pending, data)
            pending = None
    s.close()

    ok = False
    for sid, d in frames.items():
        r = color_ratio(d)
        tag = "彩色" if r > 0.10 else "灰度"
        print(f"  画面 {sid}: {len(d)/1024:.0f} KB  彩色像素 {r*100:.1f}%  -> {tag}")
        if r > 0.10:
            ok = True

    kill()
    print("\n结果:", "PASS 默认发送彩色画面" if ok else "FAIL 仍是灰度")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
