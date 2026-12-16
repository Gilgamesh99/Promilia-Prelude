"""Resumable, content-addressed downloads from the official CN file service."""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
import threading
from concurrent.futures import CancelledError, ThreadPoolExecutor, as_completed
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from urllib.parse import quote, urlsplit

import game
from game_manifest import CDNS, File

_BLOCK = 256 * 1024


def directory(path: Path):
    path.mkdir(exist_ok=True)
    if not game._dir(path):
        raise ValueError("更新缓存目录不安全，请移除其中的链接后重试。")
    return path


def regular(path: Path):
    """For a file directly below a previously checked directory, including empty files."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & 0x400):
        raise ValueError("游戏文件或缓存不是普通文件，请检查目录中的链接。")
    return info


def matches(path: Path, item: File, checkpoint, advance=None) -> bool:
    return _matches(path, item, regular(path), checkpoint, advance)


def _matches(path, item, info, checkpoint, advance=None):
    if not info or info.st_size != item.size or not game._dir(path.parent):
        return False
    digest = hashlib.md5()
    remaining = item.size
    with path.open("rb") as source:
        if game._identity(info) != game._identity(os.fstat(source.fileno())):
            return False
        while chunk := source.read(_BLOCK):
            checkpoint()
            remaining -= len(chunk)
            if remaining < 0:
                return False
            digest.update(chunk)
            if advance:
                advance(len(chunk))
    return remaining == 0 and digest.hexdigest() == item.md5


def verify_cache(files, directory, checkpoint, complete, advance=None):
    """Hash large blobs concurrently. Only the caller processes the results."""
    if not game._dir(directory):
        raise ValueError("更新缓存目录不可用。")
    stopped = threading.Event()

    def check():
        if stopped.is_set():
            raise CancelledError
        checkpoint()

    # Bound both open files and queued jobs even for very large inventories.
    with ThreadPoolExecutor(4, thread_name_prefix="game-verify") as pool:
        try:
            for start in range(0, len(files), 8):
                jobs = {}
                for item in files[start:start + 8]:
                    checkpoint()
                    path = directory / item.md5
                    info = regular(path)
                    if info and info.st_size == item.size and item.size >= _BLOCK and len(files) > 1:
                        job = pool.submit(_matches, path, item, info, check, advance)
                        jobs[job] = item, info
                    else:
                        complete(item, info, _matches(path, item, info, checkpoint, advance))
                if not jobs:
                    continue
                for job in as_completed(jobs):
                    item, info = jobs[job]
                    complete(item, info, job.result())
        finally:
            stopped.set()


def _unchanged(path, info):
    # A checksum pass may take minutes. Never remove a replacement or a redirected file.
    if not game._dir(path.parent):
        raise ValueError("缓存目录已变更。")
    current = regular(path)
    if not info or not current or game._identity(info) != game._identity(current):
        raise ValueError("下载缓存已变更，请重试。")


def _receive(connection, item, path, offset, checkpoint, advance):
    headers = {"Accept-Encoding": "identity"}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    connection.request("GET", "/" + quote(item.remote, safe="/"), headers=headers)
    with connection.getresponse() as response:
        if response.status == 200:
            start = 0  # A CDN may ignore Range and send the entire object.
        elif (response.status == 206 and response.getheader("Content-Range") ==
              f"bytes {offset}-{item.size - 1}/{item.size}"):
            start = offset
        else:
            raise HTTPException("Invalid download response")
        if response.getheader("Content-Encoding", "identity") != "identity" or (
                response.length is not None and response.length != item.size - start):
            raise HTTPException("Unexpected download size")
        if not game._dir(path.parent):
            raise ValueError("缓存目录已变更。")
        info = regular(path)
        if offset and not info:
            raise ValueError("下载缓存已变更，请重试。")
        with path.open("r+b" if info else "xb") as output:
            if info and (game._identity(info) != game._identity(os.fstat(output.fileno())) or info.st_size != offset):
                raise ValueError("下载缓存已变更，请重试。")
            if start == 0:
                output.truncate(0)
                advance(-offset)
            output.seek(start)
            remain = item.size - start
            while remain:
                checkpoint()
                block = response.read(min(remain, _BLOCK))
                if not block:
                    raise HTTPException("Incomplete download")
                output.write(block)
                remain -= len(block)
                advance(len(block))
            if response.read(1):
                raise HTTPException("Excess download data")


class _Client:
    def __init__(self, servers):
        self.hosts = [urlsplit(url).hostname for url in servers if url in CDNS]
        if not self.hosts:
            raise ValueError("没有可用的官方下载地址。")
        self.connection = None

    def close(self):
        if self.connection:
            self.connection.close()
            self.connection = None

    def fetch(self, directory, item, checkpoint, advance):
        final = directory / item.md5
        part = directory / (item.md5 + ".part")
        for attempt in range(3):
            checkpoint()
            if not game._dir(directory):
                raise ValueError("缓存目录已变更。")
            info = regular(part)
            offset = info.st_size if info else 0
            if not info and item.size == 0:
                part.open("xb").close()
            if offset < item.size:
                if self.connection is None:
                    self.connection = HTTPSConnection(self.hosts[attempt % len(self.hosts)], timeout=12)
                try:
                    _receive(self.connection, item, part, offset, checkpoint, advance)
                except (HTTPException, OSError) as exc:
                    self.close()
                    if isinstance(exc, OSError) and exc.errno in (13, 28):
                        raise
                    if attempt == 2:
                        raise ValueError("官方下载连接中断，已保留进度，请稍后继续。") from exc
                    continue
            info = regular(part)
            valid = _matches(part, item, info, checkpoint)
            _unchanged(part, info)
            if valid:
                if regular(final):
                    raise ValueError("下载缓存已变更，请重试。")
                part.replace(final)
                return
            part.unlink(missing_ok=True)
            advance(-item.size)
            self.close()
        raise ValueError("下载的游戏文件校验失败，请稍后重试。")


def transfer(files: list[File], directory: Path, servers, checkpoint, report):
    """Inputs are unique by digest. Only a verified .part is promoted to the cache."""
    total = sum(item.size for item in files)
    done, pending = 0, []

    def checked(item, info, valid):
        nonlocal done
        if valid:
            done += item.size
            report(done, total)
            return
        if info:
            final = directory / item.md5
            _unchanged(final, info)
            final.unlink()
        part = directory / (item.md5 + ".part")
        info = regular(part)
        if info and info.st_size <= item.size:
            done += info.st_size
        elif info:
            _unchanged(part, info)
            part.unlink()
        pending.append(item)

    verify_cache(files, directory, checkpoint, checked)
    report(done, total)
    if not pending:
        return
    if shutil.disk_usage(directory).free < total - done + len(pending) * 4096 + (16 << 20):
        raise ValueError("游戏所在磁盘的剩余空间不足，请腾出空间后继续下载。")

    lock = threading.Lock()
    queue = iter(pending)
    stopped = threading.Event()

    def advance(amount):
        nonlocal done
        with lock:
            done += amount
            report(done, total)

    def worker():
        client = _Client(servers)
        try:
            while not stopped.is_set():
                with lock:
                    item = next(queue, None)
                if item is None:
                    break
                client.fetch(directory, item, checkpoint, advance)
        except Exception:
            stopped.set()
            raise
        finally:
            client.close()

    workers = min(6, len(pending))
    with ThreadPoolExecutor(workers, thread_name_prefix="game-transfer") as pool:
        jobs = [pool.submit(worker) for _ in range(workers)]
        for job in jobs:
            job.result()
