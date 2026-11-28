# -*- coding: utf-8 -*-
"""网段扫描：当广播被 VLAN 隔离时，用 TCP 直连逐个探测监控端。

只扫很小范围（指定网段），并发探测，几秒完成。
"""
import ipaddress
import json
import socket
import threading
import time


def _probe(ip, port, timeout, out):
    """TCP 能连上就认为该地址有服务在跑。

    监控端的采集端口会等客户端先发 hello，所以这里连上后主动发一行
    合法握手，收到响应再确认；收不到响应也先把地址记下来（宁多勿漏）。
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    connected = False
    try:
        s.connect((ip, port))
        connected = True
        hello = {"type": "hello", "app": "LanScreenWall", "name": "scan-probe",
                 "host": "scan", "os": "scan", "token": ""}
        s.sendall((json.dumps(hello) + "\n").encode("utf-8"))
        s.settimeout(1.0)
        try:
            data = s.recv(512)
            if data and (b"welcome" in data or b"LanScreenWall" in data):
                with_lock(out, ip)
        except Exception:
            pass
    except Exception:
        pass
    finally:
        try:
            s.close()
        except Exception:
            pass
        if connected:
            with_lock(out, ip)


def with_lock(out, ip):
    if ip not in out:
        out.append(ip)


def scan(network, port=8081, timeout=0.35, workers=64, progress=None,
         limit=4096, prefer_near=None):
    """扫描一个网段内的所有地址，返回可能运行监控端的 IP 列表。

    network:   如 "10.50.195.0/24" 或 "10.50.192.0/18"
    limit:     最多扫描多少个地址，防止误填巨大网段卡死
    prefer_near: 从这个 IP 附近开始扫（大网段时先扫离自己近的）
    """
    try:
        net = ipaddress.ip_network(network, strict=False)
    except Exception:
        return []

    all_hosts = [str(h) for h in net.hosts()]
    if not all_hosts:
        return []

    # 大网段：从离本机最近的地址开始，而不是网段开头
    if prefer_near and len(all_hosts) > limit:
        try:
            base = int(ipaddress.ip_address(prefer_near))
            all_hosts.sort(key=lambda h: abs(int(ipaddress.ip_address(h)) - base))
        except Exception:
            pass
    hosts = all_hosts[:limit]

    out = []
    lock = threading.Lock()
    idx = [0]
    total = len(hosts)
    done = [0]

    def worker():
        while True:
            with lock:
                if idx[0] >= total:
                    return
                ip = hosts[idx[0]]
                idx[0] += 1
            _probe(ip, port, timeout, out)
            with lock:
                done[0] += 1
                if progress and done[0] % 64 == 0:
                    progress(done[0], total)

    threads = [threading.Thread(target=worker, daemon=True)
               for _ in range(min(workers, total))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return sorted(set(out))


if __name__ == "__main__":
    import sys
    net = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.0/30"
    t0 = time.time()
    found = scan(net, port=8081)
    print(f"扫描 {net} -> {found}  用时 {time.time()-t0:.1f}s")
