"""Build the x64 WebView2 desktop shell with the .NET Framework compiler."""

import hashlib
import os
import shutil
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

from build_icons import build_icons
import version

SDK_VERSION = "1.0.4370.26"
SDK_SHA256 = "1c0dacac84b70109b3fd42f90c53a0ba942abc3a87590d7a4e0ccd86e4a06cf4"
PACKAGE_NAME = f"microsoft.web.webview2.{SDK_VERSION}.nupkg"
PACKAGE_URL = f"https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/{SDK_VERSION}/{PACKAGE_NAME}"
SDK_FILES = (
    "lib/net462/Microsoft.Web.WebView2.Core.dll",
    "lib/net462/Microsoft.Web.WebView2.WinForms.dll",
    "runtimes/win-x64/native/WebView2Loader.dll",
    "LICENSE.txt",
    "NOTICE.txt",
)
EXE_NAME = "PreludeWindow.exe"
RELEASE_FILES = (EXE_NAME, *(Path(member).name for member in SDK_FILES))

MANIFEST = f"""\
<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <assemblyIdentity version="{version.VERSION}.0" processorArchitecture="amd64" name="PromiliaPrelude.Window" type="win32"/>
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3">
    <security><requestedPrivileges><requestedExecutionLevel level="asInvoker" uiAccess="false"/></requestedPrivileges></security>
  </trustInfo>
  <compatibility xmlns="urn:schemas-microsoft-com:compatibility.v1">
    <application><supportedOS Id="{{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}}"/></application>
  </compatibility>
  <application xmlns="urn:schemas-microsoft-com:asm.v3">
    <windowsSettings>
      <dpiAware xmlns="http://schemas.microsoft.com/SMI/2005/WindowsSettings">true/pm</dpiAware>
      <dpiAwareness xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">PerMonitorV2, PerMonitor</dpiAwareness>
    </windowsSettings>
  </application>
</assembly>
"""


def assembly_info(work: Path) -> Path:
    """Generate the common Windows version resource for all three C# executables."""
    source = work / "AssemblyInfo.cs"
    source.write_text(f'''using System.Reflection;
[assembly: AssemblyVersion("{version.VERSION}.0")]
[assembly: AssemblyFileVersion("{version.VERSION}.0")]
[assembly: AssemblyInformationalVersion("{version.VERSION}")]
[assembly: AssemblyProduct("{version.PRODUCT_NAME}")]
[assembly: AssemblyCopyright("{version.COPYRIGHT}")]
''', encoding="utf-8")
    return source


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


@contextmanager
def _build_lock(path: Path):
    # Protect the shared SDK cache and publication when two builders start together.
    import msvcrt

    with path.open("a+b") as lock:
        if lock.tell() == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        deadline = time.monotonic() + 120
        while True:
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except PermissionError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("另一项原生窗口构建尚未完成。") from None
                time.sleep(0.25)
        try:
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def _package(cache: Path, work: Path) -> Path:
    package = cache / PACKAGE_NAME
    if package.is_file() and _sha256(package) == SDK_SHA256:
        return package
    download = work / PACKAGE_NAME
    with urlopen(PACKAGE_URL, timeout=45) as response, download.open("wb") as target:
        shutil.copyfileobj(response, target)
    if _sha256(download) != SDK_SHA256:
        raise ValueError(f"WebView2 SDK {SDK_VERSION} 下载文件的 SHA-256 校验失败。")
    return download.replace(package)


def _signature(inputs: tuple[Path, ...], folder: Path) -> str:
    files = (*inputs, *(folder / name for name in RELEASE_FILES))
    return hashlib.sha256("".join(_sha256(path) for path in files).encode("ascii")).hexdigest()


def build_window(root: Path) -> Path:
    """Return build/native-window, containing the executable and its redistribution files."""
    if os.name != "nt":
        raise OSError("原生窗口需要在 Windows x64 上构建。")
    root = root.resolve()
    source = root / "windows" / "PreludeWindow.cs"
    build = root / "build"
    cache = build / "nuget"
    cache.mkdir(parents=True, exist_ok=True)
    release = build / "native-window"
    stamp = cache / "native-window.sha256"

    with _build_lock(cache / "native-window.lock"):
        icon = build_icons(root)
        inputs = (Path(__file__).resolve(), Path(version.__file__).resolve(), source, icon)
        if stamp.is_file() and all((release / name).is_file() for name in RELEASE_FILES):
            if stamp.read_bytes() == _signature(inputs, release).encode("ascii"):
                return release
        compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        winmd = Path(os.environ["WINDIR"]) / "System32" / "WinMetadata"
        if not compiler.is_file():
            raise OSError("找不到 .NET Framework 4.x 的 64 位 C# 编译器。")

        with tempfile.TemporaryDirectory(prefix="window-build-", dir=build) as working_dir:
            work = Path(working_dir)
            stage = work / "next"
            stage.mkdir()
            with ZipFile(_package(cache, work)) as sdk:
                for member in SDK_FILES:
                    with sdk.open(member) as packed, (stage / Path(member).name).open("wb") as target:
                        shutil.copyfileobj(packed, target)
            manifest = work / "window.manifest"
            manifest.write_text(MANIFEST, encoding="utf-8")
            subprocess.run([
                str(compiler), "/nologo", "/target:winexe", "/platform:x64", "/optimize+", "/codepage:65001",
                "/r:System.dll", "/r:System.Drawing.dll", "/r:System.Windows.Forms.dll",
                "/r:System.Runtime.dll", "/r:System.Runtime.InteropServices.WindowsRuntime.dll",
                "/r:System.Threading.Tasks.dll", "/r:System.Collections.dll",
                *(f"/r:{winmd / name}" for name in ("Windows.Foundation.winmd", "Windows.System.winmd", "Windows.Storage.winmd")),
                f"/r:{stage / 'Microsoft.Web.WebView2.Core.dll'}",
                f"/r:{stage / 'Microsoft.Web.WebView2.WinForms.dll'}",
                f"/win32manifest:{manifest}", f"/win32icon:{icon}", f"/out:{stage / EXE_NAME}", str(source),
                str(assembly_info(work)),
            ], check=True, cwd=root, env={**os.environ, "TEMP": str(work), "TMP": str(work)})
            next_stamp = work / "next.sha256"
            next_stamp.write_text(_signature(inputs, stage), encoding="ascii")
            previous = work / "previous"
            if release.exists():
                release.rename(previous)
            try:
                stage.rename(release)
            except OSError:
                if previous.exists():
                    previous.rename(release)
                raise
            next_stamp.replace(stamp)
        return release


if __name__ == "__main__":
    print(build_window(Path(__file__).resolve().parent))
