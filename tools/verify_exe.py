"""验证 onedir 版两个 exe 端到端可用（重点：在 Downloads 目录下运行）。

用法：python tools/verify_exe.py
"""
import json
import os
import socket
import struct
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")
MON = os.path.join(DIST, "监控端", "局域网屏幕墙-监控端", "局域网屏幕墙-监控端.exe")
AGT = os.path.join(DIST, "被控端", "局域网屏幕墙-被控端", "局域网屏幕墙-被控端.exe")
PORT = 8090


def wait_port(port, timeout=40):
    end = time.time() + timeout
    while time.time() < end:
        s = socket.socket()
        s.settimeout(0.5)
        try:
            s.connect(("127.0.0.1", port))
            return True
        except Exception:
            time.sleep(0.4)
        finally:
            s.close()
    return False


def ws_connect(port, path="/ws"):
    import base64
    s = socket.create_connection(("127.0.0.1", port), timeout=8)
    key = base64.b64encode(os.urandom(16)).decode()
    s.sendall((f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
               f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
               f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
    buf = b""
    while b"\r\n\r\n" not in buf:
        c = s.recv(4096)
        if not c:
            raise ConnectionError("握手失败")
        buf += c
    head, buf = buf.split(b"\r\n\r\n", 1)
    assert b"101" in head.split(b"\r\n")[0], head[:200]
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


def kill_all():
    for n in ("局域网屏幕墙-监控端.exe", "局域网屏幕墙-被控端.exe"):
        subprocess.run(["taskkill", "/F", "/IM", n], capture_output=True)


def main():
    for p in (MON, AGT):
        if not os.path.exists(p):
            print(f"[X] 缺少 {p}")
            return 1
    print(f"[OK] 监控端 exe  {os.path.getsize(MON)/1048576:.2f} MB")
    print(f"[OK] 被控端 exe  {os.path.getsize(AGT)/1048576:.2f} MB")

    kill_all()
    time.sleep(1)
    procs = []
    try:
        print("\n启动监控端（cwd 在 Downloads 子树下）…")
        mon = subprocess.Popen([MON, "--autostart", "--port", str(PORT), "--wait", "0"],
                               cwd=ROOT, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
        procs.append(mon)
        if not wait_port(PORT):
            print("[X] 监控端未监听端口")
            return 1
        print(f"[OK] 监听 {PORT}")

        print("启动被控端 ×2 …")
        for name in ("财务-台式机", "开发-笔记本"):
            a = subprocess.Popen(
                [AGT, "--autostart", "--host", "127.0.0.1",
                 "--port", str(PORT + 1), "--wait", "0"],
                cwd=ROOT, env=dict(os.environ, LSW_NAME=name),
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            procs.append(a)
            time.sleep(1.5)
        time.sleep(7)

        import urllib.request
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/info", timeout=5) as r:
            info = json.loads(r.read())
        print("  /api/info:", info)
        if info.get("sharers", 0) < 1:
            print("[X] 没有被控端接入")
            return 1
        print(f"[OK] {info['sharers']} 台被控端已接入")

        s, buf = ws_connect(PORT)
        frames, pending = {}, None
        end = time.time() + 6
        while time.time() < end:
            op, data = ws_recv(s, buf)
            if op == 1:
                m = json.loads(data)
                if m.get("type") == "frame":
                    pending = m.get("id")
            elif op == 2 and pending:
                frames[pending] = frames.get(pending, 0) + 1
                pending = None
        s.close()
        total = sum(frames.values())
        print(f"  收到 {len(frames)} 路画面，共 {total} 帧")
        if total < 20:
            print("[X] 画面不足")
            return 1
        print("\n[PASS] onedir 版两个 exe 在 Downloads 目录下端到端正常")
        return 0
    finally:
        for p in procs:
            try:
                p.kill()
            except Exception:
                pass
        kill_all()
        time.sleep(1)


if __name__ == "__main__":
    sys.exit(main())
