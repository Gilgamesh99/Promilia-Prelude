"""Smoke test both built Windows distributions with disposable data and unusable TEMP."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.request import ProxyHandler, build_opener
from zipfile import ZipFile

import pefile


ENTRY = "PromiliaPrelude.exe"
ARCHIVE = "PromiliaPrelude-Windows-x64.zip"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_metadata(exe: Path):
    with pefile.PE(str(exe), fast_load=True) as image:
        image.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_RESOURCE"]])
        tables = [table.entries for group in image.FileInfo for info in group
                  for table in getattr(info, "StringTable", ())]
    assert tables, exe
    for entries in tables:
        assert b"CompanyName" not in entries, exe
        for key in (b"LegalCopyright", b"FileDescription", b"FileVersion", b"ProductName", b"ProductVersion"):
            assert entries.get(key, b"").strip(), (exe, key)


def start(exe, env, data, *, default=False, offline=False):
    args = [exe, "--no-browser"]
    if offline:
        args.append("--offline")
    if not default:
        args.extend(["--data-dir", str(data) + os.sep])
    port = data / "instance.port"
    port.unlink(missing_ok=True)
    opener = build_opener(ProxyHandler({}))
    with subprocess.Popen(args, env=env, cwd=exe.parent) as proc:
        try:
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise AssertionError(f"{exe.name} exited before startup ({proc.returncode})")
                if port.is_file() and (number := port.read_text().strip()):
                    with opener.open(f"http://127.0.0.1:{int(number)}/health", timeout=5) as response:
                        health = json.load(response)
                        assert health["app"] == "promilia-prelude" and health["offline"] == offline
                    assert (data / "Temp").is_dir()
                    return
                time.sleep(.1)
            raise TimeoutError(f"No health response from {exe}")
        finally:
            # Only the launcher we spawned and its private service are stopped.
            if proc.poll() is None:
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], check=True, stdout=subprocess.DEVNULL)
            proc.wait(timeout=15)


def check(dist: Path, tmp: Path):
    for line in (dist / "SHA256SUMS.txt").read_text().splitlines():
        expected, name = line.split("  ", 1)
        assert digest(dist / name) == expected, name
    bad = tmp / "unusable"
    bad.touch()
    env = {**os.environ, "TEMP": str(bad), "TMP": str(bad), "LOCALAPPDATA": str(tmp / "Local"),
           "PATH": os.environ["SystemRoot"] + "/System32"}
    env.pop("PYTHONPATH", None)
    folder = tmp / "测试 目录"
    with ZipFile(dist / ARCHIVE) as package:
        package.extractall(folder)
    assert digest(folder / ENTRY) == digest(dist / ENTRY)
    assert (folder / ENTRY).stat().st_size < 512 * 1024
    assert (folder / "runtime/_internal/game_runtime/node.exe").is_file()
    for notice in ("python/LICENSE.txt", "THIRD-PARTY-NOTICES.txt", "PRIVACY.md"):
        assert (folder / "runtime/_internal" / notice).stat().st_size > 0, notice
    for exe in (folder / ENTRY, folder / "runtime/PromiliaCore.exe",
                folder / "runtime/_internal/window_runtime/PreludeWindow.exe", dist / "preview" / ENTRY):
        check_metadata(exe)
    start(folder / ENTRY, env, tmp / "普通 目录", offline=True)
    print("Verified extracted Windows package", flush=True)
    single = tmp / ENTRY
    shutil.copy2(dist / "preview" / ENTRY, single)
    data = tmp / "便携 目录"
    start(single, env, data)
    cache = tmp / "Local/PromiliaPrelude/Runtime"
    core, = cache.glob("*/runtime/PromiliaCore.exe")
    assert digest(core) == digest(folder / "runtime/PromiliaCore.exe")
    window = "_internal/window_runtime/PreludeWindow.exe"
    assert digest(core.parent / window) == digest(folder / "runtime" / window)
    marker = core.stat().st_mtime_ns
    start(single, env, data, offline=True)
    assert core.stat().st_mtime_ns == marker
    page = core.parent / "_internal/web/index.html"
    expected = page.read_bytes()
    timestamp = page.stat().st_mtime_ns
    page.write_bytes(b"!" + expected[1:])
    os.utime(page, ns=(timestamp, timestamp))
    start(single, env, data)
    assert page.read_bytes() == expected
    print("Verified portable first start, reuse and repair", flush=True)
    start(single, env | {"LOCALAPPDATA": str(bad)}, tmp / "PromiliaPreludeData", default=True)
    assert bad.is_file()
    print("Verified fallback profile with unavailable local data and TEMP", flush=True)


if __name__ == "__main__":
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "dist").resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="prelude-") as work:
        check(root, Path(work).resolve())
