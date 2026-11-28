#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
局域网屏幕墙 —— 监看端（服务端）

一台电脑运行本程序，即可在浏览器里同时查看局域网内多台电脑共享的屏幕。

它同时做三件事：
  1. HTTP 服务（默认 8080）：提供网页界面 /ws（WebSocket 实时推送画面）
  2. 采集接入（默认 8081）：接收各台电脑 sharer.py 推送的 JPEG 帧
  3. 局域网自动发现（UDP 8082）：让共享端不用手填 IP 就能找到你

零第三方依赖，只用 Python 标准库。
"""

import argparse
import base64
import hashlib
import json
import os
import socket
import struct
import sys
import threading
import time
import urllib.parse
import uuid
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP = "LanScreenWall"
VERSION = "1.0"
GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")

# 打包成 exe 时网页被内嵌进 web_page.py；源码运行时优先用 web/ 目录
EMBEDDED_HTML = None
try:
    from web_page import INDEX_HTML as EMBEDDED_HTML  # noqa: N813
except Exception:
    EMBEDDED_HTML = None

VERBOSE = False


def now() -> float:
    return time.time()


# --------------------------------------------------------------------------- #
# 屏幕墙数据模型
# --------------------------------------------------------------------------- #
class Sharer:
    """一台共享屏幕的电脑。"""

    __slots__ = ("id", "name", "addr", "meta", "latest", "latest_ts",
                 "connected", "since", "disconnected", "frames",
                 "total_frames", "lock")

    def __init__(self, sid: str, name: str, addr: str):
        self.id = sid
        self.name = name
        self.addr = addr
        self.meta = {}
        self.latest = None          # 最新一帧 JPEG（bytes）
        self.latest_ts = 0.0        # 服务器收到该帧的时间
        self.connected = True
        self.since = now()
        self.disconnected = 0.0
        self.frames = deque(maxlen=600)   # (ts, size)
        self.total_frames = 0
        self.lock = threading.Lock()

    def offer(self, jpeg: bytes, ts: float, size: int):
        with self.lock:
            self.latest = jpeg
            self.latest_ts = ts
            self.frames.append((ts, size))
            self.total_frames += 1

    def stats(self, t: float, window: float = 3.0):
        with self.lock:
            recent = [f for f in self.frames if f[0] > t - window]
            latest_ts = self.latest_ts
            w = self.meta.get("w")
            h = self.meta.get("h")
        if recent:
            fps = len(recent) / window
            kb_s = sum(s for _, s in recent) / window / 1024.0
        else:
            fps = 0.0
            kb_s = 0.0
        return {
            "fps": round(fps, 1),
            "kbps": round(kb_s, 1),
            "ageMs": int(max(0.0, (t - latest_ts) * 1000)) if latest_ts else None,
            "w": w,
            "h": h,
        }


class Hub:
    """所有共享端 + 所有观看端的中央状态。"""

    def __init__(self, password: str | None = None):
        self.lock = threading.Lock()
        self.sharers: dict[str, Sharer] = {}
        self.clients: set["ViewerClient"] = set()
        self.password = password or None
        self.t0 = now()

    # ---------- 共享端 ----------
    def register(self, name: str, addr: str, meta: dict) -> Sharer:
        rec = Sharer(uuid.uuid4().hex[:8], name, addr)
        rec.meta = dict(meta or {})
        with self.lock:
            self.sharers[rec.id] = rec
            n = len(self.sharers)
        print(f"[+] 共享端接入：{name} ({addr}) id={rec.id}  当前 {n} 台")
        return rec

    def drop(self, rec: Sharer, reason: str = ""):
        rec.connected = False
        rec.disconnected = now()
        with self.lock:
            n = sum(1 for s in self.sharers.values() if s.connected)
        print(f"[-] 共享端断开：{rec.name} ({rec.addr}) {reason}  当前在线 {n} 台")

    def publish(self, rec: Sharer, jpeg: bytes, ts: float):
        rec.offer(jpeg, ts, len(jpeg))
        with self.lock:
            clients = list(self.clients)
        for c in clients:
            c.offer(rec.id, jpeg, ts, rec.name)

    # ---------- 观看端 ----------
    def add_client(self, c: "ViewerClient"):
        with self.lock:
            self.clients.add(c)
            n = len(self.clients)
        print(f"[+] 观看端接入：{c.addr}  当前 {n} 个")

    def remove_client(self, c: "ViewerClient"):
        with self.lock:
            self.clients.discard(c)
            n = len(self.clients)
        print(f"[-] 观看端离开：{c.addr}  当前 {n} 个")

    # ---------- 名册 ----------
    def roster(self, ttl_idle: float = 120.0):
        t = now()
        with self.lock:
            sharers = list(self.sharers.values())
            nclients = len(self.clients)
        items, expired = [], []
        for r in sharers:
            st = r.stats(t)
            online = r.connected and st["ageMs"] is not None and st["ageMs"] < 6000
            if not r.connected and (t - r.disconnected) > ttl_idle:
                expired.append(r.id)
                continue
            items.append({
                "id": r.id,
                "name": r.name,
                "online": online,
                "connected": r.connected,
                "addr": r.addr,
                "fps": st["fps"],
                "kbps": st["kbps"],
                "ageMs": st["ageMs"],
                "w": st["w"],
                "h": st["h"],
                "since": int(t - r.since),
                "frames": r.total_frames,
            })
        if expired:
            with self.lock:
                for sid in expired:
                    self.sharers.pop(sid, None)
        items.sort(key=lambda x: (not x["online"], x["name"].lower()))
        return {"type": "roster", "sharers": items, "viewers": nclients,
                "uptime": int(t - self.t0), "password": bool(self.password)}

    def info(self):
        with self.lock:
            return {"app": APP, "version": VERSION,
                    "sharers": len(self.sharers), "clients": len(self.clients)}

    def remove(self, sid: str) -> bool:
        """手动移除一台设备（通常用于清掉离线留下的格子）。

        只允许移除已断开的：在线设备由采集端自己维护，硬删会被立刻重连顶回来。
        """
        with self.lock:
            rec = self.sharers.get(sid)
            if rec is None:
                return False
            if rec.connected:
                return False
            self.sharers.pop(sid, None)
        print(f"[-] 手动移除：{rec.name} ({rec.addr})")
        return True

    def remove_offline(self) -> int:
        """一次清掉所有离线设备，返回清理数量。"""
        with self.lock:
            gone = [s for s in self.sharers.values() if not s.connected]
            for rec in gone:
                self.sharers.pop(rec.id, None)
        for rec in gone:
            print(f"[-] 手动移除：{rec.name} ({rec.addr})")
        return len(gone)


# --------------------------------------------------------------------------- #
# 极简 WebSocket（服务端）
# --------------------------------------------------------------------------- #
def _ws_frame(opcode: int, payload: bytes) -> bytes:
    n = len(payload)
    header = bytes([0x80 | opcode])
    if n < 126:
        header += bytes([n])
    elif n < 65536:
        header += bytes([126]) + struct.pack("!H", n)
    else:
        header += bytes([127]) + struct.pack("!Q", n)
    return header + payload


def ws_send(conn: socket.socket, opcode: int, payload: bytes, lock: threading.Lock):
    with lock:
        conn.sendall(_ws_frame(opcode, payload))


def _read_exact(conn: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = conn.recv(min(262144, n - len(buf)))
        if not chunk:
            raise ConnectionError("对端已关闭")
        buf += chunk
    return bytes(buf)


def ws_read(conn: socket.socket):
    h = _read_exact(conn, 2)
    opcode = h[0] & 0x0F
    masked = h[1] & 0x80
    length = h[1] & 0x7F
    if length == 126:
        length = struct.unpack("!H", _read_exact(conn, 2))[0]
    elif length == 127:
        length = struct.unpack("!Q", _read_exact(conn, 8))[0]
    if length > 32 * 1024 * 1024:
        raise ConnectionError("帧过大")
    mask = _read_exact(conn, 4) if masked else None
    data = _read_exact(conn, length) if length else b""
    if mask:
        data = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
    return opcode, data


class ViewerClient:
    """一个浏览器观看端。每个观看端只保留“每个共享端的最新一帧”，跟不上就丢旧帧。"""

    def __init__(self, hub: Hub, conn: socket.socket, addr):
        self.hub = hub
        self.conn = conn
        self.addr = addr
        self.alive = True
        self.authed = hub.password is None
        self.sub: set[str] | None = None      # None = 订阅全部
        self.pending: dict[str, tuple[float, bytes]] = {}
        self.cv = threading.Condition()
        self.wlock = threading.Lock()
        self.sent = 0
        self.dropped = 0
        hub.add_client(self)

    # ---- 发送 ----
    def _send(self, opcode: int, payload: bytes):
        if not self.alive:
            return
        try:
            ws_send(self.conn, opcode, payload, self.wlock)
        except Exception:
            self.close()

    def send_json(self, obj: dict):
        self._send(1, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def send_pair(self, obj: dict, payload: bytes):
        """把“帧头文本 + 二进制 JPEG”拼成一次 sendall 原子发出，
        避免名册等其它消息插进两者之间导致浏览器配错帧。"""
        if not self.alive:
            return
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        frame = (_ws_frame(0x1, data), _ws_frame(0x2, payload))
        try:
            with self.wlock:
                self.conn.sendall(frame[0] + frame[1])
        except Exception:
            self.close()

    def offer(self, sid: str, jpeg: bytes, ts: float, name: str = ""):
        if not self.alive or not self.authed:
            return
        if self.sub is not None and sid not in self.sub:
            return
        with self.cv:
            if len(self.pending) > 64:
                self.dropped += 1
            self.pending[sid] = (ts, jpeg, name)
            self.cv.notify()

    def start_sender(self):
        threading.Thread(target=self._sender, daemon=True).start()

    def _sender(self):
        while self.alive:
            with self.cv:
                if not self.pending and self.alive:
                    self.cv.wait(0.5)
                batch = list(self.pending.items())
                self.pending.clear()
            if not self.alive:
                return
            for sid, (ts, jpeg, name) in batch:
                # 帧头与二进制 JPEG 原子发出，浏览器据此配对
                self.send_pair({"type": "frame", "id": sid, "ts": int(ts * 1000),
                                "name": name}, jpeg)
                if not self.alive:
                    return
                self.sent += 1

    # ---- 接收 ----
    def serve(self):
        self.start_sender()
        while self.alive:
            op, data = ws_read(self.conn)
            if op == 0x8:                     # close
                break
            if op == 0x9:                     # ping
                self._send(0xA, data)
                continue
            if op == 0xA:
                continue
            if op in (0x1, 0x2):
                try:
                    msg = json.loads(data.decode("utf-8"))
                except Exception:
                    continue
                if not isinstance(msg, dict):
                    continue
                self.handle(msg)
        self.close()

    def handle(self, msg: dict):
        t = msg.get("type")
        if t == "auth":
            if self.hub.password is None:
                self.authed = True
                self.send_json({"type": "auth", "ok": True})
                return
            ok = str(msg.get("password", "")) == self.hub.password
            self.authed = ok
            self.send_json({"type": "auth", "ok": ok})
            if ok:
                print(f"[+] 观看端通过口令验证：{self.addr}")
            else:
                print(f"[!] 观看端口令错误：{self.addr}")
                self.close()
                return
        if not self.authed:
            self.send_json({"type": "auth", "ok": False, "need": True})
            return
        if t == "sub":
            ids = msg.get("ids")
            if isinstance(ids, list):
                self.sub = {str(x) for x in ids}
            elif ids is None:
                self.sub = None
        elif t == "remove":
            # 删除一台离线设备
            sid = str(msg.get("id") or "")
            ok = self.hub.remove(sid) if sid else False
            self.send_json({"type": "remove_result", "id": sid, "ok": ok,
                            "reason": "" if ok else "只能删除已离线的设备"})
            if ok:
                self._push_roster_now()
        elif t == "remove_offline":
            n = self.hub.remove_offline()
            self.send_json({"type": "remove_result", "id": "*", "ok": True,
                            "count": n})
            self._push_roster_now()
        elif t == "ping":
            self.send_json({"type": "pong"})

    def _push_roster_now(self):
        """删除后立刻推一次名册，界面不必等下一轮（1 秒）。"""
        try:
            data = json.dumps(self.hub.roster(), ensure_ascii=False).encode("utf-8")
            self._send(1, data)
        except Exception as e:
            if VERBOSE:
                print(f"[!] 推送名册失败：{e!r}", file=sys.stderr)

    def close(self):
        if not self.alive:
            return
        self.alive = False
        with self.cv:
            self.cv.notify_all()
        try:
            self.conn.shutdown(socket.SHUT_RDWR)
        except Exception:
            pass
        try:
            self.conn.close()
        except Exception:
            pass
        self.hub.remove_client(self)


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #
MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".json": "application/json; charset=utf-8",
}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "LanScreenWall/" + VERSION

    def log_message(self, fmt, *args):
        if VERBOSE:
            sys.stderr.write("[web] %s %s\n" % (self.address_string(), fmt % args))

    # ---- 静态资源 ----
    def _send_body(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _serve_file(self, rel: str):
        if rel in ("", "/"):
            rel = "index.html"
        rel = urllib.parse.unquote(rel).lstrip("/")
        safe = os.path.normpath(rel).replace("\\", "/")
        if safe.startswith("..") or os.path.isabs(safe):
            self._send_body(403, b"forbidden", "text/plain; charset=utf-8")
            return
        path = os.path.join(WEB_DIR, safe)
        if os.path.isfile(path):
            with open(path, "rb") as f:
                body = f.read()
        elif safe == "index.html" and EMBEDDED_HTML:
            body = EMBEDDED_HTML.encode("utf-8")
        else:
            self._send_body(404, "页面不存在".encode("utf-8"), "text/plain; charset=utf-8")
            return
        ctype = MIME.get(os.path.splitext(path)[1].lower(), "text/html; charset=utf-8")
        self._send_body(200, body, ctype)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/ws":
            return self._ws()
        if u.path == "/api/info":
            body = json.dumps(self.server.hub.info(), ensure_ascii=False).encode("utf-8")
            return self._send_body(200, body, "application/json; charset=utf-8")
        if u.path == "/favicon.ico":
            return self._send_body(204, b"", "image/x-icon")
        return self._serve_file(u.path)

    # ---- WebSocket 升级 ----
    def _ws(self):
        key = self.headers.get("Sec-WebSocket-Key")
        if not key:
            return self._send_body(400, b"need websocket", "text/plain")
        accept = base64.b64encode(
            hashlib.sha1((key + GUID).encode("ascii")).digest()
        ).decode("ascii")
        self.send_response(101, "Switching Protocols")
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept)
        self.end_headers()
        self.wfile.flush()
        self.close_connection = True

        conn = self.connection
        conn.settimeout(None)
        try:
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception:
            pass
        client = ViewerClient(self.server.hub, conn, self.client_address[0])
        try:
            client.send_json({"type": "hello", "app": APP, "version": VERSION,
                              "password": bool(self.server.hub.password)})
            client.serve()
        except Exception:
            client.close()


# --------------------------------------------------------------------------- #
# 采集端接入（自定义二进制协议）
#   hello:  {"type":"hello","name":"...","token":"...","w":..,"h":..}\n
#   之后每条消息: [1字节类型][4字节大端长度][负载]
#     类型 1 = JPEG 帧      类型 2 = JSON 元信息
# --------------------------------------------------------------------------- #
class FrameReader:
    def __init__(self, conn: socket.socket, leftover: bytes = b""):
        self.conn = conn
        self.buf = leftover

    def read(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.conn.recv(max(65536, n - len(self.buf)))
            if not chunk:
                raise EOFError
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out


def handle_agent(conn: socket.socket, addr, hub: Hub):
    ip = addr[0]
    rec = None
    try:
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        conn.settimeout(20.0)
        reader = FrameReader(conn)
        # --- 握手 ---
        line = b""
        while b"\n" not in line:
            chunk = reader.read(1)
            line += chunk
            if len(line) > 65536:
                raise ValueError("握手过长")
        hello_raw, leftover = line.split(b"\n", 1)
        reader = FrameReader(conn, leftover)
        hello = json.loads(hello_raw.decode("utf-8", "replace"))
        if hello.get("type") != "hello":
            raise ValueError("需要先发送 hello")
        if hub.password and str(hello.get("token", "")) != hub.password:
            conn.sendall((json.dumps({"type": "error", "error": "口令错误"},
                                     ensure_ascii=False) + "\n").encode("utf-8"))
            print(f"[!] 共享端口令错误：{ip}")
            return
        name = str(hello.get("name") or ip)[:40]
        meta = {"w": hello.get("w"), "h": hello.get("h"),
                "host": hello.get("host"), "os": hello.get("os")}
        rec = hub.register(name, ip, meta)
        conn.sendall((json.dumps({"type": "welcome", "id": rec.id, "app": APP},
                                 ensure_ascii=False) + "\n").encode("utf-8"))
        conn.settimeout(45.0)

        # --- 收帧 ---
        last_meta = meta
        while True:
            head = reader.read(5)
            mtype, length = head[0], struct.unpack("!I", head[1:5])[0]
            if length > 16 * 1024 * 1024:
                raise ValueError("帧过大")
            payload = reader.read(length) if length else b""
            if mtype == 1:
                if payload:
                    hub.publish(rec, payload, now())
            elif mtype == 2:
                try:
                    m = json.loads(payload.decode("utf-8"))
                except Exception:
                    m = {}
                if isinstance(m, dict):
                    if m.get("w"):
                        last_meta["w"] = m["w"]
                    if m.get("h"):
                        last_meta["h"] = m["h"]
                    rec.meta = last_meta
            elif mtype == 9:          # 心跳
                pass
    except (EOFError, ConnectionError, OSError):
        pass
    except Exception as e:
        if VERBOSE:
            print(f"[!] 共享端异常 {ip}: {e!r}")
    finally:
        if rec is not None:
            hub.drop(rec)
        try:
            conn.close()
        except Exception:
            pass


def agent_server(port: int, hub: Hub):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", port))
    srv.listen(64)
    print(f"[*] 采集接入端口已就绪：TCP {port}")
    while True:
        try:
            conn, addr = srv.accept()
        except OSError:
            time.sleep(0.2)
            continue
        threading.Thread(target=handle_agent, args=(conn, addr, hub), daemon=True).start()


# --------------------------------------------------------------------------- #
# 局域网自动发现
# --------------------------------------------------------------------------- #
def lan_ips() -> list[str]:
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ips.add(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127."):
                ips.add(ip)
    except Exception:
        pass
    return sorted(ips)


def discovery_server(port: int, http_port: int, agent_port: int, hub: Hub):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind(("0.0.0.0", port))
    except OSError as e:
        print(f"[!] 自动发现端口 {port} 不可用（{e}），共享端请手动填写 IP")
        return
    print(f"[*] 自动发现已开启：UDP {port}")
    hostname = socket.gethostname()
    while True:
        try:
            data, addr = s.recvfrom(2048)
        except OSError:
            time.sleep(0.2)
            continue
        if b"LANSCREENWALL/DISCOVER" not in data:
            continue
        reply = {
            "app": APP, "version": VERSION, "name": hostname,
            "http": http_port, "agent": agent_port,
            "password": bool(hub.password),
        }
        try:
            s.sendto(json.dumps(reply, ensure_ascii=False).encode("utf-8"), addr)
        except OSError:
            pass


def roster_loop(hub: Hub):
    while True:
        time.sleep(1.0)
        data = json.dumps(hub.roster(), ensure_ascii=False).encode("utf-8")
        with hub.lock:
            clients = list(hub.clients)
        for c in clients:
            if c.authed:
                c._send(1, data)


# --------------------------------------------------------------------------- #
def main():
    ap = argparse.ArgumentParser(
        description="局域网屏幕墙 · 监看端（一台电脑查看多台电脑共享屏幕）")
    ap.add_argument("--http-port", type=int, default=8080, help="网页端口，默认 8080")
    ap.add_argument("--agent-port", type=int, default=8081, help="共享端接入端口，默认 8081")
    ap.add_argument("--discover-port", type=int, default=8082, help="自动发现端口，默认 8082")
    ap.add_argument("--password", default=None, help="口令（共享端和观看端都需填写）")
    ap.add_argument("--no-discover", action="store_true", help="关闭 UDP 自动发现")
    ap.add_argument("-v", "--verbose", action="store_true", help="打印详细日志")
    args = ap.parse_args()

    global VERBOSE
    VERBOSE = args.verbose

    if not os.path.isfile(os.path.join(WEB_DIR, "index.html")):
        print(f"[!] 找不到网页文件：{os.path.join(WEB_DIR, 'index.html')}")
        print("    请保持 viewer.py 与 web 文件夹在同一目录。")

    hub = Hub(password=args.password)
    httpd = ThreadingHTTPServer(("0.0.0.0", args.http_port), Handler)
    httpd.daemon_threads = True
    httpd.hub = hub

    threading.Thread(target=agent_server, args=(args.agent_port, hub), daemon=True).start()
    if not args.no_discover:
        threading.Thread(target=discovery_server,
                         args=(args.discover_port, args.http_port, args.agent_port, hub),
                         daemon=True).start()
    threading.Thread(target=roster_loop, args=(hub,), daemon=True).start()

    ips = lan_ips()
    line = "=" * 62
    print(line)
    print(f"  局域网屏幕墙 · 监看端已启动  (v{VERSION})")
    print(line)
    print(f"  本机观看地址： http://127.0.0.1:{args.http_port}")
    for ip in ips:
        print(f"  同局域网观看： http://{ip}:{args.http_port}")
    print(f"  共享端接入：   端口 {args.agent_port}"
          f"{'（需要口令）' if args.password else '（无口令）'}")
    print(f"  共享端命令：   python sharer.py"
          f"{' --password ' + args.password if args.password else ''}")
    print(line)
    print("  提示：首次运行如被 Windows 防火墙拦截，请选择“允许访问”。")
    print("  Ctrl+C 停止。")
    print(line)
    sys.stdout.flush()

    try:
        httpd.serve_forever(poll_interval=0.3)
    except KeyboardInterrupt:
        print("\n[*] 正在停止…")
    finally:
        httpd.shutdown()
        httpd.server_close()


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    main()
