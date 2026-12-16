"""Read the installed CN launcher's public release information and file inventories."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import game
from game_install import validate_name

CDNS = ("https://syncstation.manjuu.com/", "https://l2-syncstation.manjuu.com/")
MAX_INDEX = 96 * 1024 * 1024
_MD5 = re.compile(r"[0-9a-f]{32}")
_REMOTE = re.compile(r"azurpromilia/pg_item_v2/(?:c000|target/c000_[A-Za-z0-9_-]+)/[A-Za-z0-9_./ -]+")
_COMPONENT = "resources/app.asar.unpacked/node_modules/napi-cutils/build/Release/cutils.node"
_ROOT = Path(__file__).resolve().parent


@dataclass(frozen=True, slots=True)
class File:
    name: str
    size: int
    md5: str
    remote: str


@dataclass(frozen=True)
class Release:
    version: str
    title: str
    index: File
    servers: tuple[str, ...]
    exclusions: tuple[str, ...] = ()

    @cached_property
    def _rules(self):
        return frozenset(self.exclusions), tuple(p for p in self.exclusions if p.endswith("/"))

    def excludes(self, name):
        if not self.exclusions:
            return False
        path = name.casefold()
        paths, folders = self._rules
        return path in paths or path.startswith(folders)


def version_key(value: str) -> tuple[int, ...]:
    if not game._version(value):
        raise ValueError("游戏版本号不完整，请用官方启动器检查安装。")
    parts = tuple(map(int, value.split(".")))
    return parts + (0,) * (5 - len(parts))


def _runtime():
    if getattr(sys, "frozen", False):
        return _ROOT / "game_runtime" / "node.exe"
    node = shutil.which("node")
    if not node:
        raise ValueError("源码运行游戏更新需要 Node.js 22 或更高版本。")
    return Path(node).resolve()


def _official_component(build: Path, env: dict):
    component = build / _COMPONENT
    if not game._file(component, 32 << 20) or not game._file(build / "res/app_config.dat", 65536):
        raise ValueError("未找到完整的官方启动器组件，请检查安装目录。")
    # Known release fast path. For newer builds require the vendor's valid Authenticode signature.
    if hashlib.sha256(component.read_bytes()).hexdigest() == "6a487a372e73f8bc8b46124b134c60b17ac8465711d71584d55890cc5b0d1a78":
        return
    shell = Path(env["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    check = ("$s = Get-AuthenticodeSignature -LiteralPath $env:PRELUDE_COMPONENT -ErrorAction Stop; "
             "if ($s.Status -ne 'Valid' -or $s.SignerCertificate.Subject -notmatch "
             "'(^|, )SERIALNUMBER=91310104MAE6BBN042(,|$)') { exit 1 }")
    result = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command", check],
                            env=env | {"PRELUDE_COMPONENT": str(component)}, cwd=shell.parent,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            timeout=12, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise ValueError("无法确认官方更新组件的发布者，请检查官方启动器。")


def _bridge(build: Path, operation: str, data=b"") -> bytes:
    if os.name != "nt" or not game._dir(build) or not game._file(build / "resources/app.asar", 128 << 20):
        raise ValueError("请在资源与设置中定位国服官方启动器。")
    node = _runtime()
    # Do not inherit node preload options, proxy overrides, debugging or TLS flags.
    env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "TEMP", "TMP") if key in os.environ}
    try:
        if operation == "catalog":
            _official_component(build, env)
        result = subprocess.run([node, _ROOT / "game_catalog.cjs", build, operation], input=data,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=25, env=env,
                                cwd=node.parent, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("无法运行版本查询组件，请检查安装和网络连接。") from exc
    if result.returncode == 2:
        raise ValueError("暂不支持这个游戏渠道，请使用对应的官方启动器。")
    if result.returncode or not result.stdout:
        raise ValueError("无法读取游戏文件清单，请检查官方启动器版本。" if operation == "index" else
                         "查询国服版本失败，请检查网络或更新官方启动器后重试。")
    return result.stdout


def _remote(path, *, index=False):
    if (not isinstance(path, str) or len(path) > 1024 or not _REMOTE.fullmatch(path)
            or any(part in ("", ".", "..") for part in path.split("/"))
            or index != path.startswith("azurpromilia/pg_item_v2/c000/")):
        raise ValueError("游戏清单中的下载路径无效。")
    return path


def _release(row):
    version = row["versionCode"]
    version_key(version)
    title = game._version(row.get("versionName")) or version
    item = next(i for i in row["gamePackageList"] if str(i["packageType"]) == "2")
    urls = row.get("domainList") or item.get("cdnBaseUrls") or []
    servers = tuple(url for url in urls if url in CDNS)
    remote = _remote(item["downloadUrl"], index=True)
    size, digest = int(item["fileSize"]), item["fileMd5"].lower()
    if not servers or not _MD5.fullmatch(digest) or not 0 < size <= MAX_INDEX:
        raise ValueError("无法验证官方资源清单的来源或摘要。")
    excluded = []
    for rule in row.get("gameExcludedFileList") or ():
        path = rule["filePath"].replace("\\", "/").strip("/").casefold()
        if path:
            excluded.append(path + ("/" if str(rule["fileType"]) == "1" else ""))
    return Release(version, title, File(version, size, digest, remote), servers, tuple(excluded))


def catalog(build: Path) -> tuple[Release, Release | None]:
    raw = _bridge(build, "catalog")
    try:
        data = json.loads(raw)
        released = _release(data["released"])
        preview = data.get("preload")
        preload = _release(preview) if preview and preview.get("versionCode") else None
        return released, preload
    except (TypeError, KeyError, AttributeError, StopIteration, ValueError, OverflowError) as exc:
        raise ValueError("官方游戏版本清单不完整，请稍后重新检查。") from exc


def parse_index(text: str) -> dict[str, File]:
    """Require a complete file list, even when there are no payload bytes to fetch."""
    lines = text.strip().splitlines()
    try:
        count, files, folders = map(int, lines[0].rstrip(",").split(","))
        if count != files + folders or len(lines) != count + 1 or not 0 < files <= 350_000:
            raise ValueError
        entries = {}
        for expected, line in enumerate(lines[1:]):
            fields = line.removesuffix(",").split(",")
            if int(fields[0]) != expected:
                raise ValueError
            if len(fields) == 4 and fields[1:3] == ["0", "0" * 32]:
                continue  # Parents are created only for validated files.
            _, size, digest, name, remote = fields
            name = validate_name(name.replace("\\", "/"))
            key = name.casefold()
            if (key in entries or not _MD5.fullmatch(digest) or not 0 <= int(size) <= 128 << 30
                    or not _remote(remote).endswith("/" + name)):
                raise ValueError
            entries[key] = File(name, int(size), digest, remote)
        if len(entries) != files or not {"azurpromilia.exe", "unityplayer.dll", "gameassembly.dll"} <= entries.keys():
            raise ValueError
        return entries
    except (IndexError, ValueError) as exc:
        raise ValueError("游戏文件清单不完整或包含不支持的路径，未更改游戏。") from exc


def inventory(build: Path, path: Path, expected: File | None = None) -> dict[str, File]:
    data = game._small(path, MAX_INDEX)
    if not data or expected and (len(data) != expected.size or hashlib.md5(data).hexdigest() != expected.md5):
        raise ValueError("游戏清单校验失败，请重新下载。")
    return parse_index(_bridge(build, "index", data).decode("utf-8-sig"))
