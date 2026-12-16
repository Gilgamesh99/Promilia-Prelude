"""Local Windows integration for the official CN Azur Promilia installation."""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import stat
import struct
import subprocess
import threading
import zlib
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

_GAME = "AzurPromilia.exe"
_GAME_FOLDER = "AzurPromilia_Game"
_DATA = "AzurPromilia_Data"
_VERSION = re.compile(r"[0-9]{1,8}(?:\.[0-9]{1,8}){1,4}")
_CHANNEL = re.compile(r"35_C[0-9A-Z]+", re.I)
_IMAGES = {".png", ".jpg", ".jpeg", ".webp"}
_MAX_IMAGE = 128 * 1024 * 1024
_shots_lock = threading.Lock()
_shot_paths: dict[str, Path] = {}


def _local_path(value) -> Path | None:
    if not isinstance(value, str) or not value.strip() or len(value) > 32767:
        return None
    return _cached_path(value) if len(value) <= 1024 else _parsed_path(value)


def _parsed_path(value: str) -> Path | None:
    """Cache syntax only. All filesystem checks must still run for each access."""
    text = value.strip()
    if text.startswith(("\\", "//")) or any(ord(c) < 32 for c in text):
        return None
    path = Path(text)
    if not path.is_absolute() or ".." in path.parts:
        return None
    if os.name == "nt" and (not re.fullmatch(r"[A-Za-z]:", path.drive) or any(
        part.endswith((".", " ")) or re.search(r'[<>:"|?*]', part) or Path(part).is_reserved()
        for part in path.parts[1:]
    )):
        return None
    return path


_cached_path = lru_cache(maxsize=2048)(_parsed_path)


def _plain(path: Path | None):
    """lstat each component so Windows junctions and other redirections stay outside."""
    if path is None:
        return None
    try:
        for part in (*reversed(path.parents), path):
            info = part.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                return None
        return info
    except (OSError, ValueError):
        return None


def _dir(path: Path | None) -> bool:
    info = _plain(path)
    return bool(info and stat.S_ISDIR(info.st_mode))


def _file(path: Path, maximum: int | None = None):
    info = _plain(path)
    return info if info and _regular(info, maximum) else None


def _regular(info, maximum):
    return (stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size > 0
            and not (getattr(info, "st_file_attributes", 0) & 0x400)
            and (maximum is None or info.st_size <= maximum))


def _identity(info) -> tuple[int, ...]:
    # CPython on Windows can expose different st_ctime values via lstat and fstat.
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _small(path: Path, limit: int = 65536) -> bytes:
    info = _file(path, limit)
    if info:
        try:
            with path.open("rb") as stream:
                if _identity(os.fstat(stream.fileno())) == _identity(info):
                    data = stream.read(limit + 1)
                    if len(data) == info.st_size:
                        return data
        except OSError:
            pass
    return b""


def _metadata(path: Path) -> dict:
    try:
        result = json.loads(_small(path).decode("utf-8-sig"))
        return result if isinstance(result, dict) else {}
    except (ValueError, RecursionError):
        return {}


def _version(value) -> str:
    return value if isinstance(value, str) and _VERSION.fullmatch(value) else ""


def _registrations() -> list[tuple[Path | None, Path | None, str]]:
    """Pair per-user game locations with same-channel launcher uninstall records."""
    if os.name != "nt":
        return []
    import winreg

    def entries(hive, key, view, prefix):
        try:
            with winreg.OpenKey(hive, key, 0, winreg.KEY_READ | view) as base:
                for index in range(winreg.QueryInfoKey(base)[0]):
                    name = winreg.EnumKey(base, index)
                    channel = name[len(prefix):].upper()
                    if name[:len(prefix)].lower() == prefix.lower() and _CHANNEL.fullmatch(channel):
                        try:
                            with winreg.OpenKey(base, name) as sub:
                                yield channel, sub
                        except OSError:
                            continue
        except OSError:
            return

    def text(key, name):
        try:
            value, kind = winreg.QueryValueEx(key, name)
            return value if kind == winreg.REG_SZ and isinstance(value, str) else ""
        except OSError:
            return ""

    games = {}
    launchers = []
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        for channel, key in entries(winreg.HKEY_CURRENT_USER, r"SOFTWARE\AzurPromilia", view, ""):
            path = _local_path(text(key, "Path"))
            if path and text(key, "Exe").casefold() in ("", _GAME.casefold()):
                games.setdefault(channel, path)
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            branch = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
            for channel, key in entries(hive, branch, view, "AzurPromilia_"):
                root = _local_path(text(key, "InstallLocation"))
                if root:
                    launchers.append((channel, root, _version(text(key, "DisplayVersion"))))
    result = [(games.get(channel), root, active) for channel, root, active in launchers]
    result.extend((path, None, "") for path in games.values())
    return list(dict.fromkeys(result))


def _common_roots():
    if os.name != "nt":
        return
    for key in ("ProgramFiles", "ProgramFiles(x86)"):
        folder = _local_path(os.environ.get(key))
        if folder:
            yield folder / "AzurPromilia"
    kernel = ctypes.windll.kernel32
    drives = kernel.GetLogicalDrives()
    for index in range(26):
        drive = f"{chr(65 + index)}:\\"
        if (drives >> index) & 1 and kernel.GetDriveTypeW(drive) == 3:
            yield Path(drive) / "Game" / "AzurPromilia"
            yield Path(drive) / "Games" / "AzurPromilia"


def _windows_exe(exe: Path) -> bool:
    """Recognize a PE executable image by its DOS, COFF and optional headers."""
    info = _file(exe)
    if not info or info.st_size < 90:
        return False
    try:
        with exe.open("rb") as stream:
            if _identity(os.fstat(stream.fileno())) != _identity(info):
                return False
            dos = stream.read(64)
            if len(dos) != 64 or dos[:2] != b"MZ":
                return False
            offset = int.from_bytes(dos[60:64], "little")
            if not 64 <= offset <= info.st_size - 26:
                return False
            stream.seek(offset)
            header = stream.read(26)
            if len(header) != 26 or header[:4] != b"PE\0\0":
                return False
            machine, sections, _, _, _, optional_size, flags, magic = struct.unpack("<HHIIIHHH", header[4:])
            return bool(machine and sections and optional_size >= 2 and offset + 24 + optional_size <= info.st_size
                        and flags & 0x0002 and not flags & 0x2000 and magic in (0x10b, 0x20b))
    except (OSError, ValueError):
        return False


def _game_at(folder: Path | None) -> Path | None:
    if not _dir(folder):
        return None
    for game in (folder, folder / _GAME_FOLDER):
        data = game / _DATA
        exe = game / _GAME
        if not _dir(data) or not _windows_exe(exe):
            continue
        product_file = data / "app.info"
        if _plain(product_file):
            product = _small(product_file, 1024).decode("utf-8-sig", errors="replace").splitlines()
            if [line.strip().casefold() for line in product] != ["manjuu", "azurpromilia"]:
                continue
        elif not (_file(game / "UnityPlayer.dll") and _file(game / "GameAssembly.dll")):
            continue
        return exe
    return None


def _launcher_at(folder: Path | None, active: str) -> Path | None:
    if not _dir(folder):
        return None

    def entry(build: Path) -> Path | None:
        exe = build / "launcher.exe"
        if (_file(build / "resources" / "app.asar") and _file(build / "res" / "app_config.dat")
                and _windows_exe(exe)):
            return exe
        return None

    direct = entry(folder)
    if direct or _version(folder.name):
        return direct
    if active and (exe := entry(folder / active)):
        return exe
    try:
        builds = sorted((p for p in folder.iterdir() if _version(p.name) and p.name != active),
                        key=lambda p: tuple(map(int, p.name.split("."))), reverse=True)
    except OSError:
        return None
    return next((exe for build in builds if (exe := entry(build))), None)


def _selected(settings: dict, key: str) -> bool:
    value = settings.get(key)
    return value is not None and (not isinstance(value, str) or bool(value.strip()))


def _programs(settings: dict) -> tuple[Path | None, Path | None]:
    game_dir = _local_path(settings.get("gameDir"))
    launcher_dir = _local_path(settings.get("launcherDir"))
    if _selected(settings, "gameDir") and _selected(settings, "launcherDir") and (
            not launcher_dir or _version(launcher_dir.name)):
        return _game_at(game_dir), _launcher_at(launcher_dir, "")
    records = _registrations()
    root = launcher_dir.parent if launcher_dir and _version(launcher_dir.name) else launcher_dir
    versions = {r: version for _, r, version in records if r and version}
    game_locations = []
    launcher_locations = []
    if root:
        game_locations.extend(g for g, r, _ in records if r == root and g)
        game_locations.append(root)
    if game_dir:
        launcher_locations.extend(r for g, r, _ in records if g == game_dir and r)
        launcher_locations.extend([game_dir, game_dir.parent] if game_dir.name.casefold() == _GAME_FOLDER.casefold()
                                  else [game_dir])
    for game, registered_root, _ in records:
        game_locations.extend((game, registered_root))
        launcher_locations.extend((registered_root, game.parent if game and game.name.casefold() == _GAME_FOLDER.casefold() else None))
    game_locations = [game_dir] if _selected(settings, "gameDir") else game_locations
    launcher_locations = [launcher_dir] if _selected(settings, "launcherDir") else launcher_locations
    game_exe = next((exe for p in dict.fromkeys(game_locations) if p and (exe := _game_at(p))), None)
    launcher_exe = next((exe for p in dict.fromkeys(launcher_locations) if p and (exe := _launcher_at(p, versions.get(p, "")))), None)
    need_game = not game_exe and not _selected(settings, "gameDir")
    need_launcher = not launcher_exe and not _selected(settings, "launcherDir")
    if need_game or need_launcher:
        for p in _common_roots():
            if need_game and not game_exe:
                game_exe = _game_at(p)
            if need_launcher and not launcher_exe:
                launcher_exe = _launcher_at(p, versions.get(p, ""))
            if (game_exe or not need_game) and (launcher_exe or not need_launcher):
                break
    return game_exe, launcher_exe


def _gallery(settings: dict, game: Path | None) -> Path | None:
    if _selected(settings, "screenshotDir"):
        return _local_path(settings.get("screenshotDir"))
    root = Path.home() / "Pictures" / "LSXY_PHOTO"
    if game:
        entries = _metadata(game.parent / "_index" / "paths").get("screenshot")
        for entry in entries if isinstance(entries, list) else ():
            raw = entry.get("path") if isinstance(entry, dict) else None
            if isinstance(raw, str):
                parts = raw.replace("\\", "/").split("/")
                if parts[:3] == ["{user}", "Pictures", "LSXY_PHOTO"] and all(
                    part and part not in (".", "..") and not re.search(r'[<>:"|?*]', part)
                    for part in parts[3:]
                ):
                    return _local_path(str(root.joinpath(*parts[3:]))) or root
    return root


def _photo_folder(settings: dict) -> Path | None:
    game = None if _selected(settings, "screenshotDir") else _programs(settings)[0]
    return _gallery(settings, game)


def _container(stream, ext: str, size: int) -> bool:
    """Validate image framing and dimensions without decoding large pixel buffers."""
    head = stream.read(32)
    if ext == ".png":
        if (len(head) < 29 or head[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
                or not all(struct.unpack(">II", head[16:24])) or head[26:28] != b"\0\0"
                or head[28] not in (0, 1)):
            return False
        stream.seek(29)
        if int.from_bytes(stream.read(4), "big") != zlib.crc32(head[12:29]):
            return False
        offset = 33
        compression = b""
        while offset + 12 <= size:
            stream.seek(offset)
            length, kind = struct.unpack(">I4s", stream.read(8))
            offset += 12 + length
            if offset > size:
                return False
            if kind == b"IDAT" and len(compression) < 2:
                compression += stream.read(min(length, 2 - len(compression)))
            if kind == b"IEND":
                # PNG specifies a zlib/deflate stream, with no preset dictionary.
                return (len(compression) == 2 and compression[0] & 15 == 8 and not compression[1] & 32
                        and int.from_bytes(compression, "big") % 31 == 0 and length == 0
                        and offset == size and stream.read(4) == b"\xaeB\x60\x82")
        return False
    if ext in (".jpg", ".jpeg"):
        if not head.startswith(b"\xff\xd8\xff"):
            return False
        stream.seek(-2, os.SEEK_END)
        if stream.read(2) != b"\xff\xd9":
            return False
        stream.seek(2)
        dimensions = False
        while stream.tell() < size - 2:
            if stream.read(1) != b"\xff":
                return False
            marker = stream.read(1)
            while marker == b"\xff":
                marker = stream.read(1)
            if not marker:
                return False
            length = int.from_bytes(stream.read(2), "big")
            end = stream.tell() + length - 2
            if length < 2 or end > size - 2:
                return False
            if marker[0] in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                if length < 8:
                    return False
                dimensions = all(struct.unpack(">HH", stream.read(5)[1:]))
            if marker == b"\xda":
                return dimensions and length >= 6 and end < size - 2
            stream.seek(end)
        return False
    if ext == ".webp" and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        if int.from_bytes(head[4:8], "little") + 8 != size:
            return False
        offset = 12
        picture = False
        while offset + 8 <= size:
            stream.seek(offset)
            kind, length = struct.unpack("<4sI", stream.read(8))
            if kind == b"VP8 " and length >= 10:
                frame = stream.read(10)
                picture = frame[3:6] == b"\x9d\x01\x2a" and all(v & 0x3fff for v in struct.unpack("<HH", frame[6:]))
            elif kind == b"VP8L" and length >= 5:
                picture = stream.read(1) == b"\x2f"
            offset += 8 + length + (length & 1)
        return picture and offset == size
    return False


@lru_cache(maxsize=8192)
def _image_at(path: Path, identity: tuple[int, ...]) -> bool:
    try:
        if not _dir(path.parent):
            return False
        with path.open("rb") as stream:
            info = os.fstat(stream.fileno())
            return (info.st_nlink == 1 and _identity(info) == identity
                    and _container(stream, path.suffix.lower(), info.st_size)
                    and _identity(os.fstat(stream.fileno())) == identity)
    except (OSError, ValueError, struct.error):
        return False


def _image_info(path: Path):
    if path.suffix.lower() in _IMAGES and _local_path(str(path)):
        info = _file(path, _MAX_IMAGE)
        if info and _image_at(path, _identity(info)):
            return info
    return None


def _hero(launcher: Path | None) -> Path | None:
    if launcher:
        build = launcher.parent
        data = (build.parent if _version(build.name) else build) / "AppData"
        name = _metadata(data / "data" / "cache.json").get("bgName")
        if isinstance(name, str) and re.fullmatch(r"bg_[A-Za-z0-9_-]+\.(?:png|jpe?g|webp)", name, re.I):
            path = data / "MediaCache" / name
            if _image_info(path):
                return path
    return None


def discover(settings: dict) -> dict:
    """Return JSON-ready locations, versions, availability and per-setting diagnostics."""
    game, launcher = _programs(settings)
    index = _metadata(game.parent / "_index" / "version") if game else {}
    shots = _gallery(settings, game)
    has_shots_dir = _dir(shots)
    issues = {}
    for key, exe, label in (("gameDir", game, "游戏"), ("launcherDir", launcher, "官方启动器")):
        if not exe:
            issues[key] = ("指定目录中未识别到" if _selected(settings, key) else "未自动找到") + label + "程序。"
    if not has_shots_dir:
        issues["screenshotDir"] = ("指定的截图目录不可用。" if _selected(settings, "screenshotDir")
                                   else "游戏相册尚未创建，可在游戏内拍照后刷新。")
    return {"gameDir": str(game.parent) if game else "", "launcherDir": str(launcher.parent) if launcher else "",
            "gameExe": str(game) if game else "", "launcherExe": str(launcher) if launcher else "",
            "version": _version(index.get("version")), "versionName": _version(index.get("versionName")),
            "launcherVersion": _version(launcher.parent.name) if launcher else "", "screenshotDir": str(shots) if has_shots_dir else "",
            "screenshotExpectedDir": str(shots) if shots else "", "artAvailable": bool(_hero(launcher)), "issues": issues}


def _elevate(args: list[str], cwd: Path) -> tuple[int, int]:
    """Ask the Windows consent UI to start the identified executable and retain its process handle."""
    from ctypes import wintypes as w

    class ExecuteInfo(ctypes.Structure):
        _fields_ = [("size", w.DWORD), ("mask", w.ULONG), ("hwnd", w.HWND), ("verb", w.LPCWSTR),
                    ("file", w.LPCWSTR), ("args", w.LPCWSTR), ("cwd", w.LPCWSTR), ("show", ctypes.c_int),
                    ("instance", w.HINSTANCE), ("id_list", ctypes.c_void_p), ("class_name", w.LPCWSTR),
                    ("class_key", w.HKEY), ("hotkey", w.DWORD), ("icon", w.HANDLE), ("process", w.HANDLE)]

    shell = ctypes.WinDLL("shell32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    shell.ShellExecuteExW.argtypes = [ctypes.POINTER(ExecuteInfo)]
    shell.ShellExecuteExW.restype = w.BOOL
    kernel.GetProcessId.argtypes = [w.HANDLE]
    kernel.GetProcessId.restype = w.DWORD
    kernel.CloseHandle.argtypes = [w.HANDLE]
    info = ExecuteInfo(size=ctypes.sizeof(ExecuteInfo), mask=0x40 | 0x100, verb="runas", file=args[0],
                       args=subprocess.list2cmdline(args[1:]), cwd=str(cwd), show=1)
    if not shell.ShellExecuteExW(ctypes.byref(info)):
        code = ctypes.get_last_error()
        if code == 1223:
            raise PermissionError("已取消 Windows 启动授权。")
        raise ctypes.WinError(code)
    if not info.process:
        raise OSError("Windows 未返回可跟踪的进程句柄。")
    pid = kernel.GetProcessId(info.process)
    if not pid:
        code = ctypes.get_last_error()
        kernel.CloseHandle(info.process)
        raise ctypes.WinError(code)
    return info.process, pid


class _ElevatedProcess(subprocess.Popen):
    """Use Popen's Windows handle ownership, polling, waiting and timeout semantics."""

    def __init__(self, command: list[str], folder: Path):
        self._folder = folder
        super().__init__(command, cwd=str(folder), shell=False)

    def _execute_child(self, *args, **kwargs):
        # No pipes or redirected streams are requested from Popen.__init__ here.
        handle, self.pid = _elevate(self.args, self._folder)
        self._handle = subprocess.Handle(handle)
        self._child_created = True


def launch(settings: dict, target: str) -> subprocess.Popen:
    """Start the selected official EXE with its own cwd. Return the actual child process."""
    if target not in ("game", "launcher"):
        raise ValueError("启动目标必须是 game 或 launcher。")
    game, launcher = _programs(settings)
    exe = game if target == "game" else launcher
    if not exe:
        label = "游戏" if target == "game" else "官方启动器"
        raise FileNotFoundError("未识别到" + label + "程序，请在资源与设置中检查目录。")
    args = [str(exe)] if target == "game" else [str(exe), "source=2"]
    try:
        return subprocess.Popen(args, cwd=str(exe.parent), shell=False)
    except OSError as error:
        if os.name == "nt" and getattr(error, "winerror", None) == 740:
            return _ElevatedProcess(args, exe.parent)
        raise


def _shot_id(path: Path, info) -> str:
    source = os.fsencode(os.path.normcase(str(path))) + b"\0" + repr(_identity(info)).encode("ascii")
    return hashlib.sha256(source).hexdigest()


def screenshots(settings: dict) -> list[dict]:
    """List verified direct children of the selected gallery, newest first."""
    folder = _photo_folder(settings)
    parent = _plain(folder)
    if not parent or not stat.S_ISDIR(parent.st_mode):
        return []
    rows = []
    paths = {}
    try:
        for path in folder.iterdir():
            # One directory walk per listing. Check the full parent chain again
            # before decoding a new image and before serving an individual file.
            if path.suffix.lower() not in _IMAGES or not _local_path(str(path)):
                continue
            try:
                info = path.lstat()
            except OSError:
                continue
            if _regular(info, _MAX_IMAGE) and _image_at(path, _identity(info)):
                identifier = _shot_id(path, info)
                try:
                    modified = datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat()
                except (OverflowError, OSError, ValueError):
                    continue
                paths[identifier] = path
                rows.append((info.st_mtime_ns, {"id": identifier, "name": path.name, "modified": modified, "size": info.st_size}))
    except OSError:
        return []
    after = _plain(folder)
    if not after or not os.path.samestat(parent, after):
        return []
    rows.sort(key=lambda row: (-row[0], row[1]["name"].casefold(), row[1]["name"]))
    with _shots_lock:
        _shot_paths.clear()
        _shot_paths.update(paths)
    return [item for _, item in rows]


def media_path(settings: dict, kind: str, identifier: str = "") -> Path | None:
    """Resolve a verified local image. Input IDs never become filesystem paths."""
    if kind == "hero" and identifier == "":
        return _hero(_programs(settings)[1])
    if kind != "shot" or not isinstance(identifier, str) or not re.fullmatch(r"[0-9a-f]{64}", identifier):
        return None
    folder = _photo_folder(settings)
    if not _dir(folder):
        return None
    with _shots_lock:
        path = _shot_paths.get(identifier)
    if path is not None and path.parent == folder:
        info = _image_info(path)
        return path if info and _shot_id(path, info) == identifier else None
    # Stable IDs also work after a restart, without decoding an untrusted identifier.
    try:
        for path in folder.iterdir():
            if path.suffix.lower() in _IMAGES:
                info = _file(path, _MAX_IMAGE)
                if info and _shot_id(path, info) == identifier:
                    checked = _image_info(path)
                    return path if checked and _shot_id(path, checked) == identifier else None
    except OSError:
        pass
    return None
