"""把 web/index.html 生成内嵌模块 web_page.py（打包 exe 用）。

用 base64 内嵌，避免 HTML 里的引号/反斜杠破坏 Python 字面量。
"""
import base64
import io
import os
import textwrap

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
src = os.path.join(HERE, "web", "index.html")
dst = os.path.join(HERE, "web_page.py")

html = io.open(src, encoding="utf-8").read()
b64 = base64.b64encode(html.encode("utf-8")).decode("ascii")
wrapped = "\n".join(textwrap.wrap(b64, 100))

out = f'''# -*- coding: utf-8 -*-
"""网页界面：由 tools/gen_web_page.py 从 web/index.html 生成。

以 base64 保存，运行时解码。打包进 exe 后无需外部 web 目录。
"""

import base64

_B64 = """
{wrapped}
"""

INDEX_HTML = base64.b64decode("".join(_B64.split())).decode("utf-8")
'''
io.open(dst, "w", encoding="utf-8", newline="\n").write(out)
print(f"{dst}  {os.path.getsize(dst)} bytes")
