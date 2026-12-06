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
import website_art

FORMATS = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/avif": ".avif",
           "video/mp4": ".mp4", "video/webm": ".webm"}
LIMITS = {"image": 40 * 1024 * 1024, "video": 160 * 1024 * 1024}
SITE = "https://azurpromilia.manjuu.com/"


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


def download(row, destination):
    url, mime = row["url"], row["mime"]
    if not official_url(url):
        raise ValueError("官网素材地址无效。")
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 PromiliaPrelude/1.1",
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
            os.replace(temp, destination)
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
                        revision = entry.get("sha256", "")
                        if "path" in entry:
                            path = Path(entry["path"])
                            try:
                                identity = game._identity(path.stat())
                            except OSError:
                                continue
                            # A stable selection can point to new bytes after an official update.
                            stamp = os.fsencode(path) + repr(identity).encode("ascii")
                            revision = hashlib.sha256(stamp).hexdigest()[:24]
                        rows.setdefault(entry["id"], entry | {"revision": revision})
                except (OSError, ValueError):
                    logging.warning("Could not read artwork from %s", provider.__name__, exc_info=True)
            self.key, self.scanned, self.rows = key, time.monotonic(), rows
            return rows

    def describe(self, rows, selection):
        items = []
        base = "/api/media/background/"
        for row in rows.values():
            item = {key: row[key] for key in ("id", "title", "source", "kind")}
            item["url"] = base + row["id"]
            item["revision"] = row.get("revision", "")
            if not row.get("automatic", True):
                item["automatic"] = False
            poster = rows.get(row.get("posterId"))
            if poster and poster["kind"] == "image":
                item["poster"] = base + poster["id"]
            items.append(item)
        eligible = [row for row in rows.values() if row.get("automatic", True)]
        fallback = next((row for row in eligible if row["kind"] == "image"), next(iter(eligible), None))
        active = selection if selection in rows else fallback["id"] if fallback else None
        return {"items": items, "selection": selection, "activeId": active}

    def media(self, rows, identifier):
        row = rows.get(identifier)
        if not row:
            raise FileNotFoundError
        if "path" in row:
            return Path(row["path"]), row["mime"]
        if not identifier.startswith("web.") or not official_url(row["url"]):
            raise FileNotFoundError
        digest = hashlib.sha256(row["url"].encode()).hexdigest()[:24]
        target = self.directory / "website" / (digest + FORMATS[row["mime"]])
        with self.lock:
            guard = self.download_locks.setdefault(digest, threading.Lock())
        with guard:
            info = game._file(target, LIMITS[row["kind"]])
            if info and info.st_size == row.get("size", info.st_size):
                identity = game._identity(info), row.get("sha256")
                if self.verified.get(digest) == identity:
                    return target, row["mime"]
                with target.open("rb") as cached:
                    if valid_header(cached.read(64), row["mime"]):
                        cached.seek(0)
                        checksum = hashlib.sha256()
                        for block in iter(lambda: cached.read(256 * 1024), b""):
                            checksum.update(block)
                        if not row.get("sha256") or checksum.hexdigest() == row["sha256"]:
                            self.verified[digest] = identity
                            return target, row["mime"]
            if time.monotonic() < self.failed_at.get(digest, 0):
                raise FileNotFoundError
            try:
                download(row, target)
            except (OSError, ValueError, http.client.HTTPException) as exc:
                self.failed_at[digest] = time.monotonic() + 15
                logging.warning("Official background %s unavailable: %s", identifier, exc)
                raise FileNotFoundError from exc
            self.verified[digest] = game._identity(target.stat()), row.get("sha256")
            return target, row["mime"]
