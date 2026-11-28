"""验证断线重连：杀掉监看端 -> 采集端应持续重试 -> 重启监看端 -> 自动恢复推流。"""
import subprocess, sys, time, os, signal

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable

def run(name, args, out_file):
    f = open(out_file, "w", encoding="utf-8", errors="replace")
    p = subprocess.Popen([PY] + args, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT,
                         creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    return p, f

def tail(path, n=12):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = [l.rstrip() for l in f if l.strip()]
        return lines[-n:]
    except Exception as e:
        return [f"<读取失败 {e}>"]

print("== 阶段 1：启动监看端 + 采集端 ==")
viewer, vf = run("viewer", ["viewer.py", "--http-port", "9080", "--agent-port", "9081",
                            "--discover-port", "9082"], os.path.join(ROOT, "tests", "_t_viewer.log"))
time.sleep(2.5)
sharer, sf = run("sharer", ["sharer.py", "--server", "127.0.0.1", "--port", "9081",
                            "--name", "重连测试机", "--fps", "6"], os.path.join(ROOT, "tests", "_t_sharer.log"))
time.sleep(6)
print("采集端输出:")
for l in tail(os.path.join(ROOT, "tests", "_t_sharer.log"), 6):
    print("   ", l)
connected_first = any("已连接" in l for l in tail(os.path.join(ROOT, "tests", "_t_sharer.log"), 30))
print("首次连接成功:", "PASS" if connected_first else "FAIL")

print("\n== 阶段 2：杀掉监看端，观察采集端重试 ==")
viewer.send_signal(signal.CTRL_BREAK_EVENT)
viewer.kill()
viewer.wait()
time.sleep(5)
lines = tail(os.path.join(ROOT, "tests", "_t_sharer.log"), 8)
for l in lines:
    print("   ", l)
retrying = any("重连" in l or "断开" in l for l in lines)
print("检测到断线并重试:", "PASS" if retrying else "FAIL")

print("\n== 阶段 3：重启监看端，观察自动恢复 ==")
viewer2, vf2 = run("viewer2", ["viewer.py", "--http-port", "9080", "--agent-port", "9081",
                               "--discover-port", "9092"], os.path.join(ROOT, "tests", "_t_viewer2.log"))
time.sleep(14)
lines2 = tail(os.path.join(ROOT, "tests", "_t_sharer.log"), 8)
for l in lines2:
    print("   ", l)
recovered = any("已连接" in l for l in lines2[-6:])
print("自动重连成功:", "PASS" if recovered else "FAIL")

print("\n== 服务端日志 ==")
for l in tail(os.path.join(ROOT, "tests", "_t_viewer2.log"), 6):
    print("   ", l)

sharer.kill(); viewer2.kill()
vf.close(); sf.close(); vf2.close()
ok = connected_first and retrying and recovered
print("\n重连测试结果:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
