# -*- coding: utf-8 -*-
"""界面状态持久化：记住窗口大小/位置、列数偏好、上次设置等。

存到 %LOCALAPPDATA%\\LanScreenWall\\settings.json
"""
import json
import os
import threading

_APP = "LanScreenWall"
_lock = threading.Lock()
_cache = None


def _path():
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    if not base:
        base = os.path.expanduser("~")
    d = os.path.join(base, _APP)
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        d = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(d, "settings.json")


def load():
    global _cache
    with _lock:
        if _cache is not None:
            return dict(_cache)
        data = {}
        try:
            with open(_path(), "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                data = {}
        except FileNotFoundError:
            pass
        except Exception:
            # 配置损坏就当作空配置，不能让程序起不来
            data = {}
        _cache = data
        return dict(data)


def get(key, default=None):
    return load().get(key, default)


def put(key, value):
    """写单个键（立即落盘，避免异常退出丢配置）。"""
    global _cache
    with _lock:
        data = dict(_cache) if _cache else {}
        data[key] = value
        _cache = data
        try:
            tmp = _path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, _path())
        except Exception:
            pass


def put_many(mapping):
    global _cache
    with _lock:
        data = dict(_cache) if _cache else {}
        data.update(mapping)
        _cache = data
        try:
            tmp = _path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, _path())
        except Exception:
            pass


def geometry_str(root, default="1280x800"):
    """把当前窗口尺寸+位置存成 Tk 的 geometry 字符串。"""
    try:
        if root.state() == "zoomed":
            return {"maximized": True}
        return {"geometry": f"{root.winfo_width()}x{root.winfo_height()}"
                            f"+{root.winfo_x()}+{root.winfo_y()}",
                "maximized": False}
    except Exception:
        return {"geometry": default, "maximized": False}
