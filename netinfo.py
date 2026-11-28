# -*- coding: utf-8 -*-
"""网卡与子网工具：读取真实掩码，算出正确的广播地址。

Windows 下通过 `ipconfig` 解析（无需第三方库，也不依赖 WMI）。
"""
import ipaddress
import re
import socket
import subprocess
import sys


def _parse_ipconfig():
    """返回 [(描述, ip, mask, gateway), ...]，只含已配置 IPv4 的网卡。"""
    out = []
    try:
        raw = subprocess.run(["ipconfig"], capture_output=True,
                             timeout=8).stdout
    except Exception:
        return out
    for enc in ("gbk", "utf-8", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except Exception:
            continue
    else:
        return out

    cur_name, cur_ip, cur_mask, cur_gw = None, None, None, None

    def flush():
        if cur_ip and cur_mask:
            out.append((cur_name, cur_ip, cur_mask, cur_gw))

    for line in text.splitlines():
        ls = line.strip()
        if not ls:
            continue
        # 网卡标题行：如 "Ethernet adapter 以太网:" / "无线局域网适配器 WLAN:"
        # 注意 "Connection-specific DNS Suffix  . : " 也以冒号结尾但不是标题，
        # 靠"必须含 adapter/适配器"或"不含点号"来区分。
        is_header = (
            ls.endswith(":")
            and not re.search(r"\d+\.\d+\.\d+\.\d+", ls)
            and (re.search(r"(adapter|适配器|网络连接|Network Bridge)", ls, re.I)
                 or ("." not in ls))
        )
        if is_header:
            flush()
            cur_name, cur_ip, cur_mask, cur_gw = ls[:-1].strip(), None, None, None
            continue
        if ":" not in ls or "." not in ls:
            continue
        key, _, val = ls.partition(":")
        key, val = key.strip(), val.strip()
        # 兼容中英文
        if re.search(r"(IPv4)", key, re.I):
            m = re.search(r"\d+\.\d+\.\d+\.\d+", val)
            if m:
                cur_ip = m.group()
        elif re.search(r"(Subnet Mask|子网掩码)", key, re.I):
            m = re.search(r"\d+\.\d+\.\d+\.\d+", val)
            if m:
                cur_mask = m.group()
        elif re.search(r"(Default Gateway|默认网关)", key, re.I):
            m = re.search(r"\d+\.\d+\.\d+\.\d+", val)
            if m:
                cur_gw = m.group()
    flush()
    return out


def local_interfaces():
    """返回 [(name, ip, mask, broadcast, network), ...]。

    优先用 ipconfig 拿真实掩码；失败则退回 /24。
    """
    res = []
    seen = set()
    for name, ip, mask, gw in _parse_ipconfig():
        if ip.startswith("127.") or ip.startswith("169.254."):
            continue
        try:
            iface = ipaddress.ip_interface(f"{ip}/{mask}")
        except Exception:
            continue
        if iface.ip in seen:
            continue
        seen.add(iface.ip)
        res.append({
            "name": name or "?",
            "ip": str(iface.ip),
            "mask": str(iface.netmask),
            "broadcast": str(iface.network.broadcast_address),
            "network": str(iface.network),
            "prefix": iface.network.prefixlen,
            "hosts": iface.network.num_addresses,
            "gateway": gw,
            "virtual": bool(re.search(r"(VMware|VirtualBox|Hyper-V|vEthernet|Loopback|Bluetooth)",
                                      name or "", re.I)),
        })

    # ipconfig 不可用时退回：用默认出口 IP 按 /24
    if not res:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            iface = ipaddress.ip_interface(f"{ip}/24")
            res.append({
                "name": "默认网卡", "ip": str(iface.ip),
                "mask": "255.255.255.0",
                "broadcast": str(iface.network.broadcast_address),
                "network": str(iface.network), "prefix": 24,
                "hosts": 256, "gateway": None, "virtual": False,
            })
        except Exception:
            pass
    return res


def primary_interface():
    """返回默认出口所在的网卡（优先非虚拟网卡）。"""
    ifs = local_interfaces()
    if not ifs:
        return None
    real = [i for i in ifs if not i["virtual"]]
    if real:
        # 有多张实体网卡时，优先有网关的那张
        with_gw = [i for i in real if i["gateway"]]
        return (with_gw or real)[0]
    return ifs[0]


if __name__ == "__main__":
    print("网卡列表：")
    for i in local_interfaces():
        print(f"  {i['name']}")
        print(f"     IP      {i['ip']}/{i['prefix']}")
        print(f"     掩码    {i['mask']}")
        print(f"     网络    {i['network']}")
        print(f"     广播    {i['broadcast']}")
        print(f"     主机数  {i['hosts']}")
        print(f"     网关    {i['gateway']}")
        print(f"     虚拟    {i['virtual']}")
    p = primary_interface()
    print("\n主网卡:", p["name"] if p else "无", "->", p["broadcast"] if p else "")
