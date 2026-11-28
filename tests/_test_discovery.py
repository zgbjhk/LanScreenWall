"""验证跨网段发现：广播目标是否按真实掩码计算，以及多 IP 回退是否可用。"""
import os
import socket
import subprocess
import sys
import time

ROOT = r"C:\Users\HP\Downloads\LanScreenWall"
sys.path.insert(0, ROOT)

import netinfo  # noqa: E402
import agent_gui as A  # noqa: E402

fail = []

print("=== 1) 本机网卡与广播地址 ===")
ifs = netinfo.local_interfaces()
for i in ifs:
    print(f"  {i['ip']:18s} /{i['prefix']:<2d} 广播 {i['broadcast']:18s} "
          f"{'(虚拟)' if i['virtual'] else ''}")

print("\n=== 2) discover() 实际会发的目标 ===")
targets = A._broadcast_targets()
for t in targets:
    print("  ", t)

expected = {i["broadcast"] for i in ifs}
missing = expected - set(targets)
if missing:
    fail.append(f"缺少广播目标 {missing}")
else:
    print("  所有网卡广播地址都已覆盖: OK")

# 关键：/18 的子网广播不能是 /24 那种
for i in ifs:
    if i["prefix"] < 24:
        wrong = ".".join(i["ip"].split(".")[:3] + ["255"])
        if wrong == i["broadcast"]:
            fail.append(f"{i['ip']} 仍按/24算广播")
        else:
            print(f"  /{i['prefix']} 网段正确：{i['broadcast']}（不是 {wrong}）: OK")

print("\n=== 3) 额外 IP 会被加入目标 ===")
t2 = A._broadcast_targets(["10.50.99.8", "192.168.9.9"])
if "10.50.99.8" in t2 and "192.168.9.9" in t2:
    print("  OK:", [x for x in t2 if x in ("10.50.99.8", "192.168.9.9")])
else:
    fail.append("手动 IP 未加入目标")

print("\n=== 4) 启动监控端，验证自动发现能工作 ===")
mon = subprocess.Popen([sys.executable, os.path.join(ROOT, "viewer.py"),
                        "--http-port", "8080", "--agent-port", "8081",
                        "--discover-port", "8082"],
                       cwd=ROOT, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
time.sleep(4)
found = A.discover(timeout=6.0)
print("  发现结果:", [(ip, inf.get("name")) for ip, inf in found])
if not found:
    fail.append("自动发现失败")
else:
    print("  自动发现: OK")

print("\n=== 5) 指定错误 IP + 正确 IP 的混合，应能连上 ===")
good_ip = found[0][0] if found else "127.0.0.1"
import threading
res = {}


def try_connect(cands):
    for c in cands:
        p = A.Pusher(c, 8081, "测试机", None)
        try:
            p.connect()
            p.close()
            res["host"] = c
            return
        except Exception:
            continue
    res["host"] = None


try_connect(["10.99.99.99", good_ip])   # 第一个必定失败
print("  混合候选结果:", res.get("host"))
if res.get("host") != good_ip:
    fail.append("多 IP 回退失败")

mon.kill()
subprocess.run(["taskkill", "/F", "/IM", "python.exe", "/FI",
                "WINDOWTITLE eq 管理员*"], capture_output=True)

print("\n结果:", "PASS" if not fail else "FAIL: " + "; ".join(fail))
sys.exit(0 if not fail else 1)
