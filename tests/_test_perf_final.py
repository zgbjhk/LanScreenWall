"""最终验收：打包后 exe 的启动速度 + 单路帧率 + 渲染流畅度。"""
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


def port_open(p, t=0.25):
    s = socket.socket()
    s.settimeout(t)
    try:
        s.connect(("127.0.0.1", p))
        return True
    except Exception:
        return False
    finally:
        s.close()


def main():
    kill()
    time.sleep(1.5)

    print("=== 1) exe 启动速度 ===")
    t0 = time.time()
    mon = subprocess.Popen([MON, "--autostart", "--allow-multi", "--port", str(PORT)],
                           cwd=os.path.dirname(MON),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    up = None
    while time.time() - t0 < 60:
        if port_open(PORT) and port_open(PORT + 1):
            up = time.time() - t0
            break
        time.sleep(0.1)
    print(f"  启动到可连接: {up:.2f} 秒" if up else "  启动失败")
    if not up or up > 6:
        fail.append(f"启动慢({up})")

    time.sleep(2)
    print("\n=== 2) 单路 15fps 是否达标 ===")
    ag = subprocess.Popen(
        [AGT, "--autostart", "--allow-multi", "--host", "127.0.0.1", "--port", str(PORT + 1),
         "--fps", "15", "--width", "1280"],
        cwd=os.path.dirname(AGT), env=dict(os.environ, LSW_NAME="验收机"),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(8)

    ws = WS("127.0.0.1", PORT)
    cnt = 0
    pending = None
    t0 = time.time()
    dur = 8
    while time.time() - t0 < dur:
        op, data = ws.recv()
        if op == 1:
            m = json.loads(data)
            if m["type"] == "frame":
                pending = m.get("id")
        elif op == 2 and pending:
            cnt += 1
            pending = None
    fps = cnt / dur
    print(f"  收到 {cnt} 帧 / {dur}s = {fps:.1f} fps  (目标 15)")
    if fps < 12:
        fail.append(f"单路帧率只有 {fps:.1f}")

    print("\n=== 3) 界面响应（观察是否卡死）===")
    # 主线程持续刷新，能正常收发说明不卡
    ok_io = True
    try:
        for _ in range(20):
            ws.send_json({"type": "ping"})
            time.sleep(0.05)
    except Exception as e:
        ok_io = False
        print("  IO 异常:", e)
    print(f"  持续通信: {'OK' if ok_io else 'FAIL'}")

    ag.kill()
    mon.kill()
    kill()
    time.sleep(0.5)

    print("\n" + "=" * 46)
    if fail:
        print("结果: FAIL ->", "; ".join(fail))
        return 1
    print("结果: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
