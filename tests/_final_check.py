"""最终验收：默认参数起监看端 + 3 台采集端，1 个观看端连续校验。"""
import json, os, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
procs = []

def run(args, log):
    f = open(log, "w", encoding="utf-8", errors="replace")
    p = subprocess.Popen([PY] + args, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT)
    procs.append((p, f))
    return p

def tail(path, n=6):
    try:
        return [l.rstrip() for l in open(path, encoding="utf-8", errors="replace") if l.strip()][-n:]
    except Exception:
        return []

try:
    print("启动监看端（默认参数）…")
    run(["viewer.py"], "_f_viewer.log")
    time.sleep(2.5)

    for nm, extra in (("前台电脑", []),
                      ("财务-台式机", ["--fps", "10", "--width", "1024"]),
                      ("会议室大屏", ["--fps", "5", "--width", "1600", "--color"])):
        print(f"启动采集端：{nm}")
        run(["sharer.py", "--server", "127.0.0.1", "--name", nm] + extra, f"_f_{nm}.log")
        time.sleep(1.2)

    time.sleep(6)
    print("\n各采集端状态：")
    for nm in ("前台电脑", "财务-台式机", "会议室大屏"):
        ls = tail(f"_f_{nm}.log", 2)
        print(f"  {nm}: {ls[-1] if ls else '(无输出)'}")

    print("\n观看端连续收流 10 秒…")
    import _test_client
    from _test_client import WS
    ws = WS("127.0.0.1", 8080)
    frames, roster, pending = {}, None, None
    t_end = time.time() + 10
    while time.time() < t_end:
        op, data = ws.recv()
        if op == 1:
            m = json.loads(data)
            if m["type"] == "roster":
                roster = m
            elif m["type"] == "frame":
                pending = m
        elif op == 2 and pending:
            frames[pending["id"]] = frames.get(pending["id"], 0) + 1
            pending = None

    print(f"\n在线共享端 {len(roster['sharers'])} 台：")
    ok = True
    for s in roster["sharers"]:
        n = frames.get(s["id"], 0)
        mark = "OK " if s["online"] and n > 5 else "BAD"
        if mark == "BAD":
            ok = False
        print(f"  [{mark}] {s['name']:<14} {s['w']}x{s['h']}  "
              f"服务端 {s['fps']}fps {s['kbps']}KB/s  浏览器收到 {n} 帧  "
              f"延迟 {s['ageMs']}ms")
    print("\n验收结果:", "PASS" if ok and len(roster['sharers']) == 3 else "FAIL")
    print("\n监看端日志：")
    for l in tail("_f_viewer.log", 8):
        print("   ", l)
finally:
    for p, f in procs:
        p.kill()
        f.close()
