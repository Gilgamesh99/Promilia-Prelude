"""Offline regression tests for the public news sources and local cache."""

import io
import json
import sqlite3
import tempfile
import time
import unittest
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

import news


# Published metadata from the official listing and the publisher's game page.
OFFICIAL_ROW = {
    "id": "913228016786739200", "title": "添加官方企业微信，解锁专属福利！",
    "type": "news", "startTime": 1795658400000,
    "pcCoverImageUrl": ("https://l1-all-plat-server.manjuu.com/websiteManagent/png/"
                        "34db2156/6a7560321d1294f8f03b5d9286f2bdfc/356 200.png"),
}
POST = {
    "id_str": "877247355169014816", "is_official": True,
    "author": {"app": {"id": 593829, "title": "蓝色星原：旅谣"}},
    "sharing": {"url": "https://www.taptap.cn/moment/877247355169014816"},
    "topic": {"title": "【有奖互动】✦ 奇波装扮 | 菜鸡·穹顶翱翔 ✦"},
    "publish_time": 1796378400, "labels": [{"name": "综合"}],
    "activity_info": {"title": "==参与评论互动 抽游戏周边=="},
}


def official_response(*rows):
    return json.dumps({"code": 0, "data": {"rows": rows, "total": len(rows)}})


def publisher_page(*posts):
    table = []

    def pack(value):
        if isinstance(value, dict):
            value = {key: pack(item) for key, item in value.items()}
        elif isinstance(value, list):
            value = [pack(item) for item in value]
        table.append(value)
        return len(table) - 1

    pack(list(posts))
    return '<script id="__NUXT_DATA__" type="application/json">' + json.dumps(table) + '</script>'


class ParseNewsTests(unittest.TestCase):
    def test_website_ids_types_timestamps_and_image_urls(self):
        notice = {**OFFICIAL_ROW, "id": "913161199422672896", "type": "notice",
                  "title": "《蓝色星原：旅谣》羁点观测（灵子限定观测）玩法概率公示"}
        rows = news._official_items(official_response(
            OFFICIAL_ROW, notice, OFFICIAL_ROW, {**notice, "id": "../outside"},
            {**notice, "id": "123", "startTime": None}, None,
        ))
        self.assertEqual([i["category"] for i in rows], ["新闻", "公告"])
        self.assertEqual(rows[0]["url"], news.OFFICIAL_URL + "/detail/913228016786739200/")
        self.assertEqual(rows[0]["date"], "2026-11-26T10:00:00+08:00")
        self.assertEqual(rows[0]["title"], OFFICIAL_ROW["title"])
        self.assertTrue(rows[0]["image"].endswith("/356%20200.png"))

    def test_publisher_checks_official_identity_and_published_share_url(self):
        for changed in [{"is_official": False}, {"author": {"app": {"id": 33}}},
                        {"sharing": {"url": "https://example.org/article"}},
                        {"publish_time": True}]:
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                news._publisher_items(publisher_page({**POST, **changed}))
        rows = news._publisher_items(publisher_page(POST, POST))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0], {"title": POST["topic"]["title"], "url": POST["sharing"]["url"],
                                  "date": "2026-12-04T18:00:00+08:00", "category": "活动"})

    def test_unexpected_source_does_not_become_an_empty_success(self):
        for parser, text in [(news._official_items, '{"code":1}'),
                             (news._official_items, '{"code":0,"data":{"rows":[]}}'),
                             (news._publisher_items, "<html>维护中</html>"),
                             (news._publisher_items, publisher_page())]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                parser(text)

    def test_network_has_timeout_and_response_size_limit(self):
        with patch.object(news, "urlopen", return_value=io.BytesIO(b"{}")) as fetch:
            self.assertEqual(news._fetch_text(news._LIST_API), "{}")
            self.assertGreater(fetch.call_args.kwargs["timeout"], 0)
        with (patch.object(news, "_MAX_BYTES", 2),
              patch.object(news, "urlopen", return_value=io.BytesIO(b"123")),
              self.assertRaises(ValueError)):
            news._fetch_text(news._LIST_API)


class NewsCacheTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name)

    def test_refresh_then_offline_and_cached_read(self):
        with patch.object(news, "_fetch_text", return_value=official_response(OFFICIAL_ROW)) as fetch:
            first = news.get_news(self.directory)
            self.assertEqual(news.get_news(self.directory), first)
            fetch.assert_called_once_with(news._LIST_API)
        self.assertFalse(first["stale"])
        with patch.object(news, "_fetch_text", side_effect=URLError("offline")):
            fallback = news.get_news(self.directory, refresh=True)
        self.assertTrue(fallback["stale"])
        self.assertEqual(fallback["items"], first["items"])
        self.assertEqual(fallback["updatedAt"], first["updatedAt"])
        self.assertEqual(fallback["sourceUrl"], news.OFFICIAL_URL)

    def test_site_error_uses_verified_publisher_and_preserves_attribution(self):
        with patch.object(news, "_fetch_text", side_effect=['{"code":1}', publisher_page(POST)]):
            result = news.get_news(self.directory)
        self.assertEqual(result["sourceUrl"], news._PUBLISHER_URL)
        self.assertFalse(result["stale"])
        self.assertIn("TapTap", result["message"])
        self.assertEqual(result["items"][0]["url"], POST["sharing"]["url"])
        with patch.object(news, "_fetch_text", side_effect=AssertionError("cache was bypassed")):
            self.assertEqual(news.get_news(self.directory), result)

    def test_no_cache_or_unreadable_cache_keeps_official_browsing_url(self):
        with patch.object(news, "_fetch_text", side_effect=TimeoutError()):
            empty = news.get_news(self.directory)
            (self.directory / "news-cache.sqlite3").write_bytes(b"not a database")
            damaged = news.get_news(self.directory)
        for result in (empty, damaged):
            self.assertEqual(result["items"], [])
            self.assertIsNone(result["updatedAt"])
            self.assertEqual(result["sourceUrl"], news.OFFICIAL_URL)
            self.assertTrue(result["stale"])
            self.assertTrue(result["message"])

    def test_expired_cache_and_explicit_refresh_each_contact_the_source(self):
        with patch.object(news, "_fetch_text", return_value=official_response(OFFICIAL_ROW)) as fetch:
            first = news.get_news(self.directory)
            news.get_news(self.directory, refresh=True)
            self.assertEqual(fetch.call_count, 2)
            later = time.time_ns() + news._CACHE_TTL_NS + 1
            with patch.object(news.time, "time_ns", return_value=later):
                refreshed = news.get_news(self.directory)
            self.assertEqual(fetch.call_count, 3)
            self.assertEqual(refreshed["items"], first["items"])
            self.assertGreater(refreshed["updatedAt"], first["updatedAt"])

    def test_offline_request_can_use_a_cache_written_during_the_fetch(self):
        data = {"items": news._official_items(official_response(OFFICIAL_ROW)),
                "sourceUrl": news.OFFICIAL_URL, "updatedAt": "2026-11-26T10:00:00Z", "stale": False}

        def fetch():
            news._write_cache(self.directory / "news-cache.sqlite3", 1, 2, data)
            raise TimeoutError()

        with patch.object(news, "_fetch_news", side_effect=fetch):
            result = news.get_news(self.directory)
        self.assertEqual(result["items"], data["items"])
        self.assertTrue(result["stale"])
        self.assertIn("缓存", result["message"])

    def test_processes_keep_the_latest_request_on_disk(self):
        path = self.directory / "news-cache.sqlite3"
        items = news._official_items(official_response(OFFICIAL_ROW))
        with ProcessPoolExecutor(max_workers=3) as executor:
            writes = []
            for second in (5, 1, 4, 2, 3):
                data = {"items": items, "sourceUrl": news.OFFICIAL_URL, "stale": False,
                        "updatedAt": f"2026-11-26T10:00:0{second}+00:00"}
                writes.append(executor.submit(news._write_cache, path, second, second, data))
            for write in writes:
                write.result(timeout=10)
        completed, result = news._read_cache(path)
        self.assertEqual(completed, 5)
        self.assertEqual(result["updatedAt"], "2026-11-26T10:00:05+00:00")

    def test_cache_write_failure_preserves_fresh_results(self):
        with (patch.object(news, "_fetch_text", return_value=official_response(OFFICIAL_ROW)),
              patch.object(news, "_write_cache", side_effect=sqlite3.OperationalError("read only"))):
            result = news.get_news(self.directory)
        self.assertFalse(result["stale"])
        self.assertEqual(len(result["items"]), 1)
        self.assertIn("缓存", result["message"])

    def test_concurrent_calls_fetch_once_and_older_writer_cannot_win(self):
        with (patch.object(news, "_fetch_text", return_value=official_response(OFFICIAL_ROW)) as fetch,
              ThreadPoolExecutor(max_workers=6) as executor):
            results = list(executor.map(lambda _: news.get_news(self.directory), range(12)))
        self.assertEqual(fetch.call_count, 1)
        self.assertTrue(all(result == results[0] for result in results))
        original = results[0]
        old = {**original, "updatedAt": "2000-01-01T00:00:00+00:00"}
        path = self.directory / "news-cache.sqlite3"
        self.assertEqual(news._write_cache(path, 1, 2, old), original)
        self.assertEqual(news._read_cache(path)[1], original)


if __name__ == "__main__":
    unittest.main()
