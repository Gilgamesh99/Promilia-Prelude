"""Exercise launcher artwork with real image containers and small, synthetic ASARs."""

import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import zlib

import launcher_art as art


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def png(level, width=640, height=360, compressed=None):
    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    if compressed is None:
        compressed = zlib.compress((b"\0" + bytes([level]) * width) * height)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", compressed) + chunk(b"IEND", b"")


# Genuine 640 × 360 JPEG and WebP files, compressed for a compact standalone fixture.
JPEG = zlib.decompress(base64.b64decode(
    "eNr7f+P/AwYBLzdPNwZGRgYGRiBk+H+bwZmBg42NnY2Vg52dnZOTg4tHhJeHm5tHUkiYX0RWSl5OVkpGRkFFT11BSUdZ"
    "RkbDXFPHwNDExERe3dLWwshGz9jECGQIIycnJw83jwQvr4SRooyiEcng/wEGQQ7GDKYGZkYlBiZBRmZBxv9HGETBTkUBL"
    "EBhEQF0UQagqBgjI7pqVjaQakFM1bcYeJgZgfYwCzLYM8xhSZvCMApGwSgYBaOARkD+/00AqpErzA=="))
WEBP = zlib.decompress(base64.b64decode(
    "eNoL8nRze8fIwBDu6hQQFmCh8AjI/mDCMJdRq4Epg9Eu12ym5xJlpYUKHAwNvJ2ZeQ/LE+XuMDAI32Dfd9OSv3ZTkdzvlCe2"
    "306eqH47ecL32+qK77f5Od/PmdM+Kk0vaRkGhn//Vdb//7pl5kKf9v//pY83xnlvMrJj8VTQYMABALc9Ap8="))
UPDATE = "update_bk.0123abcd.png"


def asar(files, mutate=None, integrity=True):
    media, content = {}, bytearray()
    for name, data in files.items():
        entry = {"size": len(data), "offset": str(len(content))}
        if integrity:
            entry["integrity"] = {"algorithm": "SHA256", "hash": hashlib.sha256(data).hexdigest()}
        media[name] = entry
        content.extend(data)
    if mutate:
        mutate(media)
    directory = {"files": media}
    for name in ("media", "static", "_next"):
        directory = {"files": {name: directory}}
    header = json.dumps(directory, separators=(",", ":")).encode()
    padded = header + bytes(-len(header) % 4)
    return struct.pack("<4I", 4, 8 + len(padded), 4 + len(padded), len(header)) + padded + content


class LauncherArtTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.install = self.root / "Official Launcher"
        self.build = self.install / "1.0.2.2"
        self.build.mkdir(parents=True)
        self.archive = self.build / "resources/app.asar"
        self.media = self.install / "AppData/MediaCache"
        self.cache = self.root / "User Data/Backgrounds"
        self.state = {"launcherDir": str(self.build), "launcherExe": str(self.build / "launcher.exe"),
                      "launcherVersion": self.build.name, "gameDir": str(self.install / "Game")}

    def rows(self):
        return art.artwork(self.state, self.cache)

    def test_package_and_current_wallpaper_are_deduplicated_without_losing_the_package_fallback(self):
        main, update = png(15), png(22)
        archive = asar({"main.png": main, UPDATE: update, "gameIcon.0123abcd.png": png(3, 142, 56)})
        put(self.archive, archive)
        wallpaper = put(self.media / "bg_1796092516355.png", main)
        put(self.media / "logo_1796092516376.png", update)
        rows = self.rows()
        self.assertEqual([r["id"] for r in rows], ["launcher.current", "launcher.update"])
        self.assertEqual(rows[0]["path"], wallpaper)
        path = rows[1]["path"]
        self.assertTrue(path.is_relative_to(self.cache))
        self.assertEqual(path.read_bytes(), update)
        self.assertEqual(self.archive.read_bytes(), archive)
        self.assertEqual(wallpaper.read_bytes(), main)
        for row in rows:
            self.assertEqual(set(row), {"id", "title", "source", "kind", "mime", "path"})
            self.assertRegex(row["source"], "官方启动器")
            self.assertRegex(row["title"], "[一-龥]")
            self.assertEqual((row["kind"], row["mime"]), ("image", "image/png"))
        wallpaper.unlink()
        self.assertEqual([r["id"] for r in self.rows()], ["launcher.main", "launcher.update"])

    def test_cache_chooses_newest_valid_wallpaper_and_keeps_distinct_previous_versions(self):
        put(self.media / "bg_250.PNG", JPEG)  # Extension must agree with the payload.
        put(self.media / "bg_230.png", png(2, 640, 900))
        put(self.media / "bg_220.png", png(2, compressed=zlib.compress(b"one bad row")))
        put(self.media / "bg_210.png", png(2, compressed=zlib.compress(bytes(640 * 500))))
        put(self.media / "bg_200.png", png(2, compressed=b"\x78\x9c\xff\xfe"))
        put(self.media / "bg_80.JPG", JPEG)
        oldest = put(self.media / "bg_79.webp", WEBP)
        newest = put(self.media / "bg_90.jpeg", JPEG)
        put(self.media / "bg_999Zpng", png(5))
        put(self.media / "bg_600.mp4", png(2))
        put(self.media / "logo_1000.png", png(8))
        rows = self.rows()
        self.assertEqual([row["mime"] for row in rows], ["image/jpeg", "image/webp"])
        self.assertEqual([row["path"] for row in rows], [newest, oldest])
        self.assertEqual(rows[0]["id"], "launcher.current")
        self.assertRegex(rows[1]["id"], r"^launcher\.cached-[a-f0-9]{24}$")
        self.assertFalse(self.cache.exists())

    def test_oversized_cache_uses_packaged_fallback_without_guessing_the_current_version(self):
        put(self.media / "bg_3.png", png(5))
        put(self.media / "bg_4.png", png(6))
        put(self.media / "bg_5.png", png(7))
        put(self.archive, asar({"main.png": png(8)}))
        with patch.object(art, "_MAX_CACHE_SCAN", 2), patch.object(art, "_file_digest", wraps=art._file_digest) as check:
            self.assertEqual([r["id"] for r in self.rows()], ["launcher.main"])
            self.assertFalse(any(call.args[0].parent == self.media for call in check.call_args_list))

    def test_invalid_offsets_links_integrity_and_icons_are_isolated_from_the_other_slot(self):
        changes = [dict(offset="-1"), dict(offset="8" * 30), dict(size=True), dict(size=art._MAX_IMAGE + 1),
                   dict(offset="999999"), dict(link="../../outside.png"), dict(unpacked=True), dict(files={}),
                   dict(integrity={"algorithm": "SHA256", "hash": "1" * 64})]
        main, update = png(3), png(4)
        for change in changes:
            with self.subTest(change=change):
                put(self.archive, asar({"main.png": main, UPDATE: update},
                                       lambda media: media["main.png"].update(change)))
                self.assertEqual([r["id"] for r in self.rows()], ["launcher.update"])
        put(self.archive, asar({"main.png": png(3, 142, 56), "update_bk/12345678/png": update,
                                "../main.png": main, "unknown.png": main}))
        self.assertEqual(self.rows(), [])

    def test_missing_and_malformed_install_degrade_per_source(self):
        self.assertEqual(art.artwork({}, self.cache), [])
        self.assertEqual(art.artwork({"launcherDir": "../other"}, self.cache), [])
        self.assertEqual(self.rows(), [])
        wallpaper = put(self.media / "bg_3.png", png(5))
        invalid = [b"", b"fake", struct.pack("<4I", 4, 12, 8, 4) + b"{bad",
                   struct.pack("<4I", 4, art._MAX_HEADER + 16, art._MAX_HEADER + 12, art._MAX_HEADER + 8)]
        for value in invalid:
            with self.subTest(value=value):
                put(self.archive, value)
                self.assertEqual([r["path"] for r in self.rows()], [wallpaper])
        put(self.archive, asar({"main.png": png(33)}, integrity=False))
        self.assertEqual([r["id"] for r in self.rows()], ["launcher.current", "launcher.main"])
        for destination in (self.build, self.install, Path(self.state["gameDir"])):
            with self.subTest(destination=destination):
                self.assertEqual([r["path"] for r in art.artwork(self.state, destination)], [wallpaper])
                self.assertFalse((destination / "launcher").exists())

    def test_only_header_and_selected_entries_are_read_and_warm_cache_is_reused(self):
        main = png(7)
        put(self.archive, asar({"unrelated.bin": bytes(3 * 1024 * 1024), "main.png": main}))
        real_open = Path.open
        reads = []

        class CountReads:
            def __init__(self, stream):
                self.stream = stream

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.stream.close()

            def __getattr__(self, key):
                return getattr(self.stream, key)

            def read(self, size=-1):
                reads.append(size)
                return self.stream.read(size)

        def tracked(path, *args, **kwargs):
            stream = real_open(path, *args, **kwargs)
            return CountReads(stream) if path == self.archive else stream

        with patch.object(Path, "open", tracked):
            extracted = self.rows()[0]["path"]
            self.assertTrue(all(0 < amount < 16_384 for amount in reads))
            self.assertEqual(reads[-1], len(main))
            first = reads.copy()
            reads.clear()
            modified = extracted.stat().st_mtime_ns
            self.assertEqual(self.rows()[0]["path"], extracted)
            self.assertEqual(reads, first[:-1])
            self.assertEqual(extracted.stat().st_mtime_ns, modified)
            # On a coarse clock an equal-length rewrite can preserve every stat field we cache.
            put(extracted, b"x" * len(main))
            os.utime(extracted, ns=(extracted.stat().st_atime_ns, modified))
            self.assertEqual(self.rows()[0]["path"].read_bytes(), main)
            self.assertEqual(reads[-1], len(main))

    def test_links_and_redirected_cache_do_not_escape_their_roots(self):
        outside = put(self.root / "elsewhere/cover.png", png(19))
        self.media.mkdir(parents=True)
        os.link(outside, self.media / "bg_10.png")
        self.assertEqual(self.rows(), [])
        put(self.archive, asar({"main.png": png(25)}))
        self.cache.parent.mkdir(parents=True)
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(outside.parent), str(self.cache))
        else:
            self.cache.symlink_to(outside.parent, target_is_directory=True)
        self.assertEqual(self.rows(), [])
        self.assertEqual(list(outside.parent.iterdir()), [outside])

    def test_concurrent_reads_publish_complete_content_and_recover_from_a_write_failure(self):
        main, update = png(10), png(11)
        put(self.archive, asar({"main.png": main, UPDATE: update}))
        with patch.object(art.os, "replace", side_effect=PermissionError):
            self.assertEqual(self.rows(), [])
        self.assertEqual(list(self.cache.rglob("*.tmp")), [])
        with ThreadPoolExecutor(max_workers=4) as pool:
            catalogs = list(pool.map(lambda _: self.rows(), range(8)))
        for rows in catalogs:
            self.assertEqual([r["path"].read_bytes() for r in rows], [main, update])
        self.assertEqual(list(self.cache.rglob("*.tmp")), [])


if __name__ == "__main__":
    unittest.main()
