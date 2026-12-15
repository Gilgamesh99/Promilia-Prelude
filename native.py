"""Desktop shell integration for the local launcher."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

_dialog_lock = threading.Lock()


def default_data_dir():
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_DATA_HOME")
    return Path(base or Path.home() / ".local" / "share") / "PromiliaPrelude"


def browser_window(url):
    if not webbrowser.open(url, new=1):
        raise OSError("无法打开桌面窗口，请检查系统默认浏览器或安装 Microsoft Edge WebView2 Runtime。")


def app_window(url, directory, theme="light"):
    if sys.platform == "win32":
        root = Path(__file__).resolve().parent
        folder = root / ("window_runtime" if getattr(sys, "frozen", False) else "build/native-window")
        host = folder / "PreludeWindow.exe"
        if host.is_file():
            try:
                return subprocess.Popen([str(host), url + "/?window=desktop", str(directory / "Window"), theme],
                                        cwd=folder, close_fds=True)
            except OSError:
                import logging
                logging.exception("Could not start the native desktop window")
    browser_window(url)
    return None


def focus_window(pid):
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes
    user = ctypes.windll.user32
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    @callback
    def visit(handle, _):
        hwnd = wintypes.HWND(handle)
        owner = wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value != pid or not user.IsWindowVisible(hwnd):
            return True
        if user.IsIconic(hwnd):
            user.ShowWindowAsync(hwnd, 9)  # SW_RESTORE
        if not user.SetForegroundWindow(hwnd):
            user.FlashWindow(hwnd, True)
        # A second launch can reuse a window that already has focus.
        user.PostMessageW(hwnd, 0x8001, 0, 0)  # WM_APP + 1, PreludeWindow.WmReopen
        return False

    user.EnumWindows(visit, 0)


def open_folder(path):
    if not path or not Path(path).is_dir():
        raise ValueError("尚未找到这个目录，请先在资源与设置中定位。")
    if sys.platform == "win32":
        os.startfile(str(Path(path).resolve()))
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(Path(path).resolve())])


def open_external(url):
    if not isinstance(url, str) or len(url) > 4096 or any(ord(c) <= 32 for c in url):
        raise ValueError("外部链接格式无效。")
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or parsed.password is not None:
        raise ValueError("请选择有效的 HTTPS 网页。")
    if sys.platform == "win32":
        os.startfile(url)
    elif not webbrowser.open(url, new=2):
        raise OSError("未能打开默认浏览器。")


def _dialog(callback):
    import tkinter as tk
    from tkinter import filedialog
    with _dialog_lock:
        parent = tk.Tk()
        try:
            parent.withdraw()
            parent.attributes("-topmost", True)
            return callback(filedialog, parent)
        finally:
            parent.destroy()


def pick_folder(initial, title):
    initial_dir = initial if isinstance(initial, str) and Path(initial).is_dir() else str(Path.home())
    return _dialog(lambda dialog, parent: dialog.askdirectory(
        parent=parent, title=str(title or "选择目录")[:100], initialdir=initial_dir, mustexist=True)) or ""


def _save_as(name, title, write_to):
    suffix = Path(name).suffix.lower()
    dest = _dialog(lambda dialog, parent: dialog.asksaveasfilename(parent=parent, title=title,
        initialfile=name, defaultextension=suffix, filetypes=[(suffix[1:].upper(), "*" + suffix)]))
    if not dest:
        return False
    dest = Path(dest)
    tmp = tempfile.NamedTemporaryFile(mode="wb", delete=False, dir=dest.parent, prefix=".prelude-", suffix=".tmp")
    staging = Path(tmp.name)
    try:
        with tmp:
            write_to(tmp)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(staging, dest)
    finally:
        staging.unlink(missing_ok=True)
    return True


def export_file(name, content):
    if not isinstance(name, str) or not re.fullmatch(r"[\w .()\-]+\.(json|csv)", name, re.IGNORECASE):
        raise ValueError("请选择 JSON 或 CSV 文件名。")
    if not isinstance(content, str):
        raise ValueError("导出内容无效。")
    return _save_as(name, "导出到本机", lambda stream: stream.write(content.encode("utf-8")))


def export_image(path):
    def copy_to(stream):
        with path.open("rb") as source:
            shutil.copyfileobj(source, stream)
    return _save_as(path.name, "另存游戏原图", copy_to)


def reveal_image(path):
    if sys.platform == "win32":
        explorer = Path(os.environ["WINDIR"]) / "explorer.exe"
        subprocess.Popen([str(explorer), "/select,", str(path.resolve())])
    else:
        open_folder(path.parent)
