"""精确验证：两台不同设备，杀一台，删除它，另一台不受影响。"""
import os
import subprocess
import sys
import time

ROOT = r"C:\Users\HP\Downloads\LanScreenWall"
sys.path.insert(0, os.path.join(ROOT, "tests"))
from _test_client import WS  # noqa: E402

PY = sys.executable


def roster(ws, sec=2):
    end = time.time() + sec
    r = None
    while time.time() < end:
        op, d = ws.recv()
        if op == 1:
            import json
            m = json.loads(d)
            if m["type"] == "roster":
                r = m
    return r


def main():
    for n in ("局域网屏幕墙-监控端.exe", "局域网屏幕墙-被控端.exe"):
        subprocess.run(["taskkill", "/F", "/IM", n], capture_output=True)
    subprocess.run(["taskkill", "/F", "/IM", "python.exe", "/FI",
                    "WINDOWTITLE eq N/A"], capture_output=True)
    time.sleep(1)

    mon = subprocess.Popen([PY, os.path.join(ROOT, "monitor_gui.py"),
                            "--autostart", "--allow-multi", "--port", "8080"],
                           cwd=ROOT, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
    time.sleep(7)

    ags = {}
    for nm in ("设备甲", "设备乙"):
        p = subprocess.Popen(
            [PY, os.path.join(ROOT, "sharer.py"), "--server", "127.0.0.1",
             "--name", nm, "--fps", "6"],
            cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ags[nm] = p
        time.sleep(2)
    time.sleep(6)

    ws = WS("127.0.0.1", 8080)
    r = roster(ws)
    print(f"两台都在线: {len(r['sharers'])} 台")
    for s in r["sharers"]:
        print(f"  {s['id']} {s['name']} online={s['online']}")
    if len(r["sharers"]) != 2:
        print("FAIL 设备数不对（可能残留旧进程）")
        return 1

    # 杀掉设备乙
    print("\n杀掉设备乙…")
    ags["设备乙"].kill()
    time.sleep(6)
    r = roster(ws)
    print(f"断开后: {len(r['sharers'])} 台")
    off = None
    for s in r["sharers"]:
        print(f"  {s['id']} {s['name']} online={s['online']}")
        if not s["online"]:
            off = s
    if len(r["sharers"]) != 2 or off is None:
        print("FAIL 应保持2条（1在线1离线）")
        return 1

    # 通过 WS 删除离线的那台
    print(f"\n删除离线的「{off['name']}」…")
    ws.send_json({"type": "remove", "id": off["id"]})
    time.sleep(3)
    r = roster(ws, 2)
    print(f"删除后: {len(r['sharers'])} 台")
    for s in r["sharers"]:
        print(f"  {s['id']} {s['name']} online={s['online']}")

    ok = (len(r["sharers"]) == 1 and r["sharers"][0]["name"] == "设备甲")
    print("\n结果:", "PASS 只剩设备甲，离线设备已删除" if ok else "FAIL")

    ws.close()
    for p in list(ags.values()) + [mon]:
        try:
            p.kill()
        except Exception:
            pass
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
