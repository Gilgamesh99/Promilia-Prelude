"""Exercise artwork hot paths with synthetic, isolated inputs and deterministic checks."""

import hashlib
import io
import os
import struct
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest.mock import patch

import backgrounds
import extracted_art
import game
import game_art
import launcher_art
import thumbnails


class ArtPerformanceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def test_native_reuses_only_matching_pixels_and_verified_png(self):
        raw = bytes(range(24))
        with (patch.object(game_art, "_NATIVE_DIGESTS", {}),
              patch.object(game_art, "_png", wraps=game_art._png) as encode):
            def render(data=raw, width=3, height=2):
                return game_art._native_image(self.root, data, width, height, 4)

            digest, target = render()
            png = target.read_bytes()
            self.assertEqual(render(), (digest, target))
            self.assertEqual(encode.call_count, 1)
            stamp = target.stat()
            target.write_bytes(bytes(len(png)))
            os.utime(target, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            self.assertEqual(render(), (digest, target))
            self.assertEqual(target.read_bytes(), png)
            self.assertNotEqual(render(raw[::-1])[0], digest)
            self.assertNotEqual(render(raw, 2, 3)[0], digest)
            self.assertEqual(encode.call_count, 4)

    def test_png_validation_bounds_inflation_and_checks_content(self):
        data = game_art._png(bytes(960 * 540 * 3), 960, 540, 3)
        digest = hashlib.sha256(data).hexdigest()
        corrupt = data[:-16] + bytes(4) + data[-12:]  # Invalid IDAT CRC.
        with (patch.object(launcher_art, "_VERIFIED_PNGS", set()),
              patch.object(zlib, "decompressobj", wraps=zlib.decompressobj) as inflater):
            self.assertEqual(launcher_art._image_digest(data, ".png"), digest)
            self.assertEqual(launcher_art._image_digest(data, ".png"), digest)
            self.assertIsNone(launcher_art._image_digest(data, ".jpg"))
            portrait = game_art._png(bytes(540 * 960 * 3), 540, 960, 3)
            self.assertIsNone(launcher_art._image_digest(portrait, ".png"))
            inflater.assert_called_once()
            self.assertIsNone(launcher_art._image_digest(corrupt, ".png"))

    def test_unsupported_archive_does_not_hide_other_backgrounds(self):
        folder = self.root / "install/AzurPromilia_Data/StreamingAssets"
        folder.mkdir(parents=True)
        with zipfile.ZipFile(folder / "bad.r", "w") as archive:
            entry = zipfile.ZipInfo("Loading/Scene.png")
            entry.extract_version = 255
            archive.writestr(entry, b"unsupported")
        path = folder / "loading.png"
        path.write_bytes(game_art._png(bytes(640 * 360 * 3), 640, 360, 3))
        rows = game_art.artwork({"gameDir": str(self.root / "install")}, self.root / "cache")
        self.assertEqual([r["path"] for r in rows], [path])

    def test_skip_non_media_before_parsing_paths(self):
        for i in range(16):
            (self.root / f"ignore-{i}.txt").touch()
        (self.root / ".png").touch()  # No suffix according to pathlib.
        nested = self.root / "album.mixed"
        nested.mkdir()
        path = nested / "scene.PNG"
        path.touch()
        with patch.object(game, "_local_path", wraps=game._local_path) as parse:
            self.assertEqual(list(extracted_art._candidates(self.root)), [path])
            self.assertFalse(any(call.args[0].endswith(".txt") for call in parse.call_args_list))

    def test_short_webp_header_during_read(self):
        data = bytes(12) + struct.pack("<4sI", b"VP8X", 10)
        with self.assertRaises(ValueError):
            extracted_art._webp_size(extracted_art._Probe(io.BytesIO(data)), 30)

    def test_changed_website_file_is_retryable(self):
        path = self.root / "poster.jpg"
        path.write_bytes(b"\xff\xd8\xffexample")
        row = {"kind": "image", "mime": "image/jpeg"}
        self.assertIsNone(backgrounds._matches_cache(path, row, (0, 0, 0, 0)))
        self.assertTrue(backgrounds._matches_cache(path, row, game._identity(path.stat())))

    @unittest.skipIf(thumbnails.Image is None, "requires Pillow")
    def test_preview_recovers_from_codec_and_temporary_read_errors(self):
        path = self.root / "preview.png"
        path.write_bytes(game_art._png(bytes(640 * 360 * 3), 640, 360, 3))
        args = self.root, "local.scene", "rev", path, "image/png", path.stat()
        with patch.object(thumbnails.Image.Image, "save", side_effect=KeyError("WEBP")):
            with self.assertRaises(FileNotFoundError):
                thumbnails.thumbnail(*args)
        target, _ = thumbnails.thumbnail(*args)
        with patch.object(thumbnails, "_webp_size", side_effect=PermissionError):
            self.assertFalse(thumbnails._cached(target))
        with patch.object(thumbnails, "_render", side_effect=AssertionError("unnecessary render")):
            self.assertEqual(thumbnails.thumbnail(*args), (target, "image/webp"))
