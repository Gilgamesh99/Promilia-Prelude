"""Build a Windows x64 folder distribution and a self-contained portable executable."""

import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile

from version import COPYRIGHT, PRODUCT_NAME, VERSION
from window_build import EXE_NAME, _build_lock, _sha256, assembly_info, build_window
from windows_signing import configured_signer


NODE_VERSION = "v24.24.0"
NODE_ARCHIVE = f"node-{NODE_VERSION}-win-x64"
NODE_SHA256 = "97cde0e6f2bfc44422cdb37ea507ca06f257b8bd70852ee532d44684e46561fc"


def update_runtime(root: Path) -> Path:
    """Bundle a pinned runtime with its notices, without npm or any game files."""
    folder = root / "build" / "update-runtime"
    folder.mkdir(parents=True, exist_ok=True)
    archive = folder / (NODE_ARCHIVE + ".zip")
    if not archive.is_file() or _sha256(archive) != NODE_SHA256:
        url = f"https://nodejs.org/dist/{NODE_VERSION}/{archive.name}"
        with tempfile.TemporaryDirectory(dir=folder) as work:
            part = Path(work) / archive.name
            with urlopen(url, timeout=120) as stream, part.open("wb") as out:
                shutil.copyfileobj(stream, out, 1024 * 1024)
            if _sha256(part) != NODE_SHA256:
                raise RuntimeError("游戏版本管理运行时下载校验失败。")
            part.replace(archive)
    with ZipFile(archive) as package:
        for name in ("node.exe", "LICENSE"):
            with package.open(f"{NODE_ARCHIVE}/{name}") as src, (folder / name).open("wb") as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)
    return folder


ENTRY = "PromiliaPrelude.exe"
ARCHIVE = "PromiliaPrelude-Windows-x64.zip"


def build_core(root: Path, work: Path, output: Path):
    native_host = build_window(root)
    runtime = update_runtime(root)
    assets = ("index.html", "app.js", "style.css", "lifecycle.js", "profile_views.js", "profile_views.css",
              "updates.js", "updates.css",
              "backgrounds.js", "backgrounds.css", "framing.css", "commands.js", "commands.css",
              "icons.js", "appearance.js", "type.css", "material.css", "polish.css", "icon.svg",
              "toolbox.js", "toolbox.css", "tool_page.js", "tool_page.css", "tool-art.svg")
    bundle = ["--add-data", str(native_host) + ":window_runtime", "--add-data", "LICENSE:.",
              "--add-data", str(Path(sys.base_prefix) / "LICENSE.txt") + ":python",
              "--add-data", "docs/THIRD-PARTY-NOTICES.txt:.", "--add-data", "PRIVACY.md:.",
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
            StringStruct('LegalCopyright', {COPYRIGHT!r}),
            StringStruct('FileDescription', '星原序曲 · 启动器核心服务'),
            StringStruct('ProductName', {PRODUCT_NAME!r}),
            StringStruct('InternalName', 'PromiliaCore'),
            StringStruct('OriginalFilename', 'PromiliaCore.exe'),
            StringStruct('FileVersion', '{VERSION}.0'), StringStruct('ProductVersion', '{VERSION}')])]),
            VarFileInfo([VarStruct('Translation', [0x0804, 1200])])])"""
    version_file = work / "version.txt"
    version_file.write_text(metadata, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir",
                    "--distpath", str(work / "dist"), "--workpath", str(work / "freeze"),
                    "--specpath", str(root), "--exclude-module", "tkinter", "--noupx",
                    "--windowed", "--name", "PromiliaCore", "--icon", str(root / "build/icons/icon.ico"),
                    "--version-file", str(version_file), *bundle, "launcher.py"],
                   cwd=root, check=True, env={**os.environ, "TEMP": str(work), "TMP": str(work)})
    (work / "dist/PromiliaCore").rename(output / "runtime")


def build_entry(root: Path, work: Path, target: Path, *, portable=False):
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    options = []
    if portable:
        options = ["/define:PORTABLE", f"/resource:{work / ARCHIVE},payload",
                   f"/resource:{work / 'runtime.sha256'},manifest"]
    target.parent.mkdir(exist_ok=True)
    subprocess.run([str(compiler), "/nologo", "/target:winexe", "/platform:x64", "/optimize+", "/codepage:65001",
                    "/r:System.dll", "/r:System.Windows.Forms.dll", "/r:System.IO.Compression.dll",
                    f"/win32icon:{root / 'build/icons/icon.ico'}", f"/out:{target}", *options,
                    str(root / "windows/Bootstrap.cs"), str(assembly_info(work))], cwd=root, check=True,
                   env={**os.environ, "TEMP": str(work), "TMP": str(work)})


def package(root: Path, work: Path):
    signer = configured_signer()
    output = work / "release"
    output.mkdir()
    build_core(root, work, output)
    build_entry(root, work, output / ENTRY)
    if signer:
        # Sign only staged project executables, before hashing the portable runtime.
        signer.sign(output / "runtime/PromiliaCore.exe")
        signer.sign(output / "runtime/_internal/window_runtime" / EXE_NAME)
        signer.sign(output / ENTRY)
    files = sorted(path for path in (output / "runtime").rglob("*") if path.is_file())
    manifest = [f"{_sha256(path)}  {path.relative_to(output).as_posix()}\n" for path in files]
    (work / "runtime.sha256").write_text("".join(manifest), encoding="utf-8", newline="\n")
    with ZipFile(work / ARCHIVE, "w", compression=ZIP_DEFLATED) as payload:
        for path in files:
            payload.write(path, path.relative_to(output).as_posix())
    build_entry(root, work, output / "preview" / ENTRY, portable=True)
    if signer:
        signer.sign(output / "preview" / ENTRY)
    with ZipFile(work / ARCHIVE, "a", compression=ZIP_DEFLATED) as package:
        package.write(output / ENTRY, ENTRY)
    (work / ARCHIVE).rename(output / ARCHIVE)
    checksums = [f"{_sha256(output / name)}  {name}\n" for name in (ARCHIVE, f"preview/{ENTRY}")]
    (output / "SHA256SUMS.txt").write_text("".join(checksums), encoding="utf-8", newline="\n")
    return output


def publish(output: Path, dist: Path):
    """Replace only our build outputs. A locked executable must not leave a mixed runtime."""
    dist.mkdir(exist_ok=True)
    previous = output.parent / "previous"
    moved, installed = [], []
    try:
        for name in ("runtime", ENTRY, f"preview/{ENTRY}", ARCHIVE, "SHA256SUMS.txt"):
            destination = dist / name
            destination.parent.mkdir(exist_ok=True)
            if destination.exists():
                backup = previous / name
                backup.parent.mkdir(parents=True, exist_ok=True)
                destination.rename(backup)
                moved.append((backup, destination))
            (output / name).rename(destination)
            installed.append((destination, output / name))
    except OSError:
        for source, target in reversed(installed):
            source.rename(target)
        for source, target in reversed(moved):
            source.rename(target)
        raise


if __name__ == "__main__":
    if sysconfig.get_platform() != "win-amd64":
        raise SystemExit("请使用 Windows x64 和 64 位 x86 Python 构建 Windows 发行包。")
    root = Path(__file__).resolve().parent
    build = root / "build"
    build.mkdir(exist_ok=True)
    with _build_lock(build / "package.lock"), tempfile.TemporaryDirectory(prefix="package-", dir=build) as working:
        publish(package(root, Path(working)), root / "dist")
