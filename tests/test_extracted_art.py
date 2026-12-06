"""Local media discovery with real fixtures and bounded traversal. No external codecs required."""

import base64
import hashlib
import io
import os
import struct
import tempfile
import unittest
import zlib
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import extracted_art


# FFmpeg produced 960x540 MJPEG, VP8L/VP8, H.264 and VP9 frames, a 1024x1024
# WebP, a fragmented MP4, and two audio-only files (AAC, Opus).
_ENCODED = {
    "fragmented.mp4": (
        "eNpjYGCQSSupLMgszjdlYGBiANFAbJZbYGII5N/Pzc8vY2BgyMkty0hhQAEOEIoRjBCAEVUVOt+BAS9gAiK2kqLEbC"
        "A7piQbbCczHtNJspf5ANB0GbDkotyUzEQgQyE3Bbu/Qo+AKd2MlJwimExZZkoqssowID/fIzEvJScVpIbRNzczLw3I"
        "ECnLBRuK7ASVFIicTEpRahqSE3lKi3IUoMHIW1ySlANkHywuKU5BUrMxsSzZEFcAMB8AeskDyPAgGEQwIPH/P5A0B5"
        "rqzJjCIP//IYNUOpBec9Phg2DdB0FQiDOCCCZ+CcNpjAxsGa8fn1Y68PfHD5BmgYLE4gKoNSAsklRSVAIxl+UEBDMI"
        "FJeUFCNZCOQXJyPxRYD8KjRHAdUk5yPxNXLLUitAMVRSBKYZkOxEBralKSWgmDTNTQXTIKCIHGvAmC5KLCjIQdbEkZ"
        "lTDHJ0BjB5g2JDIDctAznEA4BJEBxbJSBxJgYLiDg4acxkhDhBpCQtpQTNNRIlRaV5QJoVak4BE0R8YW5KIsi+qakd"
        "LQyi//+9OV/Hau62s/uzZN6Z8udxlr1WGeldr/77vhIX7LH4FN0ATvRgxMjOahVSPeOildY6sMgWBo4fjA0MsQ0qB/"
        "gOcBiwdrAkMP1gesCkwKSA0EQSEgElLefctCJQ6GmXAGlG1ISE5kem34zgEACGWREswpwB9FWUdA=="
    ),
    "square.webp": (
        "eNoL8nRz82NgYAh3dQoIC7DwcQKy9f8f/s/APiHywD92FqaT/54Ji1z83/P/z3P7/z/P1//7PJ8Qs54ZAOkLMqo="
    ),
    "scene.jpg": (
        "eNrtzMENwjAMBdDvpjROGkWNxJETi3BAqgQSc7EIg/TAEFAOsIlx4QJlA+QXyfm2LMtFHuj2/a4HVQDpg9ywBdeTxU"
        "vzyXvPzFqnqIlDCO8vxphS2+acS1nKGQeQXvviieazuunmWyg/ExlQuFq5wdEaVYErkBHJkTaaNzjifoIxxhhjjDHm"
        "j3m5PgF3WRSN"
    ),
    "scene.webp": (
        "eNoL8nRzM2NgYAh3dQoIC7Dw0QKy9fcfbmNgnxB54B87g8jL//VdL+pf1f//ff//v+/7//99D2dGMwEA8OYgfw=="
    ),
    "scene.lossy.webp": (
        "eNoL8nRze8PMwBDu6hQQFmCh8ADI/lDAMJdR6wCzDJPdRI+FvqpLlJUUOBg2CHFm5j0sT5R24HzDfD9nTvu+m5b8tZ"
        "uK5H6nPLH9dvJE9dvJE77fVld8v83PeVR6VHpUmjrSvA8Y/v2/bvz//0/N/8+///n3fPcv/p7iWXkszB4PG5lusTCQ"
        "DABy1B2q"
    ),
    "scene.mp4": (
        "eNpjYGBQSCupLMgszs9lYGBiANFAbJRYlmyYW2BiyMDAwJFWlJoKpBfmpiSWAOmpqR0tDKL//705X8dq7raz+7Nk3p"
        "ny53GWvVYZ6V2v/vu+EhfssfgU3cDAwAxFjOysViHVMy5aaa0Di2xh4PjB2MAQ26BygO8AhwFrB0sC0w+mB0wKTAoI"
        "TSQhEaBDmT7n5ueXAR2Yk1uWkcKAAphfgDEjAwghACOqKnS+AwNewARETiVFidlAdkxJNthOZkzTQHbjtwebvcwHgK"
        "bLgLkqqSklxUBaJjWnuAShA2ouWC/jrtyUzEQgQyE3Bd3vDmAcegTM0c1IySmCyZRlpqQiqwwD8vM9EvNSclJBahhT"
        "czPz0oAMkbJcsKHIzlRJgcjJpBSlpiF5g6e0KEcBwmZULS5JygGyDxaXFKcgqdkISl04ggLocaC3PYAMD5gKHh+geo"
        "WczKQKIzMTbBEh8f8/kDQHqnJmTGGQ//+QQSodSK+56fBBsO6DIDgJgggmfgnDaYwMbBmvH59WOvD3xw+QZoGCxOIC"
        "qENAWCSppAgayiwnYBYUl4BjgAGhDpw2ZIAeS0YVR5gDlKuCys1EiCXnI6k3AGLb0pQSUMyZ5qaCaRBQRI4lYMwWJR"
        "YU5CD7mCMTmBQAVRqM6w=="
    ),
    "scene.webm": (
        "eNqTcr2/eL5TWyOj03cg/tTI4vS5kcOpqaU8NSnXqb2Ryam1kUkiuCGdkQEEmG4K+s4u2eW7uzt4dYuo58q04DWNCy"
        "E8sZB12UDeMd/dPUCeUMjh9OA1TYwqEK5M8G6gZBPT4TcQcxgiGWgFQK5aoHV9YzO/k4NvQ4tPYllauCOYcunscOh3"
        "ACsCOfbmOqhbAq43MhYf7YDqZ5zTyKC0dU5zaV5KRyNDW2tYfFiAZXMjo/Lj5hbrWacYHkza0MR8YFcTk8ysRqbQDS"
        "2hOxsZQ981MsB8xsTAAPL8leLii8kHupMR5qafmOO6uN3Vz9nfxTXIpb0f6KRkhZzMpLKCCt2yAsv0EwtdF3e4hAY5"
        "hnj6+7m0TzYwsAIhQz0DGGCQd95W6ujwvJFhsaNVIwNDQ5NnsxOD9QfFbWwWKjISXgIMB9xv/E+/z3ZtU0ajz8Ltly"
        "qKZGuVN+z/8ADkgPpsa72UT121RnqvGLYd/sGqI6nqYrGoam/xx4/+y1zvOojdqGdY2qyyol3E53TLlv+bnNK+nWRI"
        "/6458ydnWfS0rarOxfaKeqeLri1ZkZf+RPVmXtSVqbxn/rTs1j0dNWnhzvkTpqfuzA4KMTf+JPRmu26WV9uzOqfYaU"
        "/XegZcn/i++tYVBjKtl2zQ2BgYIvRmp26W93lpqabY6aprPQPv3P/hvenO1pVaUk3zquxAznMP8N6ysnUT0HlZnGUx"
        "i43OAJ3nqHd60nWGwKRFK1RvFkVdmSax+973vS9AiXHi7v7NjQzbu4CJ/mMTY+2HRmYAv+ceRA=="
    ),
    "audio.mp4": (
        "eNqVUr1KA0EQnk0umsIiRYIiB54QOy0UFSyElPaiIKS5ZPaSI7t3x+4moIVc6eMkta2vYuNLxNnLHdkYERx2mL9vZ3"
        "ZmFgD8yDxnsU4lQA2sJL6Q2eU5ADQjxTnJtsTQsINgt2LCfsk0nVFMyNkYYYOOegDeHBjYsya2ifpp9+BPqtG5MSqc"
        "kN43k6JmfTsb1XV87P91uxyNJulzoc36hs3rlXfZQmIckhJI/K335vzhozDOxihUFdHpNHGR92TjXZig4BbD+jJOIl"
        "JaWm4k7eLK76PikdPC3lSJYKWzQJuBIP1VG40OJqFFhlttM2hVTyW65hptw1DP8/yEgh7J/V6nCL7nBH9qkKfReXv8"
        "hB3SWM1+iYFR5XhWGDsObYrRleuy7FWV7Vp8et3QeQ0rV2hlm2IvZcwr/eQbpg7+lPhQjzK0hkqFKOuw5bLIPhhlsI"
        "642W+naOwcriQ31TyO3eXQQlWYZcJdUDOmH/ANg6dk+Q=="
    ),
    "audio.webm": (
        "eNqTcr2/eL5TWyOj03cg/tTI4vS5kcOpqaU8NSnXqR3IbW1kkghuSGdkAAEmZkHf2SW7fHd3B69uEfVcmRa8pnEhhC"
        "cWsi4byDvmu7sHyBMKOZwevKaJ0QbClQnenQ3ivn0DMYchkoFWAOSqBVrXNzbzOzn4NrT4JJalhTuCKZfODofkA2BF"
        "IMd+XAd1S8b1Rsbiox1Q/YxzGhmUts5pLs1L6WhkaGtzjPcPCA0OW9WcrLcgbHcLy5EtDM2NTMqPm1sYDXUZHk6c38"
        "i4tcNhvwNYc1JKo0Dou0aG5EWT/QtKiz1SE1MYGS0YHeTBsqBAuVhcfC75QHcywr70EzNdF7e7+jn7u7gGubT3AJ2a"
        "rJCTmZQPNCD9xELXxR0uoUGOIZ7+fi7tkw0MrMBIz9DUwgAMGOSdt5Vee97IsLi9kYGhYcb/fyCGKIyhCWPYwhiBME"
        "YqjFEJYiyYtBDI7GUAMmc3CpYuajZNfwCKtom7+zc3MmzvAiaPj02Mkz40MgMAVxS59A=="
    ),
}


def sample(name):
    return zlib.decompress(base64.b64decode(_ENCODED[name]))


def png(width=960, height=540, compressed=None):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    if compressed is None:
        compressed = zlib.compress(bytes((width + 1) * height))  # Filter 0, black 8-bit grayscale.
    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", compressed) + chunk(b"IEND", b"")


class ExtractedArtTests(unittest.TestCase):
    def setUp(self):
        scratch = Path(__file__).resolve().parents[1] / ".test-data" / "extracted-art"
        scratch.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / "本机导出目录"
        self.root.mkdir()
        self.cache = self.base / "unused cache"

    def put(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def rows(self):
        return extracted_art.artwork({"artworkDir": str(self.root)}, self.cache)

    def test_real_media_contract_and_same_folder_posters(self):
        sources = {
            "原画/远景.PNG": (png(1920, 1080), "image/png"),
            "原画/scene.JPEG": (sample("scene.jpg"), "image/jpeg"),
            "原画/云层.webp": (sample("scene.webp"), "image/webp"),
            "过场/场景.夜景.WebP": (sample("scene.lossy.webp"), "image/webp"),
            "过场/场景.夜景.MP4": (sample("scene.mp4"), "video/mp4"),
            "另一个目录/场景.夜景.webm": (sample("scene.webm"), "video/webm"),
        }
        paths = {self.put(name, data): (data, mime) for name, (data, mime) in sources.items()}
        timestamps = {p: p.stat().st_mtime_ns for p in paths}
        catalogue = self.rows()
        self.assertEqual(self.rows(), catalogue)
        found = {item["path"]: item for item in catalogue}
        self.assertEqual(set(found), set(paths))
        self.assertEqual(len({row["id"] for row in catalogue}), len(paths))
        for path, (data, mime) in paths.items():
            row = found[path]
            with self.subTest(path=path.name):
                self.assertEqual(row["source"], "本机素材目录")
                self.assertEqual(row["title"], path.stem)
                self.assertEqual((row["kind"], row["mime"]), (mime.split("/")[0], mime))
                self.assertRegex(row["id"], r"^local\.[0-9a-f]{64}$")
                self.assertEqual(extracted_art.media_mime(path), mime)
                self.assertEqual(path.read_bytes(), data)
                self.assertEqual(path.stat().st_mtime_ns, timestamps[path])
        self.assertEqual(found[self.root / "过场/场景.夜景.MP4"]["posterId"], found[self.root / "过场/场景.夜景.WebP"]["id"])
        self.assertNotIn("posterId", found[self.root / "另一个目录/场景.夜景.webm"])
        self.assertFalse(self.cache.exists())
        self.assertEqual({p for p in self.root.rglob("*") if p.is_file()}, set(paths))

    def test_relative_identity_survives_relocation_and_content_replacement(self):
        first = self.put("day/scene.png", png())
        self.put("night/scene.png", png())
        original = {r["path"].relative_to(self.root): r["id"] for r in self.rows()}
        self.assertEqual(len(set(original.values())), 2)
        first.write_bytes(png(1280, 720))
        self.root = self.root.rename(self.base / "moved")
        self.assertEqual({r["path"].relative_to(self.root): r["id"] for r in self.rows()}, original)

    def test_no_auto_discovery_or_volume_root(self):
        file = self.put("wallpaper.png", png())
        with patch.object(os, "scandir", side_effect=AssertionError("unexpected directory scan")):
            for value in (None, "", "   ", [], 7, ".", "relative", str(self.root.anchor),
                          str(self.root / ".." / self.root.name), str(self.base / "missing"), str(file)):
                with self.subTest(value=value):
                    self.assertEqual(extracted_art.artwork({"gameDir": str(self.root), "artworkDir": value}, self.cache), [])
            self.assertEqual(extracted_art.artwork({"gameDir": str(self.root), "screenshotDir": str(self.root)}, self.cache), [])
        self.assertIsNone(extracted_art.media_mime(Path("relative.png")))

    def test_wrong_extensions_truncated_media_and_audio_tracks_are_rejected(self):
        clip = sample("scene.mp4")
        webm = sample("scene.webm")
        image = png()
        ftyp = clip[:int.from_bytes(clip[:4], "big")]
        for name, data in {
            "text.png": b"<html>example</html>", "signature.png": image[:33], "cut.png": image[:-4],
            "png.jpg": image, "jpeg.webp": sample("scene.jpg"), "cut.jpg": sample("scene.jpg")[:-2],
            "cut.webp": sample("scene.webp")[:-3], "hidden.svg": image,
            "mp4-signature.mp4": ftyp + b"plain text", "only-ftyp.mp4": ftyp,
            "no-samples.mp4": clip.replace(b"mdat", b"free", 1), "truncated.mp4": clip[:-1],
            "audio-only.mp4": sample("audio.mp4"), "audio-only.webm": sample("audio.webm"),
            "wrong.webm": clip, "signature.webm": webm[:12], "wrong.mp4": webm,
            "matroska.webm": webm.replace(b"webm", b"fake", 1),
            "unknown-codec.webm": webm.replace(b"V_VP9", b"A_FA1", 1), "cut.webm": webm[:-1],
        }.items():
            self.put(name, data)
        self.assertEqual(self.rows(), [])

    def test_extended_webp_canvas_must_match_frame(self):
        simple = sample("scene.webp")

        def with_canvas(width):
            header = b"\x04\0\0\0" + (width - 1).to_bytes(3, "little") + (539).to_bytes(3, "little")
            chunks = b"VP8X\x0a\0\0\0" + header + simple[12:] + b"XMP \x04\0\0\0<x/>"
            return b"RIFF" + struct.pack("<I", 4 + len(chunks)) + b"WEBP" + chunks

        valid = self.put("with metadata.webp", with_canvas(960))
        self.put("bad canvas.webp", with_canvas(12000))
        self.assertEqual([r["path"] for r in self.rows()], [valid])

    def test_video_streams_require_declared_samples_from_the_video_track(self):
        for name, tag, offset in (("scene.mp4", b"stsz", 12), ("fragmented.mp4", b"trun", 8),
                                  ("fragmented.mp4", b"tfhd", 8)):
            data = bytearray(sample(name))
            with self.subTest(name=name, box=tag):
                self.assertEqual(extracted_art.video_mime(io.BytesIO(data), ".MP4", len(data)), "video/mp4")
                start = data.index(tag) + offset
                data[start:start + 4] = bytes(4)
                self.assertIsNone(extracted_art.video_mime(io.BytesIO(data), ".mp4", len(data)))
        webm = sample("scene.webm")
        self.assertEqual(extracted_art.video_mime(io.BytesIO(webm), ".webm", len(webm)), "video/webm")
        self.assertIsNone(extracted_art.video_mime(io.BytesIO(webm), ".mkv", len(webm)))

    def test_landscape_dimensions_for_images_and_videos(self):
        for n, (width, height) in enumerate([(959, 540), (1280, 539), (960, 960), (540, 960)]):
            self.put(f"filtered{n}.png", png(width, height))
        clip = bytearray(sample("scene.mp4"))
        tkhd = clip.index(b"tkhd") - 4
        length = int.from_bytes(clip[tkhd:tkhd + 4], "big")
        matrix = tkhd + length - 44
        struct.pack_into(">iiiiii", clip, matrix, 0, 65536, 0, -65536, 0, 0)  # Portrait display rotation.
        self.put("rotated.mp4", clip)
        webm = sample("scene.webm")
        # PixelWidth 960 -> 320 in the actual VP9 TrackEntry.
        self.assertIn(b"\xb0\x82\x03\xc0", webm)
        self.put("small.webm", webm.replace(b"\xb0\x82\x03\xc0", b"\xb0\x82\x01\x40", 1))
        self.assertEqual(self.rows(), [])

    def test_square_map_requires_matching_dimensions_size_and_whole_file_digest(self):
        square = sample("square.webp")

        def tagged(tag):
            # A harmless ancillary RIFF chunk gives two same-size files with different digests.
            chunk = struct.pack("<4sI", b"TEST", len(tag)) + tag
            return square[:4] + struct.pack("<I", len(square) + len(chunk) - 8) + square[8:] + chunk

        original = tagged(b"1234")
        matched = self.put("renamed.webp", original)
        self.put("sprout-overview.webp", tagged(b"5678"))
        self.put("unknown.webp", square)
        self.put("other format.png", png(1024, 1024))
        self.assertEqual(self.rows(), [])
        with patch.object(extracted_art, "_MAPS", {len(original): (hashlib.sha256(original).hexdigest(), "测试地图")}):
            rows = self.rows()
            self.assertEqual(len(rows), 1)
            row = rows[0]
            self.assertEqual((row["path"], row["title"], row["source"], row["automatic"]),
                             (matched, "测试地图", "本机素材目录", False))
            self.assertEqual(extracted_art.media_mime(matched), "image/webp")

    @unittest.skipUnless(os.environ.get("PROMILIA_TEST_MAP_DIR"), "可指定包含三张原件的测试目录")
    def test_player_supplied_original_map_exports(self):
        root = Path(os.environ["PROMILIA_TEST_MAP_DIR"])
        rows = extracted_art.artwork({"artworkDir": str(root)}, self.cache)
        maps = {r["path"].name: r for r in rows if r.get("automatic") is False}
        for name, title in (("sprout-overview.webp", "新芽山谷地图"), ("fleece-overview.webp", "弗利斯城邦地图"),
                            ("charlulu-native.webp", "夏露露村地图")):
            self.assertEqual((maps[name]["title"], maps[name]["source"], maps[name]["mime"]),
                             (title, "本机素材目录", "image/webp"))
        self.assertFalse(self.cache.exists())

    def test_extreme_dimensions_and_oversize_files_are_skipped_before_validation(self):
        for n, (width, height) in enumerate([(2**31, 1080), (8193, 540), (8000, 5000)]):
            path = self.put(f"huge{n}.png", png(width, height, zlib.compress(b"\0\0")))
            with patch.object(extracted_art.game, "_container", side_effect=AssertionError("oversize image read")):
                self.assertIsNone(extracted_art.media_mime(path))
        image = self.put("large.png", png())
        clip = self.put("large.mp4", sample("scene.mp4"))
        with patch.object(extracted_art, "_MAX_IMAGE", image.stat().st_size - 1), \
             patch.object(extracted_art, "_MAX_VIDEO", clip.stat().st_size - 1), \
             patch.object(extracted_art, "_Probe", side_effect=AssertionError("should skip before opening")):
            self.assertIsNone(extracted_art.media_mime(image))
            self.assertIsNone(extracted_art.media_mime(clip))

    def test_directory_junctions_link_ancestors_and_hardlinks(self):
        inside = self.put("inside.png", png())
        outside = self.base / "elsewhere"
        (outside / "sub").mkdir(parents=True)
        external = outside / "sub" / "elsewhere.png"
        external.write_bytes(png())
        os.link(external, self.root / "hard.png")
        junction = self.root / "link"
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(outside), str(junction))
        else:
            junction.symlink_to(outside, target_is_directory=True)
            (self.root / "symbolic.png").symlink_to(external)
        self.assertEqual([r["path"] for r in self.rows()], [inside])
        for root in (junction, junction / "sub"):
            self.assertEqual(extracted_art.artwork({"artworkDir": str(root)}, self.cache), [])

    def test_depth_limit_includes_six_subdirectories(self):
        folder = Path(*[str(i) for i in range(6)])
        accepted = self.put(folder / "allowed.png", png())
        self.put(folder / "7/too deep.png", png())
        self.assertEqual([r["path"] for r in self.rows()], [accepted])

    def test_bounds_limit_directory_enumeration_media_probes_and_output(self):
        image = png()
        for n in range(10):
            self.put(f"scene{n}.png", image)
        original = os.scandir
        seen = []

        @contextmanager
        def counted(folder):
            def count(entries):
                for entry in entries:
                    seen.append(entry.name)
                    yield entry
            with original(folder) as entries:
                yield count(entries)

        with patch.object(os, "scandir", counted), patch.object(extracted_art, "_MAX_ENTRIES", 3):
            self.assertEqual(len(self.rows()), 3)
        self.assertEqual(len(seen), 3)
        with patch.object(extracted_art, "_MAX_CANDIDATES", 4), \
             patch.object(extracted_art, "_inspect", return_value=None) as probe:
            self.assertEqual(self.rows(), [])
            self.assertEqual(probe.call_count, 4)
        with patch.object(extracted_art, "_MAX_ITEMS", 2):
            self.assertEqual(len(self.rows()), 2)


if __name__ == "__main__":
    unittest.main()
