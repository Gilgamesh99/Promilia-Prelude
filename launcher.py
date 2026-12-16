"""Promilia Prelude desktop launcher. Run with Python 3.10+ or the portable EXE."""

import argparse
import ctypes
import json
import logging
import os
import re
import secrets
import sys
import tempfile
import threading
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

import native
from application import Application, VERSION
from local_server import LocalServer


@contextmanager
def instance_lock(directory):
    # File locking survives crashes and prevents two processes timing the same session.
    with (directory / "instance.lock").open("a+b") as stream:
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True


def existing_url(port_file, *, offline=False):
    # A second click can arrive while the first instance is still opening SQLite.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(24):
        try:
            port = int(port_file.read_text(encoding="ascii"))
            if 0 < port < 65536:
                url = "http://127.0.0.1:" + str(port)
                with opener.open(url + "/health", timeout=0.75) as response:
                    health = json.load(response)
                    if health.get("app") == "promilia-prelude":
                        if offline and not health.get("offline"):
                            raise RuntimeError("请先完全退出正在运行的星原序曲，再以离线模式启动。")
                        if os.name == "nt" and isinstance(health.get("pid"), int) and health["pid"] > 0:
                            ctypes.windll.user32.AllowSetForegroundWindow(health["pid"])
                        return url
        except (OSError, ValueError):
            pass
        time.sleep(0.2)
    raise OSError("另一个星原序曲窗口正在启动，请稍后重试。")


def activate_existing(url):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url + "/", timeout=3) as page:
        key = re.search(rb'<meta name="prelude-key" content="([A-Za-z0-9_-]+)"', page.read(65536))
    if key is None:
        raise OSError("已有启动器窗口的连接已失效。")
    request = urllib.request.Request(url + "/api", data=b'{"action":"window.open"}',
        headers={"Content-Type": "application/json", "X-Prelude-Key": key[1].decode("ascii")})
    with opener.open(request, timeout=8) as response:
        if not json.load(response).get("ok"):
            raise OSError("未能激活已有窗口。")


def check_temp(path):
    # On Windows, tempfile may treat a denied creation in an existing folder
    # as a name collision and retry indefinitely. Make exactly one attempt.
    probe = path / ("prelude-" + secrets.token_hex(12))
    probe.mkdir()
    try:
        sample = probe / "write.tmp"
        sample.touch(exist_ok=False)
        sample.unlink()
    finally:
        probe.rmdir()


def prepare_temp(directory):
    """Keep a broken Windows temp path out of SQLite, WebView2 and child tools."""
    if sys.platform != "win32":
        return
    for value in {os.environ.get("TMP"), os.environ.get("TEMP")}:
        try:
            if value and Path(value).is_absolute():
                check_temp(Path(value))
                continue
        except (OSError, ValueError):
            pass
        fallback = directory / "Temp"
        fallback.mkdir(exist_ok=True)
        check_temp(fallback)
        os.environ["TEMP"] = os.environ["TMP"] = tempfile.tempdir = str(fallback)
        return


def main():
    parser = argparse.ArgumentParser(description="星原序曲 · Promilia Prelude")
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--data-dir", type=Path, default=native.default_data_dir(), help="本机数据目录")
    parser.add_argument("--no-browser", action="store_true", help="仅启动本地服务，向终端输出地址")
    parser.add_argument("--offline", action="store_true", help="本次不联网获取新闻、官网背景或游戏版本与更新")
    args = parser.parse_args()
    if os.name == "nt" and getattr(sys, "frozen", False):
        # Keep bundled DLLs available to Python without changing the search path of the game or browser.
        bundled_libraries = os.add_dll_directory(sys._MEIPASS)
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    directory = args.data_dir.expanduser().resolve()
    directory.mkdir(parents=True, exist_ok=True)
    prepare_temp(directory)
    logging.basicConfig(filename=directory / "prelude.log", encoding="utf-8", level=logging.WARNING,
                        format="%(asctime)s %(levelname)s %(message)s")
    port_file = directory / "instance.port"
    with instance_lock(directory) as owner:
        if not owner:
            url = existing_url(port_file, offline=args.offline)
            if args.no_browser:
                if sys.stdout:
                    print(url, flush=True)
            else:
                activate_existing(url)
            return
        app = Application(directory, offline=args.offline)
        with LocalServer(app, Path(__file__).resolve().parent / "web") as server:
            port_file.write_text(str(server.server_port), encoding="ascii")
            try:
                if args.no_browser:
                    if sys.stdout:
                        print(server.url, flush=True)
                else:
                    server.open_window()
                    threading.Thread(target=server.watch_windows, daemon=True, name="desktop-windows").start()
                server.serve_forever(poll_interval=0.3)
            except KeyboardInterrupt:
                pass
            finally:
                app.updates.close()
                port_file.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        logging.exception("Launcher could not start")
        if sys.stderr:
            print(str(error), file=sys.stderr)
        elif os.name == "nt":
            ctypes.windll.user32.MessageBoxW(None, str(error), "星原序曲", 0x10)
        sys.exit(1)
