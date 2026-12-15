"""Render the vector app mark for both Windows executables."""

from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile

from PIL import Image


SIZES = (16, 20, 24, 28, 32, 40, 48, 56, 64, 96, 128, 256)


def windows_icon(png: bytes) -> bytes:
    with Image.open(BytesIO(png)) as source:
        if source.size != (1024, 1024):
            raise ValueError("应用图标画布应为 1024 × 1024。")
        source = source.convert("RGBA")
        output = BytesIO()
        source.save(output, format="ICO", sizes=[(size, size) for size in SIZES])
        with Image.open(BytesIO(output.getvalue())) as check:
            if check.ico.sizes() != {(size, size) for size in SIZES}:
                raise ValueError("生成的图标缺少尺寸。")
        return output.getvalue()


def build_icons(root: Path) -> Path:
    import resvg_py

    svg = (root / "web" / "icon.svg").read_text(encoding="utf-8")
    png = resvg_py.svg_to_bytes(svg_string=svg)
    directory = root / "build" / "icons"
    directory.mkdir(parents=True, exist_ok=True)
    for name, contents in (("icon.png", png), ("icon.ico", windows_icon(png))):
        path = directory / name
        if path.is_file() and path.read_bytes() == contents:
            continue
        with NamedTemporaryFile(dir=directory, delete=False) as temp:
            temp.write(contents)
        Path(temp.name).replace(path)
    return directory / "icon.ico"


if __name__ == "__main__":
    print(build_icons(Path(__file__).resolve().parent))
