#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
局域网屏幕墙 —— 监控端（GUI 版）

双击即用：一个窗口里同时查看局域网内多台电脑的屏幕，不需要浏览器。

依赖：Python 3.8+ / Pillow（打包成 exe 后无需安装任何东西）
"""

import base64
import hashlib
import io
import json
import os
import queue
import socket
import struct
import sys
import threading
import time
import tkinter as tk
import urllib.parse
import urllib.request
from tkinter import messagebox, ttk

APP = "LanScreenWall"
VERSION = "1.0"
GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
TILE_FPS = 30          # 单个画面每秒最多重绘次数（与采集端满帧 30fps 对齐）

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except Exception:
    HAS_PIL = False

try:
    import applog
except Exception:          # 日志模块缺失时退化为空实现，不能影响主程序
    class applog:          # type: ignore
        @staticmethod
        def info(msg): pass

        @staticmethod
        def warn(msg): pass

        @staticmethod
        def error(msg, exc=None): pass

        @staticmethod
        def tail(n=200): return "（日志模块未加载）"

        @staticmethod
        def set_enabled(flag): pass

        @staticmethod
        def log_path(): return ""


# --------------------------------------------------------------------------- #
# WebSocket 客户端（标准库实现）
# --------------------------------------------------------------------------- #
class WSClient:
    def __init__(self, host, port, path="/ws"):
        self.sock = socket.create_connection((host, port), timeout=8)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\n"
               f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
               f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.sock.sendall(req.encode())
        self.buf = b""
        while b"\r\n\r\n" not in self.buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("服务端关闭了连接")
            self.buf += chunk
        head, self.buf = self.buf.split(b"\r\n\r\n", 1)
        if b"101" not in head.split(b"\r\n")[0]:
            raise ConnectionError("WebSocket 握手失败")
        self.sock.settimeout(None)
        self.send_lock = threading.Lock()

    def _read(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("连接已断开")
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
        return op, (self._read(n) if n else b"")

    def send_json(self, obj):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        mask = os.urandom(4)
        n = len(data)
        head = bytes([0x81])
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack("!H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack("!Q", n)
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
        with self.send_lock:
            self.sock.sendall(head + mask + masked)

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass


# --------------------------------------------------------------------------- #
# 内嵌服务端（复用 viewer.py）
# --------------------------------------------------------------------------- #
class EmbeddedServer:
    """在后台线程里跑 viewer.py 的 HTTP/采集/发现服务。"""

    def __init__(self, http_port=8080, agent_port=8081, discover_port=8082,
                 password=None, log=print):
        self.http_port, self.agent_port = http_port, agent_port
        self.discover_port, self.password = discover_port, password
        self.log = log
        self.hub = None
        self.httpd = None
        self._thread = None

    def start(self):
        import viewer as V

        hub = V.Hub(password=self.password)
        httpd = V.ThreadingHTTPServer(("0.0.0.0", self.http_port), V.Handler)
        httpd.daemon_threads = True
        httpd.hub = hub
        self.hub, self.httpd = hub, httpd

        threading.Thread(target=V.agent_server, args=(self.agent_port, hub),
                         daemon=True).start()
        if self.discover_port:
            threading.Thread(
                target=V.discovery_server,
                args=(self.discover_port, self.http_port, self.agent_port, hub),
                daemon=True).start()
        threading.Thread(target=V.roster_loop, args=(hub,), daemon=True).start()
        self._thread = threading.Thread(
            target=lambda: httpd.serve_forever(poll_interval=0.3), daemon=True)
        self._thread.start()
        return True

    def stop(self):
        try:
            if self.httpd:
                self.httpd.shutdown()
                self.httpd.server_close()
        except Exception:
            pass


def lan_ip():
    """返回默认出口 IP（用于显示给用户）。"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def lan_info_lines():
    """列出所有可用的访问地址（跨网段时用户需要知道该发哪个）。"""
    lines = []
    try:
        import netinfo
        ifs = [i for i in netinfo.local_interfaces() if not i["virtual"]]
        for i in ifs:
            lines.append(f"{i['ip']}  ({i['network']})")
        if not ifs:
            for i in netinfo.local_interfaces():
                lines.append(f"{i['ip']}  ({i['network']})")
    except Exception:
        ip = lan_ip()
        if ip != "127.0.0.1":
            lines.append(ip)
    return lines


# --------------------------------------------------------------------------- #
# 单个画面格子
# --------------------------------------------------------------------------- #
class Tile:
    def __init__(self, sid, name):
        self.sid = sid
        self.name = name
        self.online = True
        self.connected = True
        self.fps = 0.0
        self.kbps = 0.0
        self.w = 0
        self.h = 0
        self.latest = None          # 最新 JPEG bytes
        self.seq = 0                # 每来一帧 +1，用于判断是否需要重绘
        self.drawn_seq = -1
        self.photo = None
        self.last_draw = 0.0
        self.frames = 0
        self.since = time.time()


class MonitorApp:
    def __init__(self, root):
        self.root = root
        self.root.title(f"局域网屏幕墙 · 监控端 v{VERSION}")
        # 恢复上次的窗口大小和位置（首次运行用默认值）
        try:
            import settings as cfg
            geo = cfg.get("monitor_geometry")
            maximized = cfg.get("monitor_maximized", False)
        except Exception:
            geo, maximized = None, False
        self.root.geometry(geo or "1280x800")
        self.root.minsize(880, 560)
        self._start_maximized = bool(maximized)
        # 恢复上次的列数偏好（0=自动）
        try:
            import settings as cfg0
            self.cols_pref = int(cfg0.get("monitor_cols", 0) or 0)
        except Exception:
            self.cols_pref = 0
        self.root.configure(bg="#0b0e14")

        self.tiles = {}
        self.order = []
        self.ws = None
        self.ws_gen = 0
        self.password = ""
        self.need_pwd = False
        self.server = None
        self.sharers = []
        self.focused = None
        self.paused = False
        self.queue = queue.Queue()
        self.canvas_widgets = {}
        self.stop_flag = False
        self._pending_header = None
        # 用户手动删掉的设备 id：服务端名册里若还带着，界面上也不再显示
        self.hidden = set()

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(60, self._pump)
        # 启动询问框由 main() 决定是否弹出（--autostart 时跳过）
        self._ask_on_start = True

    def ask_start_later(self):
        # 恢复上次的最大化状态（窗口尺寸已在上面的 geometry 里恢复）
        if getattr(self, "_start_maximized", False):
            try:
                self.root.state("zoomed")
            except Exception:
                pass
        if self._ask_on_start:
            self.root.after(400, self.ask_start)

    # ---------------- UI ----------------
    def _build_ui(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("TButton", padding=(10, 5))

        bar = tk.Frame(self.root, bg="#10151e", height=54)
        bar.pack(side="top", fill="x")
        bar.pack_propagate(False)

        self.dot = tk.Canvas(bar, width=12, height=12, bg="#10151e",
                             highlightthickness=0)
        self.dot.pack(side="left", padx=(14, 6))
        self.dot_id = self.dot.create_oval(2, 2, 10, 10, fill="#f5a524", outline="")

        tk.Label(bar, text="局域网屏幕墙", bg="#10151e", fg="#e6edf7",
                 font=("Microsoft YaHei UI", 11, "bold")).pack(side="left")

        self.lbl_stat = tk.Label(bar, text="0 / 0 在线", bg="#10151e", fg="#8b9bb4",
                                 font=("Microsoft YaHei UI", 9))
        self.lbl_stat.pack(side="left", padx=(16, 0))

        self.lbl_viewers = tk.Label(bar, text="观看端 0", bg="#10151e", fg="#8b9bb4",
                                    font=("Microsoft YaHei UI", 9))
        self.lbl_viewers.pack(side="left", padx=(12, 0))

        right = tk.Frame(bar, bg="#10151e")
        right.pack(side="right", padx=12)

        for text, cmd in (("全屏", self.toggle_fullscreen),
                          ("暂停", self.toggle_pause)):
            tk.Button(right, text=text, command=cmd, bg="#141922", fg="#e6edf7",
                      activebackground="#1d2532", activeforeground="#e6edf7",
                      relief="flat", bd=0, padx=12, pady=4,
                      font=("Microsoft YaHei UI", 9),
                      cursor="hand2").pack(side="right", padx=(6, 0))

        # 清理离线设备
        self.btn_clean = tk.Button(
            right, text="清除离线", command=self.remove_all_offline,
            bg="#1b2230", fg="#8b9bb4", activebackground="#252f40",
            activeforeground="#e6edf7", relief="flat", bd=0, padx=10, pady=4,
            font=("Microsoft YaHei UI", 9), cursor="hand2")
        self.btn_clean.pack(side="right", padx=(6, 0))

        # 列数选择
        self.col_btns = {}
        for n in (4, 3, 2, 1, 0):
            label = "自动" if n == 0 else f"{n}列"
            b = tk.Button(right, text=label, command=lambda x=n: self.set_cols(x),
                          bg="#141922", fg="#8b9bb4", activebackground="#1d2532",
                          activeforeground="#e6edf7", relief="flat", bd=0,
                          padx=10, pady=4, font=("Microsoft YaHei UI", 9),
                          cursor="hand2")
            b.pack(side="right", padx=(6, 0))
            self.col_btns[n] = b

        self.status = tk.Frame(self.root, bg="#10151e", height=26)
        self.status.pack(side="bottom", fill="x")
        self.status.pack_propagate(False)
        self.lbl_hint = tk.Label(self.status, text="正在启动…", bg="#10151e",
                                 fg="#8b9bb4", font=("Microsoft YaHei UI", 8),
                                 anchor="w")
        self.lbl_hint.pack(side="left", padx=12)
        self.lbl_tip = tk.Label(
            self.status, text="单击放大 · 双击全屏 · Esc 返回",
            bg="#10151e", fg="#5d6b82", font=("Microsoft YaHei UI", 8))
        self.lbl_tip.pack(side="right", padx=12)
        # 出问题时能自己看一眼日志，不用求人
        self.lbl_log = tk.Label(self.status, text="查看日志", bg="#10151e",
                                fg="#5d6b82", font=("Microsoft YaHei UI", 8),
                                cursor="hand2")
        self.lbl_log.pack(side="right", padx=(0, 10))
        self.lbl_log.bind("<Button-1>", lambda e: self.show_log())

        self.body = tk.Frame(self.root, bg="#0b0e14")
        self.body.pack(side="top", fill="both", expand=True, padx=10, pady=10)

        self.empty = tk.Frame(self.body, bg="#0b0e14")
        # 用 Canvas 画一个显示器轮廓。
        # 原来这里用的是 emoji Label（font=("Segoe UI Emoji", 44)），
        # 实测单这一行就要 800ms 以上——Tk 首次匹配彩色 emoji 字体非常慢，
        # 是启动卡顿的主因。Canvas 画线几乎是瞬时完成。
        icon = tk.Canvas(self.empty, width=120, height=96, bg="#0b0e14",
                         highlightthickness=0, bd=0)
        icon.pack(pady=(90, 10))
        icon.create_rectangle(14, 8, 106, 70, outline="#2b3648", width=3)
        icon.create_line(60, 70, 60, 84, fill="#2b3648", width=3)
        icon.create_line(38, 86, 82, 86, fill="#2b3648", width=3)
        tk.Label(self.empty, text="还没有电脑共享屏幕", bg="#0b0e14", fg="#e6edf7",
                 font=("Microsoft YaHei UI", 12, "bold")).pack()
        tk.Label(self.empty,
                 text="在每台要共享的电脑上运行【局域网屏幕墙-被控端.exe】即可自动接入",
                 bg="#0b0e14", fg="#8b9bb4",
                 font=("Microsoft YaHei UI", 9)).pack(pady=(6, 0))
        self.empty.pack(fill="both", expand=True)

        self.root.bind("<Escape>", self._on_esc)
        self.root.bind("<F11>", lambda e: self.toggle_fullscreen())

    # ---------------- 启动询问 ----------------
    def ask_start(self):
        win = tk.Toplevel(self.root)
        win.title("启动监控端")
        win.configure(bg="#141922")
        win.resizable(False, False)
        win.transient(self.root)
        win.grab_set()

        pad = {"padx": 18}
        tk.Label(win, text="局域网屏幕墙 · 监控端", bg="#141922", fg="#e6edf7",
                 font=("Microsoft YaHei UI", 12, "bold")).pack(pady=(18, 2), **pad)
        tk.Label(win, text="在一台电脑上运行本程序，即可同时查看多台电脑的屏幕",
                 bg="#141922", fg="#8b9bb4",
                 font=("Microsoft YaHei UI", 9)).pack(pady=(0, 14), **pad)

        frm = tk.Frame(win, bg="#141922")
        frm.pack(padx=18, fill="x")
        tk.Label(frm, text="访问口令（留空则局域网内任何人可看）", bg="#141922",
                 fg="#8b9bb4", font=("Microsoft YaHei UI", 9)).pack(anchor="w")
        pwd = tk.Entry(frm, bg="#0f1621", fg="#e6edf7", insertbackground="#e6edf7",
                       relief="flat", font=("Microsoft YaHei UI", 10), show="●")
        pwd.pack(fill="x", ipady=5, pady=(4, 10))

        tk.Label(frm, text="网页端口（用浏览器看时访问）", bg="#141922",
                 fg="#8b9bb4", font=("Microsoft YaHei UI", 9)).pack(anchor="w")
        port = tk.Entry(frm, bg="#0f1621", fg="#e6edf7", insertbackground="#e6edf7",
                        relief="flat", font=("Microsoft YaHei UI", 10))
        port.insert(0, "8080")
        port.pack(fill="x", ipady=5, pady=(4, 14))

        def go():
            # 必须在 destroy 之前读取控件值：窗口销毁后控件就不存在了
            port_text = port.get().strip()
            pwd_text = pwd.get().strip()
            try:
                p = int(port_text or "8080")
            except ValueError:
                messagebox.showerror("端口错误", "端口必须是数字", parent=win)
                return
            win.destroy()
            self.start_server(p, pwd_text)

        btns = tk.Frame(win, bg="#141922")
        btns.pack(padx=18, pady=(0, 18), fill="x")
        tk.Button(btns, text="开始监控", command=go, bg="#3d8bfd", fg="white",
                  activebackground="#2f74d9", activeforeground="white",
                  relief="flat", bd=0, padx=18, pady=7,
                  font=("Microsoft YaHei UI", 10, "bold"),
                  cursor="hand2").pack(side="right")
        tk.Button(btns, text="取消", command=lambda: (win.destroy(), self.root.destroy()),
                  bg="#1b2230", fg="#8b9bb4", activebackground="#252f40",
                  relief="flat", bd=0, padx=14, pady=7,
                  font=("Microsoft YaHei UI", 10), cursor="hand2").pack(side="right",
                                                                        padx=(0, 8))
        pwd.focus_set()
        win.bind("<Return>", lambda e: go())
        self._center(win)

    def _center(self, win):
        win.update_idletasks()
        w, h = win.winfo_width(), win.winfo_height()
        x = (win.winfo_screenwidth() - w) // 2
        y = (win.winfo_screenheight() - h) // 3
        win.geometry(f"+{x}+{y}")

    def start_server(self, port, password):
        self.password = password
        self.http_port = port
        try:
            self.server = EmbeddedServer(
                http_port=port,
                agent_port=port + 1,
                discover_port=port + 2 if port + 2 <= 65535 else 0,
                password=password or None,
                log=lambda *a: None)
            self.server.start()
        except Exception as e:
            messagebox.showerror("启动失败",
                                 f"端口 {port} 可能被占用：\n{e}\n\n请换一个端口重试。")
            self.root.destroy()
            return

        ip = lan_ip()
        addrs = lan_info_lines()
        shown = " / ".join(addrs[:3]) if addrs else ip
        self.lbl_hint.config(
            text=f"被控端自动发现即可 · 浏览器可访问 http://{ip}:{port}"
                 f"{'（需口令）' if password else ''}    本机地址：{shown}")
        for a in addrs:
            print(f"  可用地址 {a.split()[0]}:{port}")
        self.connect_ws()
        self.root.after(1000, self._tick_roster)

    # ---------------- 连接自己的服务端 ----------------
    def connect_ws(self):
        self.ws_gen += 1
        gen = self.ws_gen

        def run():
            while not self.stop_flag:
                try:
                    ws = WSClient("127.0.0.1", self.http_port)
                    if gen != self.ws_gen:
                        ws.close()
                        return
                    self.ws = ws
                    self.queue.put(("status", "已连接"))
                    if self.password:
                        ws.send_json({"type": "auth", "password": self.password})
                    while not self.stop_flag:
                        op, data = ws.recv()
                        if op == 1:
                            self.queue.put(("json", data))
                        elif op == 2:
                            self.queue.put(("bin", data))
                        elif op == 8:
                            raise ConnectionError("服务端关闭连接")
                except Exception:
                    self.queue.put(("status", "已断开"))
                    if gen != self.ws_gen or self.stop_flag:
                        return
                    time.sleep(1.5)

        threading.Thread(target=run, daemon=True).start()

    def _tick_roster(self):
        if self.stop_flag:
            return
        if self.ws is not None:
            try:
                self.ws.send_json({"type": "ping"})
            except Exception:
                pass
        try:
            self.root.after(1500, self._tick_roster)
        except tk.TclError:
            pass

    # ---------------- 消息泵 ----------------
    def _pump(self):
        if self.stop_flag:
            return
        try:
            self._drain()
        except tk.TclError:
            return
        # 每轮画两路：3~4 路时仍能接近 30fps，同时不会长时间占用主线程
        try:
            self._draw_due()
            self._draw_due()
        except tk.TclError:
            return
        # 有积压时缩短间隔，空闲时放慢，减少无谓的唤醒
        backlog = sum(1 for t in self.tiles.values() if t.latest is not None)
        delay = 16 if backlog else 40
        try:
            self.root.after(delay, self._pump)
        except tk.TclError:
            pass

    def _drain(self):
        try:
            for _ in range(600):
                kind, data = self.queue.get_nowait()
                if kind == "status":
                    self._set_status(data)
                elif kind == "json":
                    try:
                        m = json.loads(data)
                    except Exception:
                        continue
                    t = m.get("type")
                    if t == "frame":
                        # 帧头必须是实例字段：下一批数据里才到的 JPEG 要靠它配对
                        self._pending_header = m
                    elif t == "roster":
                        self.apply_roster(m)
                    elif t == "hello":
                        self.need_pwd = bool(m.get("password"))
                    elif t == "auth":
                        if not m.get("ok") and self.need_pwd:
                            self._set_status("口令错误，无法收流")
                    elif t == "remove_result":
                        if not m.get("ok") and m.get("reason"):
                            self.lbl_hint.config(text=m["reason"])
                elif kind == "bin":
                    h = self._pending_header
                    if h:
                        self._pending_header = None
                        tile = self.tiles.get(h.get("id"))
                        if tile and not self.paused:
                            tile.latest = data
                            tile.seq += 1
        except queue.Empty:
            pass

    def _draw_due(self):
        """每轮最多画一路，避免一路接一路把主线程占满导致界面卡顿。

        剩下的留到下一轮（33ms 后），画面多时表现为轮流刷新，但界面始终可响应。
        """
        now = time.time()
        best = None
        for sid, tile in self.tiles.items():
            if tile.latest is None or tile.seq == tile.drawn_seq:
                continue
            if now - tile.last_draw < 1.0 / TILE_FPS:
                continue
            cw = self.canvas_widgets.get(tile.sid)
            if cw is None or cw[0].winfo_width() <= 1:
                continue          # 还没布局好，保留 latest 下次再画
            # 挑最久没刷新的一路，保证各画面轮流更新、不饿死
            if best is None or tile.last_draw < best[1].last_draw:
                best = (sid, tile)

        if best is None:
            return
        sid, tile = best
        jpeg, tile.latest = tile.latest, None
        tile.drawn_seq = tile.seq
        tile.last_draw = now
        self._render_tile(tile, jpeg)

    def _render_tile(self, tile, jpeg):
        cw = self.canvas_widgets.get(tile.sid)
        if cw is None:
            return
        canvas, holder = cw
        try:
            tw, th = canvas.winfo_width(), canvas.winfo_height()
            if tw <= 1 or th <= 1:
                return
            # 名称条只在宫格模式占位；放大时画面铺满整个画布
            bar_h = 0 if self.focused == tile.sid else 26
            avail_h = max(20, th - bar_h)

            im = Image.open(io.BytesIO(jpeg))
            src_w, src_h = im.size
            tile.w, tile.h = src_w, src_h
            if not src_w or not src_h:
                return

            sc = min(tw / src_w, avail_h / src_h)
            size = (max(1, int(src_w * sc)), max(1, int(src_h * sc)))

            im.load()

            if size != im.size:
                # 统一用 LANCZOS：实测比 BILINEAR 清晰度高约 46%（742 -> 1071），
                # 这是"画面像马赛克"的主因，不能为了省几毫秒牺牲清晰度。
                # 注：曾试过 draft() 预降采样，实测对 LANCZOS 的画质无提升且更慢，
                # 所以不用它。
                im = im.resize(size, Image.LANCZOS)

            tile.photo = ImageTk.PhotoImage(im)
            canvas.delete("img")
            canvas.create_image(tw // 2, avail_h // 2, image=tile.photo, tags="img")
            canvas.tag_lower("img")
            canvas.itemconfigure(tile.placeholder, state="hidden")
            # 放大时名称条置于底部，不遮挡画面
            if bar_h == 0:
                canvas.coords(tile.name_win, 8, th - 26)
                tile.name_bar.configure(width=max(1, tw - 16))
            tile.frames += 1
        except Exception as e:
            self.render_errors = getattr(self, "render_errors", 0) + 1
            if self.render_errors <= 3:
                applog.error("渲染画面失败", e)
                print("渲染失败:", repr(e), file=sys.stderr)

    def _set_status(self, text):
        self.lbl_hint.config(text=text)
        color = "#2ecc71" if text == "已连接" else "#f5a524" if "核对" in text else "#ef5350"
        self.dot.itemconfig(self.dot_id, fill=color)

    # ---------------- 名册 ----------------
    def apply_roster(self, m):
        items = m.get("sharers", [])
        # 过滤掉用户手动删除、但服务端名册里还留着的设备。
        # 一旦该设备重新上线（重新共享），就取消隐藏让它回来。
        filtered = []
        for it in items:
            sid = it["id"]
            if sid in self.hidden:
                if it.get("online"):
                    self.hidden.discard(sid)
                else:
                    continue
            filtered.append(it)
        items = filtered
        self.sharers = items
        ids = [it["id"] for it in items]

        for sid in list(self.tiles):
            if sid not in ids:
                self._remove_tile(sid)

        for it in items:
            sid = it["id"]
            tile = self.tiles.get(sid)
            if tile is None:
                tile = Tile(sid, it.get("name") or sid)
                self.tiles[sid] = tile
                self._create_widget(tile)
            tile.name = it.get("name") or sid
            tile.online = bool(it.get("online"))
            tile.connected = bool(it.get("connected", True))
            tile.fps = it.get("fps") or 0
            tile.kbps = it.get("kbps") or 0
            if it.get("w"):
                tile.w, tile.h = it["w"], it["h"]
            self._update_label(tile)

        self.order = ids
        n_online = sum(1 for i in items if i.get("online"))
        self.lbl_stat.config(text=f"{n_online} / {len(items)} 在线")
        self.lbl_viewers.config(text=f"观看端 {m.get('viewers', 0)}")
        # 没有离线设备时按钮置灰
        n_off = len(items) - n_online
        try:
            if n_off:
                self.btn_clean.config(state="normal", fg="#e6edf7",
                                      text=f"清除离线({n_off})")
            else:
                self.btn_clean.config(state="disabled", fg="#4a5a72",
                                      text="清除离线")
        except Exception as e:
            applog.error("更新清除离线按钮状态失败", e)

        if items:
            self.empty.pack_forget()
        else:
            self.empty.pack(fill="both", expand=True)
        self.relayout()

    def _create_widget(self, tile):
        card = tk.Frame(self.body, bg="#0e131c", highlightthickness=1,
                        highlightbackground="#232c3b", bd=0)
        canvas = tk.Canvas(card, bg="#000000", highlightthickness=0, bd=0)
        canvas.pack(fill="both", expand=True)

        name_bar = tk.Frame(canvas, bg="#000000")
        lbl_name = tk.Label(name_bar, text=tile.name, bg="#000000", fg="#ffffff",
                            font=("Microsoft YaHei UI", 10, "bold"), anchor="w")
        lbl_name.pack(side="left")
        lbl_info = tk.Label(name_bar, text="", bg="#000000", fg="#8b9bb4",
                            font=("Microsoft YaHei UI", 8), anchor="e")
        lbl_info.pack(side="right")
        wid = canvas.create_window(0, 0, window=name_bar, anchor="nw")

        ph = canvas.create_text(0, 0, text="等待画面…", fill="#5d6b82",
                                font=("Microsoft YaHei UI", 10))

        def on_resize(e, c=canvas, nw=name_bar, ns=wid, ph_item=ph):
            c.coords(ns, 8, max(0, e.height - 26))
            nw.configure(width=max(1, e.width - 16))
            c.coords(ph_item, e.width // 2, e.height // 2)

        # 单击与双击共存：单击延迟 260ms 执行，若期间来了双击就取消单击。
        tile.click_job = None

        def on_click(e, sid=tile.sid, tl=tile):
            if tl.click_job is not None:
                try:
                    self.root.after_cancel(tl.click_job)
                except Exception:
                    pass
            tl.click_job = self.root.after(260, lambda: self._do_single(sid, tl))

        def on_double(e, sid=tile.sid, tl=tile):
            # 取消待执行的单击，避免"放大又立刻全屏"
            if tl.click_job is not None:
                try:
                    self.root.after_cancel(tl.click_job)
                except Exception:
                    pass
                tl.click_job = None
            self.fullscreen_card(tl.card)

        canvas.bind("<Configure>", on_resize)
        canvas.bind("<Button-1>", on_click)
        canvas.bind("<Double-Button-1>", on_double)
        # 右键菜单：删除离线设备
        canvas.bind("<Button-3>", lambda e, s=tile.sid: self._show_menu(e, s))
        card.bind("<Button-3>", lambda e, s=tile.sid: self._show_menu(e, s))
        tile.lbl_name, tile.lbl_info, tile.placeholder = lbl_name, lbl_info, ph
        tile.name_bar, tile.name_win = name_bar, wid
        self.canvas_widgets[tile.sid] = (canvas, name_bar)
        tile.card = card
        tile.canvas = canvas

    def _update_label(self, tile):
        if not hasattr(tile, "lbl_info"):
            return
        if tile.online:
            tile.lbl_info.config(text=f"{tile.fps:.0f} fps   {tile.w}×{tile.h}"
                                       if tile.w else f"{tile.fps:.0f} fps",
                                 fg="#57e08e")
            tile.card.config(highlightbackground="#232c3b")
            tile.canvas.itemconfigure(tile.placeholder, state="hidden")
        else:
            msg = "信号中断…" if tile.connected else "已断开"
            tile.lbl_info.config(text=msg, fg="#ef5350")
            tile.card.config(highlightbackground="#3a2730")
            tile.canvas.itemconfigure(tile.placeholder, state="normal",
                                      text=msg)
            tile.canvas.itemconfigure("img", state="hidden")

    def _remove_tile(self, sid):
        tile = self.tiles.pop(sid, None)
        self.canvas_widgets.pop(sid, None)
        if tile is not None:
            try:
                tile.card.destroy()
            except Exception:
                pass
        if self.focused == sid:
            self.focused = None

    # ---------------- 布局 ----------------
    def set_cols(self, n):
        self.cols_pref = n
        for k, b in self.col_btns.items():
            active = (k == n)
            b.config(bg="#3d8bfd" if active else "#141922",
                     fg="#ffffff" if active else "#8b9bb4")
        try:
            import settings as cfg
            cfg.put("monitor_cols", n)
        except Exception:
            pass
        self.relayout()

    def relayout(self):
        # 关键：格子是用 grid() 摆放的，必须用 grid_forget() 移除，
        # 用 pack_forget() 无效，会导致其他格子仍占着网格位置。
        for tile in self.tiles.values():
            try:
                tile.card.grid_forget()
            except Exception:
                pass
        self.empty.pack_forget()

        n = len(self.tiles)
        if n == 0:
            self.empty.pack(fill="both", expand=True)
            return

        shown = 1 if self.focused else n
        cols = 1 if self.focused else (
            self.cols_pref or max(1, min(4, int(shown ** 0.5 + 0.999))))
        rows = max(1, (shown + cols - 1) // cols)

        # 只保留实际用到的行列有权重，其余清零
        for i in range(8):
            self.body.grid_columnconfigure(
                i, weight=(1 if i < cols else 0),
                uniform=("c" if i < cols else ""))
            self.body.grid_rowconfigure(
                i, weight=(1 if i < rows else 0),
                uniform=("r" if i < rows else ""))

        idx = 0
        for sid in self.order:
            tile = self.tiles.get(sid)
            if tile is None:
                continue
            if self.focused and sid != self.focused:
                continue
            r, c = divmod(idx, cols)
            pad = 0 if self.focused else 4
            tile.card.grid(row=r, column=c, sticky="nsew",
                           padx=pad, pady=pad)
            idx += 1

    def _do_single(self, sid, tile):
        """单击真正执行的逻辑（延迟调用，以便区分双击）。"""
        tile.click_job = None
        self.toggle_focus(sid)

    # ---------------- 删除离线设备 ----------------
    def _show_menu(self, event, sid):
        tile = self.tiles.get(sid)
        if tile is None:
            return
        menu = tk.Menu(self.root, tearoff=0, bg="#1b2230", fg="#e6edf7",
                       activebackground="#3d8bfd", activeforeground="#ffffff",
                       bd=0, font=("Microsoft YaHei UI", 9))
        if tile.online:
            menu.add_command(label=f"{tile.name} 在线，无法删除", state="disabled")
        else:
            menu.add_command(
                label=f"删除「{tile.name}」",
                command=lambda: self.remove_device(sid))
        menu.add_separator()
        menu.add_command(label="清除所有离线设备", command=self.remove_all_offline)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def remove_device(self, sid):
        tile = self.tiles.get(sid)
        if tile is None:
            return
        if tile.online:
            self.lbl_hint.config(text="在线设备不能删除（请先在被控端停止共享）")
            return
        name = tile.name
        try:
            self.ws.send_json({"type": "remove", "id": sid})
        except Exception as e:
            self.lbl_hint.config(text=f"删除失败：{e}")
            return
        self.hidden.add(sid)
        # 本地立刻移除，不等服务端回名册
        self._remove_tile(sid)
        self.order = [s for s in self.order if s != sid]
        self.relayout()
        self._refresh_counts()
        self.lbl_hint.config(text=f"已删除「{name}」")

    def remove_all_offline(self):
        offline = [s for s, t in self.tiles.items() if not t.online]
        if not offline:
            self.lbl_hint.config(text="当前没有离线设备")
            return
        try:
            self.ws.send_json({"type": "remove_offline"})
        except Exception as e:
            self.lbl_hint.config(text=f"操作失败：{e}")
            return
        for sid in offline:
            self.hidden.add(sid)
            self._remove_tile(sid)
        self.order = [s for s in self.order if s not in offline]
        self.relayout()
        self._refresh_counts()
        self.lbl_hint.config(text=f"已清除 {len(offline)} 台离线设备")

    def _refresh_counts(self):
        n_online = sum(1 for t in self.tiles.values() if t.online)
        self.lbl_stat.config(text=f"{n_online} / {len(self.tiles)} 在线")
        if not self.tiles:
            self.empty.pack(fill="both", expand=True)
        self.relayout()

    def toggle_focus(self, sid):
        self.focused = None if self.focused == sid else sid
        self.relayout()
        if self.focused:
            self.lbl_hint.config(text="已放大，点击画面或按 Esc 返回宫格")

    def fullscreen_card(self, card):
        """双击：全屏并只显示这一路。"""
        sid = next((s for s, t in self.tiles.items() if t.card is card), None)
        if sid:
            self.focused = sid
            self.relayout()
        self.root.attributes("-fullscreen", True)

    def toggle_fullscreen(self):
        self.root.attributes("-fullscreen",
                             not self.root.attributes("-fullscreen"))

    def toggle_pause(self):
        self.paused = not self.paused
        self.lbl_hint.config(text="已暂停刷新（仍在接收）" if self.paused else "已恢复")

    def _on_esc(self, e=None):
        if self.focused:
            self.focused = None
            self.relayout()
        elif self.root.attributes("-fullscreen"):
            self.root.attributes("-fullscreen", False)

    # ---------------- 日志窗口 ----------------
    def show_log(self):
        """日志查看窗。出画面问题时用户能自己先看一眼。"""
        win = tk.Toplevel(self.root)
        win.title("运行日志")
        win.geometry("900x520")
        win.configure(bg="#0b0e14")
        path = applog.log_path()
        bar = tk.Frame(win, bg="#10151e")
        bar.pack(side="top", fill="x")
        tk.Label(bar, text=f"日志文件：{path}", bg="#10151e", fg="#8b9bb4",
                 font=("Microsoft YaHei UI", 8), anchor="w").pack(
            side="left", padx=10, pady=6)
        txt = tk.Text(win, bg="#0e131c", fg="#c9d5e5", insertbackground="#e6edf7",
                      relief="flat", wrap="none", font=("Consolas", 9))
        txt.pack(fill="both", expand=True, padx=8, pady=8)
        txt.insert("1.0", applog.tail(500) or "（还没有日志）")
        txt.see("end")

        def refresh():
            txt.delete("1.0", "end")
            txt.insert("1.0", applog.tail(500) or "（还没有日志）")
            txt.see("end")

        def open_dir():
            try:
                os.startfile(os.path.dirname(path))
            except Exception:
                pass

        tk.Button(bar, text="刷新", command=refresh, bg="#1b2230", fg="#9ecbff",
                  relief="flat", bd=0, padx=12, pady=3,
                  font=("Microsoft YaHei UI", 8), cursor="hand2").pack(
            side="right", padx=(0, 10), pady=4)
        tk.Button(bar, text="打开文件夹", command=open_dir, bg="#1b2230",
                  fg="#9ecbff", relief="flat", bd=0, padx=12, pady=3,
                  font=("Microsoft YaHei UI", 8), cursor="hand2").pack(
            side="right", padx=(0, 6), pady=4)

    # ---------------- 退出 ----------------
    def on_close(self):
        self.stop_flag = True
        try:
            if self.ws:
                self.ws.close()
        except Exception:
            pass
        if self.server:
            self.server.stop()
        # 记住窗口状态，下次打开还是这个大小和位置
        try:
            import settings as settings_mod
            state = settings_mod.geometry_str(self.root)
            settings_mod.put_many({
                "monitor_geometry": state.get("geometry"),
                "monitor_maximized": state.get("maximized", False),
                "monitor_cols": self.cols_pref,
            })
        except Exception as e:
            applog.warn(f"保存窗口状态失败：{e}")
        self.root.destroy()

    # ---------------- 自检 // 截图 ----------------
    def autostart(self, port=8080, password=None, shot=None, wait=0, diag=False):
        """无人值守启动：直接开服务、连自己、在 wait 秒后截图并退出（用于验证）。"""
        self.start_server_quiet(port, password)
        if diag:
            def report():
                tot = sum(t.frames for t in self.tiles.values())
                print(f"[diag] tiles={len(self.tiles)} 累计绘制={tot} "
                      f"渲染错误={getattr(self, 'render_errors', 0)}", file=sys.stderr)
                for sid, t in self.tiles.items():
                    cw = self.canvas_widgets.get(sid)
                    print(f"[diag]   {t.name}: seq={t.seq} drawn={t.drawn_seq} "
                          f"frames={t.frames} latest={'有' if t.latest else '无'} "
                          f"canvas={cw[0].winfo_width()}x{cw[0].winfo_height() if cw else '?'}",
                          file=sys.stderr)
                self.root.after(2000, report)
            self.root.after(3000, report)
        if shot:
            def snap():
                try:
                    sys.path.insert(0, os.path.join(os.path.dirname(
                        os.path.abspath(__file__)), "tools"))
                    import wincap
                    top = self.root.winfo_toplevel()
                    top.lift()
                    top.focus_force()
                    top.update()
                    # PrintWindow 抓不到 Tk Canvas 的位图，改用整屏截图
                    if not wincap.capture_screen_region_for(top, shot):
                        wincap.capture_window(top.winfo_id(), shot)
                except Exception as e:
                    print("capture failed:", e, file=sys.stderr)
                self.root.after(300, self.on_close)
            self.root.after(int(wait * 1000), snap)

    def start_server_quiet(self, port, password):
        self.password = password or ""
        self.http_port = port
        try:
            self.server = EmbeddedServer(
                http_port=port, agent_port=port + 1,
                discover_port=port + 2 if port + 2 <= 65535 else 0,
                password=password or None, log=lambda *a: None)
            self.server.start()
        except Exception as e:
            print("server start failed:", e, file=sys.stderr)
            return False
        ip = lan_ip()
        self.lbl_hint.config(
            text=f"被控端自动发现即可 · 浏览器可访问 http://{ip}:{port}")
        self.connect_ws()
        self.root.after(1000, self._tick_roster)
        return True


def main():
    if not HAS_PIL:
        # 没有 Pillow 也要能开窗口提示
        r = tk.Tk()
        r.withdraw()
        messagebox.showerror("缺少组件",
                             "缺少 Pillow 图像库，无法显示画面。\n请运行：pip install pillow")
        return

    # ---- 无人值守自检：python monitor_gui.py --autostart --shot x.png --wait 8 ----
    shot = wait = None
    port, pwd = 8080, None
    autostart = False
    diag = False
    argv = sys.argv[1:]
    # 只有显式 --allow-multi 才跳过单实例检查（供自动化测试多开）。
    # 注意不能按 --autostart 跳过：那是正常的开机自启用法，照样要防重复。
    allow_multi = "--allow-multi" in argv
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--autostart":
            autostart = True
        elif a == "--diag":
            diag = True
        elif a == "--shot":
            i += 1
            shot = argv[i]
        elif a == "--wait":
            i += 1
            wait = float(argv[i])
        elif a == "--port":
            i += 1
            port = int(argv[i])
        elif a == "--password":
            i += 1
            pwd = argv[i]
        i += 1

    # 单实例检查：重复双击时把已有窗口叫到前台，而不是再开一个
    # （两个监控端抢同一端口必然失败，用户只会看到一个看不懂的报错）
    if not allow_multi:
        try:
            import single
            ok, existed = single.acquire("LanScreenWall-Monitor")
            if not ok:
                if not single.bring_to_front("监控端"):
                    r = tk.Tk()
                    r.withdraw()
                    messagebox.showinfo("已经在运行",
                                        "局域网屏幕墙 · 监控端 已经在运行中。")
                return
        except Exception as e:
            applog.warn(f"单实例检查失败，继续启动：{e}")

    root = tk.Tk()
    try:
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    app = MonitorApp(root)
    if autostart:
        app._ask_on_start = False
        # 跳过启动询问框
        root.after(200, lambda: app.autostart(port, pwd, shot, wait or 8.0, diag))
    else:
        app.ask_start_later()
    root.mainloop()


if __name__ == "__main__":
    main()
