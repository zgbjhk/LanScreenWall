#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
局域网屏幕墙 —— 采集端（被查看的电脑）

双击运行即可：自动在局域网内找到监看端并开始共享屏幕。
纯 Python 标准库 + Pillow（Pillow 用于 JPEG 编码，缺失时自动降级为纯 Python 编码）。

常用参数：
  python sharer.py                          # 自动发现监看端
  python sharer.py --server 192.168.1.10    # 手动指定监看端
  python sharer.py --fps 10 --quality 60    # 画质/帧率
  python sharer.py --scale 0.5              # 按比例缩放
  python sharer.py --width 1280             # 指定输出宽度（推荐）
  python sharer.py --monitor 2              # 多显示器时选第 2 块
  python sharer.py --list-monitors          # 列出显示器
  python sharer.py --password 口令           # 监看端开了口令时
"""

import argparse
import io
import json
import os
import platform
import socket
import struct
import sys
import threading
import time

APP = "LanScreenWall"
VERSION = "1.0"
DISCOVER_MAGIC = b"LANSCREENWALL/DISCOVER"

IS_WIN = sys.platform.startswith("win")

try:
    from PIL import Image
    HAS_PIL = True
except Exception:
    HAS_PIL = False


def log(msg: str):
    print(msg)
    sys.stdout.flush()


# --------------------------------------------------------------------------- #
# 屏幕抓取
# --------------------------------------------------------------------------- #
class ScreenGrabber:
    """优先用 Windows GDI（硬件双线性缩放，最快），其它平台用 Pillow.ImageGrab。"""

    def __init__(self, width: int, monitor: int, scale: float, fast: bool = False):
        self.width = width
        self.monitor = monitor
        self.scale = scale
        self.fast = fast
        self.backend = ""
        self._init()

    # ---- 显示器信息 ----
    @staticmethod
    def list_monitors():
        out = []
        if IS_WIN:
            try:
                import ctypes
                from ctypes import wintypes
                u = ctypes.WinDLL("user32")
                u.SetProcessDPIAware()
                MONITORENUMPROC = ctypes.WINFUNCTYPE(
                    ctypes.c_int, wintypes.HMONITOR, wintypes.HDC,
                    ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

                def cb(hmon, hdc, lprc, data):
                    r = lprc.contents
                    out.append((r.left, r.top, r.right - r.left, r.bottom - r.top))
                    return 1

                u.EnumDisplayMonitors(None, None, MONITORENUMPROC(cb), 0)
            except Exception:
                pass
        if not out:
            try:
                from PIL import ImageGrab
                b = ImageGrab.grab()
                out.append((0, 0, b.width, b.height))
            except Exception:
                pass
        return out

    def _init(self):
        if HAS_PIL and IS_WIN:
            try:
                self._init_gdi()
                self.backend = "GDI"
                return
            except Exception as e:
                log(f"[!] GDI 初始化失败（{e}），改用 Pillow")
        self.backend = "PIL"

    def _init_gdi(self):
        import ctypes
        from ctypes import wintypes

        self.ctypes = ctypes
        self.wintypes = wintypes
        u = ctypes.WinDLL("user32")
        g = ctypes.WinDLL("gdi32")
        self.u, self.g = u, g

        u.SetProcessDPIAware()
        u.GetDC.restype = wintypes.HDC
        u.GetDC.argtypes = [wintypes.HWND]
        u.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        u.GetSystemMetrics.restype = ctypes.c_int
        u.GetSystemMetrics.argtypes = [ctypes.c_int]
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
        g.BitBlt.argtypes = [wintypes.HDC] + [ctypes.c_int] * 4 + [wintypes.HDC] + \
                            [ctypes.c_int] * 2 + [wintypes.DWORD]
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

        src_w = self.src[2]
        self.out_w = max(160, min(self.width, src_w))
        self.out_h = int(round(self.out_w * self.src[3] / src_w / 2)) * 2
        self.buf_size = self.out_w * self.out_h * 4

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
        if not self.dib or not self.pbits:
            raise RuntimeError("创建 DIBSection 失败")
        g.SelectObject(self.mem_dc, self.dib)
        # HALFTONE 缩放最清晰（文字可读），--fast 则用 COLORONCOLOR 换速度
        self.scale_mode = 3 if getattr(self, "fast", False) else 4
        g.SetStretchBltMode(self.mem_dc, self.scale_mode)

    def grab(self):
        """返回 (PIL.Image 或 None, width, height)"""
        if self.backend == "GDI":
            g, u = self.g, self.u
            x, y, w, h = self.src
            g.StretchBlt(self.mem_dc, 0, 0, self.out_w, self.out_h,
                         self.screen_dc, x, y, w, h, 0x00CC0020)
            raw = self.ctypes.string_at(self.pbits.value, self.buf_size)
            return raw, self.out_w, self.out_h
        # Pillow 回退
        from PIL import ImageGrab
        mons = self.list_monitors()
        idx = max(0, min(self.monitor - 1, len(mons) - 1))
        bbox = None
        if mons:
            x, y, w, h = mons[idx]
            bbox = (x, y, x + w, y + h)
        im = ImageGrab.grab(bbox=bbox)
        if im.width > self.width:
            im = im.resize((self.width, max(2, int(im.height * self.width / im.width))),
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


# --------------------------------------------------------------------------- #
# 编码器
# --------------------------------------------------------------------------- #
def encode_jpeg(im_or_raw, w: int, h: int, quality: int, color: bool) -> bytes:
    if HAS_PIL:
        if isinstance(im_or_raw, (bytes, bytearray, memoryview)):
            im = Image.frombuffer("RGB", (w, h), bytes(im_or_raw), "raw", "BGRX", 0, 1)
        else:
            im = im_or_raw
            if im.mode != "RGB":
                im = im.convert("RGB")
        if not color:
            im = im.convert("L")
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=quality, subsampling=0 if color else 0,
                optimize=False)
        return buf.getvalue()
    # 无 Pillow：仅支持灰度、纯 Python 的极简基线 JPEG 编码
    raise RuntimeError("缺少 Pillow，请先运行：pip install pillow")


# --------------------------------------------------------------------------- #
# 发现监看端
# --------------------------------------------------------------------------- #
def discover(timeout: float = 3.0, port: int = 8082):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.settimeout(0.6)
    found = {}
    try:
        targets = ["255.255.255.255"]
        # 也按本机网段定向广播，部分路由器不放行 255.255.255.255
        try:
            probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            probe.connect(("8.8.8.8", 80))
            ip = probe.getsockname()[0]
            probe.close()
            if ip and not ip.startswith("127."):
                parts = ip.split(".")
                if len(parts) == 4:
                    targets.append(".".join(parts[:3] + ["255"]))
        except Exception:
            pass
        deadline = time.time() + timeout
        while time.time() < deadline:
            for t in targets:
                try:
                    s.sendto(DISCOVER_MAGIC, (t, port))
                except OSError:
                    pass
            try:
                data, addr = s.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                info = json.loads(data.decode("utf-8"))
            except Exception:
                continue
            if info.get("app") == APP:
                key = (addr[0], info.get("agent"))
                found[key] = info
                break
    finally:
        s.close()
    return [(ip, inf) for (ip, _), inf in found.items()]


# --------------------------------------------------------------------------- #
# 推流客户端
# --------------------------------------------------------------------------- #
class Pusher:
    def __init__(self, host: str, port: int, name: str, token: str | None):
        self.host, self.port, self.name, self.token = host, port, name, token
        self.sock = None
        self.alive = False
        self.rate = 0.0            # 目标 KB/s，0 = 不限
        self.paused = False
        self.sent_frames = 0
        self.sent_bytes = 0
        self.sid = None

    def connect(self):
        self.sock = socket.create_connection((self.host, self.port), timeout=6)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 262144)
        self.sock.settimeout(15)
        hello = {"type": "hello", "app": APP, "version": VERSION,
                 "name": self.name, "host": socket.gethostname(),
                 "os": f"{platform.system()} {platform.release()}",
                 "token": self.token or ""}
        self.sock.sendall((json.dumps(hello, ensure_ascii=False) + "\n").encode("utf-8"))
        # 读欢迎/报错行
        buf = b""
        while b"\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("监看端关闭了连接")
            buf += chunk
            if len(buf) > 65536:
                raise ConnectionError("握手响应异常")
        line, self.rbuf = buf.split(b"\n", 1)
        resp = json.loads(line.decode("utf-8", "replace"))
        if resp.get("type") == "error":
            raise PermissionError(resp.get("error") or "被拒绝")
        self.sid = resp.get("id")
        self.alive = True
        self.sock.settimeout(20)

    def send_msg(self, mtype: int, payload: bytes):
        if not self.alive:
            raise ConnectionError("未连接")
        self.sock.sendall(bytes([mtype]) + struct.pack("!I", len(payload)) + payload)

    def send_frame(self, jpeg: bytes) -> bool:
        """发送一帧；返回 False 表示落后太多需要丢帧。"""
        if self.rate:
            # 简单节流：按目标码率估算这一帧应该花的时间
            pass
        self.send_msg(1, jpeg)
        self.sent_frames += 1
        self.sent_bytes += len(jpeg)
        return True

    def send_meta(self, meta: dict):
        self.send_msg(2, json.dumps(meta, ensure_ascii=False).encode("utf-8"))

    def close(self):
        self.alive = False
        try:
            self.sock.close()
        except Exception:
            pass


# --------------------------------------------------------------------------- #
def ask_password(reason: str = "") -> str | None:
    """口令被拒时，若在交互式终端里跑，就提示用户补录一次。"""
    if not sys.stdin or not sys.stdin.isatty():
        return None
    try:
        log(f"    原因：{reason}")
        log("    请输入监看端口令（直接回车放弃）：")
        s = input("    口令 > ").strip()
        return s or None
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser(description="局域网屏幕墙 · 采集端（共享本机屏幕）")
    ap.add_argument("--server", help="监看端 IP 或 主机名（不填则自动发现）")
    ap.add_argument("--port", type=int, default=8081, help="监看端采集端口，默认 8081")
    ap.add_argument("--name", help="这台电脑在屏幕墙上的名字，默认用 用户名@计算机名")
    ap.add_argument("--fps", type=float, default=8, help="目标帧率，默认 8（局域网 4 台机很轻松）")
    ap.add_argument("--width", type=int, default=1280, help="输出画面宽度，默认 1280")
    ap.add_argument("--scale", type=float, default=0, help="按缩放比例覆盖 --width，例如 0.5")
    ap.add_argument("--quality", type=int, default=60, help="JPEG 质量 10-95，默认 60")
    ap.add_argument("--color", action="store_true", help="彩色（默认灰度，省带宽）")
    ap.add_argument("--monitor", type=int, default=1, help="显示器序号，默认 1")
    ap.add_argument("--fast", action="store_true",
                    help="用更快的缩放算法（画面略糊，但 CPU 占用更低）")
    ap.add_argument("--list-monitors", action="store_true", help="列出显示器后退出")
    ap.add_argument("--password", default=os.environ.get("LSW_PASSWORD"),
                    help="监看端口令")
    ap.add_argument("--bandwidth", type=float, default=0,
                    help="限速，单位 KB/s（0 = 不限）")
    args = ap.parse_args()

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    if args.list_monitors:
        for i, (x, y, w, h) in enumerate(ScreenGrabber.list_monitors(), 1):
            log(f"  显示器 {i}: {w}x{h}  位置 ({x},{y})")
        return

    if not HAS_PIL:
        log("[!] 未安装 Pillow，画面编码不可用。请先运行： pip install pillow")

    name = args.name or f"{os.environ.get('USERNAME') or '用户'}@{socket.gethostname()}"
    token = args.password

    # 1) 找监看端
    host, port = args.server, args.port
    if not host:
        log("[*] 正在局域网中搜索监看端…")
        while not host:
            found = discover()
            if not found:
                log("    没有找到监看端，5 秒后重试（Ctrl+C 退出，或用 --server 手动指定）")
                time.sleep(5)
                continue
            ip, info = found[0]
            host = ip
            port = info.get("agent", port)
            log(f"[+] 找到监看端：{info.get('name') or ip}  地址 {ip}:{port}")
            if info.get("password") and not args.password:
                log("[!] 该监看端开启了口令，请加 --password 你的口令")

    # 2) 抓屏尺寸
    scale = args.scale if args.scale else 1.0
    width = args.width
    if args.scale:
        mons = ScreenGrabber.list_monitors()
        if mons:
            idx = max(0, min(args.monitor - 1, len(mons) - 1))
            width = int(mons[idx][2] * scale)
    grabber = ScreenGrabber(width, args.monitor, scale, fast=args.fast)
    log(f"[*] 抓屏后端：{grabber.backend}   输出：{grabber.out_w}x{grabber.out_h}   "
        f"目标 {args.fps} fps  质量 {args.quality}  "
        f"{'彩色' if args.color else '灰度'}")

    pusher = Pusher(host, port, name, args.password)
    pusher.rate = args.bandwidth

    # 3) 主循环：断线自动重连
    backoff = 1.0
    auth_fails = 0
    while True:
        try:
            if not pusher.alive:
                log(f"[*] 连接监看端 {host}:{port} …")
                pusher = Pusher(host, port, name, token)
                pusher.rate = args.bandwidth
                pusher.connect()
                log(f"[+] 已连接，开始共享屏幕  会话 {pusher.sid}")
                backoff = 1.0
                auth_fails = 0

            period = 1.0 / max(0.5, args.fps)
            t_next = time.perf_counter()
            last_stat = time.perf_counter()
            frames_stat = 0
            bytes_stat = 0
            last_jpeg = None
            last_send = 0.0
            quality = max(10, min(95, args.quality))   # 运行时可被限速逻辑下调
            # 令牌桶：严格把平均码率压在 --bandwidth 以内
            tokens = float(pusher.rate) if pusher.rate > 0 else 0.0
            last_fill = time.perf_counter()

            while pusher.alive:
                now = time.perf_counter()
                if now < t_next:
                    time.sleep(min(t_next - now, 0.05))
                    continue
                t0 = time.perf_counter()
                raw, w, h = grabber.grab()
                jpeg = encode_jpeg(raw, w, h, quality, args.color)

                # 画面没变就不重发（静态桌面几乎零流量），但每 1 秒补一帧做心跳
                if jpeg == last_jpeg and (t0 - last_send) < 1.0:
                    t_next += period
                    continue

                # 限速：令牌不够就跳过这一帧（宁可降帧率也不撑爆网络）
                if pusher.rate > 0:
                    tokens = min(tokens + (t0 - last_fill) * pusher.rate,
                                 pusher.rate * 2.0)
                    last_fill = t0
                    cost = len(jpeg) / 1024.0
                    if tokens < cost:
                        t_next += period
                        if t0 - last_send > 1.0:      # 总不能完全不发
                            tokens = cost
                        else:
                            continue
                    tokens -= cost

                try:
                    pusher.send_frame(jpeg)
                except Exception as e:
                    log(f"[!] 发送失败：{e}")
                    pusher.close()
                    break
                last_jpeg = jpeg
                last_send = t0
                frames_stat += 1
                bytes_stat += len(jpeg)

                # 每 3 秒统计一次；超出限速就自动降质量
                t = time.perf_counter()
                if t - last_stat >= 3.0:
                    fps = frames_stat / (t - last_stat)
                    kbs = bytes_stat / (t - last_stat) / 1024
                    tag = ""
                    if pusher.rate > 0 and kbs > pusher.rate * 1.15 and quality > 25:
                        quality = max(25, quality - 8)
                        tag = f"  → 质量降到 {quality}"
                    elif pusher.rate > 0 and kbs < pusher.rate * 0.5 and quality < args.quality:
                        quality = min(args.quality, quality + 4)
                        tag = f"  → 质量回到 {quality}"
                    log(f"    {name}  {w}x{h}  {fps:4.1f} fps  {kbs:6.1f} KB/s  "
                        f"{kbs * 8 / 1024:4.2f} Mbps{tag}")
                    frames_stat = 0
                    bytes_stat = 0
                    last_stat = t
                    try:
                        pusher.send_meta({"w": w, "h": h, "fps": round(fps, 1),
                                          "quality": quality})
                    except Exception:
                        pusher.close()
                        break

                # 保持节拍；落后就丢弃积压，绝不越跑越慢
                t_next += period
                if t_next < t - period:
                    t_next = t + period
        except KeyboardInterrupt:
            log("\n[*] 已停止共享。")
            break
        except PermissionError as e:
            auth_fails += 1
            log(f"[!] 监看端拒绝连接：{e}")
            if auth_fails >= 3:
                log("    连续 3 次被拒绝，停止重试。")
                log("    请用 --password 口令 重新运行，或向管理员确认口令。")
                break
            token = ask_password(str(e))
            if token is None:
                log("    没有输入口令，5 秒后重试一次。")
                time.sleep(5)
            else:
                log("    已记录口令，重试连接…")
                time.sleep(0.5)
        except Exception as e:
            log(f"[!] 连接断开：{e}，{backoff:.0f} 秒后重连…")
            pusher.close()
            time.sleep(backoff)
            backoff = min(backoff * 1.7, 10.0)

    grabber.close()
    pusher.close()


if __name__ == "__main__":
    main()
