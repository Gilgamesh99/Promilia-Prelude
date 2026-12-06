"""Regression coverage for the installed-game background provider (stdlib only)."""

import base64
import hashlib
import os
import struct
import tempfile
import unittest
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

import game_art


# A synthetic blue 960×540 VP8 frame, independently decoded with FFmpeg.
_VIDEO = zlib.decompress(base64.b64decode(
    "eNqTcr2/eL5TWyOj0/dGRqdPjSxOnxs5nJpaylOTcp3aG5mcWhuZJIIb0hkZQIA1W9B3dsku393dwatbRD1XpgWvaVwI"
    "4YmFrMsOXtN4zXd3T/DqFqGQw+nBa5oYTSBcmeDd2cFrmlhD30DMYYhkoBUAuWqD1vWNzfxODr4NPT6JZWlmxn"
    "qGeoYGRuGOKFyXzg6HfgewJpDjb66Dui3geiNj8dEOwVXygiJKsq1zGhmUts5pLs1L6WhkaGsNiw8LsGhuZFR+3"
    "NxiPesUw4NJG5qYD+xqYpKZ1cgUuqEldGcjY+i7RgaYT5kYGECB8au4eH7ygYb0EzNdF7e7+jn7u7gGubSjuKe4"
    "+Gryge5khM3pJxYgK57sk1iWDFOskJOZVFZQkX5ioeviDpfQIMcQT38/l/bJBgZWIGSoZwADDPLO20qd5zxvZFjsP"
    "K2RgaFhQj7DXEatA8wyTFzuHK2tHTNbOsybmEo+WVldSXwz5+EoGkWjiMZoB8O/Z+fu3a7+8DlCvLsBVDxO3N2/"
    "uZFhe9f3RsaPTYybPzQyAwC/wGyX"
))


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def image(width=960, height=540, color=60):
    def chunk(tag, data):
        record = tag + data
        return struct.pack(">I", len(data)) + record + struct.pack(">I", zlib.crc32(record))

    rows = (b"\0" + bytes((color, 45, 127)) * width) * height
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def decode_native_png(path):
    raw = path.read_bytes()
    assert raw.startswith(b"\x89PNG\r\n\x1a\n")
    pos = 8
    encoded = bytearray()
    while pos < len(raw):
        length, tag = struct.unpack_from(">I4s", raw, pos)
        end = pos + 8 + length
        assert zlib.crc32(raw[pos + 4:end]) == struct.unpack_from(">I", raw, end)[0]
        if tag == b"IHDR":
            width, height, depth, color, _, _, interlace = struct.unpack_from(">IIBBBBB", raw, pos + 8)
            assert depth == 8 and color == 6 and not interlace
        elif tag == b"IDAT":
            encoded.extend(raw[pos + 8:end])
        pos = end + 4
    scanlines = zlib.decompress(encoded)
    stride = width * 4 + 1
    assert len(scanlines) == stride * height and not any(scanlines[::stride])
    return (width, height), b"".join(scanlines[p + 1:p + stride] for p in range(0, len(scanlines), stride))


def unity(data, *, width=960, height=540, name="tex_plotskip_bg_bg01", sidecar="resources.assets.resS",
          stream_offset=19, type_id=28, declared_offset=None, byte_count=None):
    # Build an actual stripped v22 SerializedFile table and streamed Texture2D.
    label = name.encode("utf-8")
    path = sidecar.encode("ascii")
    start = (4 + len(label) + 3) & ~3
    obj = bytearray((start + 112 + len(path) + 3) & ~3)
    struct.pack_into("<I", obj, 0, len(label))
    obj[4:4 + len(label)] = label
    struct.pack_into("<6I", obj, start + 8, width, height, width * height * 4, 0, 4, 1)
    struct.pack_into("<II", obj, start + 48, 1, 2)
    struct.pack_into("<QII", obj, start + 96, stream_offset,
                     width * height * 4 if byte_count is None else byte_count, len(path))
    obj[start + 112:start + 112 + len(path)] = path
    meta = bytearray(b"2022.3.62f3\0" + struct.pack("<iBi", 19, 0, 2))
    meta.extend(struct.pack("<iBh", 114, 0, 0) + bytes(32))  # MonoBehaviour's extra script ID
    meta.extend(struct.pack("<iBh", type_id, 0, -1) + bytes(16))
    meta.extend(struct.pack("<i", 1))
    meta.extend(bytes(-len(meta) % 4))
    meta.extend(struct.pack("<qQIi", 125, 0 if declared_offset is None else declared_offset, len(obj), 1))
    data_start = (48 + len(meta) + 15) & ~15
    header = bytearray(48)
    struct.pack_into(">I", header, 8, 22)
    struct.pack_into(">IQQ", header, 20, len(meta), data_start + len(obj), data_start)
    put(data / "resources.assets", header + meta + bytes(data_start - 48 - len(meta)) + obj)
    bottom = bytes((5, 11, 20, 42)) * width
    top = bytes((85, 99, 101, 147)) * width
    raw = bottom * (height - 1) + top
    put(data / "resources.assets.resS", bytes(19) + raw)
    return top + bottom * (height - 1)


class GameArtTests(unittest.TestCase):
    def setUp(self):
        scratch = Path(__file__).resolve().parents[1] / ".test-data"
        scratch.mkdir(exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=scratch, prefix="game-art-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.game = self.root / "AzurPromilia_Game"
        self.data = self.game / "AzurPromilia_Data"
        self.data.mkdir(parents=True)
        self.cache = self.root / "cache"
        self.install = {"gameDir": str(self.game), "version": "1.0.0.30"}

    def catalog(self):
        return game_art.artwork(self.install, self.cache)

    def test_native_pixels_orientation_alpha_and_cache_recovery(self):
        expected = unity(self.data)
        row, = self.catalog()
        self.assertEqual((row["id"], row["kind"], row["mime"], row["automatic"]),
                         ("game.plot-fade", "image", "image/png", False))
        self.assertEqual(decode_native_png(row["path"]), ((960, 540), expected))
        self.assertTrue(row["path"].is_relative_to(self.cache))
        self.assertFalse(any(self.data.glob("*.png")))
        encoded = row["path"].read_bytes()
        row["path"].write_bytes(bytes(len(encoded)))
        self.assertEqual(self.catalog()[0]["path"].read_bytes(), encoded)
        row["path"].unlink()
        first_write = Barrier(2)
        original = game_art._cache_file

        def simultaneous(*args):
            first_write.wait(timeout=10)
            return original(*args)

        with (patch.object(game_art, "_cache_file", side_effect=simultaneous),
              patch.object(game_art.launcher_art, "_store", wraps=game_art.launcher_art._store) as publish,
              ThreadPoolExecutor(2) as pool):
            paths = list(pool.map(lambda _: self.catalog()[0]["path"], range(2)))
        self.assertEqual(publish.call_count, 1)
        self.assertEqual(paths, [row["path"], row["path"]])
        self.assertEqual(decode_native_png(paths[0])[1], expected)
        self.assertFalse(list(self.cache.rglob("*.tmp")))
        (self.data / "resources.assets.resS").unlink()
        self.assertEqual(self.catalog(), [])

    def test_external_publisher_must_match_expected_content(self):
        expected = image()
        digest = hashlib.sha256(expected).hexdigest()
        for competing in (bytes(len(expected)), expected):
            cache = self.root / hashlib.sha256(competing).hexdigest()

            def competing_writer(path, _):
                put(path, competing)
                raise PermissionError("target is open in another process")

            with patch.object(game_art.launcher_art, "_store", side_effect=competing_writer):
                result = game_art._cache_file(cache, expected, ".png", digest)
            if competing == expected:
                self.assertEqual(result.read_bytes(), expected)
            else:
                self.assertIsNone(result)

    def test_native_rejects_other_object_or_out_of_bounds_stream(self):
        examples = ({"name": "loading_button_icon"}, {"type_id": 48}, {"width": 8, "height": 5},
                    {"sidecar": "../resources.assets.resS"}, {"stream_offset": 1 << 44},
                    {"declared_offset": 1 << 40}, {"byte_count": 0})
        for arguments in examples:
            with self.subTest(arguments=arguments):
                unity(self.data, **arguments)
                self.assertEqual(self.catalog(), [])
        self.assertFalse(self.cache.exists())

    def test_zip_r_and_extensionless_media_read_verified_picture(self):
        folder = self.data / ".res" / "raw_streaming_package" / "BundleFiles"
        folder.mkdir(parents=True)
        archive = folder / "56a2ff.r"
        picture = image()
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
            bundle.comment = "官方资源".encode("utf-8")
            bundle.writestr("Assets/Loading/Dawn.png", picture)
            bundle.writestr("Assets/Loading/Ambiguous.png", image(color=2))
            bundle.writestr("Assets/Loading/ambiguous.png", image(color=3))
            bundle.writestr("Assets/Loading/Duplicate.png", picture)
            bundle.writestr("../Loading/escape.png", image(color=30))
            bundle.writestr("C:/Loading/alternate.png", image(color=40))
            bundle.writestr("Assets/Icons/Loading.png", image(color=70))
            bundle.writestr("Loading/portrait.png", image(540, 960))
            bundle.writestr("Splash/tiny.png", image(20, 15))
            bundle.writestr("Splash/truncated.png", picture[:-20])
        put(folder / "loading-02.r", image(color=90))
        put(folder / "3cb36f.r", b"UnityFS\0" + picture)
        put(folder / "unknown.r", image(color=71))
        rows = self.catalog()
        self.assertEqual(len(rows), 2)
        self.assertEqual({row["path"].read_bytes() for row in rows}, {picture, image(color=90)})
        for row in rows:
            self.assertRegex(row["id"], r"^game\.[a-z0-9.-]+$")
            self.assertEqual((row["title"], row["kind"], row["mime"]), ("游戏载入画面", "image", "image/png"))
            self.assertTrue(row["path"].is_relative_to(self.cache))
        archive.unlink()
        self.assertEqual(len(self.catalog()), 1)

    def test_zip_typed_and_unlabelled_movies_need_real_frames(self):
        folder = self.data / "StreamingAssets" / ".res"
        folder.mkdir(parents=True)
        with zipfile.ZipFile(folder / "063f.r", "w") as archive:
            archive.writestr("cinematics/opening-film", _VIDEO)
            archive.writestr("loading/poster.jpg", _VIDEO)
            archive.writestr("movie/opening.mp4", b"\0\0\0\x18ftypisom" + bytes(1024))
        put(folder / "cinematic-backdrop.res", _VIDEO)
        row, = self.catalog()
        self.assertEqual((row["kind"], row["mime"], row["path"].suffix), ("video", "video/webm", ".webm"))
        self.assertEqual(row["path"].read_bytes(), _VIDEO)

    def test_archive_count_caps_and_scan_limits(self):
        folder = self.data / "StreamingAssets" / ".res" / "raw_base_package"
        folder.mkdir(parents=True)
        archive = folder / "big.r"
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("Loading/scene.png", image())
            for i in range(128):
                bundle.writestr(f"graph{i}.json", b"{}")
        self.assertEqual(self.catalog(), [])
        for n in range(15):
            put(folder / f"{n:02}.r", b"CRID" + bytes(128))
        with patch.object(game_art, "_SCAN_ENTRIES", 3), patch.object(game_art, "_resource_rows", return_value=[]) as visit:
            self.assertEqual(self.catalog(), [])
            self.assertLessEqual(visit.call_count, 3)
        self.assertFalse(self.cache.exists())

    def test_native_texture_budget_and_archive_expansion_budget(self):
        unity(self.data)
        with (patch.object(game_art, "_texture_objects", return_value=iter([(0, 160)] * 2000)),
              patch.object(game_art, "_texture", return_value=None) as inspect):
            self.assertEqual(self.catalog(), [])
        self.assertEqual(inspect.call_count, 256)
        (self.data / "resources.assets").unlink()
        folder = self.data / "StreamingAssets"
        folder.mkdir()
        with zipfile.ZipFile(folder / "artwork.res", "w", zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr("Loading/oversized.png", bytes(4 * 1024 * 1024))
        with patch.object(game_art.launcher_art, "_image_digest") as image_check:
            self.assertEqual(self.catalog(), [])
        image_check.assert_not_called()

    def test_loose_real_video_and_scene_images_survive_partial_install(self):
        folder = self.data / "StreamingAssets"
        movie = put(folder / "Movies/opening.webm", _VIDEO)
        art = put(folder / "Loading/dawn.png", image())
        put(folder / "Loading/evening.png", art.read_bytes())
        put(folder / "Movies/trailer.mp4", b"\0\0\0\x18ftypmp42" + bytes(1200))
        put(folder / "Movies/logo.webm", _VIDEO)
        put(folder / "Loading/atlas.png", image(color=249))
        put(folder / "Wallpapers/damaged.png", image()[:-24])
        put(folder / "Wallpapers/wrong-orientation.png", image(540, 960))
        rows = self.catalog()
        self.assertEqual(len(rows), 2)
        videos = [row for row in rows if row["kind"] == "video"]
        self.assertEqual([(row["path"], row["mime"]) for row in videos], [(movie, "video/webm")])
        self.assertEqual(next(row["path"].read_bytes() for row in rows if row["kind"] == "image"), art.read_bytes())
        self.assertFalse(self.cache.exists())
        self.assertFalse(any("url" in row for row in rows))

    def test_missing_install_cache_boundary_and_hardlinks(self):
        self.assertEqual(game_art.artwork({}, self.cache), [])
        self.assertEqual(game_art.artwork({"gameDir": "../outside"}, self.cache), [])
        unity(self.data)
        self.assertEqual(game_art.artwork(self.install, self.data / "cache"), [])
        self.assertFalse((self.data / "cache").exists())
        side = self.data / "resources.assets.resS"
        try:
            os.link(side, self.root / "another-name")
        except OSError as error:
            self.skipTest(str(error))
        self.assertEqual(self.catalog(), [])

    @unittest.skipUnless(os.environ.get("PROMILIA_ART_TEST_INSTALL"), "local PC installation not supplied")
    def test_reference_build_matches_independently_decoded_rgba(self):
        rows = game_art.artwork({"gameDir": os.environ["PROMILIA_ART_TEST_INSTALL"]}, self.cache)
        row = next(item for item in rows if item["id"] == "game.plot-fade")
        dimensions, pixels = decode_native_png(row["path"])
        self.assertEqual(dimensions, (1250, 780))
        self.assertEqual(hashlib.sha256(pixels).hexdigest(),
                         "5e4446d6848a941f202d1cacca9dad7cc4a3b9e051b81423711f05621e75be6f")
