"""模拟跨网段场景：广播搜不到时，扫描能找到并连上。"""
import os
import socket
import subprocess
import sys
import time

ROOT = r"C:\Users\HP\Downloads\LanScreenWall"
sys.path.insert(0, ROOT)

import netinfo  # noqa: E402
import netscan  # noqa: E402
import agent_gui as A  # noqa: E402

fail = []

print("=== 1) 本机网段信息 ===")
p = netinfo.primary_interface()
print(f"  {p['name']}")
print(f"  IP     {p['ip']}/{p['prefix']}")
print(f"  网络   {p['network']}")
print(f"  广播   {p['broadcast']}")
print(f"  网关   {p['gateway']}")

print("\n=== 2) 判断 /18 是否 On-link（决定广播能否跨 /24）===")
try:
    out = subprocess.run(["route", "print", "-4"], capture_output=True,
                         timeout=10).stdout
    for enc in ("gbk", "utf-8", "latin-1"):
        try:
            text = out.decode(enc)
            break
        except Exception:
            continue
    net = p["network"]          # 如 10.50.192.0/18
    netaddr = net.split("/")[0]
    onlink = any(netaddr in l and ("On-link" in l or "在链路上" in l)
                 for l in text.splitlines())
    print(f"  {net} 是直连路由: {'是（广播可跨 /24）' if onlink else '否（需扫描）'}")
    if not onlink:
        print("  -> 跨网段时必须手动填 IP 或使用扫描")
except Exception as e:
    print("  读取路由失败:", e)

print("\n=== 3) 启动监控端 ===")
mon = subprocess.Popen([sys.executable, os.path.join(ROOT, "viewer.py"),
                        "--http-port", "8080", "--agent-port", "8081",
                        "--discover-port", "8082"],
                       cwd=ROOT, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
time.sleep(4)

print("=== 4) 广播发现 ===")
found = A.discover(timeout=5.0)
print("  发现:", [ip for ip, _ in found])
if not found:
    fail.append("广播发现失败")

print("\n=== 5) 扫描本机 IP 所在 /24 ===")
import ipaddress  # noqa: E402
own_net = str(ipaddress.ip_network(f"{p['ip']}/24", strict=False))
print(f"  扫描 {own_net}")
t0 = time.time()
scanned = netscan.scan(own_net, port=8081, workers=96, limit=512)
print(f"  扫描结果 {scanned}  用时 {time.time()-t0:.1f}s")
if not scanned:
    fail.append("扫描未找到")
else:
    print("  扫描: OK")

print("\n=== 6) 用扫描结果连接 ===")
if scanned:
    pu = A.Pusher(scanned[0], 8081, "跨网段测试", None)
    try:
        pu.connect()
        print("  连接成功，会话", pu.sid)
        pu.close()
        print("  连接: OK")
    except Exception as e:
        fail.append(f"连接失败 {e}")

mon.kill()
print("\n结果:", "PASS" if not fail else "FAIL: " + "; ".join(fail))
sys.exit(0 if not fail else 1)
