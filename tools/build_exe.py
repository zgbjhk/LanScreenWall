# -*- coding: utf-8 -*-
"""一键打包：生成【监控端】和【被控端】两个独立程序。

用法（在项目根目录）：
    python tools/build_exe.py

产物：
    dist/监控端/局域网屏幕墙-监控端.exe     + 同目录依赖文件
    dist/被控端/局域网屏幕墙-被控端.exe     + 同目录依赖文件

为什么用 onedir 而不是 onefile：
    onefile 每次启动都要把自身解包到临时目录，在部分 Windows 环境
    （例如带特殊 ACL 或只读属性的 Downloads 目录）会因为无法创建
    临时目录而报 "Could not create temporary directory!" 直接退出。
    onedir 不需要解包，启动更快、更稳定，双击 exe 即可运行。
    分发时把整个文件夹一起复制过去。
"""
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(HERE, "build_tmp")
DIST = os.path.join(HERE, "dist")

TARGETS = [
    ("监控端", "局域网屏幕墙-监控端", "monitor_gui.py",
     ["viewer.py", "web_page.py", "netinfo.py", "applog.py", "single.py",
      "settings.py"]),
    ("被控端", "局域网屏幕墙-被控端", "agent_gui.py",
     ["netinfo.py", "netscan.py", "applog.py", "single.py", "settings.py"]),
]


def run(cmd):
    print("  $", " ".join(cmd[:8]), "…")
    p = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if p.returncode != 0:
        print(p.stdout[-4000:])
        print(p.stderr[-4000:])
        raise SystemExit(f"打包失败：{cmd[0]} 返回 {p.returncode}")
    return p


def main():
    print("[1/3] 生成内嵌网页 …")
    run([sys.executable, os.path.join("tools", "gen_web_page.py")])

    os.makedirs(DIST, exist_ok=True)
    for folder, name, script, modules in TARGETS:
        print(f"\n[2/3] 打包 {name} …")
        out_dir = os.path.join(DIST, folder)
        shutil.rmtree(out_dir, ignore_errors=True)
        # PyInstaller 要求 distpath 已存在，否则会静默不产出
        os.makedirs(out_dir, exist_ok=True)
        cmd = [
            sys.executable, "-m", "PyInstaller",
            "--noconfirm", "--clean",
            "--onedir",                  # 关键：不依赖临时解包
            "--windowed",                # 不弹黑框控制台
            f"--name={name}",
            f"--distpath={out_dir}",
            f"--workpath={BUILD}",
            f"--specpath={BUILD}",
            "--noupx",
            "--collect-submodules=PIL",
            "--exclude-module=numpy",
            "--exclude-module=dxcam",
            "--exclude-module=scipy",
            "--exclude-module=matplotlib",
            "--exclude-module=pandas",
            "--exclude-module=pytest",
        ]
        for mod in modules:
            cmd.append(f"--hidden-import={mod[:-3]}")
            cmd.append(f"--add-data={os.path.join(HERE, mod)}{os.pathsep}.")
        cmd.append(script)
        run(cmd)

    # 3. 报告 + 生成启动说明
    print("\n[3/3] 完成")
    readme = [
        "【局域网屏幕墙】使用说明",
        "",
        "两个文件夹，各对应一种角色：",
        "",
        "  监控端\\局域网屏幕墙-监控端.exe",
        "      放在你要看屏幕的那台电脑上。双击运行，点【开始监控】。",
        "      首次运行如弹防火墙提示，务必点【允许访问】。",
        "",
        "  被控端\\局域网屏幕墙-被控端.exe",
        "      放在每台要共享屏幕的电脑上。双击运行，点【开始共享屏幕】。",
        "      它会自动找到监控端，不用填 IP。",
        "",
        "注意：exe 必须和它同文件夹里的其他文件放在一起，不能单独拷走。",
        "      分发时把整个文件夹一起复制。",
        "",
        "详细说明见 EXE使用说明.md",
    ]
    with open(os.path.join(DIST, "使用说明.txt"), "w", encoding="utf-8-sig") as f:
        f.write("\r\n".join(readme))

    for folder, name, _, _ in TARGETS:
        # onedir 的产物是 dist/<folder>/<name>/<name>.exe
        exe = os.path.join(DIST, folder, name, name + ".exe")
        if os.path.exists(exe):
            size = sum(os.path.getsize(os.path.join(dp, fn))
                       for dp, _, fns in os.walk(os.path.dirname(exe))
                       for fn in fns)
            print(f"  [OK] dist/{folder}/{name}/  "
                  f"({size / 1048576:.1f} MB 总计)")
        else:
            print(f"  [X]  缺少 {exe}")

    shutil.rmtree(BUILD, ignore_errors=True)


if __name__ == "__main__":
    main()
