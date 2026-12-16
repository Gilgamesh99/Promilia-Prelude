"""Install verified CN game updates. One durable undo plan precedes all game writes."""

from __future__ import annotations

import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path
import re
import secrets
import shutil
import stat
from typing import Callable

import game

if os.name == "nt":
    import ctypes
    _replace_file = ctypes.WinDLL("kernel32", use_last_error=True).ReplaceFileW

# Only game-owned paths in the official file index. Never accept launcher data,
# the runtime .res cache, or _index entries from a resource manifest.
_ROOT_FILES = {
    "azurpromilia.exe", "unitycrashhandler64.exe", "azurpromiliabase.dll", "baselib.dll",
    "gameassembly.dll", "libcrypto-1_1-x64.dll", "libssl-1_1-x64.dll", "nvngx_dlss.dll",
    "nvunityplugin.dll", "unityplayer.dll",
}
_FOLDERS = {
    "azurpromilia_data": {"streamingassets", "plugins", "resources", "il2cpp_data"},
    "anticheatexpert": set(),
    "mj_sdk": {"res"},
}
_EXTENSIONS = {
    "", "assets", "bin", "bytes", "config", "dat", "dll", "exe", "hash", "info", "json",
    "pak", "r", "ress", "sys", "sys2", "sysa", "sysa2", "version", "vuplex",
}
_DEVICE = re.compile(r"(?:aux|con|prn|nul|com[0-9]|lpt[0-9]) *($|\.)", re.I)
_MD5 = re.compile(r"[a-f0-9]{32}")
_MAX_LOG = 64 * 1024 * 1024


# Only the spelling is reusable across entries, never the state of a path on disk.
@lru_cache(maxsize=512)
def _component(text: str) -> bool:
    return bool(re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_. -]{0,254}", text)
                and not text.endswith((" ", ".")) and not _DEVICE.match(text))


def validate_name(name: str) -> str:
    """Validate the original POSIX spelling before Path can normalize it."""
    if not isinstance(name, str) or not 1 <= len(name) <= 1024:
        raise ValueError("游戏文件路径无效。")
    pieces = name.split("/")
    parts = name.lower().split("/")
    root, leaf = parts[0], parts[-1]
    if len(parts) == 1 and root in _ROOT_FILES and _component(name):
        return name
    for i, part in enumerate(pieces):
        if i == 2 and len(parts) > 3 and parts[:3] == ["azurpromilia_data", "streamingassets", ".res"]:
            continue
        if not _component(part):
            raise ValueError("游戏文件路径不安全。")
    if (len(parts) < 2 or root not in _FOLDERS
            or (len(parts) > 2 and parts[1] not in _FOLDERS[root])
            or ("." in leaf and leaf.rsplit(".", 1)[1] not in _EXTENSIONS)):
        raise ValueError("清单包含非游戏文件，已停止安装。")
    return name


def _stat(path: Path, *, directory=False):
    """Only absence is optional. Broken links and permission errors must fail closed."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    if not valid or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError("安装路径包含链接或文件类型异常。")
    return info


def _target(root: Path, name: str, *, create=False):
    parent = root
    for component in name.split("/")[:-1]:
        parent /= component
        if _stat(parent, directory=True) is None:
            if not create:
                return None
            parent.mkdir()
    return _stat(root / name)


def _stamp(info):
    return list(game._identity(info)) if info else None


def _check_work(root: Path, work: Path):
    if (game._local_path(str(root)) != root or root == root.parent
            or work != root / ".prelude-update" or not game._dir(work)):
        raise ValueError("游戏目录或更新缓存位置不安全。")


def interrupted(work: Path) -> bool:
    """A suspicious or unreadable journal must also prevent another installation."""
    try:
        if _stat(work, directory=True) is None:
            return False
        _check_work(work.parent, work)
        return _stat(work / "install.json") is not None
    except (ValueError, OSError):
        return True


def _digest(path: Path, dest=None) -> str:
    digest = hashlib.md5()
    before = _stat(path)
    if before is None:
        raise ValueError("安装文件缺失，请重新检查更新。")
    with path.open("rb") as stream:
        if _stamp(os.fstat(stream.fileno())) != _stamp(before):
            raise ValueError("安装文件已发生变化。")
        while block := stream.read(1024 * 1024):
            digest.update(block)
            if dest is not None:
                dest.write(block)
    return digest.hexdigest()


def _write(temp: Path, source: Path | bytes, md5: str):
    if not game._dir(temp.parent) or (isinstance(source, Path) and not game._dir(source.parent)):
        raise ValueError("安装缓存目录已发生变化。")
    with temp.open("xb") as stream:
        if isinstance(source, bytes):
            stream.write(source)
            digest = hashlib.md5(source).hexdigest()
        else:
            digest = _digest(source, stream)
        if digest != md5:
            raise ValueError("安装文件校验失败，请重新下载。")
        stream.flush()
        os.fsync(stream.fileno())


def _version_data(root: Path, version: str, version_name: str) -> bytes:
    if not game._version(version) or not game._version(version_name):
        raise ValueError("游戏版本号无效。")
    data = {}
    if _target(root, "_index/version"):
        try:
            data = json.loads(game._small(root / "_index/version").decode("utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError
        except (ValueError, RecursionError) as exc:
            raise ValueError("无法读取本地版本信息，请先使用官方启动器修复。") from exc
    data.update(version=version, versionName=version_name)
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()


def _claim(name: str, seen: dict[str, bool]):
    # A file cannot also be the parent of another entry, even on a fresh install.
    key = validate_name(name).lower()
    if key in seen:
        raise ValueError("游戏清单中有重复路径。")
    seen[key] = True
    while "/" in key:
        key = key.rsplit("/", 1)[0]
        if seen.setdefault(key, False):
            raise ValueError("游戏文件与目录重名。")


def _plan(root, work, entries, obsolete, index, version, data):
    if index.parent != work / "indices" or not _component(index.name):
        raise ValueError("版本索引路径无效。")
    info = _target(work, "indices/" + index.name)
    if not info or not info.st_size:
        raise ValueError("缺少新版本索引。")
    total = 0
    rows = []
    seen = {}
    for items, remove in ((entries, False), (obsolete, True)):
        for entry in items:
            name, digest, size = entry.name, entry.md5, entry.size
            _claim(name, seen)
            if (not isinstance(digest, str) or not _MD5.fullmatch(digest)
                    or type(size) is not int or size < 0):
                raise ValueError("游戏文件摘要或大小无效。")
            current = _target(root, name)
            if remove:
                if not current or current.st_size != size or _digest(root / name) != digest:
                    continue
                digest = None
            else:
                source = _target(work, "files/" + digest)
                if not source or source.st_size != size:
                    raise ValueError("下载缓存不完整，请重新下载。")
                total += size
            rows.append([name, _stamp(current), digest])
    for name, digest in (("_index/" + version, _digest(index)), ("_index/version", hashlib.md5(data).hexdigest())):
        rows.append([name, _stamp(_target(root, name)), digest])
    # Renames keep old file bytes on the same volume. Allow for filesystem allocation units.
    required = total + info.st_size + len(data) + 4096 * (len(entries) + 4)
    return rows, total, required


def _transaction(work: Path, raw: bytes, *, create=False) -> Path:
    # Derive the backup directory from the entire plan. An edited plan cannot
    # redirect backups or replay removals against a different list of targets.
    parent = work / "rollback"
    if create:
        parent.mkdir(exist_ok=True)
    if not _stat(parent, directory=True):
        raise ValueError("找不到安装备份。")
    backup = parent / hashlib.sha256(raw).hexdigest()
    if create:
        backup.mkdir()
    if not _stat(backup, directory=True):
        raise ValueError("安装记录与备份不匹配。")
    return backup


def _cleanup(backup: Path):
    # Once the journal is gone, even a locked backup must not undo a commit.
    try:
        if not game._dir(backup):
            return
        for file in backup.iterdir():
            if (file.name == "pending" or file.name.isdecimal()) and _stat(file):
                file.unlink()
        backup.rmdir()
    except (OSError, ValueError):
        pass


def _replace(target: Path, pending: Path, old: Path):
    # Preserve the old file and switch the game executable in one Windows call.
    if os.name == "nt":
        if not _replace_file(str(target), str(pending), str(old), 0, None, None):
            raise ctypes.WinError(ctypes.get_last_error())
    else:
        os.replace(target, old)
        os.replace(pending, target)


def install(root: Path, work: Path, entries: list, index: Path, version: str, version_name: str,
            progress: Callable[[int, int], None], obsolete=()) -> None:
    """Copy verified files and publish the version last. Progress counts changed bytes."""
    _check_work(root, work)
    if interrupted(work):
        raise ValueError("存在未完成的安装，请先恢复。")
    data = _version_data(root, version, version_name)
    rows, total, required = _plan(root, work, entries, obsolete, index, version, data)
    raw = json.dumps([secrets.token_hex(16), version, rows], separators=(",", ":")).encode()
    if len(raw) > _MAX_LOG:
        raise ValueError("安装记录过大。")
    if shutil.disk_usage(work).free < required + len(raw):
        raise OSError("磁盘空间不足，安装时需要保留下载缓存。")
    backup = _transaction(work, raw, create=True)
    journal = work / "install.json"
    pending = backup / "pending"
    done = 0
    try:
        _write(pending, raw, hashlib.md5(raw).hexdigest())
        os.replace(pending, journal)
        for i, (name, before, digest) in enumerate(rows):
            dest, old = root / name, backup / str(i)
            if digest is not None:
                if name == "_index/version":
                    source = data
                elif name.startswith("_index/"):
                    source = index
                else:
                    source = work / "files" / digest
                _write(pending, source, digest)
            elif not game._dir(backup):
                raise ValueError("安装备份目录已发生变化。")
            if _stamp(_target(root, name, create=True)) != before or _stat(old):
                raise ValueError("游戏文件在安装期间发生变化。")
            if digest is None:
                os.replace(dest, old)
            elif before is None:
                os.replace(pending, dest)
            else:
                _replace(dest, pending, old)
            if i < len(entries):
                done += entries[i].size
                progress(done, total)
        journal.unlink()
    except Exception as exc:
        if interrupted(work):
            recover(root, work)
        else:
            _cleanup(backup)
        if isinstance(exc, ValueError):
            raise
        raise OSError("安装失败，已撤销更改。请检查磁盘空间和文件占用后重试。") from exc
    _cleanup(backup)


def _read_plan(raw: bytes) -> list:
    try:
        nonce, version, rows = json.loads(raw)
        if (not isinstance(nonce, str) or not _MD5.fullmatch(nonce) or not game._version(version)
                or not isinstance(rows, list) or len(rows) < 2):
            raise ValueError
        seen = {}
        for i, (name, before, digest) in enumerate(rows):
            if before is not None and (not isinstance(before, list) or len(before) != 4
                                       or not all(type(n) is int for n in before)):
                raise ValueError
            if digest is None:
                if before is None or i >= len(rows) - 2:
                    raise ValueError
            elif not isinstance(digest, str) or not _MD5.fullmatch(digest):
                raise ValueError
            if i < len(rows) - 2:
                _claim(name, seen)
            elif name != ("_index/" + version if i == len(rows) - 2 else "_index/version"):
                raise ValueError
        return rows
    except (ValueError, TypeError, RecursionError) as exc:
        raise ValueError("安装记录无效，已停止恢复。") from exc


def recover(root: Path, work: Path) -> None:
    """Replay an unfinished transaction. Re-running after a second interruption is safe."""
    _check_work(root, work)
    journal = work / "install.json"
    if _stat(journal) is None:
        return
    raw = game._small(journal, _MAX_LOG)
    rows = _read_plan(raw)
    backup = _transaction(work, raw)
    # Validate every source and destination before changing even the version marker.
    undo = []
    for i in reversed(range(len(rows))):
        name, before, digest = rows[i]
        dest, old = root / name, backup / str(i)
        saved, current = _stat(old), _target(root, name)
        if not saved and _stamp(current) == before:
            continue  # untouched or already restored
        if _stamp(saved) != before:
            raise ValueError("原文件备份已丢失或发生变化，已停止恢复。")
        if current and (not digest or _digest(dest) != digest):
            raise ValueError("游戏文件在中断后发生变化，已停止恢复。")
        undo.append((name, old, before, _stamp(current)))
    for name, old, before, checked in undo:
        # A long verification pass must not leave a stale path check in force.
        if (not game._dir(backup) or _stamp(_stat(old)) != before
                or _stamp(_target(root, name)) != checked):
            raise ValueError("恢复期间文件已发生变化，请重新检查。")
        dest = root / name
        if before is not None:
            os.replace(old, dest)
        else:
            dest.unlink()
    journal.unlink()
    _cleanup(backup)
