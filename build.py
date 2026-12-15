"""Build the Windows x64 portable release with PyInstaller 6.22.3."""

import hashlib
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

from version import VERSION


NODE_VERSION = "v24.24.0"
NODE_ARCHIVE = f"node-{NODE_VERSION}-win-x64"
NODE_SHA256 = "97cde0e6f2bfc44422cdb37ea507ca06f257b8bd70852ee532d44684e46561fc"


def update_runtime(root: Path) -> Path:
    """Bundle a pinned runtime with its notices, without npm or any game files."""
    folder = root / "build" / "update-runtime"
    folder.mkdir(parents=True, exist_ok=True)
    archive = folder / (NODE_ARCHIVE + ".zip")
    if not archive.is_file() or hashlib.sha256(archive.read_bytes()).hexdigest() != NODE_SHA256:
        url = f"https://nodejs.org/dist/{NODE_VERSION}/{archive.name}"
        with tempfile.TemporaryDirectory(dir=folder) as work:
            part = Path(work) / archive.name
            with urlopen(url, timeout=120) as stream, part.open("wb") as out:
                shutil.copyfileobj(stream, out, 1024 * 1024)
            if hashlib.sha256(part.read_bytes()).hexdigest() != NODE_SHA256:
                raise RuntimeError("游戏版本管理运行时下载校验失败。")
            part.replace(archive)
    with ZipFile(archive) as package:
        for name in ("node.exe", "LICENSE"):
            with package.open(f"{NODE_ARCHIVE}/{name}") as src, (folder / name).open("wb") as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)
    return folder


if __name__ == "__main__":
    if sysconfig.get_platform() != "win-amd64":
        raise SystemExit("请使用 Windows x64 和 64 位 x86 Python 构建 Windows 发行包。")
    from window_build import build_window
    root = Path(__file__).resolve().parent
    native_host = build_window(root)
    runtime = update_runtime(root)
    assets = ("index.html", "app.js", "style.css", "lifecycle.js", "profile_views.js", "profile_views.css",
              "updates.js", "updates.css",
              "backgrounds.js", "backgrounds.css", "framing.css", "commands.js", "commands.css",
              "icons.js", "appearance.js", "type.css", "material.css", "polish.css", "icon.svg",
              "toolbox.js", "toolbox.css", "tool_page.js", "tool_page.css", "tool-art.svg")
    bundle = ["--add-data", str(native_host) + ":window_runtime", "--add-data", "LICENSE:.",
              "--add-data", "game_catalog.cjs:.",
              "--add-data", str(runtime / "node.exe") + ":game_runtime",
              "--add-data", str(runtime / "LICENSE") + ":game_runtime",
              "--add-data", "tool_catalog.json:.", "--add-data", "CHANGELOG.md:.",
              "--add-data", "web/fonts:web/fonts", "--copy-metadata", "Pillow"]
    for asset in assets:
        bundle.extend(["--add-data", "web/" + asset + ":web"])
    version_tuple = (*map(int, VERSION.split(".")), 0)
    metadata = f"""VSVersionInfo(
        ffi=FixedFileInfo(filevers={version_tuple}, prodvers={version_tuple},
            mask=0x3f, flags=0, OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
        kids=[StringFileInfo([StringTable('080404B0', [
            StringStruct('FileDescription', '星原序曲 · 蓝色星原：旅谣增强启动器'),
            StringStruct('ProductName', '星原序曲 · Promilia Prelude'),
            StringStruct('InternalName', 'PromiliaPrelude'),
            StringStruct('OriginalFilename', 'PromiliaPrelude.exe'),
            StringStruct('FileVersion', '{VERSION}'), StringStruct('ProductVersion', '{VERSION}')])]),
            VarFileInfo([VarStruct('Translation', [0x0804, 1200])])])"""
    with tempfile.TemporaryDirectory(prefix="promilia-build-") as work:
        version_file = Path(work) / "version.txt"
        version_file.write_text(metadata, encoding="utf-8")
        subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile",
                        "--windowed", "--name", "PromiliaPrelude", "--icon", str(root / "build" / "icons" / "icon.ico"),
                        "--version-file", str(version_file), *bundle, "launcher.py"],
                       cwd=root, check=True)
