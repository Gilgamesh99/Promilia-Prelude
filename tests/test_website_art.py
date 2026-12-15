"""Offline checks against media observed on the official desktop homepage."""

import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import website_art


class WebsiteArtworkTests(unittest.TestCase):
    def setUp(self):
        self.cache = Path("absent-background-cache")
        self.items = website_art.artwork({}, self.cache)

    def test_assets_are_pinned_to_the_official_desktop_cdn(self):
        self.assertEqual(website_art.TRUSTED_HOSTS, frozenset({"webstatic.manjuu.com"}))
        self.assertEqual(len({item["id"] for item in self.items}), len(self.items))
        for item in self.items:
            with self.subTest(item=item["id"]):
                url = urlsplit(item["url"])
                self.assertRegex(item["id"], r"^web\.[a-z0-9.-]+$")
                self.assertEqual(url.scheme, "https")
                self.assertIn(url.netloc, website_art.TRUSTED_HOSTS)
                source = urlsplit(item["sourceUrl"])
                self.assertIn(item["sourceUrl"], ("https://azurpromilia.manjuu.com/",
                                                  "https://azurpromilia.manjuu.com/home/"))
                self.assertTrue(url.path.startswith(f"/web/static/{source.netloc}{source.path}assets/"))
                self.assertFalse(url.query or url.fragment)
                self.assertEqual(item["referer"], item["sourceUrl"])
                self.assertIn("官网", item["source"])
                self.assertNotIn("path", item)
                self.assertRegex(item["sha256"], r"^[0-9a-f]{64}$")

    def test_public_video_points_to_its_measured_poster(self):
        # Values from the public <video> and decoded originals, 2026-12-06.
        items = {item["id"]: item for item in self.items}
        video = items["web.home-kv-loop"]
        poster = items[video["posterId"]]
        self.assertEqual((video["kind"], video["mime"]), ("video", "video/mp4"))
        self.assertTrue(video["url"].endswith("/kv-D8QVMDES.mp4"))
        self.assertEqual(video["size"], 31_586_393)
        self.assertAlmostEqual(video["duration"], 451 / 30, places=5)
        self.assertEqual((poster["kind"], poster["mime"]), ("image", "image/jpeg"))
        self.assertTrue(poster["url"].endswith("/kv_poster-DmJ_mC8Q.jpg"))
        self.assertEqual(poster["size"], 1_839_265)
        for item in (video, poster):
            self.assertEqual((item["width"], item["height"]), (3840, 2160))

    def test_full_character_backdrops_and_civilization_atlas(self):
        # Full-size <img> sources in the public main page's role and world views.
        items = {item["id"]: item for item in self.items}
        portraits = {
            "web.tushan-xiaoyu": ("涂山小玉", "background-BPOao-rT.png"),
            "web.minamoto-chiyo": ("源千代", "background-DHu48Cek.png"),
            "web.abby": ("阿比", "background-DTLaY6DP.png"),
        }
        for identifier, (name, filename) in portraits.items():
            with self.subTest(identifier=identifier):
                item = items[identifier]
                self.assertEqual((item["title"], item["kind"], item["mime"]), (name, "image", "image/png"))
                self.assertEqual((item["width"], item["height"]), (3840, 2160))
                self.assertTrue(item["url"].endswith("/home/assets/" + filename))
                self.assertIn("角色", item["source"])
        atlas = items["web.world-map"]
        self.assertEqual((atlas["width"], atlas["height"]), (1920, 1080))
        self.assertEqual((atlas["kind"], atlas["mime"]), ("image", "image/webp"))
        self.assertTrue(atlas["url"].endswith("/home/assets/world_bg-D3A0_Nr9.webp"))
        self.assertIn("文明", atlas["source"])

    def test_enumeration_needs_no_network_game_files_or_cache(self):
        installation = {"gameDir": "missing game", "url": "https://example.invalid/"}
        with (patch("socket.getaddrinfo", side_effect=AssertionError("unexpected network lookup")),
              patch.object(Path, "stat", side_effect=AssertionError("unexpected file lookup")),
              patch.object(Path, "open", side_effect=AssertionError("unexpected file access")),
              patch.object(Path, "mkdir", side_effect=AssertionError("unexpected cache write"))):
            rows = website_art.artwork(installation, self.cache)
            rows[0]["url"] = "overwritten by caller"
            self.assertEqual(website_art.artwork(installation, self.cache), self.items)


if __name__ == "__main__":
    unittest.main()
