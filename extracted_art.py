"""从玩家选定的已解包目录读取横屏壁纸。来源标记为「本机素材目录」。

含根目录及其下 6 层，最多遍历 4096 个目录项、检查 256 个候选文件、收录 128 项。
PNG/JPEG/WebP 最大 64 MiB，MP4/WebM 最大 512 MiB。宽 > 高，至少 960×540，
单边最多 8192 像素，总像素最多 3600 万。三张已知的 1024×1024 地图只在文件指纹
完全匹配时供手动选择。核对容器和地图文件字节，不解码像素或复制文件。
"""

from __future__ import annotations

import hashlib
import os
import struct
from collections import deque
from itertools import islice
from pathlib import Path

import game


_MAX_DEPTH = 6
_MAX_ENTRIES = 4096
_MAX_CANDIDATES = 256
_MAX_ITEMS = 128
_MAX_IMAGE = 64 * 1024 * 1024
_MAX_VIDEO = 512 * 1024 * 1024
_MIMES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
          ".mp4": "video/mp4", ".webm": "video/webm"}

# Original WebP exports of three CN Android 1.0.1 maps, resource revision 3292500.
# Size prefilters ensure that unrelated square artwork never triggers an unbounded digest.
_MAPS = {
    967_560: ("529fec015dd041bf16ef5d879b053a727a2dbf942f7921df261f8faa30debc7c", "新芽山谷地图"),
    1_102_186: ("5f01f2eb55f6333f72daad4ac8c69da03984770e7e5d3b0e1e7cbe24863c602c", "弗利斯城邦地图"),
    987_312: ("b7099f8df55cf87d7418a33c226bbef65c4e3abb8c90ec8a4e1b360a03921e27", "夏露露村地图"),
}


def _landscape(width, height):
    return 960 <= width <= 8192 and 540 <= height < width and width * height <= 36_000_000


class _Probe:
    """Bound fragmented metadata walks, including calls made by game._container."""

    def __init__(self, stream):
        self.stream = stream
        self.seek = stream.seek
        self.tell = stream.tell
        self.reads_left = 8192
        self.bytes_left = 256 * 1024

    def read(self, count):
        self.reads_left -= 1
        self.bytes_left -= count
        if self.reads_left < 0 or self.bytes_left < 0:
            raise ValueError("media metadata budget exceeded")
        return self.stream.read(count)

    def at(self, offset, count):
        self.seek(offset)
        data = self.read(count)
        if len(data) != count:
            raise ValueError("short media field")
        return data


def _jpeg_size(probe, size):
    offset = 2
    while offset + 4 <= size:
        if probe.at(offset, 1) != b"\xff":
            break
        marker = probe.read(1)
        while marker == b"\xff":
            marker = probe.read(1)
        length = int.from_bytes(probe.read(2), "big")
        offset = probe.tell() + length - 2
        if length < 2 or offset > size or marker == b"\xda":
            break
        if marker in (b"\xc0", b"\xc1", b"\xc2") and length >= 11:
            precision, height, width, channels = struct.unpack(">BHHB", probe.read(6))
            if precision in (8, 12) and channels in (1, 3, 4) and length == 8 + 3 * channels:
                return width, height
            break
    return 0, 0


def _webp_size(probe, size):
    offset = 12
    canvas = None
    while offset + 8 <= size:
        kind, length = struct.unpack("<4sI", probe.at(offset, 8))
        if offset + 8 + length > size:
            break
        frame_size = None
        if kind == b"VP8X":
            if offset != 12 or length != 10:
                break
            header = probe.read(10)
            if header[0] & 0xc3 or header[1:4] != bytes(3):  # Reserved flags or an animation.
                break
            canvas = int.from_bytes(header[4:7], "little") + 1, int.from_bytes(header[7:10], "little") + 1
        elif kind == b"VP8 " and length > 10:
            frame = probe.read(10)
            if frame[3:6] == b"\x9d\x01\x2a" and not frame[0] & 1:
                width, height = struct.unpack("<HH", frame[6:])
                frame_size = width & 0x3fff, height & 0x3fff
        elif kind == b"VP8L" and length > 5:
            signature, bits = struct.unpack("<BI", probe.read(5))
            if signature == 0x2f and bits >> 29 == 0:
                frame_size = (bits & 0x3fff) + 1, ((bits >> 14) & 0x3fff) + 1
        if frame_size:
            return frame_size if canvas is None or canvas == frame_size else (0, 0)
        offset += 8 + length + (length & 1)
    return 0, 0


def _image(probe, ext, size):
    if ext == ".png":
        width, height, depth, color = struct.unpack(">IIBB", probe.at(16, 10))
        depths = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
        if depth not in depths.get(color, ()):
            return False, None
    elif ext == ".webp":
        width, height = _webp_size(probe, size)
    else:
        width, height = _jpeg_size(probe, size)
    probe.seek(0)
    if _landscape(width, height):
        return game._container(probe, ext, size), None
    known = _MAPS.get(size) if ext == ".webp" and (width, height) == (1024, 1024) else None
    if known and game._container(probe, ext, size):
        probe.seek(0)
        if hashlib.sha256(probe.stream.read(size)).hexdigest() == known[0]:
            return True, known[1]
    return False, None


def _boxes(probe, start, end):
    """Yield bounded ISO BMFF children. Skip media payloads by their declared extent."""
    while start < end:
        if end - start < 8:
            raise ValueError("incomplete box")
        size, kind = struct.unpack(">I4s", probe.at(start, 8))
        body = start + 8
        if size == 1:
            size = int.from_bytes(probe.at(body, 8), "big")
            body += 8
        elif size == 0:
            size = end - start
        stop = start + size
        if not body <= stop <= end:
            raise ValueError("invalid box length")
        yield kind, body, stop
        start = stop


def _box_map(probe, bounds):
    return {kind: (start, end) for kind, start, end in _boxes(probe, *bounds)}


def _mp4_track(probe, start, end):
    track = _box_map(probe, (start, end))
    media = _box_map(probe, track.get(b"mdia", (0, 0)))
    handler, stop = media.get(b"hdlr", (0, 0))
    if stop - handler < 24 or probe.at(handler + 8, 4) != b"vide":
        return None
    info = _box_map(probe, media.get(b"minf", (0, 0)))
    table = _box_map(probe, info.get(b"stbl", (0, 0)))
    desc, stop = table.get(b"stsd", (0, 0))
    if stop - desc < 8 or probe.at(desc, 4) != bytes(4):
        return None
    count = int.from_bytes(probe.read(4), "big")
    header, header_end = track.get(b"tkhd", (0, 0))
    if header_end - header < 84:
        return None
    version = probe.at(header, 1)[0]
    if version > 1 or (version == 1 and header_end - header < 96):
        return None
    number = int.from_bytes(probe.at(header + (20 if version else 12), 4), "big")
    # The first two columns of the track matrix describe display rotation.
    a, b, _, c, d = struct.unpack(">iiiii", probe.at(header_end - 44, 20))
    rotated = a == d == 0 and b != 0 and c != 0
    video_codecs = {b"avc1", b"avc3", b"hvc1", b"hev1", b"av01", b"vp09", b"mp4v"}
    for codec, body, entry_end in islice(_boxes(probe, desc + 8, stop), count):
        if codec in video_codecs and entry_end - body >= 78:
            width, height = struct.unpack(">HH", probe.at(body + 24, 4))
            if rotated:
                width, height = height, width
            if number and _landscape(width, height):
                sizes, stop = table.get(b"stsz", table.get(b"stz2", (0, 0)))
                populated = stop - sizes >= 12 and probe.at(sizes + 8, 4) != bytes(4)
                return number, populated
    return None


def _fragment_tracks(probe, start, end):
    for kind, body, stop in _boxes(probe, start, end):
        if kind == b"traf":
            fragment = _box_map(probe, (body, stop))
            header, header_end = fragment.get(b"tfhd", (0, 0))
            run, run_end = fragment.get(b"trun", (0, 0))
            if header_end - header >= 8 and run_end - run >= 8 and probe.at(run + 4, 4) != bytes(4):
                yield int.from_bytes(probe.at(header + 4, 4), "big")


def _mp4(probe, size):
    boxes = _boxes(probe, 0, size)
    kind, start, end = next(boxes)
    if kind != b"ftyp" or not 8 <= end - start <= 1024 or (end - start) % 4:
        return False
    brands = probe.at(start, end - start)
    compatible = {brands[:4]} | {brands[i:i + 4] for i in range(8, len(brands), 4)}
    if not compatible.intersection((b"isom", b"iso2", b"iso4", b"iso5", b"iso6", b"mp41", b"mp42",
                                    b"avc1", b"M4V ", b"dash", b"MSNV")):
        return False
    has_data = False
    video_tracks = set()
    populated = set()
    for kind, start, end in boxes:
        if kind == b"mdat" and end > start:
            has_data = True
        elif kind == b"moov":
            for tag, body, stop in _boxes(probe, start, end):
                if tag == b"trak" and (track := _mp4_track(probe, body, stop)):
                    number, has_samples = track
                    video_tracks.add(number)
                    if has_samples:
                        populated.add(number)
        elif kind == b"moof" and not video_tracks.intersection(populated):
            populated.update(_fragment_tracks(probe, start, end))
    return has_data and bool(video_tracks.intersection(populated))


def _vint(data, offset=0, *, identifier=False):
    """Read one EBML variable-length integer. None denotes an unknown element size."""
    if offset >= len(data):
        raise ValueError("missing variable-length integer")
    width = 9 - data[offset].bit_length()
    if width > (4 if identifier else 8) or offset + width > len(data):
        raise ValueError("invalid variable-length integer")
    value = int.from_bytes(data[offset:offset + width], "big")
    if not identifier:
        mask = (1 << (7 * width)) - 1
        value &= mask
        if value == mask:
            value = None
    return value, width


def _elements(probe, start, end):
    while start < end:
        head = probe.at(start, min(12, end - start))
        kind, key_width = _vint(head, identifier=True)
        size, length_width = _vint(head, key_width)
        body = start + key_width + length_width
        if size is None and kind not in (0x18538067, 0x1f43b675):  # Segment, Cluster
            raise ValueError("unknown nested element size")
        stop = end if size is None else body + size
        if stop > end:
            raise ValueError("invalid element length")
        yield kind, body, stop
        start = stop


def _element_map(probe, bounds):
    return {kind: (start, end) for kind, start, end in _elements(probe, *bounds)}


def _field(probe, fields, key, limit=8):
    start, end = fields.get(key, (0, 0))
    return probe.at(start, end - start) if 0 < end - start <= limit else b""


def _webm_tracks(probe, start, end):
    tracks = set()
    for kind, body, stop in _elements(probe, start, end):
        if kind != 0xae:  # TrackEntry
            continue
        track = _element_map(probe, (body, stop))
        codec = _field(probe, track, 0x86)
        if int.from_bytes(_field(probe, track, 0x83), "big") != 1 or codec not in (b"V_VP8", b"V_VP9", b"V_AV1"):
            continue
        video = _element_map(probe, track.get(0xe0, (0, 0)))
        width = int.from_bytes(_field(probe, video, 0xb0), "big")
        height = int.from_bytes(_field(probe, video, 0xba), "big")
        number = int.from_bytes(_field(probe, track, 0xd7), "big")
        if number and _landscape(width, height):
            tracks.add(number)
    return tracks


def _webm(probe, size):
    outer = _elements(probe, 0, size)
    kind, start, end = next(outer)
    if kind != 0x1a45dfa3 or _field(probe, _element_map(probe, (start, end)), 0x4282) != b"webm":
        return False
    for kind, start, end in outer:
        if kind != 0x18538067:  # Segment
            continue
        tracks = set()
        for tag, body, stop in _elements(probe, start, end):
            if tag == 0x1654ae6b:  # Tracks
                tracks.update(_webm_tracks(probe, body, stop))
            elif tag == 0x1f43b675 and tracks:  # Cluster
                for block, pos, limit in _elements(probe, body, stop):
                    if block == 0xa0:  # BlockGroup contains a Block
                        pos, limit = _element_map(probe, (pos, limit)).get(0xa1, (0, 0))
                    elif block != 0xa3:  # SimpleBlock
                        continue
                    if limit - pos >= 5:
                        number, width = _vint(probe.at(pos, min(8, limit - pos)))
                        if number in tracks and limit - pos > width + 3:
                            return True
    return False


def video_mime(stream, ext: str, size: int) -> str | None:
    """Verify an MP4/WebM in a caller-owned seekable stream of the given byte size."""
    ext = ext.lower()
    if ext not in (".mp4", ".webm") or not 0 < size <= _MAX_VIDEO:
        return None
    probe = _Probe(stream)
    try:
        valid = _mp4(probe, size) if ext == ".mp4" else _webm(probe, size)
        return _MIMES[ext] if valid else None
    except (OSError, ValueError, StopIteration, struct.error):
        return None


def _inspect(path: Path) -> tuple[str, str | None] | None:
    """Return MIME and optional recognized map name for this open regular file."""
    ext = path.suffix.lower()
    mime = _MIMES.get(ext)
    if not mime or game._local_path(str(path)) != path:
        return None
    limit = _MAX_VIDEO if ext in (".mp4", ".webm") else _MAX_IMAGE
    before = game._file(path, limit)
    if not before:
        return None
    identity = game._identity(before)
    try:
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            info = os.fstat(stream.fileno())
            if info.st_nlink != 1 or game._identity(info) != identity:
                return None
            map_name = None
            if mime.startswith("video/"):
                valid = video_mime(stream, ext, info.st_size) is not None
            else:
                valid, map_name = _image(_Probe(stream), ext, info.st_size)
            after = game._file(path, limit) if valid else None
            if after and game._identity(after) == identity and game._identity(os.fstat(stream.fileno())) == identity:
                return mime, map_name
    except (OSError, ValueError, StopIteration, struct.error):
        pass
    return None


def media_mime(path: Path) -> str | None:
    """Verify a local wallpaper file and return its MIME for other artwork providers."""
    result = _inspect(path)
    return result[0] if result else None


def _candidates(root):
    folders = deque([(root, 0)])
    remaining = _MAX_ENTRIES
    while folders and remaining:
        folder, depth = folders.popleft()
        if not game._dir(folder):
            continue
        batch = []
        try:
            with os.scandir(folder) as entries:
                batch.extend(islice(entries, remaining))
        except OSError:
            pass  # Entries already read still count toward the global limit.
        remaining -= len(batch)
        for entry in sorted(batch, key=lambda e: (e.name.casefold(), e.name)):
            path = folder / entry.name
            if game._local_path(str(path)) != path:
                continue
            try:
                if entry.is_dir(follow_symlinks=False):
                    if depth < _MAX_DEPTH:
                        folders.append((path, depth + 1))
                elif path.suffix.lower() in _MIMES and entry.is_file(follow_symlinks=False):
                    yield path
            except OSError:
                continue


def artwork(installation: dict, cache: Path) -> list[dict]:
    """读取选定目录中的原件。标识仅取决于带扩展名的相对路径，移动整个目录后仍可用。"""
    value = installation.get("artworkDir")
    root = game._local_path(str(value) if isinstance(value, Path) else value)
    if root is None or root == root.parent:
        return []
    rows = []
    posters = {}
    for path in islice(_candidates(root), _MAX_CANDIDATES):
        inspected = _inspect(path)
        if inspected is None:
            continue
        mime, map_name = inspected
        relative = path.relative_to(root).as_posix().encode("utf-8", errors="surrogatepass")
        identifier = "local." + hashlib.sha256(relative).hexdigest()
        kind = mime.split("/", 1)[0]
        row = {"id": identifier, "title": map_name or path.stem, "kind": kind, "mime": mime,
               "path": path, "source": "本机素材目录"}
        if map_name:
            row["automatic"] = False
        rows.append(row)
        if kind == "image":
            posters.setdefault((path.parent, path.stem.casefold()), identifier)
        if len(rows) == _MAX_ITEMS:
            break
    for row in rows:
        if row["kind"] == "video":
            path = row["path"]
            poster = posters.get((path.parent, path.stem.casefold()))
            if poster:
                row["posterId"] = poster
    return rows
