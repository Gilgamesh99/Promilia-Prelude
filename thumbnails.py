"""Bounded, on-demand gallery thumbnails for artwork already on disk."""

import hashlib
import io
import struct
import threading
from functools import lru_cache

import extracted_art
import game
import game_art
import launcher_art

try:
    from PIL import Image, ImageOps
except ImportError:  # A source checkout can still run the rest of the application.
    Image = ImageOps = None


SIZE = (400, 240)
MAX_BYTES = 64 * 1024 * 1024
MAX_PIXELS = 36_000_000
MAX_EDGE = 8192
MAX_OUTPUT = 512 * 1024
FORMATS = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP", "image/avif": "AVIF"}
_LOCKS = tuple(threading.Lock() for _ in range(32))
# Each full raster can be over 100 MiB, even when the compressed PNG is tiny.
_DECODERS = threading.BoundedSemaphore(2)


def _webp_size(stream, info):
    # libwebp allocates its canvas inside Image.open, before Image.thumbnail can check it.
    size = extracted_art._webp_size(extracted_art._Probe(stream), info.st_size)
    stream.seek(0)
    return size


@lru_cache(maxsize=256)
def _valid_thumbnail(path, identity):
    """Check the small cached WebP once per file identity, including after restart."""
    try:
        with game_art._opened(path, MAX_OUTPUT) as (stream, info):
            if game._identity(info) != identity:
                return False
            width, height = _webp_size(stream, info)
            if not (0 < width <= SIZE[0] and 0 < height <= SIZE[1]):
                return False
            with Image.open(stream, formats=("WEBP",)) as image:
                image.load()
                return True
    except (OSError, ValueError, EOFError, SyntaxError, struct.error, Image.DecompressionBombError):
        return False


def _render(path, mime, identity):
    with game_art._opened(path, MAX_BYTES) as (stream, info):
        if game._identity(info) != identity:
            raise ValueError("背景原件已变化。")
        if mime == "image/webp":
            width, height = _webp_size(stream, info)
            if not (0 < width <= MAX_EDGE and 0 < height <= MAX_EDGE and width * height <= MAX_PIXELS):
                raise ValueError("WebP 画布超出预览尺寸限制。")
        with Image.open(stream, formats=(FORMATS[mime],)) as image:
            if (max(image.size) > MAX_EDGE or image.width * image.height > MAX_PIXELS
                    or getattr(image, "is_animated", False)):
                raise ValueError("只支持尺寸范围内的静态背景预览。")
            # Resize before transposing to keep EXIF rotation from copying a full-size raster.
            orientation = image.getexif().get(274, 1)
            box = SIZE[::-1] if orientation in (5, 6, 7, 8) else SIZE
            image.thumbnail(box, Image.Resampling.LANCZOS)
            with ImageOps.exif_transpose(image) as preview, io.BytesIO() as output:
                preview.save(output, format="WEBP", quality=80, method=3)
                if not 0 < output.tell() <= MAX_OUTPUT:
                    raise ValueError("背景预览超出大小限制。")
                return output.getvalue()


def thumbnail(directory, identifier, revision, path, mime, info):
    """Return a complete thumbnail for precisely this source and revision."""
    if Image is None:
        raise FileNotFoundError("背景缩略图需要安装 Pillow。")
    stamp = ("webp-400x240-v1", identifier, revision)
    target = directory / (hashlib.sha256(repr(stamp).encode("utf-8")).hexdigest() + ".webp")
    with _LOCKS[hash(target) % len(_LOCKS)]:
        cached = game._file(target, MAX_OUTPUT)
        if cached and _valid_thumbnail(target, game._identity(cached)):
            return target, "image/webp"
        try:
            with _DECODERS:
                data = _render(path, mime, game._identity(info))
            if not launcher_art._store(target, data):
                raise FileNotFoundError("背景预览缓存目录不可用。")
        except (OSError, ValueError, EOFError, SyntaxError, struct.error, Image.DecompressionBombError) as exc:
            # A different process may already serve the complete same-revision file on Windows.
            cached = game._file(target, MAX_OUTPUT)
            if not cached or not _valid_thumbnail(target, game._identity(cached)):
                raise FileNotFoundError("无法生成背景缩略图。") from exc
        return target, "image/webp"
