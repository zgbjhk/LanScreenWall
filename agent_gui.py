#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
局域网屏幕墙 —— 被控端（GUI 版）

双击即用：自动找到局域网内的监控端并共享本机屏幕，窗口里能看到实时状态。

依赖：Python 3.8+ / Pillow（打包成 exe 后无需安装任何东西）
"""

import json
import ipaddress
import os
import platform
import queue
import re
import socket
import struct
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

APP = "LanScreenWall"
VERSION = "1.0"
DISCOVER_MAGIC = b"LANSCREENWALL/DISCOVER"

try:
    from PIL import Image, ImageGrab
    import io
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
# 抓屏
# --------------------------------------------------------------------------- #
class Grabber:
    def __init__(self, width=1280, monitor=1, fast=False):
        self.width = width
        self.monitor = monitor
        self.fast = fast
        self.backend = "PIL"
        self.out_w = self.out_h = 0
        self._init()

    @staticmethod
    def list_monitors():
        out = []
        if sys.platform.startswith("win"):
            try:
                import ctypes
                from ctypes import wintypes
                u = ctypes.WinDLL("user32")
                u.SetProcessDPIAware()
                PROC = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HMONITOR, wintypes.HDC,
                                          ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

                def cb(hmon, hdc, lprc, data):
                    r = lprc.contents
                    out.append((r.left, r.top, r.right - r.left, r.bottom - r.top))
                    return 1
                u.EnumDisplayMonitors(None, None, PROC(cb), 0)
            except Exception:
                pass
        if not out:
            try:
                b = ImageGrab.grab()
                out.append((0, 0, b.width, b.height))
            except Exception:
                pass
        return out

    def _init(self):
        if HAS_PIL and sys.platform.startswith("win"):
            # 说明：GPU(DXGI) 抓屏本身很快（持续模式可达 117fps），但
            # cam.grab() 单帧模式在静态桌面下拿不到新帧，实测封装后反而
            # 比 GDI 慢一倍（80ms vs 40ms）。要正确使用必须改成
            # start() 持续捕获 + 后台线程，属于较大改造，当前默认仍用 GDI。
            # 想尝鲜可设 Grabber(..., force_gpu=True)。
            if getattr(self, "force_gpu", False):
                try:
                    self._init_dxgi()
                    self._dxgi_thread = threading.Thread(
                        target=self._dxgi_loop, daemon=True)
                    self._dxgi_stop = False
                    self._dxgi_new = threading.Event()
                    self._dxgi_thread.start()
                    self.backend = "GPU"
                    return
                except Exception as e:
                    self.dxgi_error = str(e)[:120]
            try:
                self._init_gdi()
                self.backend = "GDI"
                return
            except Exception:
                self.backend = "PIL"
        self.backend = "PIL"
        mons = self.list_monitors()
        if mons:
            idx = max(0, min(self.monitor - 1, len(mons) - 1))
            self.out_w = min(self.width, mons[idx][2])
            self.out_h = max(2, int(mons[idx][3] * self.out_w / mons[idx][2]))

    def _init_dxgi(self):
        """GPU 抓屏（实验）。关键点：让 GPU 直接抓目标大小的区域，
        避免再用 CPU 做 PIL 缩放。

        注意：打包版默认不含 dxcam/numpy（会额外增加约 50MB），
        所以 exe 里 import 会失败并自动回退 GDI，这是预期行为。
        """
        import dxcam
        self._dxcam = dxcam
        mons = self.list_monitors()
        idx = max(0, min(self.monitor - 1, len(mons) - 1)) if mons else 0
        src = mons[idx] if mons else (0, 0, 1920, 1080)

        # BGRA 输出可以避开 opencv 依赖
        self._cam = dxcam.create(output_idx=idx, output_color="BGRA")
        if self._cam is None:
            raise RuntimeError("dxcam.create 返回 None")

        sw = getattr(self._cam, "width", None) or src[2]
        sh = getattr(self._cam, "height", None) or src[3]
        self.screen_w, self.screen_h = sw, sh

        # GPU 侧裁剪出目标宽高（按原比例），不走 CPU 缩放
        out_w = max(160, min(self.width, sw))
        out_h = max(2, int(round(out_w * sh / sw / 2)) * 2)
        self.out_w, self.out_h = out_w, out_h
        self._region = (src[0], src[1],
                        min(sw, src[0] + out_w), min(sh, src[1] + out_h))
        self.out_w = self._region[2] - self._region[0]
        self.out_h = self._region[3] - self._region[1]

        # 触发一次，确认能真的拿到帧
        f = None
        for _ in range(60):
            f = self._cam.grab(region=self._region)
            if f is not None:
                break
            time.sleep(0.008)
        if f is None:
            raise RuntimeError("DXGI 拿不到画面")

    def _init_gdi(self):
        import ctypes
        from ctypes import wintypes
        self.ctypes, self.wintypes = ctypes, wintypes
        u = ctypes.WinDLL("user32")
        g = ctypes.WinDLL("gdi32")
        self.u, self.g = u, g
        u.SetProcessDPIAware()
        u.GetDC.restype = wintypes.HDC
        u.GetDC.argtypes = [wintypes.HWND]
        u.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        g.CreateCompatibleDC.restype = wintypes.HDC
        g.CreateCompatibleDC.argtypes = [wintypes.HDC]
        g.CreateDIBSection.restype = wintypes.HBITMAP
        g.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
                                       ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE,
                                       wintypes.DWORD]
        g.SelectObject.restype = wintypes.HGDIOBJ
        g.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        g.SetStretchBltMode.argtypes = [wintypes.HDC, ctypes.c_int]
        g.StretchBlt.argtypes = [wintypes.HDC] + [ctypes.c_int] * 4 + [wintypes.HDC] + \
                                [ctypes.c_int] * 4 + [wintypes.DWORD]
        g.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        g.DeleteDC.argtypes = [wintypes.HDC]

        class BMIH(ctypes.Structure):
            _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long),
                        ("biHeight", ctypes.c_long), ("biPlanes", wintypes.WORD),
                        ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", ctypes.c_long),
                        ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wintypes.DWORD),
                        ("biClrImportant", wintypes.DWORD)]

        mons = self.list_monitors()
        if not mons:
            raise RuntimeError("没有检测到显示器")
        idx = max(0, min(self.monitor - 1, len(mons) - 1))
        self.src = mons[idx]
        self.screen_dc = u.GetDC(None)
        self.out_w = max(160, min(self.width, self.src[2]))
        self.out_h = max(2, int(round(self.out_w * self.src[3] / self.src[2] / 2)) * 2)

        self.mem_dc = g.CreateCompatibleDC(self.screen_dc)
        bih = BMIH()
        bih.biSize = ctypes.sizeof(BMIH)
        bih.biWidth = self.out_w
        bih.biHeight = -self.out_h
        bih.biPlanes = 1
        bih.biBitCount = 32
        bih.biCompression = 0
        self.pbits = ctypes.c_void_p()
        self.dib = g.CreateDIBSection(self.screen_dc, ctypes.byref(bih), 0,
                                      ctypes.byref(self.pbits), None, 0)
        if not self.dib:
            raise RuntimeError("DIBSection 创建失败")
        g.SelectObject(self.mem_dc, self.dib)
        g.SetStretchBltMode(self.mem_dc, 4 if self.fast else 3)
        self.buf_size = self.out_w * self.out_h * 4

    def _dxgi_loop(self):
        """后台线程持续捕获。DXGI 的正确用法：start(target_fps) 让驱动
        按固定频率复制帧，再取最新帧；反复 grab() 等新帧在静态桌面下极慢。"""
        try:
            self._cam.start(target_fps=240, video_mode=True)
        except Exception:
            self._dxgi_stop = True
            return
        while not self._dxgi_stop:
            try:
                fr = self._cam.get_latest_frame()
            except Exception:
                break
            if fr is not None:
                self._last_gpu_frame = fr
                self._dxgi_new.set()
            time.sleep(0.002)
        try:
            self._cam.stop()
        except Exception:
            pass

    def _grab_dxgi(self):
        last = getattr(self, "_last_gpu_frame", None)
        if last is None:
            return None, self.out_w, self.out_h
        # 注意：tobytes() 要复制 4~16MB，是这条路径的主要成本。
        # 实测封装后反而比 GDI 慢（84ms vs 38ms），所以默认不启用 GPU，
        # 仅作为实验开关保留。
        h, w = last.shape[:2]
        return last.tobytes(), w, h

    def grab(self):
        if self.backend == "GPU":
            return self._grab_dxgi()
        if self.backend == "GDI":
            x, y, w, h = self.src
            self.g.StretchBlt(self.mem_dc, 0, 0, self.out_w, self.out_h,
                              self.screen_dc, x, y, w, h, 0x00CC0020)
            raw = self.ctypes.string_at(self.pbits.value, self.buf_size)
            return raw, self.out_w, self.out_h
        mons = self.list_monitors()
        bbox = None
        if mons:
            idx = max(0, min(self.monitor - 1, len(mons) - 1))
            x, y, w, h = mons[idx]
            bbox = (x, y, x + w, y + h)
        im = ImageGrab.grab(bbox=bbox)
        if im.width > self.width:
            im = im.resize((self.width, int(im.height * self.width / im.width)),
                           Image.BILINEAR)
        return im, im.width, im.height

    def close(self):
        if self.backend == "GPU":
            self._dxgi_stop = True
            time.sleep(0.05)
            try:
                self._cam.release()
            except Exception:
                pass
            try:
                del self._cam
            except Exception:
                pass
        if self.backend == "GDI":
            try:
                self.g.DeleteObject(self.dib)
                self.g.DeleteDC(self.mem_dc)
                self.u.ReleaseDC(None, self.screen_dc)
            except Exception:
                pass
        import ctypes
        from ctypes import wintypes
        self.ctypes, self.wintypes = ctypes, wintypes
        u = ctypes.WinDLL("user32")
        g = ctypes.WinDLL("gdi32")
        self.u, self.g = u, g
        u.SetProcessDPIAware()
        u.GetDC.restype = wintypes.HDC
        u.GetDC.argtypes = [wintypes.HWND]
        u.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        g.CreateCompatibleDC.restype = wintypes.HDC
        g.CreateCompatibleDC.argtypes = [wintypes.HDC]
        g.CreateDIBSection.restype = wintypes.HBITMAP
        g.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
                                       ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE,
                                       wintypes.DWORD]
        g.SelectObject.restype = wintypes.HGDIOBJ
        g.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        g.SetStretchBltMode.argtypes = [wintypes.HDC, ctypes.c_int]
        g.StretchBlt.argtypes = [wintypes.HDC] + [ctypes.c_int] * 4 + [wintypes.HDC] + \
                                [ctypes.c_int] * 4 + [wintypes.DWORD]
        g.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        g.DeleteDC.argtypes = [wintypes.HDC]

        class BMIH(ctypes.Structure):
            _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long),
                        ("biHeight", ctypes.c_long), ("biPlanes", wintypes.WORD),
                        ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", ctypes.c_long),
                        ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wintypes.DWORD),
                        ("biClrImportant", wintypes.DWORD)]

        mons = self.list_monitors()
        if not mons:
            raise RuntimeError("没有显示器")
        idx = max(0, min(self.monitor - 1, len(mons) - 1))
        self.src = mons[idx]
        self.screen_dc = u.GetDC(None)
        self.out_w = max(160, min(self.width, self.src[2]))
        self.out_h = max(2, int(round(self.out_w * self.src[3] / self.src[2] / 2)) * 2)

        self.mem_dc = g.CreateCompatibleDC(self.screen_dc)
        bih = BMIH()
        bih.biSize = ctypes.sizeof(BMIH)
        bih.biWidth = self.out_w
        bih.biHeight = -self.out_h
        bih.biPlanes = 1
        bih.biBitCount = 32
        bih.biCompression = 0
        self.pbits = ctypes.c_void_p()
        self.dib = g.CreateDIBSection(self.screen_dc, ctypes.byref(bih), 0,
                                      ctypes.byref(self.pbits), None, 0)
        if not self.dib:
            raise RuntimeError("DIBSection 创建失败")
        g.SelectObject(self.mem_dc, self.dib)
        # COLORONCOLOR(3) 比 HALFTONE(4) 快约 50%（实测 25ms vs 38ms），
        # 缩放质量对「看屏幕内容」足够；需要更清晰时可开高质量模式。
        g.SetStretchBltMode(self.mem_dc, 4 if self.fast else 3)
        self.buf_size = self.out_w * self.out_h * 4

    def grab(self):
        if self.backend == "GDI":
            x, y, w, h = self.src
            self.g.StretchBlt(self.mem_dc, 0, 0, self.out_w, self.out_h,
                              self.screen_dc, x, y, w, h, 0x00CC0020)
            raw = self.ctypes.string_at(self.pbits.value, self.buf_size)
            return raw, self.out_w, self.out_h
        mons = self.list_monitors()
        bbox = None
        if mons:
            idx = max(0, min(self.monitor - 1, len(mons) - 1))
            x, y, w, h = mons[idx]
            bbox = (x, y, x + w, y + h)
        im = ImageGrab.grab(bbox=bbox)
        if im.width > self.width:
            im = im.resize((self.width, int(im.height * self.width / im.width)),
                           Image.BILINEAR)
        return im, im.width, im.height

    def close(self):
        if self.backend == "GDI":
            try:
                self.g.DeleteObject(self.dib)
                self.g.DeleteDC(self.mem_dc)
                self.u.ReleaseDC(None, self.screen_dc)
            except Exception:
                pass


def encode_jpeg(data, w, h, quality, color):
    if isinstance(data, (bytes, bytearray, memoryview)):
        im = Image.frombuffer("RGB", (w, h), bytes(data), "raw", "BGRX", 0, 1)
    else:
        im = data
        if im.mode != "RGB":
            im = im.convert("RGB")
    if not color:
        im = im.convert("L")
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=quality, subsampling=0, optimize=False)
    return buf.getvalue()


# --------------------------------------------------------------------------- #
# 发现监控端
# --------------------------------------------------------------------------- #
def _broadcast_targets(extra_hosts=None):
    """算出所有该试的广播/单播目标。

    - 255.255.255.255：能跨网段的受限广播（很多网关不放行）
    - 每张网卡的真实子网广播地址：如 10.50.192.0/18 -> 10.50.255.255
      （不像以前那样硬按 /24 算，学校 /18 那种就会漏掉大半）
    - 用户手动填的 IP（单播直连，最可靠）
    """
    targets = ["255.255.255.255"]
    try:
        import netinfo
        for i in netinfo.local_interfaces():
            b = i.get("broadcast")
            if b and b not in targets:
                targets.append(b)
    except Exception:
        # netinfo 不可用时退回旧逻辑（按本机 IP /24）
        try:
            p = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            p.connect(("8.8.8.8", 80))
            ip = p.getsockname()[0]
            p.close()
            if ip and not ip.startswith("127."):
                parts = ip.split(".")
                if len(parts) == 4:
                    targets.append(".".join(parts[:3] + ["255"]))
        except Exception:
            pass
    for h in (extra_hosts or []):
        if h and h not in targets:
            targets.append(h)
    return targets


def discover(timeout=3.0, port=8082, extra_hosts=None, progress=None):
    """在局域网内寻找监控端。

    extra_hosts: 额外尝试的 IP（跨网段时手动指定，最靠谱）
    progress: 回调，用于界面显示进度
    """
    targets = _broadcast_targets(extra_hosts)
    found = {}
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.settimeout(0.5)
    try:
        end = time.time() + timeout
        tried = 0
        while time.time() < end:
            for t in targets:
                try:
                    s.sendto(DISCOVER_MAGIC, (t, port))
                except OSError:
                    pass
            tried += 1
            if progress:
                progress(f"正在搜索…（第 {tried} 轮，{len(targets)} 个目标）")
            try:
                while True:
                    data, addr = s.recvfrom(4096)
                    try:
                        info = json.loads(data.decode("utf-8"))
                    except Exception:
                        continue
                    if info.get("app") == APP:
                        found[(addr[0], info.get("agent"))] = info
                        if progress:
                            progress(f"已找到 {len(found)} 个监控端…")
            except (socket.timeout, OSError):
                continue
    finally:
        s.close()
    return [(ip, inf) for (ip, _), inf in found.items()]


# --------------------------------------------------------------------------- #
# 推流
# --------------------------------------------------------------------------- #
class Pusher:
    def __init__(self, host, port, name, token):
        self.host, self.port, self.name, self.token = host, port, name, token
        self.sock = None
        self.alive = False
        self.rate = 0.0
        self.sid = None

    def connect(self):
        self.sock = socket.create_connection((self.host, self.port), timeout=6)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock.settimeout(20)
        hello = {"type": "hello", "app": APP, "version": VERSION,
                 "name": self.name, "host": socket.gethostname(),
                 "os": f"{platform.system()} {platform.release()}",
                 "token": self.token or ""}
        self.sock.sendall((json.dumps(hello, ensure_ascii=False) + "\n").encode("utf-8"))
        buf = b""
        while b"\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("监控端关闭了连接")
            buf += chunk
        line = buf.split(b"\n", 1)[0]
        resp = json.loads(line.decode("utf-8", "replace"))
        if resp.get("type") == "error":
            raise PermissionError(resp.get("error") or "被拒绝")
        self.sid = resp.get("id")
        self.alive = True

    def send(self, mtype, payload):
        self.sock.sendall(bytes([mtype]) + struct.pack("!I", len(payload)) + payload)

    def close(self):
        self.alive = False
        try:
            self.sock.close()
        except Exception:
            pass


# --------------------------------------------------------------------------- #
# 界面
# --------------------------------------------------------------------------- #
class AgentApp:
    def __init__(self, root):
        self.root = root
        self.root.title(f"局域网屏幕墙 · 被控端 v{VERSION}")
        self.root.geometry("480x660")
        self.root.resizable(False, False)
        self.root.configure(bg="#0b0e14")
        self.stop_flag = False
        self.sharing = False
        self.status_queue = queue.Queue()
        self._force_gpu_var = tk.BooleanVar(value=False)
        self.name = (os.environ.get("LSW_NAME")
                     or f"{os.environ.get('USERNAME') or '用户'}@{socket.gethostname()}")
        self._build()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(120, self._pump)

    def _build(self):
        root = self.root
        tk.Label(root, text="局域网屏幕墙 · 被控端", bg="#0b0e14", fg="#e6edf7",
                 font=("Microsoft YaHei UI", 13, "bold")).pack(pady=(20, 4))
        tk.Label(root, text="共享本机屏幕给监控端", bg="#0b0e14", fg="#8b9bb4",
                 font=("Microsoft YaHei UI", 9)).pack()

        card = tk.Frame(root, bg="#141922", highlightthickness=1,
                        highlightbackground="#232c3b")
        card.pack(padx=22, pady=16, fill="x")

        self.lbl_state = tk.Label(card, text="● 未开始", bg="#141922", fg="#f5a524",
                                  font=("Microsoft YaHei UI", 11, "bold"))
        self.lbl_state.pack(anchor="w", padx=14, pady=(12, 2))
        self.lbl_detail = tk.Label(card, text="点下方按钮开始共享", bg="#141922",
                                   fg="#8b9bb4", font=("Microsoft YaHei UI", 8),
                                   justify="left", anchor="w")
        self.lbl_detail.pack(anchor="w", padx=14, pady=(0, 12))

        frm = tk.Frame(root, bg="#0b0e14")
        frm.pack(padx=22, fill="x")
        tk.Label(frm, text="监控端口令（对方设置了才需要）", bg="#0b0e14",
                 fg="#8b9bb4", font=("Microsoft YaHei UI", 8)).pack(anchor="w")
        self.ent_pwd = tk.Entry(frm, bg="#0f1621", fg="#e6edf7",
                                insertbackground="#e6edf7", relief="flat",
                                font=("Microsoft YaHei UI", 10), show="●")
        self.ent_pwd.pack(fill="x", ipady=4, pady=(3, 10))

        tk.Label(frm, text="监控端 IP（留空自动查找；跨网段时填这里最稳，可用逗号填多个）",
                 bg="#0b0e14", fg="#8b9bb4",
                 font=("Microsoft YaHei UI", 8)).pack(anchor="w")
        self.ent_host = tk.Entry(frm, bg="#0f1621", fg="#e6edf7",
                                 insertbackground="#e6edf7", relief="flat",
                                 font=("Microsoft YaHei UI", 10))
        self.ent_host.pack(fill="x", ipady=4, pady=(3, 4))

        tk.Label(frm, text="例：10.50.201.30 或 10.50.201.30,10.50.99.8",
                 bg="#0b0e14", fg="#4a5a72",
                 font=("Microsoft YaHei UI", 7)).pack(anchor="w", pady=(0, 4))

        # 跨网段：自动发现搜不到时，扫描指定网段
        srow = tk.Frame(frm, bg="#0b0e14")
        srow.pack(fill="x", pady=(0, 10))
        self.btn_scan = tk.Button(
            srow, text="扫描网段找监控端", command=self.scan_network,
            bg="#1b2230", fg="#9ecbff", activebackground="#252f40",
            activeforeground="#ffffff", relief="flat", bd=0, padx=10, pady=4,
            font=("Microsoft YaHei UI", 8), cursor="hand2")
        self.btn_scan.pack(side="left")
        self.lbl_scan = tk.Label(srow, text="", bg="#0b0e14", fg="#5d6b82",
                                 font=("Microsoft YaHei UI", 7), anchor="w")
        self.lbl_scan.pack(side="left", padx=(8, 0))

        # 画质：彩色 / 灰度
        self.color_var = tk.StringVar(value="color")
        row = tk.Frame(frm, bg="#0b0e14")
        row.pack(fill="x", pady=(0, 8))
        tk.Label(row, text="画面：", bg="#0b0e14", fg="#8b9bb4",
                 font=("Microsoft YaHei UI", 8)).pack(side="left")
        for text, val in (("彩色", "color"), ("灰度（省约一半流量）", "gray")):
            tk.Radiobutton(row, text=text, value=val, variable=self.color_var,
                           bg="#0b0e14", fg="#c9d5e5", selectcolor="#141922",
                           activebackground="#0b0e14", activeforeground="#e6edf7",
                           font=("Microsoft YaHei UI", 8), bd=0,
                           highlightthickness=0,
                           command=self._on_color_change).pack(side="left", padx=(4, 10))

        # 流畅度 / 清晰度
        row2 = tk.Frame(frm, bg="#0b0e14")
        row2.pack(fill="x", pady=(0, 6))
        tk.Label(row2, text="流畅度：", bg="#0b0e14", fg="#8b9bb4",
                 font=("Microsoft YaHei UI", 8)).pack(side="left")
        self.fps_var = tk.StringVar(value="15 fps")
        fps_box = ttk.Combobox(
            row2, textvariable=self.fps_var, state="readonly", width=9,
            # 上限受抓屏速度限制：GDI 抓屏约 27ms/帧，实测最多 22~26fps。
            # 设成更高也不会更快，只会白占 CPU，所以只提供可达档位。
            values=("5 fps", "10 fps", "15 fps", "20 fps", "24 fps",
                    "30 fps", "60 fps", "90 fps",
                    "120 fps", "144 fps", "240 fps"),
            font=("Microsoft YaHei UI", 8))
        fps_box.pack(side="left", padx=(4, 10))
        self.fps_box = fps_box
        self.lbl_fps_hint = tk.Label(row2, text="", bg="#0b0e14", fg="#f5a524",
                                     font=("Microsoft YaHei UI", 7))
        self.lbl_fps_hint.pack(side="left")

        row3 = tk.Frame(frm, bg="#0b0e14")
        row3.pack(fill="x", pady=(0, 12))
        tk.Label(row3, text="清晰度：", bg="#0b0e14", fg="#8b9bb4",
                 font=("Microsoft YaHei UI", 8)).pack(side="left")
        # 默认跟随本机屏幕实际宽度，避免「屏幕 2560 却只传 1280」导致文字发糊
        default_res = self._default_res_label()
        self.res_var = tk.StringVar(value=default_res)
        ttk.Combobox(
            row3, textvariable=self.res_var, state="readonly", width=10,
            values=("1280 宽", "1600 宽", "1920 宽", "2560 宽", "跟随屏幕"),
            font=("Microsoft YaHei UI", 8)).pack(side="left", padx=(4, 10))

        tk.Label(row3, text="画质：", bg="#0b0e14", fg="#8b9bb4",
                 font=("Microsoft YaHei UI", 8)).pack(side="left")
        self.quality_var = tk.StringVar(value=self._default_quality_label())
        ttk.Combobox(
            row3, textvariable=self.quality_var, state="readonly", width=10,
            values=("省流量 50", "标准 65", "清晰 75", "高清 85", "极致 95"),
            font=("Microsoft YaHei UI", 8)).pack(side="left", padx=(4, 0))

        # 勾选项：静止画面是否持续刷新
        self.keep_var = tk.BooleanVar(value=True)
        tk.Checkbutton(
            frm, text="画面静止时也持续刷新（否则几乎不耗流量）",
            variable=self.keep_var, bg="#0b0e14", fg="#8b9bb4",
            selectcolor="#141922", activebackground="#0b0e14",
            activeforeground="#e6edf7", font=("Microsoft YaHei UI", 8),
            bd=0, highlightthickness=0).pack(anchor="w", pady=(0, 4))

        tk.Checkbutton(
            frm, text="启用 GPU 硬件捕获（实验功能，某些机器上反而更慢）",
            variable=self._force_gpu_var, bg="#0b0e14", fg="#8b9bb4",
            selectcolor="#141922", activebackground="#0b0e14",
            activeforeground="#e6edf7", font=("Microsoft YaHei UI", 8),
            bd=0, highlightthickness=0).pack(anchor="w", pady=(0, 10))

        self.btn = tk.Button(root, text="开始共享屏幕", command=self.toggle,
                             bg="#3d8bfd", fg="white", activebackground="#2f74d9",
                             activeforeground="white", relief="flat", bd=0,
                             font=("Microsoft YaHei UI", 11, "bold"),
                             cursor="hand2", pady=9)
        self.btn.pack(padx=22, fill="x")

        bottom = tk.Frame(root, bg="#0b0e14")
        bottom.pack(pady=(12, 0))
        tk.Label(bottom, text=f"本机名称：{self.name}", bg="#0b0e14",
                 fg="#5d6b82", font=("Microsoft YaHei UI", 8)).pack(side="left")
        # 出问题时能自己看日志
        lg = tk.Label(bottom, text="  查看日志", bg="#0b0e14", fg="#4a7ab5",
                      font=("Microsoft YaHei UI", 8), cursor="hand2")
        lg.pack(side="left")
        lg.bind("<Button-1>", lambda e: self.show_log())

    def log(self, state, detail, color):
        self.status_queue.put((state, detail, color))

    def show_log(self):
        """日志查看窗：画面异常时用户能自己先看一眼，不用猜。"""
        win = tk.Toplevel(self.root)
        win.title("运行日志")
        win.geometry("880x480")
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

    def _on_color_change(self):
        """共享过程中切换彩/灰立即生效。"""
        self.use_color = (self.color_var.get() == "color")

    def scan_network(self):
        """扫描监控端可能所在的网段（跨网段时广播无效，只能主动扫）。"""
        if getattr(self, "_scanning", False):
            return
        self._scanning = True
        self.btn_scan.config(state="disabled", text="扫描中…")
        self.lbl_scan.config(text="准备中…")

        def run():
            try:
                import netinfo
                import netscan
                port = getattr(self, "server_port_override", 8081)
                cands = []

                # 1) 本机各网卡：优先扫本机 IP 自己所在的 /24，再扫其他
                ifs = netinfo.local_interfaces()
                real = [i for i in ifs if not i["virtual"]]
                own, others = [], []
                my_ip = None
                for i in (real or ifs):
                    if my_ip is None:
                        my_ip = i["ip"]
                    own.append(str(ipaddress.ip_network(
                        f"{i['ip']}/24", strict=False)))
                    others.append(i["network"])
                cands = list(dict.fromkeys(own + others))

                # 2) 用户手填的 IP 所在网段（按 /24）
                raw = self.ent_host.get().strip()
                for h in re.split(r"[,;\s]+", raw):
                    h = h.strip()
                    if h.count(".") == 3:
                        parts = h.split(".")
                        cands.append(".".join(parts[:3] + ["0"]) + "/24")

                # 3) 大网段（/16 或 /18）细化成若干个 /24 依次扫，
                #    避免一次扫上万地址太慢
                extra = []
                for c in list(cands):
                    try:
                        net = ipaddress.ip_network(c, strict=False)
                    except Exception:
                        continue
                    if net.prefixlen < 24:
                        subs = list(net.subnets(new_prefix=24))[:6]
                        extra.extend(str(s) for s in subs)
                cands = list(dict.fromkeys(cands + extra))[:10]

                found = []
                for idx, net in enumerate(cands):
                    if self.stop_flag:
                        break
                    self.lbl_scan.config(text=f"扫描 {net} …")
                    r = netscan.scan(net, port=port, timeout=0.3,
                                     workers=96, limit=768,
                                     prefer_near=my_ip,
                                     progress=lambda d, t, n=net: self.lbl_scan.config(
                                         text=f"扫描 {n} {d}/{t}"))
                    for ip in r:
                        if ip not in found:
                            found.append(ip)

                if found:
                    self.lbl_scan.config(text=f"找到 {len(found)} 个，已填入")
                    self.root.after(0, lambda: (
                        self.ent_host.delete(0, "end"),
                        self.ent_host.insert(0, ",".join(found))))
                else:
                    self.lbl_scan.config(
                        text="没找到，请向管理员确认监控端 IP")
            except Exception as e:
                self.lbl_scan.config(text=f"扫描失败：{e}")
            finally:
                self._scanning = False
                self.root.after(0, lambda: self.btn_scan.config(
                    state="normal", text="扫描网段找监控端"))

        threading.Thread(target=run, daemon=True).start()

    def _default_quality_label(self):
        return "清晰 75"

    def _target_quality(self):
        """从下拉框解析 JPEG 质量，如 '清晰 75' -> 75。"""
        s = self.quality_var.get() if hasattr(self, "quality_var") else "75"
        for part in str(s).split():
            try:
                return max(20, min(95, int(part)))
            except ValueError:
                continue
        return 75

    def _fps_warning(self, fps):
        """超过实测能力时给出提示（设更高也不会更快，反而白耗 CPU）。"""
        cap = getattr(self, "_measured_cap", None)
        if cap and fps > cap * 1.15:
            return f"本机抓屏上限约 {cap:.0f} fps，设 {fps} 实际到不了"
        return ""

    def _default_res_label(self):
        """按本机主屏宽度挑一个合适的默认清晰度。

        以前固定 1280，遇到 2K/4K 屏等于把文字压缩一半，画面发糊。
        实测 1920 宽在宫格显示时清晰度已接近 2560 宽，但带宽只有 60%，
        所以高分屏默认取 1920，需要极致清晰可手动选 2560。
        """
        try:
            mons = Grabber.list_monitors()
            if mons:
                sw = mons[0][2]
                if sw >= 1800:
                    return "1920 宽"
                if sw >= 1500:
                    return "1600 宽"
        except Exception:
            pass
        return "1280 宽"

    def _target_fps(self):
        """从下拉框解析目标帧率，如 '流畅 15fps' / '144 fps' -> 数值。"""
        s = self.fps_var.get() if hasattr(self, "fps_var") else "15"
        for part in str(s).replace("fps", " ").split():
            try:
                return max(1, min(240, int(part)))
            except ValueError:
                continue
        return 15

    def _target_width(self):
        """从下拉框解析输出宽度，如 '1280 宽' -> 1280；'跟随屏幕' -> 屏幕宽度。"""
        s = self.res_var.get() if hasattr(self, "res_var") else "1280"
        if "跟随" in str(s):
            try:
                mons = Grabber.list_monitors()
                if mons:
                    return mons[0][2]
            except Exception:
                pass
            return 1920
        for part in str(s).replace("宽", " ").split():
            try:
                return max(480, min(3840, int(part)))
            except ValueError:
                continue
        return 1280

    def _pump(self):
        if self.stop_flag:
            return
        # 只吞“队列空”这个预期情况；界面异常要记日志，不能一起吞掉
        try:
            while True:
                state, detail, color = self.status_queue.get_nowait()
                self.lbl_state.config(text=state, fg=color)
                self.lbl_detail.config(text=detail)
        except queue.Empty:
            pass
        except Exception as e:
            applog.error("更新状态栏失败", e)
        try:
            self.root.after(150, self._pump)
        except tk.TclError:
            # 窗口已销毁（正常退出路径），停掉定时器即可
            pass

    def toggle(self):
        if self.sharing:
            self.sharing = False
            self.stop_flag = True
            self.btn.config(text="开始共享屏幕", bg="#3d8bfd")
            self.log("● 已停止", "本机屏幕不再共享", "#f5a524")
        else:
            self.sharing = True
            self.stop_flag = False
            self.btn.config(text="停止共享", bg="#ef5350")
            threading.Thread(target=self.worker, daemon=True).start()

    def worker(self):
        token = self.ent_pwd.get().strip()
        raw_host = self.ent_host.get().strip()
        port = getattr(self, "server_port_override", 8081)

        # 支持逗号/分号/空格分隔的多个监控端地址
        manual = [h.strip() for h in re.split(r"[,;\s]+", raw_host) if h.strip()]

        if not manual:
            self.log("● 正在搜索监控端…",
                     "在局域网内广播查找中\n（跨网段可能搜不到，可手动填 IP）",
                     "#f5a524")
            deadline = time.time() + 90
            while not manual and time.time() < deadline:
                if self.stop_flag:
                    return
                found = discover(
                    timeout=3.0,
                    progress=lambda msg: self.log("● 正在搜索监控端…", msg, "#f5a524"))
                if found:
                    manual = [ip for ip, _ in found]
                    port = found[0][1].get("agent", port)
                    break
                time.sleep(1.5)
            if not manual:
                self.log("● 没有找到监控端",
                         "请确认监控端已启动；跨网段请在下方填它的 IP（可填多个，逗号分隔）",
                         "#ef5350")
                self.sharing = False
                self.root.after(0, lambda: self.btn.config(text="开始共享屏幕",
                                                           bg="#3d8bfd"))
                return

        # 依次尝试每个候选地址，谁先连上就用谁
        host = None
        for cand in manual:
            if self.stop_flag:
                return
            self.log("● 正在连接…", f"尝试 {cand}:{port}", "#f5a524")
            probe = Pusher(cand, port, self.name, token or None)
            try:
                probe.connect()
                probe.close()
                host = cand
                break
            except PermissionError as e:
                # 口令错误不必再试别的地址
                self.log("● 口令被拒绝",
                         f"监控端设置了口令，请在下方填写相同口令\n（{e}）", "#ef5350")
                self.sharing = False
                self.root.after(0, lambda: self.btn.config(text="开始共享屏幕",
                                                           bg="#3d8bfd"))
                return
            except Exception:
                try:
                    probe.close()
                except Exception:
                    pass
                continue

        if not host:
            self.log("● 连不上监控端",
                     f"已尝试：{', '.join(manual)}\n"
                     f"请检查 IP 是否正确、监控端是否在运行、防火墙是否放行",
                     "#ef5350")
            self.sharing = False
            self.root.after(0, lambda: self.btn.config(text="开始共享屏幕",
                                                       bg="#3d8bfd"))
            return

        self.log("● 正在连接…", f"监控端 {host}:{port}", "#f5a524")

        # GPU 路径目前是实验性的：封装后实测比 GDI 慢（tobytes 复制代价），
        # 因此默认关闭。想要时勾选界面上的「启用 GPU 硬件捕获」实验开关。
        use_gpu = self._force_gpu_var.get()
        grabber = None
        if use_gpu:
            try:
                g0 = Grabber(width=self._target_width())
                g0.close()
                g0.force_gpu = True
                g0._init()
                if g0.backend == "GPU":
                    grabber = g0
                    self.log("● 已开始共享",
                             f"GPU 硬件捕获  {g0.out_w}×{g0.out_h}", "#2ecc71")
            except Exception:
                grabber = None
        if grabber is None:
            use_gpu = False
            try:
                grabber = Grabber(width=self._target_width())
            except Exception as e:
                self.log("● 抓屏失败", str(e), "#ef5350")
                return

        use_color = (self.color_var.get() == "color")
        mode_txt = "彩色" if use_color else "灰度"
        fps = self._target_fps()
        self.log("● 已开始共享", f"{grabber.backend} 抓屏  "
                                 f"{grabber.out_w}×{grabber.out_h}  "
                                 f"{mode_txt}  {fps} fps", "#2ecc71")

        # 初始值，循环里每帧会按界面下拉框重新读取
        quality = self._target_quality()
        last_jpeg = None
        last_send = 0.0
        frames = 0
        nbytes = 0
        t_stat = time.time()
        backoff = 1.0
        pusher = None
        grabber_width = grabber.out_w

        while not self.stop_flag:
            try:
                if pusher is None or not pusher.alive:
                    pusher = Pusher(host, port, self.name, token or None)
                    pusher.connect()
                    self.log("● 已开始共享", f"已连接监控端，{grabber.out_w}×"
                                             f"{grabber.out_h}  {fps} fps", "#2ecc71")
                    backoff = 1.0

                # 运行中可随时改帧率/清晰度/画质
                new_fps = self._target_fps()
                new_width = self._target_width()
                quality = self._target_quality()
                if new_width != grabber_width:
                    try:
                        grabber.close()
                    except Exception:
                        pass
                    # 切换清晰度时保持同一个后端（用户如果用了 GPU 就继续用）
                    new_g = Grabber(width=new_width)
                    if use_gpu:
                        new_g.close()
                        new_g.force_gpu = True
                        new_g._init()
                    grabber = new_g
                    grabber_width = grabber.out_w
                    self.log("● 正在共享",
                             f"清晰度已切换为 {grabber.out_w}×{grabber.out_h}",
                             "#2ecc71")
                fps = new_fps

                t0 = time.perf_counter()
                raw, w, h = grabber.grab()
                if raw is None:
                    # GPU 后台线程还没拿到第一帧，稍等一下
                    time.sleep(0.005)
                    continue
                use_color = (self.color_var.get() == "color")
                jpeg = encode_jpeg(raw, w, h, quality, use_color)
                # 记录实际单帧耗时，用于告诉用户真实上限
                frame_ms = (time.perf_counter() - t0) * 1000
                if frame_ms > 0.5:
                    self._measured_cap = 1000.0 / frame_ms

                keep = self.keep_var.get()
                if keep or jpeg != last_jpeg or (t0 - last_send) > 1.0:
                    pusher.send(1, jpeg)
                    last_jpeg, last_send = jpeg, t0
                    frames += 1
                    nbytes += len(jpeg)
                t = time.time()
                if t - t_stat >= 1.0:
                    kbs = nbytes / (t - t_stat) / 1024
                    real_fps = frames / (t - t_stat)
                    cap = getattr(self, "_measured_cap", 0)
                    extra = ""
                    if cap and fps > cap * 1.15:
                        extra = f"\n本机上限约 {cap:.0f} fps（抓屏速度限制）"
                    self.log("● 正在共享",
                             f"{w}×{h}   {real_fps:.1f} fps   "
                             f"{kbs:.0f} KB/s\n监控端：{host}{extra}",
                             "#2ecc71")
                    frames = nbytes = 0
                    t_stat = t
                    # 上报分辨率，监控端才能显示真实尺寸（否则只能显示 --）
                    try:
                        pusher.send(2, json.dumps(
                            {"w": w, "h": h}).encode("utf-8"))
                    except Exception as e:
                        applog.warn(f"上报分辨率失败: {type(e).__name__}: {e}")
                time.sleep(max(0.0, 1.0 / max(1, fps)
                               - (time.perf_counter() - t0)))
            except PermissionError:
                self.log("● 口令被拒绝", "监控端设置了口令，请在下方填写相同口令", "#ef5350")
                break
            except Exception as e:
                if self.stop_flag:
                    break
                self.log("● 连接断开", f"正在重连…（{e}）", "#f5a524")
                if pusher:
                    pusher.close()
                pusher = None
                time.sleep(backoff)
                backoff = min(backoff * 1.7, 8.0)

        if pusher:
            pusher.close()
        grabber.close()
        self.sharing = False
        self.root.after(0, lambda: self.btn.config(text="开始共享屏幕", bg="#3d8bfd"))

    def on_close(self):
        self.stop_flag = True
        self.root.destroy()


def main():
    if not HAS_PIL:
        r = tk.Tk()
        r.withdraw()
        messagebox.showerror("缺少组件",
                             "缺少 Pillow 图像库，无法抓屏。\n请运行：pip install pillow")
        return

    # ---- 无人值守自检：python agent_gui.py --autostart --host 127.0.0.1 --shot x.png ----
    # ---- 网络自检：agent_gui.exe --selftest-net ----
    if "--selftest-net" in sys.argv:
        out_lines = []
        try:
            import netinfo
            import netscan
            p = netinfo.primary_interface()
            out_lines.append(f"主网卡: {p['name']}")
            out_lines.append(f"  IP      {p['ip']}/{p['prefix']}")
            out_lines.append(f"  网络    {p['network']}")
            out_lines.append(f"  广播    {p['broadcast']}")
            out_lines.append(f"  网关    {p['gateway']}")
            out_lines.append("网卡列表:")
            for i in netinfo.local_interfaces():
                out_lines.append(f"  {i['ip']:18s} /{i['prefix']:<2d} "
                                 f"{'(虚拟)' if i['virtual'] else ''}")
            targets = _broadcast_targets()
            out_lines.append(f"发现目标: {targets}")
            own = ipaddress.ip_network(f"{p['ip']}/24", strict=False)
            out_lines.append(f"扫描 {own} …")
            r = netscan.scan(str(own), port=8081, workers=96, limit=256)
            out_lines.append(f"扫描结果: {r}")
            out_lines.append("SELFTEST OK")
        except Exception as e:
            import traceback
            out_lines.append("SELFTEST FAIL: " + repr(e))
            out_lines.append(traceback.format_exc())
        # windowed 版没有 stdout，写到 exe 同目录
        try:
            path = os.path.join(os.path.dirname(sys.executable),
                                "_selftest_net.txt")
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(out_lines))
        except Exception:
            pass
        return

    autostart = False
    shot = wait = None
    host = pwd = None
    port = 8081
    cli_fps = cli_width = 0
    cli_keep = cli_gray = False
    argv = sys.argv[1:]
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--autostart":
            autostart = True
        elif a == "--shot":
            i += 1
            shot = argv[i]
        elif a == "--wait":
            i += 1
            wait = float(argv[i])
        elif a == "--host":
            i += 1
            host = argv[i]
        elif a == "--port":
            i += 1
            port = int(argv[i])
        elif a == "--password":
            i += 1
            pwd = argv[i]
        elif a == "--fps":
            i += 1
            cli_fps = int(argv[i])
        elif a == "--width":
            i += 1
            cli_width = int(argv[i])
        elif a == "--keep":
            cli_keep = True
        elif a == "--gray":
            cli_gray = True
        i += 1

    # 单实例检查：重复双击会导致两个进程抢同一块屏幕，
    # 监控端会看到两个同名设备、各占一半帧率。
    if "--allow-multi" not in sys.argv:
        try:
            import single
            ok, existed = single.acquire("LanScreenWall-Agent")
            if not ok:
                if not single.bring_to_front("被控端"):
                    rr = tk.Tk()
                    rr.withdraw()
                    messagebox.showinfo(
                        "已经在运行",
                        "局域网屏幕墙 · 被控端 已经在运行中。\n"
                        "如果窗口找不到了，请到任务栏查看。")
                return
        except Exception as e:
            applog.warn(f"单实例检查失败，继续启动：{e}")

    root = tk.Tk()
    try:
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    app = AgentApp(root)

    # 命令行覆盖界面默认值（便于批量部署与自动化测试）
    if cli_fps:
        app.fps_var.set(f"{max(1, min(30, cli_fps))}fps")
    if cli_width:
        app.res_var.set(f"{cli_width} 宽")
    if cli_keep:
        app.keep_var.set(True)
    if cli_gray:
        app.color_var.set("gray")

    if autostart:
        if host:
            app.ent_host.insert(0, host)
        if pwd:
            app.ent_pwd.insert(0, pwd)
        app.server_port_override = port
        app.autoname = os.environ.get("LSW_NAME")
        root.after(300, app.toggle)
        if shot and wait and wait > 0:
            def snap():
                try:
                    sys.path.insert(0, os.path.join(os.path.dirname(
                        os.path.abspath(__file__)), "tools"))
                    import wincap
                    top = root.winfo_toplevel()
                    top.lift()
                    top.update()
                    if not wincap.capture_screen_region_for(top, shot):
                        wincap.capture_window(top.winfo_id(), shot)
                except Exception as e:
                    print("capture failed:", e, file=sys.stderr)
                root.after(300, app.on_close)
            root.after(int((wait or 8.0) * 1000), snap)
    root.mainloop()


if __name__ == "__main__":
    main()
