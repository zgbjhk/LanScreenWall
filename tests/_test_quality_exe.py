"""打包后 exe 的画质与帧率验收。"""
import json
import os
import socket
import subprocess
import sys
import time

ROOT = r"C:\Users\HP\Downloads\LanScreenWall"
DIST = os.path.join(ROOT, "dist")
MON = os.path.join(DIST, "监控端", "局域网屏幕墙-监控端", "局域网屏幕墙-监控端.exe")
AGT = os.path.join(DIST, "被控端", "局域网屏幕墙-被控端", "局域网屏幕墙-被控端.exe")
sys.path.insert(0, os.path.join(ROOT, "tests"))
from _test_client import WS  # noqa: E402

PORT = 8080
fail = []


def kill():
    for n in ("局域网屏幕墙-监控端.exe", "局域网屏幕墙-被控端.exe"):
        subprocess.run(["taskkill", "/F", "/IM", n], capture_output=True)


def main():
    kill()
    time.sleep(1.5)

    mon = subprocess.Popen([MON, "--autostart", "--allow-multi", "--port", str(PORT)],
                           cwd=os.path.dirname(MON),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(8)

    print("启动被控端（默认设置，应自动选 1920 宽 / q75）…")
    ag = subprocess.Popen(
        [AGT, "--autostart", "--allow-multi", "--host", "127.0.0.1", "--port", str(PORT + 1),
         "--fps", "15"],
        cwd=os.path.dirname(AGT), env=dict(os.environ, LSW_NAME="画质验收"),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(9)

    ws = WS("127.0.0.1", PORT)
    frames = []
    roster = None
    pending = None
    t0 = time.time()
    while time.time() - t0 < 8:
        op, data = ws.recv()
        if op == 1:
            m = json.loads(data)
            if m["type"] == "frame":
                pending = m.get("id")
            elif m["type"] == "roster":
                roster = m
        elif op == 2 and pending:
            if len(frames) < 5:
                frames.append(data)
            pending = None

    if roster:
        for s in roster["sharers"]:
            print(f"  被控端上报: {s['w']}x{s['h']}  {s['fps']}fps  "
                  f"{s['kbps']:.0f} KB/s")

    if frames:
        import io
        from PIL import Image
        im = Image.open(io.BytesIO(frames[-1]))
        im.load()
        kb = len(frames[-1]) / 1024
        print(f"  实际画面分辨率: {im.width}x{im.height}  "
              f"帧大小 {kb:.0f} KB")
        if im.width < 1600:
            fail.append(f"分辨率太低({im.width})")
        # 帧大小与屏幕内容强相关（纯色桌面可能只有几十 KB），
        # 只做一个宽松下限，避免误判。
        if kb < 40:
            fail.append(f"帧过小({kb:.0f}KB)，可能画面异常")
    else:
        fail.append("没收到画面")

    ag.kill()
    mon.kill()
    kill()
    time.sleep(0.5)
    print("\n结果:", "PASS" if not fail else "FAIL: " + "; ".join(fail))
    return 0 if not fail else 1


if __name__ == "__main__":
    sys.exit(main())
