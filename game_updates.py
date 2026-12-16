"""One background game transfer per installation. Never install a preload."""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import game
import game_install
import game_manifest as manifest
import game_transfer as transfer
from atomic_io import atomic_writer

_WORK = ".prelude-update"
_BLOB = re.compile(r"[a-f0-9]{32}(?:\.part)?")
_ACTIONS = {"check": "checking", "start": "planning", "clear": "clearing",
            "install": "installing", "recover": "recovering"}


class _Paused(Exception):
    pass


def _locations(settings, info):
    root = game._local_path(info.get("gameDir"))
    build = game._local_path(info.get("launcherDir"))
    if not root:
        # A crash may have left a previously discoverable installation incomplete.
        selected = game._local_path(settings.get("gameDir"))
        candidates = [selected] if selected else [g for g, _, _ in game._registrations() if g]
        if not selected:
            candidates.extend(game._common_roots())
        for parent in candidates:
            for path in (parent, parent / "AzurPromilia_Game"):
                if game._dir(path) and game_install.interrupted(path / _WORK):
                    return path, build, ""
    return root, build, info.get("version", "")


@contextmanager
def _exclusive(work):
    # Different Prelude data directories can still refer to one installation.
    transfer.directory(work)
    path = work / "update.lock"
    info = transfer.regular(path)
    with path.open("r+b" if info else "xb+") as stream:
        if not info or not info.st_size:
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
        except OSError as exc:
            raise ValueError("另一个窗口正在管理这个游戏目录，请稍后重试。") from exc
        yield


def _cache_bytes(work: Path, *, clear=False) -> int:
    if not game._dir(work):
        return 0
    total = 0
    for folder in (work / "indices", work / "files"):
        if not game._dir(folder):
            continue
        with os.scandir(folder) as entries:
            for entry in entries:
                if _BLOB.fullmatch(entry.name) and entry.is_file(follow_symlinks=False):
                    total += entry.stat(follow_symlinks=False).st_size
                    if clear:
                        path = folder / entry.name
                        if not game._dir(folder):
                            raise ValueError("缓存目录已变更，请重试。")
                        if transfer.regular(path):
                            path.unlink()
    if clear:
        marker = work / "task.json"
        if transfer.regular(marker):
            marker.unlink()
        return 0
    return total


def _changed_files(root, build, current, release, index, checkpoint):
    new = manifest.inventory(build, index, release.index)
    try:
        old = manifest.inventory(build, root / "_index" / current)
    except (ValueError, OSError):
        # A missing old inventory costs a local scan, never a full redownload or blind deletion.
        old = {}
    changes, parents = [], {}
    for key, item in new.items():
        checkpoint()
        if release.excludes(item.name):
            continue
        # Missing folders can contain thousands of new files. This snapshot is
        # only for planning. The installer checks every target again before writing.
        folder, _, leaf = item.name.rpartition("/")
        if folder not in parents:
            parent = root / folder
            if game._dir(parent):
                parents[folder] = parent
            elif parent.exists():
                raise ValueError("游戏目录包含不可用于更新的链接。")
            else:
                parents[folder] = None
        parent = parents[folder]
        if parent is None:
            changes.append(item)
            continue
        path = parent / leaf
        info = transfer.regular(path)
        previous = old.get(key)
        if info and info.st_size == item.size:
            if previous and (previous.md5, previous.size) == (item.md5, item.size):
                continue
            if transfer.matches(path, item, checkpoint):
                continue
        changes.append(item)
    obsolete = [entry for name, entry in old.items() if name not in new and not release.excludes(name)]
    return changes, obsolete


def _game_closed(build):
    if os.name != "nt":
        return
    # Include copies of the game started outside Prelude. Avoid matching unrelated launchers.
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = ("$ErrorActionPreference = 'Stop'; $all = Get-Process; "
              "foreach ($p in $all) { if ($p.Name -eq 'AzurPromilia' -or "
              "($p.Name -eq 'launcher' -and (!$p.Path -or $p.Path -eq $env:PRELUDE_LAUNCHER))) {exit 2} }; exit 0")
    exe = str(build / "launcher.exe") if build else ""
    try:
        result = subprocess.run([powershell, "-NoProfile", "-NonInteractive", "-Command", script],
                                env=os.environ | {"PRELUDE_LAUNCHER": exe}, timeout=12,
                                capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired as exc:
        raise ValueError("无法确认游戏是否已退出，请稍后重试。") from exc
    if result.returncode:
        raise ValueError("请退出游戏和官方启动器后重试。")


def _registration(root, release=None):
    """Keep the matching official registration in sync. Never create or redirect one."""
    if os.name != "nt":
        return
    import winreg
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\AzurPromilia", 0, winreg.KEY_READ | view) as parent:
                for i in range(winreg.QueryInfoKey(parent)[0]):
                    name = winreg.EnumKey(parent, i)
                    if not game._CHANNEL.fullmatch(name):
                        continue
                    with winreg.OpenKey(parent, name) as key:
                        if game._local_path(winreg.QueryValueEx(key, "Path")[0]) != root:
                            continue
                    if name.upper() != "35_C000":
                        raise ValueError("此安装属于其他游戏渠道，请使用对应的官方启动器。")
                    if release:
                        with winreg.OpenKey(parent, name, 0, winreg.KEY_SET_VALUE | view) as key:
                            winreg.SetValueEx(key, "VersionName", 0, winreg.REG_SZ, release.title)
                            winreg.SetValueEx(key, "Version", 0, winreg.REG_SZ, release.version)
                    return
        except FileNotFoundError:
            continue


class GameUpdates:
    def __init__(self, app):
        self.app = app
        self.lock = app.lock
        self.stop = threading.Event()
        self.thread = None
        self.operation = ""
        self.location = None
        self.closed = False

    def _bind(self, refresh=False):
        settings = self.app.store.settings()
        info = self.app.installation(settings, refresh)
        location = _locations(settings, info)
        if self.location != location:
            self.location = location
            self.root, self.build, self.current = location
            self.work = self.root / _WORK if self.root else None
            self.released = self.preload = self.target = None
            self.ready = False
            self.kind = self.error = ""
            self.checked = self.done = self.total = self.speed = self.cached = 0
            self.phase = "idle"
            if self.work and game._dir(self.work):
                self.cached = _cache_bytes(self.work)
        if self.work and game_install.interrupted(self.work):
            self.phase = "recovery"
        elif self.phase == "recovery":
            self.phase, self.error = "idle", ""

    def _status(self):
        available = not self.operation and self.phase != "recovery"
        free = 0
        if self.root:
            try:
                free = shutil.disk_usage(self.root).free
            except OSError:
                pass
        return {"current": self.current, "released": self.released.version if self.released else "",
                "preload": self.preload.version if self.preload else "", "checkedAt": self.checked,
                "kind": self.kind, "target": self.target.version if self.target else "",
                "phase": self.phase, "error": self.error, "busy": bool(self.operation),
                "free": free, "cached": self.cached, "done": self.done, "total": self.total, "speed": self.speed,
                "canStart": available and bool(self.target) and not self.ready,
                "canPause": self.operation == "start" and self.phase in ("planning", "downloading"),
                "canInstall": available and self.kind == "update" and self.ready and not self.app.running(),
                "canClear": available and bool(self.cached or self.ready)}

    def guard(self, *, changing=False):
        with self.lock:
            if changing:
                if self.operation:
                    raise ValueError("请等版本操作结束或暂停下载后再更改目录。")
                return
            if not self.operation:
                self._bind(refresh=True)
            if self.operation in ("install", "recover") or self.phase == "recovery":
                raise ValueError("请先完成游戏安装或恢复，再启动游戏或官方启动器。")

    def handle(self, action, payload):
        with self.lock:
            if self.closed:
                raise ValueError("启动器正在关闭。")
            if not self.operation:
                self._bind(refresh=action != "status")
            if action == "status":
                return self._status()
            if action == "pause" and self.operation == "start" and self.phase in ("planning", "downloading"):
                self.stop.set()
                self.phase = "pausing"
                return self._status()
            if action not in _ACTIONS:
                raise ValueError("无效的游戏更新操作。")
            if self.operation:
                if action == "check":
                    return self._status()
                raise ValueError("已有版本任务正在进行。")
            if (self.phase == "recovery") != (action == "recover"):
                raise ValueError("请检查是否需要恢复安装。")
            status = self._status()
            if action in ("start", "install"):
                if not self.target or payload.get("version") != self.target.version:
                    raise ValueError("游戏版本已变化，请重新检查。")
                if action == "start" and (not status["canStart"] or payload.get("kind") != self.kind):
                    raise ValueError("当前没有对应的下载任务。")
                if action == "install" and not status["canInstall"]:
                    raise ValueError("请先完成正式版下载并退出游戏。")
            if action == "clear" and not status["canClear"]:
                raise ValueError("没有可清理的更新缓存。")
            if action == "recover" and self.app.running():
                raise ValueError("请先退出游戏。")
            self.operation = action
            self.phase = _ACTIONS[action]
            self.error = ""
            self.stop.clear()
            self.thread = threading.Thread(target=self._run, name="game-update", daemon=False)
            try:
                self.thread.start()
            except RuntimeError:
                self.operation, self.phase, self.thread = "", "idle", None
                raise
            return self._status()

    def close(self):
        with self.lock:
            self.closed = True
            self.stop.set()
            thread = self.thread
        if thread:
            thread.join()

    def _checkpoint(self):
        if self.stop.is_set() and self.operation == "start":
            raise _Paused

    def _stage(self, phase):
        with self.lock:
            self._checkpoint()
            self.phase = phase
            self.done = self.total = self.speed = 0
            self._sample = (time.monotonic(), 0)

    def _progress(self, done, total):
        with self.lock:
            now = time.monotonic()
            before, count = self._sample
            if now - before >= 0.75:
                self.speed = max(0, int((done - count) / (now - before)))
                self._sample = now, done
            self.done, self.total = done, total

    def _check(self):
        if not self.root or not self.current:
            raise ValueError("未找到完整的游戏版本信息，请先定位或修复游戏。")
        if not self.build:
            raise ValueError("请在资源与设置中定位国服官方启动器。")
        _registration(self.root)
        released, preload = manifest.catalog(self.build)
        local = manifest.version_key(self.current)
        live = manifest.version_key(released.version)
        kind, target = "", None
        if live > local:
            kind, target = "update", released
        elif live == local and preload and manifest.version_key(preload.version) > live:
            kind, target = "preload", preload
        record = game._metadata(self.work / "task.json")
        resume = bool(target and record.get("index") == target.index.md5
                      and record.get("version") == target.version and record.get("base") == self.current)
        with self.lock:
            self.checked = int(time.time() * 1000)
            self.released, self.preload = released, preload
            self.kind, self.target = kind, target
            self.ready = (resume and record.get("ready") is True
                          and bool(game._file(self.work / "indices" / target.index.md5, manifest.MAX_INDEX))
                          and game._dir(self.work / "files"))
            self.done = self.total = 0
            if resume and all(type(record.get(k)) is int for k in ("done", "total")):
                self.total = max(0, record["total"])
                self.done = min(max(0, record["done"]), self.total)
            if self.operation == "check":
                self.phase = "ready" if self.ready else "paused" if resume else "idle"

    def _record(self, ready):
        if not self.target or not game._dir(self.work):
            return
        record = {"base": self.current, "version": self.target.version, "index": self.target.index.md5,
                  "done": self.done, "total": self.total, "ready": ready}
        with atomic_writer(self.work / "task.json") as out:
            out.write(json.dumps(record).encode("utf-8"))

    def _download(self, release):
        self._stage("planning")
        self._record(False)
        indices = transfer.directory(self.work / "indices")
        files = transfer.directory(self.work / "files")
        transfer.transfer([release.index], indices, release.servers, self._checkpoint, self._progress)
        changes, _ = _changed_files(self.root, self.build, self.current, release,
                                    indices / release.index.md5, self._checkpoint)
        payload = list({item.md5: item for item in changes}.values())
        self._stage("downloading")
        transfer.transfer(payload, files, release.servers, self._checkpoint, self._progress)
        with self.lock:
            self._checkpoint()
            self._record(True)
            self.phase, self.ready = "ready", True

    def _install(self, release):
        index = self.work / "indices" / release.index.md5
        self._stage("verifying")
        try:
            changes, obsolete = _changed_files(self.root, self.build, self.current, release, index, self._checkpoint)
            payload = list({item.md5: item for item in changes}.values())
            total = sum(item.size for item in payload)
            self._progress(0, total)

            def advance(amount):
                with self.lock:
                    self._progress(self.done + amount, total)

            def checked(item, info, valid):
                if not valid:
                    raise ValueError("部分缓存已变化，请重新下载缺失的文件。")

            transfer.verify_cache(payload, self.work / "files", self._checkpoint, checked, advance)
        except (ValueError, OSError):
            self.ready = False
            self._record(False)
            raise
        _game_closed(self.build)
        self._unchanged()
        self._stage("installing")
        game_install.install(self.root, self.work, changes, index, release.version, release.title,
                             self._progress, obsolete)
        with self.lock:
            self.current = release.version
            self.location = self.root, self.build, self.current
            self.phase, self.kind, self.target, self.ready = "installed", "", None, False
            self.app.discovery = None
        try:
            _registration(self.root, release)
            _cache_bytes(self.work, clear=True)
        except (OSError, ValueError):
            self.error = "游戏已更新，但未能同步官方版本记录或清理缓存，请检查目录权限。"

    def _unchanged(self):
        settings = self.app.store.settings()
        info = self.app.installation(settings, refresh=True)
        if not info.get("gameExe") or _locations(settings, info) != self.location:
            raise ValueError("游戏目录或版本已变化，请重新检查。")

    def _work(self):
        if self.operation == "check":
            self._check()
            return
        with _exclusive(self.work):
            if self.operation == "recover":
                _game_closed(self.build)
                game_install.recover(self.root, self.work)
                self.app.discovery = None
                self.phase = "idle"
                return
            if game_install.interrupted(self.work):
                raise ValueError("上次安装未完成，请先恢复安装。")
            if self.operation == "clear":
                _cache_bytes(self.work, clear=True)
                with self.lock:
                    self.phase, self.ready = "idle", False
                    self.done = self.total = 0
                return
            # Never rely on a previous web view, task file or cached release for permission to install.
            requested, kind = self.target, self.kind
            self._check()
            if (not self.target or self.kind != kind or self.target.version != requested.version
                    or self.target.index != requested.index):
                raise ValueError("官方版本信息已变化，请确认新版本后再操作。")
            self._unchanged()
            if self.operation == "start":
                try:
                    self._download(self.target)
                except _Paused:
                    self._record(False)
                    self.phase = "paused"
                except (OSError, ValueError):
                    # Keep the last byte count for the next run. Actual files are rechecked on resume.
                    try:
                        self._record(False)
                    except OSError:
                        pass
                    raise
            elif self.kind == "update" and self.ready:
                self._install(self.target)
            else:
                raise ValueError("未找到已下载的正式版，请重新检查。")

    def _run(self):
        try:
            self._work()
        except Exception as exc:
            if isinstance(exc, PermissionError):
                message = "无法写入游戏目录，请检查文件占用和目录权限。"
            elif isinstance(exc, (ValueError, OSError)):
                message = str(exc) or "无法访问游戏文件，请检查磁盘和目录权限。"
            else:
                logging.exception("Game update failed")
                message = "版本操作失败，请重新检查游戏安装。"
            with self.lock:
                self.phase, self.error = "error", message
                if self.operation == "check":
                    self.target, self.kind, self.ready = None, "", False
                    self.released = self.preload = None
        finally:
            try:
                if self.work:
                    self.cached = _cache_bytes(self.work)
                    if game_install.interrupted(self.work):
                        self.phase = "recovery"
            except OSError:
                pass
            with self.lock:
                self.speed = 0
                self.operation = ""
