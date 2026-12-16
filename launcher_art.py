"""Official launcher backgrounds from its local MediaCache and ordinary ASAR images."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import struct
import threading
import zlib
from functools import lru_cache
from itertools import islice
from pathlib import Path

import game
from atomic_io import atomic_writer


_CACHE_WRITE_LOCK = threading.Lock()
_PNG_LOCK = threading.Lock()
_VERIFIED_PNGS = set()
_MAX_HEADER = 1024 * 1024
_MAX_IMAGE = 12 * 1024 * 1024
_MAX_CACHE_SCAN = 128
_MAX_CACHE_CHECK = 8
_MAX_CACHE_BYTES = 32 * 1024 * 1024
_MIMES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
_WALLPAPER = re.compile(r"bg_([a-z0-9_-]{1,64})\.(?:png|jpe?g|webp)", re.I | re.ASCII)
_UPDATE = re.compile(r"update_bk(?:\.[0-9a-f]{8,32})?\.png")
# These two ordinary PNGs were decoded and inspected in launcher 1.0.2.2.
_TITLES = {
    "e31d04ad0a74e4b64c25a640cb3d65cb8dadc7d90a1bf59fb6cb5ae3b5f03e0d": "雪地围炉",
    "d1fd3fbae4d879286fd83a02bf11a631352d51b6b7c6e157122269f2928c0a9c": "星夜原野",
}


class _ImageStream(io.BytesIO):
    """Limit the number of framing operations on images with excessive tiny chunks."""

    def __init__(self, data):
        super().__init__(data)
        self.remaining = 8192

    def read(self, size=-1):
        if self.remaining == 0:
            raise ValueError("Too many image records")
        self.remaining -= 1
        return super().read(size)


def _landscape(width, height):
    return (640 <= width <= 8192 and 360 <= height <= 8192 and height < width <= 4 * height
            and width * height <= 20_000_000)


def _png_dimensions(data):
    width, height, bits, color = struct.unpack_from(">IIBB", data, 16)
    if not _landscape(width, height):
        return 0, 0
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color)
    if (not channels or bits not in (1, 2, 4, 8, 16) or (color == 3 and bits == 16)
            or (color not in (0, 3) and bits < 8)):
        return 0, 0
    passes = [(0, 0, 1, 1)]
    if data[28]:  # The seven Adam7 passes have independently padded scanlines.
        passes = [(0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
                  (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2)]
    expected = 0
    for x, y, dx, dy in passes:
        if width > x and height > y:
            columns = (width - x + dx - 1) // dx
            rows = (height - y + dy - 1) // dy
            expected += rows * (1 + (columns * bits * channels + 7) // 8)
    if expected > 32 * 1024 * 1024:
        return 0, 0
    view = memoryview(data)
    decoder = zlib.decompressobj()
    pos = 8
    remaining = expected
    for _ in range(4096):
        if pos + 12 > len(view):
            break
        length = struct.unpack_from(">I", view, pos)[0]
        end = pos + 8 + length
        if end + 4 > len(view) or zlib.crc32(view[pos + 4:end]) != struct.unpack_from(">I", view, end)[0]:
            break
        if view[pos + 4:pos + 8] == b"IDAT":
            # Count the decoded rows without materializing a full 32 MiB raster.
            for start in range(pos + 8, end, 65536):
                block = view[start:min(start + 65536, end)]
                while block:
                    remaining -= len(decoder.decompress(block, min(remaining + 1, 256 * 1024)))
                    if remaining < 0 or decoder.unused_data:
                        return 0, 0
                    block = decoder.unconsumed_tail
        pos = end + 4
        if pos == len(view) and decoder.eof and remaining == 0:
            return width, height
    return 0, 0


def _dimensions(data, ext):
    if ext == ".png":
        return _png_dimensions(data)
    if ext == ".webp":
        kind = data[12:16]
        if kind == b"VP8X":
            return 1 + int.from_bytes(data[24:27], "little"), 1 + int.from_bytes(data[27:30], "little")
        if kind == b"VP8 ":
            w, h = struct.unpack_from("<HH", data, 26)
            return w & 0x3fff, h & 0x3fff
        if kind == b"VP8L":
            dims = struct.unpack_from("<I", data, 21)[0]
            return 1 + (dims & 0x3fff), 1 + ((dims >> 14) & 0x3fff)
    else:  # JPEG frame headers carry the decoded width and height.
        pos = 2
        for _ in range(512):
            if data[pos:pos + 1] != b"\xff":
                break
            pos += 1
            marker = data[pos]
            if marker == 0xff:
                continue
            length = struct.unpack_from(">H", data, pos + 1)[0]
            if length < 2 or pos + 1 + length > len(data) or marker == 0xda:
                break
            if 0xc0 <= marker <= 0xcf and marker not in (0xc4, 0xc8, 0xcc):
                height, width = struct.unpack_from(">HH", data, pos + 4)
                return width, height
            pos += 1 + length
    return 0, 0


def _image_digest(data, ext):
    digest = hashlib.sha256(data).hexdigest()
    if ext == ".png":
        # Repeated archives and their extracted files share content, not paths.
        with _PNG_LOCK:
            if digest in _TITLES or digest in _VERIFIED_PNGS:
                return digest
    try:
        if not game._container(_ImageStream(data), ext, len(data)):
            return None
        if _landscape(*_dimensions(data, ext)):
            if ext == ".png":
                with _PNG_LOCK:
                    if len(_VERIFIED_PNGS) >= 64:
                        _VERIFIED_PNGS.pop()
                    _VERIFIED_PNGS.add(digest)
            return digest
    except (ValueError, IndexError, struct.error, zlib.error):
        pass
    return None


def _read_digest(path, identity):
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        if opened.st_nlink != 1 or game._identity(opened) != identity:
            raise OSError("Image file changed before opening")
        data = stream.read(opened.st_size + 1)
        if len(data) != opened.st_size or game._identity(os.fstat(stream.fileno())) != identity:
            raise OSError("Image file changed during reading")
    return _image_digest(data, path.suffix.lower())


_scan_digest = lru_cache(maxsize=64)(_read_digest)


def _file_digest(path, identity, *, verify=False):
    # Keep transient open/sharing failures out of the identity cache.
    try:
        return _read_digest(path, identity) if verify else _scan_digest(path, identity)
    except OSError:
        return None


def _row(identifier, title, source, path):
    return {"id": identifier, "title": title, "source": source, "kind": "image",
            "mime": _MIMES[path.suffix.lower()], "path": path}


def _wallpapers(root, seen):
    folder = root / "AppData" / "MediaCache"
    if not game._dir(folder):
        return []
    candidates = []
    try:
        with os.scandir(folder) as entries:
            for index, entry in enumerate(islice(entries, _MAX_CACHE_SCAN + 1)):
                if index == _MAX_CACHE_SCAN:
                    # A partial listing cannot identify which wallpaper is current.
                    return []
                match = _WALLPAPER.fullmatch(entry.name)
                if match:
                    path = Path(entry.path)
                    info = game._file(path, _MAX_IMAGE)
                    if info:
                        stamp = match[1]
                        # The official numeric suffix is the publication/cache timestamp.
                        order = int(stamp) if stamp.isdecimal() else info.st_mtime_ns // 1_000_000
                        candidates.append((order, info.st_mtime_ns, path, game._identity(info)))
    except OSError:
        pass
    rows = []
    remaining = _MAX_CACHE_BYTES
    for _, _, path, identity in sorted(candidates, reverse=True)[:_MAX_CACHE_CHECK]:
        size = identity[2]
        if size > remaining:
            continue
        remaining -= size
        digest = _file_digest(path, identity)
        if digest and digest not in seen:
            identifier = "launcher.current" if not rows else "launcher.cached-" + digest[:24]
            title = "当前版本壁纸" if not rows else f"往期版本壁纸（{len(rows)}）"
            rows.append(_row(identifier, _TITLES.get(digest, title), "官方启动器 · 版本壁纸", path))
            seen.add(digest)
    return rows


def _asar_entries(stream, archive_size):
    prefix = stream.read(16)
    if len(prefix) != 16:
        return 0, {}
    marker, header_size, payload_size, text_size = struct.unpack("<4I", prefix)
    start = 8 + header_size
    if (marker != 4 or not 0 < text_size <= _MAX_HEADER or start > archive_size
            or header_size != 4 + payload_size or payload_size != 4 + ((text_size + 3) & ~3)):
        return 0, {}
    directory = json.loads(stream.read(text_size).decode("utf-8"))
    for key in ("_next", "static", "media"):
        files = directory.get("files") if isinstance(directory, dict) else None
        directory = files.get(key) if isinstance(files, dict) else None
        if not isinstance(directory, dict) or "link" in directory or directory.get("unpacked"):
            return 0, {}
    entries = directory.get("files")
    return start, entries if isinstance(entries, dict) else {}


def _location(entry, available):
    if not isinstance(entry, dict) or "link" in entry or "files" in entry or entry.get("unpacked"):
        return None
    size, offset = entry.get("size"), entry.get("offset")
    if (type(size) is not int or not 0 < size <= _MAX_IMAGE or not isinstance(offset, str)
            or not re.fullmatch(r"[0-9]{1,18}", offset) or int(offset) + size > available):
        return None
    integrity = entry.get("integrity")
    digest = None
    if integrity is not None:
        if not isinstance(integrity, dict) or integrity.get("algorithm") != "SHA256":
            return None
        digest = integrity.get("hash")
        if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
            return None
    return int(offset), size, digest


def _prepare_cache(path):
    # mkdir may create a new cache, but must never descend through a junction.
    ancestor = next((p for p in path.parents if p.exists()), None)
    if not game._dir(ancestor):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    return game._dir(path.parent)


def _store(path, data):
    if not _prepare_cache(path):
        return False
    with atomic_writer(path) as output:
        output.write(data)
    return True


def _cached(path, size, digest):
    # Recheck the bytes of extracted artwork. A same-size rewrite can retain its timestamp.
    info = game._file(path, size)
    return info and info.st_size == size and _file_digest(path, game._identity(info), verify=True) == digest


def _archive_image(stream, info, start, location, cache, seen):
    offset, size, expected = location
    if expected and expected in seen:
        return None
    if expected:
        path = cache / (expected + ".png")
        if _cached(path, size, expected):
            return expected, path
    stream.seek(start + offset)
    data = stream.read(size)
    digest = _image_digest(data, ".png") if len(data) == size else None
    if not digest or (expected and digest != expected) or digest in seen:
        return None
    if game._identity(os.fstat(stream.fileno())) != game._identity(info):
        return None
    path = cache / (digest + ".png")
    with _CACHE_WRITE_LOCK:
        if not _cached(path, size, digest):
            try:
                if not _store(path, data):
                    return None
            except OSError:
                # Another process may already have published this same immutable image.
                if not _cached(path, size, digest):
                    return None
    return digest, path


def _packaged(build, cache, seen):
    archive = build / "resources" / "app.asar"
    info = game._file(archive)
    if not info:
        return []
    rows = []
    try:
        with archive.open("rb") as stream:
            opened = os.fstat(stream.fileno())
            if opened.st_nlink != 1 or game._identity(opened) != game._identity(info):
                return []
            start, entries = _asar_entries(stream, info.st_size)
            updates = [name for name in entries if _UPDATE.fullmatch(name)]
            # Only these two known artwork slots can be selected from the ASAR.
            slots = [("main.png", "launcher.main", "内置主画面")]
            if len(updates) == 1:
                slots.append((updates[0], "launcher.update", "更新界面壁纸"))
            for name, identifier, title in slots:
                location = _location(entries.get(name), info.st_size - start)
                if not location:
                    continue
                image = _archive_image(stream, info, start, location, cache, seen)
                if image:
                    digest, path = image
                    rows.append(_row(identifier, _TITLES.get(digest, title), "官方启动器 · 内置背景", path))
                    seen.add(digest)
    except (OSError, ValueError, RecursionError):
        pass
    return rows


def artwork(installation: dict, cache: Path) -> list[dict]:
    """List verified local launcher artwork in display order, preferring the version wallpaper."""
    build = game._local_path(installation.get("launcherDir"))
    if not game._dir(build):
        return []
    root = build.parent if game._version(build.name) else build
    seen = set()
    rows = _wallpapers(root, seen)
    cache = game._local_path(str(cache))
    game_dir = game._local_path(installation.get("gameDir"))
    if cache:
        destination = cache / "launcher"
        if not any(destination.is_relative_to(p) for p in (root, game_dir) if p):
            rows.extend(_packaged(build, destination, seen))
    return rows
