"""验证：口令鉴权 + 多观看端并发。

运行（在项目根目录）：
    python tests/_test_auth.py
需先启动监看端： python viewer.py --password test123
"""
import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _test_client import WS

PWD = "test123"


def watcher(idx, pwd, results, dur=6.0):
    try:
        ws = WS("127.0.0.1", 8080)
        if pwd is not None:
            ws.send_json({"type": "auth", "password": pwd})
        t_end = time.time() + dur
        frames = {}
        auth = None
        roster = None
        pending = None
        while time.time() < t_end:
            op, data = ws.recv()
            if op == 1:
                m = json.loads(data)
                if m["type"] == "auth":
                    auth = m
                elif m["type"] == "roster":
                    roster = m
                elif m["type"] == "frame":
                    pending = m
            elif op == 2:
                if pending:
                    sid = pending["id"]
                    frames[sid] = frames.get(sid, 0) + 1
                    pending = None
        results[idx] = {"auth": auth, "frames": frames, "roster": roster}
    except Exception as e:
        results[idx] = {"error": f"{type(e).__name__}: {e}"}


def main():
    fail = 0

    print("=== 1) 口令错误应被拒绝 ===")
    r = {}
    watcher(-1, "wrong-pass", r, dur=3)
    d = r[-1]
    rejected = "error" in d or (d.get("auth") and not d["auth"].get("ok"))
    print("   结果:", d if "error" in d else d.get("auth"))
    print("   ", "PASS" if rejected else "FAIL")
    if not rejected:
        fail += 1

    print("\n=== 2) 正确口令应放行 ===")
    r = {}
    watcher(-2, PWD, r, dur=5)
    d = r[-2]
    ok2 = (d.get("auth") or {}).get("ok") is True and sum(d.get("frames", {}).values()) > 0
    print("   鉴权:", d.get("auth"), " 收帧:", d.get("frames"))
    print("   ", "PASS" if ok2 else "FAIL")
    if not ok2:
        fail += 1

    print("\n=== 3) 四个观看端并发（模拟多个人同时看）===")
    res = {}
    ths = [threading.Thread(target=watcher, args=(i, PWD, res, 6)) for i in range(4)]
    t0 = time.time()
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    dt = time.time() - t0
    counts = []
    for i in range(4):
        d = res[i]
        if "error" in d:
            print(f"   观看端{i}: 错误 {d['error']}")
            fail += 1
        else:
            f = d["frames"]
            counts.append(sum(f.values()))
            print(f"   观看端{i}: 收到 {sum(f.values())} 帧  {f}")
    if counts and min(counts) < 30:
        fail += 1
    if len(counts) == 4 and max(counts) - min(counts) <= 2:
        print("   四个观看端收到的帧数一致（无某个客户端被饿死）")
    else:
        print("   ！各观看端帧数差异较大")
        fail += 1

    print("\n并发结果:", "PASS" if fail == 0 else f"FAIL ({fail} 项)")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
