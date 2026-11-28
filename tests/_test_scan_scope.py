"""验证扫描能遍历多个 /24 网段（模拟学校多个网段）。"""
import ipaddress
import os
import sys
import time

ROOT = r"C:\Users\HP\Downloads\LanScreenWall"
sys.path.insert(0, ROOT)
import netscan  # noqa: E402

print("=== 模拟：/18 细分成 64 个 /24，逐个扫会太慢 ===")
net = ipaddress.ip_network("10.50.192.0/18")
subs = list(net.subnets(new_prefix=24))
print(f"  总 /24 数量: {len(subs)}")
print(f"  每个 /24 扫描约 1.1 秒 -> 全扫需 {len(subs)*1.1/60:.1f} 分钟（不可接受）")

print("\n=== 策略：先扫本机所在 /24，再扫相邻几个 ===")
print("  本机在 10.50.195.214 -> 首选 10.50.195.0/24")
print("  相邻: 10.50.194.0/24, 10.50.196.0/24 ...")

print("\n=== 实测：扫描 3 个 /24 的耗时 ===")
targets = ["10.50.194.0/24", "10.50.195.0/24", "10.50.196.0/24"]
t0 = time.time()
allfound = []
for t in targets:
    r = netscan.scan(t, port=8081, workers=128, timeout=0.25, limit=256)
    print(f"  {t}: {r or '无'}")
    allfound.extend(r)
print(f"  合计用时 {time.time()-t0:.1f}s")

print("\n=== 实测：扫描一个大网段（限制 512 地址）===")
t0 = time.time()
r = netscan.scan("10.50.192.0/18", port=8081, workers=128,
                 timeout=0.25, limit=512)
print(f"  结果 {r or '无'}  用时 {time.time()-t0:.1f}s")
print("  说明：limit 防止误扫巨大网段卡死")
