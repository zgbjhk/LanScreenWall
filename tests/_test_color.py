"""验证彩色/灰度：直接比较两种模式编码出来的 JPEG 内容差异。

不启动 GUI，直接调用编码函数，最快最准。
"""
import io
import os
import sys

ROOT = r"C:\Users\HP\Downloads\LanScreenWall"
sys.path.insert(0, ROOT)

from PIL import Image  # noqa: E402
import agent_gui as A  # noqa: E402


def color_ratio(jpeg_bytes):
    im = Image.open(io.BytesIO(jpeg_bytes)).convert("RGB")
    im = im.resize((120, 68))
    px = list(im.getdata())
    colored = sum(1 for r, g, b in px if abs(r - g) > 6 or abs(g - b) > 6)
    return colored / max(1, len(px))


print("=== 抓一帧真实屏幕 ===")
g = A.Grabber(width=1280)
raw, w, h = g.grab()
print(f"抓屏后端 {g.backend}  {w}x{h}")

print("\n=== 彩色编码 ===")
j_color = A.encode_jpeg(raw, w, h, 60, True)
r_c = color_ratio(j_color)
print(f"  大小 {len(j_color)} B   彩色像素占比 {r_c*100:.1f}%")

print("\n=== 灰度编码 ===")
j_gray = A.encode_jpeg(raw, w, h, 60, False)
r_g = color_ratio(j_gray)
print(f"  大小 {len(j_gray)} B   彩色像素占比 {r_g*100:.1f}%")

print("\n=== 判定 ===")
ok1 = r_c > 0.15
ok2 = r_g < 0.01
print(f"  彩色模式有彩色: {'OK' if ok1 else 'FAIL'} ({r_c*100:.1f}%)")
print(f"  灰度模式全灰  : {'OK' if ok2 else 'FAIL'} ({r_g*100:.1f}%)")
print(f"  灰度更省流量  : {'OK' if len(j_gray) < len(j_color) else '注意'} "
      f"({len(j_gray)/1024:.0f} KB vs {len(j_color)/1024:.0f} KB)")
g.close()
print("\n结果:", "PASS" if (ok1 and ok2) else "FAIL")
sys.exit(0 if (ok1 and ok2) else 1)
