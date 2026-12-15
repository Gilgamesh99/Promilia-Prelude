"""Build the Windows x64 portable release with PyInstaller 6.22.3."""

import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

from version import VERSION


if __name__ == "__main__":
    if sysconfig.get_platform() != "win-amd64":
        raise SystemExit("请使用 Windows x64 和 64 位 x86 Python 构建 Windows 发行包。")
    from window_build import build_window
    root = Path(__file__).resolve().parent
    native_host = build_window(root)
    assets = ("index.html", "app.js", "style.css", "lifecycle.js", "profile_views.js", "profile_views.css",
              "backgrounds.js", "backgrounds.css", "framing.css", "commands.js", "commands.css",
              "icons.js", "appearance.js", "type.css", "material.css", "polish.css", "icon.svg",
              "toolbox.js", "toolbox.css", "tool_page.js", "tool_page.css", "tool-art.svg")
    bundle = ["--add-data", str(native_host) + ":window_runtime", "--add-data", "LICENSE:.",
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
