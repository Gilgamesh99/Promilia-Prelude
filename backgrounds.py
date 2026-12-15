"""Select official artwork from the installation and serve verified website media offline."""

import hashlib
import http.client
import logging
import os
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

import extracted_art
import game
import game_art
import launcher_art
import thumbnails
import website_art
from version import VERSION

FORMATS = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/avif": ".avif",
           "video/mp4": ".mp4", "video/webm": ".webm"}
LIMITS = {"image": 40 * 1024 * 1024, "video": 160 * 1024 * 1024}
SITE = "https://azurpromilia.manjuu.com/"
_VERIFY_LOCKS = tuple(threading.Lock() for _ in range(32))


def official_url(url):
    parsed = urlsplit(url)
    return (parsed.scheme == "https" and parsed.hostname in website_art.TRUSTED_HOSTS and
            parsed.port in (None, 443) and parsed.username is None and parsed.password is None)


class OfficialRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        if not official_url(newurl):
            raise ValueError("官网素材的下载地址已变更。")
        return super().redirect_request(request, fp, code, msg, headers, newurl)


def valid_header(header, mime):
    if mime == "image/png":
        return header.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
    if mime == "image/jpeg":
        return header.startswith(b"\xff\xd8\xff")
    if mime == "image/webp":
        return header[:4] == b"RIFF" and header[8:12] == b"WEBP"
    if mime == "video/webm":
        return header.startswith(b"\x1aE\xdf\xa3")
    if mime == "image/avif":
        return header[4:8] == b"ftyp" and any(brand in header[8:] for brand in (b"avif", b"avis"))
    return mime == "video/mp4" and header[4:8] == b"ftyp"


def _local_revision(path, info):
    stamp = os.fsencode(path) + repr(game._identity(info)).encode("ascii")
    return hashlib.sha256(stamp).hexdigest()[:24]


def _frame_id(identifier):
    # The launcher exposes its previous current wallpaper under a cached ID after an update.
    return "launcher.current" if identifier.startswith("launcher.cached-") else identifier


def _read_local_digest(path, identity):
    with game_art._opened(path, identity[2]) as (stream, info):
        if game._identity(info) != identity:
            raise ValueError("Artwork changed before framing")
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
        return digest.hexdigest()


def _website_target(directory, row):
    url = row.get("url", "")
    if not row["id"].startswith("web.") or not official_url(url):
        raise FileNotFoundError
    digest = hashlib.sha256(url.encode()).hexdigest()[:24]
    return directory / "website" / (digest + FORMATS[row["mime"]])


def _matches_cache(path, row, identity):
    try:
        with game_art._opened(path, LIMITS[row["kind"]]) as (stream, info):
            if game._identity(info) != identity or not valid_header(stream.read(64), row["mime"]):
                return False
            if row.get("sha256"):
                stream.seek(0)
                digest = hashlib.sha256()
                for block in iter(lambda: stream.read(256 * 1024), b""):
                    digest.update(block)
                return digest.hexdigest() == row["sha256"]
            return True
    except (OSError, ValueError):
        return None  # The file was inaccessible or changed while it was being verified.


def download(row, destination):
    url, mime = row["url"], row["mime"]
    if not official_url(url):
        raise ValueError("官网素材地址无效。")
    request = urllib.request.Request(url, headers={"User-Agent": f"Mozilla/5.0 PromiliaPrelude/{VERSION}",
        "Referer": row.get("referer", SITE), "Accept-Encoding": "identity"})
    opener = urllib.request.build_opener(OfficialRedirect())
    limit = LIMITS[row["kind"]]
    deadline = time.monotonic() + 90
    with opener.open(request, timeout=12) as response:
        length = response.headers.get("Content-Length")
        if response.status != 200 or (length is not None and not 0 < int(length) <= limit):
            raise ValueError("官网素材大小或响应无效。")
        total = 0
        digest = hashlib.sha256()
        head = response.read(64)
        if not valid_header(head, mime):
            raise ValueError("官网素材格式已变更。")
        destination.parent.mkdir(parents=True, exist_ok=True)
        temp = None
        try:
            with tempfile.NamedTemporaryFile(dir=destination.parent, prefix="fetch-", suffix=".tmp", delete=False) as out:
                temp = Path(out.name)
                block = head
                while block:
                    total += len(block)
                    if total > limit or time.monotonic() > deadline:
                        raise ValueError("官网素材下载超过大小或时间限制。")
                    digest.update(block)
                    out.write(block)
                    block = response.read(256 * 1024)
                if (length is not None and total != int(length)) or total != row.get("size", total):
                    raise ValueError("官网素材下载不完整。")
                if row.get("sha256") and digest.hexdigest() != row["sha256"]:
                    raise ValueError("官网素材校验失败。")
                out.flush()
                os.fsync(out.fileno())
                identity = game._identity(os.fstat(out.fileno()))
            os.replace(temp, destination)
            return identity
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)


class BackgroundLibrary:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.lock = threading.Lock()
        self.key = None
        self.scanned = 0.0
        self.rows = {}
        self.frame_digests = {}
        self.download_locks = {}
        self.verified = {}
        self.failed_at = {}

    def catalog(self, installation, refresh=False):
        key = tuple(installation.get(name, "") for name in ("gameDir", "launcherDir", "version", "launcherVersion", "artworkDir"))
        with self.lock:
            if not refresh and self.key == key and time.monotonic() - self.scanned < 120:
                return self.rows
            rows = {}
            for provider in (launcher_art, game_art, website_art, extracted_art):
                try:
                    entries = provider.artwork(installation, self.directory)
                    for entry in entries:
                        if entry["mime"] not in FORMATS or entry["kind"] != entry["mime"].split("/", 1)[0]:
                            continue
                        if "path" in entry:
                            path = Path(entry["path"])
                            try:
                                info = path.stat()
                            except OSError:
                                continue
                            entry = entry | {"size": info.st_size, "revision": _local_revision(path, info)}
                        else:
                            entry = entry | {"revision": entry.get("sha256", "")}
                        rows.setdefault(entry["id"], entry)
                except (OSError, ValueError):
                    logging.warning("Could not read artwork from %s", provider.__name__, exc_info=True)
            # Copies may retain size and modification time. A rescan verifies edited artwork again.
            self.frame_digests = {}
            self.key, self.scanned, self.rows = key, time.monotonic(), rows
            return rows

    def _cached_website(self, row, target):
        with _VERIFY_LOCKS[hash(target) % len(_VERIFY_LOCKS)]:
            info = game._file(target, LIMITS[row["kind"]])
            if not info or info.st_size != row.get("size", info.st_size):
                return None
            identity = game._identity(info)
            tag = identity, row.get("sha256"), row["mime"]
            record = self.verified.get(target)
            if record and record[0] == tag:
                return info if record[1] else None
            valid = _matches_cache(target, row, identity)
            if valid is not None:
                self.verified[target] = tag, valid
            return info if valid else None

    def _available_source(self, row):
        """Look only on disk. This path never takes a download lock or initiates a fetch."""
        if "path" in row:
            path = game._local_path(str(row["path"]))
            info = game._file(path)
            if not info:
                return None
            revision = _local_revision(path, info)
            if row.get("revision") and revision != row["revision"]:
                return None  # The catalog still describes the pre-update file.
        else:
            if not row.get("sha256") or not row.get("size"):
                return None
            try:
                path = _website_target(self.directory, row)
            except (FileNotFoundError, ValueError):
                return None
            info = self._cached_website(row, path)
            if not info:
                return None
            revision = row.get("revision") or row.get("sha256") or _local_revision(path, info)
        return path, info, revision

    def _frame_digest(self, row, source, *, verify=False):
        if "path" not in row:
            return row.get("sha256")  # Catalog metadata is available even before downloading.
        if not source:
            return None
        path, info, _ = source
        key = path, game._identity(info)
        with _VERIFY_LOCKS[hash(path) % len(_VERIFY_LOCKS)]:
            digests = self.frame_digests
            if verify or key not in digests:
                try:
                    digests[key] = _read_local_digest(*key)
                except (OSError, ValueError):
                    digests.pop(key, None)
                    return None
            return digests[key]

    def frame_key(self, rows, identifier):
        row = rows.get(identifier) if isinstance(identifier, str) and identifier != "auto" else None
        if not row:
            raise ValueError("这张背景暂不可用，请刷新背景库。")
        digest = self._frame_digest(row, self._available_source(row) if "path" in row else None, verify=True)
        if not digest:
            raise ValueError("背景素材已变更或无法读取，请刷新背景库。")
        return _frame_id(identifier), digest

    def describe(self, rows, selection, frames=None):
        frames = frames or {}
        items = []
        previews = {}
        base = "/api/media/background/"
        for row in rows.values():
            item = {key: row[key] for key in ("id", "title", "source", "kind")}
            item["url"] = base + row["id"]
            source = self._available_source(row)
            default = {"x": 50, "y": 40}
            overrides = frames.get(_frame_id(row["id"]))
            focus = overrides.get(self._frame_digest(row, source), default) if overrides else default
            item["defaultFocus"] = default
            item["focus"] = focus.copy()
            item["revision"] = row.get("revision") or (source[2] if source else row.get("sha256", ""))
            size = source[1].st_size if source else row.get("size")
            if type(size) is int and size > 0:
                item["bytes"] = size
            if "path" not in row:
                item["cached"] = source is not None
            if row.get("description"):
                item["description"] = row["description"]
            elif (row["kind"] == "image" and "url" in row and row.get("width") and row.get("height")):
                item["description"] = f"{row['width']} × {row['height']} 像素 · {thumbnails.FORMATS[row['mime']]}"
            if (row["kind"] == "image" and row["mime"] in thumbnails.FORMATS and thumbnails.Image is not None
                    and source and source[1].st_size <= thumbnails.MAX_BYTES):
                previews[row["id"]] = "/api/media/preview/" + row["id"] + "?v=" + source[2]
            if not row.get("automatic", True):
                item["automatic"] = False
            poster = rows.get(row.get("posterId"))
            if poster and poster["kind"] == "image":
                item["poster"] = base + poster["id"]
            items.append(item)
        for item in items:
            row = rows[item["id"]]
            origin = row["id"] if row["kind"] == "image" else row.get("posterId")
            if origin in previews:
                item["previewUrl"] = previews[origin]
        eligible = [row for row in rows.values() if row.get("automatic", True)]
        fallback = next((row for row in eligible if row["kind"] == "image"), next(iter(eligible), None))
        active = selection if selection in rows else fallback["id"] if fallback else None
        return {"items": items, "selection": selection, "activeId": active}

    def preview(self, rows, identifier):
        """Resolve the catalog's static image ID to a local thumbnail and its MIME type."""
        row = rows.get(identifier) if isinstance(identifier, str) else None
        if not row or row["kind"] != "image" or row["mime"] not in thumbnails.FORMATS:
            raise FileNotFoundError
        source = self._available_source(row)
        if not source or source[1].st_size > thumbnails.MAX_BYTES:
            raise FileNotFoundError
        path, info, revision = source
        return thumbnails.thumbnail(self.directory / "previews", identifier, revision, path, row["mime"], info)

    def media(self, rows, identifier):
        row = rows.get(identifier)
        if not row:
            raise FileNotFoundError
        if "path" in row:
            return Path(row["path"]), row["mime"]
        target = _website_target(self.directory, row)
        with self.lock:
            guard = self.download_locks.setdefault(target, threading.Lock())
        with guard:
            if self._cached_website(row, target):
                return target, row["mime"]
            if time.monotonic() < self.failed_at.get(target, 0):
                raise FileNotFoundError
            try:
                identity = download(row, target)
            except (OSError, ValueError, http.client.HTTPException) as exc:
                self.failed_at[target] = time.monotonic() + 15
                logging.warning("Official background %s unavailable: %s", identifier, exc)
                raise FileNotFoundError from exc
            with _VERIFY_LOCKS[hash(target) % len(_VERIFY_LOCKS)]:
                self.verified[target] = (identity, row.get("sha256"), row["mime"]), True
            return target, row["mime"]
