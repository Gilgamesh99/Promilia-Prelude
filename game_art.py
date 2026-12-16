"""Read named background artwork from the installed game's ordinary data files."""

from __future__ import annotations

import hashlib
import io
import os
import re
import stat
import struct
import threading
import zipfile
import zlib
from collections import Counter
from contextlib import contextmanager
from itertools import islice
from pathlib import Path, PurePosixPath

import extracted_art
import game
import launcher_art


_MIB = 1024 * 1024
_IMAGE_LIMIT = 12 * _MIB
_ARCHIVE_LIMIT = 64 * _MIB
_SCAN_ENTRIES = 24
_MAX_ART = 8
# Stable lock stripes keep publication for one path exclusive without retaining every past path.
_CACHE_LOCKS = tuple(threading.Lock() for _ in range(32))
_NATIVE_LOCK = threading.Lock()
_NATIVE_DIGESTS = {}
_IMAGE_TYPES = {".png": "image/png", ".webp": "image/webp", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
_VIDEO_TYPES = {".mp4": "video/mp4", ".webm": "video/webm"}
_PACKED_TYPES = {**_IMAGE_TYPES, **_VIDEO_TYPES}
_PLOT = "tex_plotskip_bg_bg01"
# Run only on landscape artwork with a meaningful resource name. The only UI
# treatment explicitly admitted is the real, optional plot transition backdrop.
_EXCLUDED = re.compile(r"icon|atlas|sprite|thumb|button|mask|logo|font|normalmap|tile|portrait", re.I)
_SLOTS = (
    (re.compile(r"load(?:ing|screen)|载入|加载", re.I), "游戏载入画面"),
    (re.compile(r"wallpaper|key[_-]?visual|splash|主视觉|壁纸", re.I), "游戏主视觉"),
    (re.compile(r"title|login|start[_-]?screen|标题|登录", re.I), "游戏标题画面"),
    (re.compile(r"background|backdrop|背景", re.I), "游戏场景背景"),
    (re.compile(r"opening|intro|cinematic|trailer|过场|片头|开场|预告", re.I), "游戏过场画面"),
)


def _title(name):
    path = PurePosixPath(name)
    if path.stem.casefold() == _PLOT:
        return "剧情界面 · 灰阶渐影"
    if _EXCLUDED.search(name):
        return None
    return next((title for pattern, title in _SLOTS if pattern.search(name)), None)


def _row(key, title, source, path, *, mime=None, treatment=False):
    identifier = ("game.plot-fade" if treatment else
                  "game." + hashlib.sha256(key.casefold().encode("utf-8")).hexdigest()[:24])
    mime = mime or _IMAGE_TYPES[path.suffix.lower()]
    entry = {"id": identifier, "title": title, "source": source, "kind": mime.split("/", 1)[0],
             "mime": mime, "path": path}
    if treatment or title == "剧情界面 · 灰阶渐影":
        entry["automatic"] = False
    return entry


@contextmanager
def _opened(path, limit):
    info = game._file(path, limit)
    if not info:
        raise ValueError("Missing or unsupported artwork source")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        identity = game._identity(info)
        opened = os.fstat(stream.fileno())
        if opened.st_nlink != 1 or game._identity(opened) != identity:
            raise ValueError("Artwork source changed")
        yield stream, info
        if game._identity(os.fstat(stream.fileno())) != identity:
            raise ValueError("Artwork source changed")


def _cache_file(cache, data, suffix, digest):
    path = cache / (digest + suffix)
    # An open Windows reader can deny os.replace. Keep the complete check/write
    # sequence under the same lock, so a second request reuses the published file.
    with _CACHE_LOCKS[hash(path) % len(_CACHE_LOCKS)]:
        if game._small(path, len(data)) == data:
            return path
        try:
            if launcher_art._store(path, data):
                return path if game._file(path, len(data)) else None
        except OSError:
            pass  # Another process can publish the same content between the two checks.
        return path if game._small(path, len(data)) == data else None


def _png(pixels, width, height, channels):
    parts = [b"\x89PNG\r\n\x1a\n"]

    def chunk(tag, blocks):
        parts.append(struct.pack(">I4s", sum(map(len, blocks)), tag))
        crc = zlib.crc32(tag)
        for block in blocks:
            parts.append(block)
            crc = zlib.crc32(block, crc)
        parts.append(struct.pack(">I", crc))

    stride = width * channels
    # Unity's first row is at the bottom. A zero PNG filter preserves the RGBA
    # bytes, including semi-transparent pixels, without a platform image library.
    encoder = zlib.compressobj(3)
    packed = []
    for start in range(len(pixels) - stride, -1, -stride):
        block = encoder.compress(b"\0" + pixels[start:start + stride])
        if block:
            packed.append(block)
    packed.append(encoder.flush())
    header = struct.pack(">IIBBBBB", width, height, 8, {3: 2, 4: 6}[channels], 0, 0, 0)
    chunk(b"IHDR", [header])
    chunk(b"IDAT", packed)
    chunk(b"IEND", [])
    return b"".join(parts)


def _cached_png(path, size, digest):
    with _CACHE_LOCKS[hash(path) % len(_CACHE_LOCKS)]:
        try:
            with _opened(path, size) as (stream, info):
                if info.st_size != size:
                    return False
                check = hashlib.sha256()
                while size:
                    block = stream.read(min(size, 256 * 1024))
                    if not block:
                        return False
                    check.update(block)
                    size -= len(block)
                return check.hexdigest() == digest
        except (OSError, ValueError):
            return False


def _native_image(cache, raw, width, height, channels):
    # Keep only digests. An in-place update can preserve both size and mtime,
    # so check the source pixels and the cached PNG before skipping compression.
    key = width, height, channels, hashlib.sha256(raw).digest()
    with _NATIVE_LOCK:
        cached = _NATIVE_DIGESTS.get(key)
    if cached:
        digest, size = cached
        path = cache / (digest + ".png")
        if _cached_png(path, size, digest):
            return digest, path
    png = _png(raw, width, height, channels)
    digest = hashlib.sha256(png).hexdigest()
    with _NATIVE_LOCK:
        if key not in _NATIVE_DIGESTS and len(_NATIVE_DIGESTS) >= 64:
            _NATIVE_DIGESTS.pop(next(iter(_NATIVE_DIGESTS)))
        _NATIVE_DIGESTS[key] = digest, len(png)
    return digest, _cache_file(cache, png, ".png", digest)


def _texture_objects(stream, size):
    """Bound the stripped Unity 2022.3 (v22, PC, little-endian) object table."""
    header = stream.read(48)
    if len(header) != 48 or header[8:17] != b"\0\0\0\x16\0\0\0\0\0":
        return
    meta_size, declared, data_start = struct.unpack_from(">IQQ", header, 20)
    if not (declared == size and 0 < meta_size <= _MIB and 48 + meta_size <= data_start <= size):
        return
    meta = stream.read(meta_size)
    end_version = meta.find(b"\0", 0, 48)
    if not meta.startswith(b"2022.3.") or end_version < 0:
        return
    platform, trees, type_count = struct.unpack_from("<iBi", meta, end_version + 1)
    if platform != 19 or trees != 0 or not 0 < type_count <= 1024:
        return
    pos = end_version + 10
    textures = set()
    for index in range(type_count):
        class_id = struct.unpack_from("<i", meta, pos)[0]
        if class_id == 28:  # Texture2D
            textures.add(index)
        # Class, stripped flag, script index, optional MonoBehaviour script ID, type hash.
        pos += 23 + (16 if class_id == 114 else 0)
    count = struct.unpack_from("<i", meta, pos)[0]
    pos = (pos + 7) & ~3
    if not 0 < count <= 8192 or pos + count * 24 > len(meta):
        return
    for index in range(count):
        _, start, length, type_index = struct.unpack_from("<qQIi", meta, pos + index * 24)
        if type_index in textures and 128 <= length <= 512 and start + length <= size - data_start:
            yield data_start + start, length


def _texture(blob, sidecar_name):
    length = struct.unpack_from("<I", blob)[0]
    if not 1 <= length <= 128:
        return None
    name = blob[4:4 + length].decode("utf-8")
    title = _title(name)
    pos = (length + 7) & ~3
    if not title or pos + 112 > len(blob):
        return None
    width, height, byte_size, stripped, fmt, mips = struct.unpack_from("<6I", blob, pos + 8)
    if (fmt not in (3, 4) or stripped or mips != 1 or not 640 <= width <= 4096
            or not 360 <= height < width <= 4 * height or width * height > 4_000_000
            or byte_size != width * height * fmt or byte_size > _IMAGE_LIMIT):
        return None
    # Only a 2D texture with no custom platform blob and no inline image. The
    # StreamData path must name this very asset file's sibling, without directories.
    if struct.unpack_from("<II", blob, pos + 48) != (1, 2) or blob[pos + 88:pos + 96] != bytes(8):
        return None
    offset, count, path_length = struct.unpack_from("<QII", blob, pos + 96)
    if (count != byte_size or path_length != len(sidecar_name) or len(blob) != ((pos + 115 + path_length) & ~3)
            or blob[pos + 112:pos + 112 + path_length] != sidecar_name.encode("ascii")):
        return None
    return name, title, width, height, fmt, offset, count


def _native_rows(asset, cache, available):
    sidecar = asset.with_suffix(".assets.resS")
    results = []
    budget = 20 * _MIB
    with _opened(asset, 256 * _MIB) as (stream, info), _opened(sidecar, 512 * _MIB) as (pixels, storage):
        for start, length in islice(_texture_objects(stream, info.st_size), 256):
            stream.seek(start)
            try:
                texture = _texture(stream.read(length), sidecar.name)
            except (UnicodeError, struct.error):
                continue
            if not texture:
                continue
            name, title, width, height, channels, offset, count = texture
            if count > budget or offset + count > storage.st_size:
                continue
            budget -= count
            pixels.seek(offset)
            raw = pixels.read(count)
            if len(raw) != count:
                continue
            digest, path = _native_image(cache, raw, width, height, channels)
            del raw  # Release this raster before the next read.
            if path:
                source = "游戏本体 · 界面纹理" if name == _PLOT else "游戏本体 · Unity 纹理"
                row = _row(asset.name + "/" + name, title, source, path, treatment=name == _PLOT)
                results.append((digest, row))
            if len(results) == available:
                break
    return tuple(results)


def _files(folder, count):
    if game._dir(folder):
        try:
            with os.scandir(folder) as entries:
                for entry in islice(entries, count):
                    if entry.is_file(follow_symlinks=False):
                        yield Path(entry.path)
        except OSError:
            return


def _sources(data):
    streaming = data / "StreamingAssets"
    if game._dir(streaming):
        for directory in ("", "Loading", "Splash", "Background", "Backgrounds", "Wallpapers", "Movies", "Video"):
            yield from _files(streaming / directory, 48)
    for root, subdir in ((data / ".res", "BundleFiles"), (streaming / ".res", "")):
        if not game._dir(root):
            continue
        yield from _files(root, _SCAN_ENTRIES)
        for package in ("raw_base_package", "raw_streaming_package", "raw_nostreaming_package", "default_package"):
            yield from _files(root / package / subdir, _SCAN_ENTRIES)


def _zip_directory(stream, size):
    """Reject oversized/multidisk/ZIP64 directories before zipfile allocates them."""
    if size < 22:
        return 0
    stream.seek(size - 22)
    tail = stream.read(22)
    if not tail.startswith(b"PK\x05\x06"):
        stream.seek(max(0, size - 65557))  # maximum ZIP comment plus the 22-byte footer
        tail = stream.read(65557)
        footer = tail.rfind(b"PK\x05\x06")
        if footer < 0 or footer + 22 > len(tail):
            return 0
        tail = tail[footer:]
    _, disk, central_disk, count, total, length, start, comment = struct.unpack_from("<4s4H2IH", tail)
    if (disk == central_disk == 0 and count == total and 0 < total <= 128 and len(tail) == 22 + comment
            and total * 46 <= length <= 65536 and start + length + len(tail) == size):
        return count
    return 0


def _packed_format(head):
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    if head[4:8] == b"ftyp":
        return ".mp4"
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return ".webm"
    return None


def _packed_row(key, title, raw, suffix, cache):
    ext = _packed_format(raw[:16])
    if not ext or (suffix in _PACKED_TYPES and _PACKED_TYPES[suffix] != _PACKED_TYPES[ext]):
        return None
    if ext in _IMAGE_TYPES:
        digest = launcher_art._image_digest(raw, ext) if len(raw) <= _IMAGE_LIMIT else None
    else:
        mime = extracted_art.video_mime(io.BytesIO(raw), ext, len(raw))
        digest = hashlib.sha256(raw).hexdigest() if mime else None
    if digest:
        path = _cache_file(cache, raw, ext, digest)
        if path:
            return digest, _row(key, title, "游戏本体 · 美术资源包", path, mime=_PACKED_TYPES[ext])
    return None


def _zip_rows(stream, size, key, cache, budget, available):
    count = _zip_directory(stream, size)
    if not count:
        return
    with zipfile.ZipFile(stream) as archive:
        members = archive.infolist()
        if len(members) != count:
            return
        names = Counter(member.orig_filename.casefold() for member in members)
        for member in members:
            name = member.orig_filename
            path = PurePosixPath(name)
            ext = path.suffix.lower()
            if ((ext not in _PACKED_TYPES and ext not in ("", ".r", ".res"))
                    or names[name.casefold()] != 1 or path.is_absolute() or ".." in path.parts
                    or any(ch in name for ch in ("\\", ":", "\0")) or member.flag_bits & 1
                    or stat.S_ISLNK(member.external_attr >> 16)
                    or member.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                    or not 0 < member.file_size <= budget[0]
                    or member.file_size > max(1, member.compress_size) * 150):
                continue
            title = _title(name)
            if not title:
                continue
            # Count bytes even if a later CRC or image check fails.
            budget[0] -= member.file_size
            try:
                with archive.open(member) as source:
                    raw = source.read(member.file_size + 1)
                if len(raw) == member.file_size:
                    result = _packed_row(key + "/" + name, title, raw, ext, cache)
                    if result:
                        yield result
                        available -= 1
                        if not available:
                            return
            except (OSError, RuntimeError, ValueError, EOFError, zipfile.BadZipFile, zlib.error):
                continue


def _resource_rows(path, key, title, cache, budget, available):
    with _opened(path, _ARCHIVE_LIMIT) as (stream, info):
        head = stream.read(16)
        if head.startswith(b"PK\x03\x04"):
            return list(_zip_rows(stream, info.st_size, key, cache, budget, available))
        if not title or info.st_size > budget[0] or not _packed_format(head):
            return []
        budget[0] -= info.st_size
        stream.seek(0)
        raw = stream.read(info.st_size)
        if len(raw) == info.st_size:
            result = _packed_row(key, title, raw, path.suffix.lower(), cache)
            if result:
                return [result]
    return []


def artwork(installation: dict, cache: Path) -> list[dict]:
    """Discover verified local art without starting the game or scanning the full install."""
    game_dir = game._local_path(installation.get("gameDir"))
    if not game_dir or not game._dir(game_dir / "AzurPromilia_Data"):
        return []
    data = game_dir / "AzurPromilia_Data"
    cache = game._local_path(str(cache))
    cache = cache / "game" if cache else None
    launcher = game._local_path(installation.get("launcherDir"))
    if cache and any(cache.is_relative_to(root) for root in (game_dir, launcher) if root):
        cache = None
    rows = {}
    video_checks = 0
    budget = [24 * _MIB]  # Shared by loose images, raw image payloads and decompressed ZIP members.
    for path in _sources(data):
        name = path.relative_to(data).as_posix()
        ext = path.suffix.lower()
        try:
            title = _title(name)
            if ext in _IMAGE_TYPES and title:
                info = game._file(path, min(_IMAGE_LIMIT, budget[0]))
                if info:
                    budget[0] -= info.st_size
                    digest = launcher_art._file_digest(path, game._identity(info))
                    if digest:
                        rows.setdefault(digest, _row(name, title, "游戏本体 · 本地图像", path))
            elif ext in _VIDEO_TYPES and title and video_checks < 8:
                video_checks += 1
                mime = extracted_art.media_mime(path)
                if mime:
                    rows[name] = _row(name, title, "游戏本体 · 本地影片", path, mime=mime)
            elif cache and ext in (".r", ".res", ".zip"):
                for digest, row in _resource_rows(path, name, title, cache, budget, _MAX_ART - len(rows)):
                    rows.setdefault(digest, row)
        except (OSError, ValueError, EOFError, struct.error, zipfile.BadZipFile, NotImplementedError):
            continue
        if len(rows) >= _MAX_ART:
            break
    if cache and len(rows) < _MAX_ART:
        for name in ("resources.assets", "sharedassets0.assets"):
            asset = data / name
            try:
                for digest, row in _native_rows(asset, cache, _MAX_ART - len(rows)):
                    rows.setdefault(digest, row)
            except (OSError, ValueError, struct.error):
                continue
            if len(rows) >= _MAX_ART:
                break
    # Distinct source data can share a logical slot, e.g. the plot gradient in two asset files.
    catalog = {}
    for row in rows.values():
        catalog.setdefault(row["id"], row)
    return list(catalog.values())
