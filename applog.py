# -*- coding: utf-8 -*-
"""统一日志：把以前被静默吞掉的异常记录下来，方便排查问题。

日志位置：%LOCALAPPDATA%\\LanScreenWall\\logs\\app.log
超过 2MB 自动滚动，只保留最近一份备份。
"""
import os
import sys
import threading
import time
import traceback

_APP = "LanScreenWall"
_lock = threading.Lock()
_log_path = None
_enabled = True
_MAX_BYTES = 2 * 1024 * 1024


def log_dir():
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    if not base:
        base = os.path.expanduser("~")
    d = os.path.join(base, _APP, "logs")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        d = os.path.dirname(os.path.abspath(sys.argv[0] or "."))
    return d


def log_path():
    global _log_path
    if _log_path is None:
        _log_path = os.path.join(log_dir(), "app.log")
    return _log_path


def _rotate_if_needed(path):
    try:
        if os.path.getsize(path) > _MAX_BYTES:
            bak = path + ".1"
            try:
                if os.path.exists(bak):
                    os.remove(bak)
            except Exception:
                pass
            os.replace(path, bak)
    except OSError:
        pass


def _write(level, msg):
    if not _enabled:
        return
    path = log_path()
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{level}] {msg}\n"
    try:
        with _lock:
            _rotate_if_needed(path)
            with open(path, "a", encoding="utf-8", errors="replace") as f:
                f.write(line)
    except Exception:
        # 日志本身失败不能再抛异常，否则会掩盖真正的问题
        pass


def info(msg):
    _write("INFO", msg)


def warn(msg):
    _write("WARN", msg)


def error(msg, exc=None):
    """记录错误。exc 传 True 表示自动带上当前 traceback。"""
    if exc is True:
        tb = traceback.format_exc().strip().replace("\n", " | ")
        _write("ERROR", f"{msg} :: {tb}")
    elif exc is not None:
        _write("ERROR", f"{msg} :: {type(exc).__name__}: {exc}")
    else:
        _write("ERROR", msg)


def set_enabled(flag):
    global _enabled
    _enabled = bool(flag)


def tail(n=200):
    """读最近 n 行，供界面上“查看日志”用。"""
    try:
        with open(log_path(), "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        return "".join(lines[-n:])
    except FileNotFoundError:
        return "（还没有日志）"
    except Exception as e:
        return f"（读取日志失败：{e}）"


class guarded:
    """上下文管理器：把块内的异常记进日志，不再静默吞掉。

    用法：
        with guarded("渲染画面"):
            ...
    默认不向外抛（保持原有容错行为），只是不再悄悄失败。
    """

    def __init__(self, what, reraise=False, level="ERROR"):
        self.what = what
        self.reraise = reraise
        self.level = level

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc is None:
            return False
        detail = "".join(traceback.format_exception(exc_type, exc, tb))
        _write(self.level,
               f"{self.what} 失败 :: {detail.strip().replace(chr(10), ' | ')}")
        return not self.reraise
