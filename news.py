"""Public Azur Promilia announcements and the publisher's verified TapTap feed."""

import json
import re
import sqlite3
import threading
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from http.client import HTTPException
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit
from urllib.request import Request, urlopen

from version import VERSION


OFFICIAL_URL = "https://azurpromilia.manjuu.com/home/news"
_LIST_API = ("https://api-grp.manjuu.com/announce/web/announcement/pagelatestlist"
             "?page=1&pageSize=30")
_PUBLISHER_URL = "https://www.taptap.cn/app/593829/topic?type=official"
_APP_ID = 593829
_CN = timezone(timedelta(hours=8))
_CATEGORIES = {"news": "新闻", "notice": "公告", "activity": "活动"}
_TIMEOUT = 4
_MAX_BYTES = 2 * 1024 * 1024
_CACHE_TTL_NS = 15 * 60 * 1_000_000_000
_REFRESH_LOCK = threading.Lock()
_SOURCE_ERRORS = (OSError, HTTPException, ValueError, OverflowError, RecursionError)


def _fetch_text(url):
    request = Request(url, headers={
        "User-Agent": f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) PromiliaPrelude/{VERSION}",
        "Accept": "application/json, text/html;q=0.9",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Accept-Encoding": "identity",
    })
    deadline = time.monotonic() + _TIMEOUT
    with urlopen(request, timeout=_TIMEOUT) as response:
        body = bytearray()
        while time.monotonic() < deadline:
            chunk = response.read1(min(65536, _MAX_BYTES + 1 - len(body)))
            if not chunk:
                return body.decode("utf-8-sig")
            body.extend(chunk)
            if len(body) > _MAX_BYTES:
                raise ValueError("新闻来源返回的数据过大")
    raise TimeoutError("新闻来源响应超时")


def _date(value, divisor=1):
    if type(value) is not int or value <= 0:
        return None
    try:
        return datetime.fromtimestamp(value / divisor, _CN).isoformat(timespec="seconds")
    except (OSError, ValueError, OverflowError):
        return None


def _image(url, domain):
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if (parts.scheme != "https" or parts.netloc != host or
                (host != domain and not host.endswith("." + domain))):
            return None
        return urlunsplit(("https", host, quote(parts.path, safe="/%"), parts.query, ""))
    except ValueError:
        return None


def _official_items(text):
    body = json.loads(text)
    if not isinstance(body, dict) or type(body.get("code")) is not int or body["code"] != 0:
        raise ValueError("官网列表暂未返回成功结果")
    data = body.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
        raise ValueError("官网新闻格式已变化")
    items = {}
    for row in data["rows"]:
        if not isinstance(row, dict):
            continue
        article_id = str(row.get("id", ""))
        title = row.get("title")
        date = _date(row.get("startTime"), 1000)
        kind = row.get("type")
        if (not re.fullmatch(r"[0-9]{1,22}", article_id) or not date or
                not isinstance(title, str) or not title.strip() or not isinstance(kind, str)):
            continue
        url = f"{OFFICIAL_URL}/detail/{article_id}/"
        item = {"title": title.strip(), "url": url, "date": date,
                "category": _CATEGORIES.get(kind, kind.strip() or "资讯")}
        image = _image(row.get("pcCoverImageUrl") or row.get("mobileCoverImageUrl"), "manjuu.com")
        if image:
            item["image"] = image
        items.setdefault(url, item)
    if not items:
        raise ValueError("官网未提供可用新闻")
    return list(items.values())


class _PublisherPage(HTMLParser):
    """Read the JSON hydration data that accompanies the public HTML article cards."""

    def __init__(self):
        super().__init__()
        self.in_data = False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.in_data = dict(attrs).get("id") == "__NUXT_DATA__"

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_data = False

    def handle_data(self, text):
        if self.in_data:
            self.parts.append(text)


def _publisher_items(text):
    page = _PublisherPage()
    page.feed(text)
    page.close()
    table = json.loads("".join(page.parts))
    if not isinstance(table, list):
        raise ValueError("发布者动态格式已变化")

    # Nuxt serializes objects as indexes into a shared value table, including booleans.
    def dereference(index):
        if type(index) is int and 0 <= index < len(table):
            return table[index]
        return None

    def field(obj, key):
        if isinstance(obj, dict):
            return dereference(obj.get(key))
        return None

    items = {}
    for post in table:
        if not isinstance(post, dict) or field(post, "is_official") is not True:
            continue
        publisher = field(field(post, "author"), "app")
        if field(publisher, "id") != _APP_ID:
            continue
        topic = field(post, "topic")
        post_id = field(post, "id_str")
        url = field(field(post, "sharing"), "url")
        title = field(topic, "title")
        date = _date(field(post, "publish_time"))
        if (not isinstance(post_id, str) or not re.fullmatch(r"[0-9]{1,22}", post_id) or
                url != f"https://www.taptap.cn/moment/{post_id}" or not date or
                not isinstance(title, str) or not title.strip() or url in items):
            continue
        labels = field(post, "labels")
        names = [field(dereference(i), "name") for i in labels] if isinstance(labels, list) else []
        category = next((name for name in names if isinstance(name, str) and name), "动态")
        if field(post, "activity_info") or title.startswith(("【有奖活动】", "【有奖互动】")):
            category = "活动"
        item = {"title": title.strip(), "url": url, "date": date, "category": category}
        images = field(topic, "images")
        if isinstance(images, list) and images:
            image = _image(field(dereference(images[0]), "medium_url"), "tapimg.com")
            if image:
                item["image"] = image
        items[url] = item
    if not items:
        raise ValueError("未找到游戏官方团队发布的动态")
    return sorted(items.values(), key=lambda item: item["date"], reverse=True)


def _fetch_news():
    try:
        items = _official_items(_fetch_text(_LIST_API))
    except _SOURCE_ERRORS:
        # The site can serve only its interactive client. The same publisher posts
        # directly to this public game page, whose HTML includes its source metadata.
        items = _publisher_items(_fetch_text(_PUBLISHER_URL))
        return {"items": items, "sourceUrl": _PUBLISHER_URL,
                "message": "官网列表暂时无法直接读取，当前显示《蓝色星原：旅谣》官方团队在 TapTap 发布的动态。"}
    return {"items": items, "sourceUrl": OFFICIAL_URL}


def _read_cache(path):
    try:
        if not path.is_file():
            return None
        with closing(sqlite3.connect(path, timeout=1)) as db:
            row = db.execute("SELECT completed, body FROM news_cache WHERE id=1").fetchone()
        if not row or type(row[0]) is not int:
            return None
        data = json.loads(row[1])
        if not isinstance(data, dict) or data.get("sourceUrl") not in (OFFICIAL_URL, _PUBLISHER_URL):
            return None
        items = data.get("items")
        if not isinstance(data.get("updatedAt"), str) or not isinstance(items, list) or not items:
            return None
        fields = ("title", "url", "date", "category")
        if all(isinstance(item, dict) and all(isinstance(item.get(key), str) for key in fields)
               for item in items):
            return row[0], data
    except (OSError, sqlite3.Error, TypeError, ValueError, RecursionError):
        pass
    return None


def _write_cache(path, started, completed, news):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=2)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS news_cache
                      (id INTEGER PRIMARY KEY, started INTEGER, completed INTEGER, body TEXT)""")
        # A slow response from another process cannot replace a later refresh.
        db.execute("""INSERT INTO news_cache VALUES (1, ?, ?, ?)
                      ON CONFLICT(id) DO UPDATE SET started=excluded.started,
                          completed=excluded.completed, body=excluded.body
                      WHERE excluded.started >= news_cache.started""",
                   (started, completed, json.dumps(news, ensure_ascii=False)))
        return json.loads(db.execute("SELECT body FROM news_cache WHERE id=1").fetchone()[0])


def get_news(data_dir: Path, refresh: bool = False) -> dict:
    """Get published articles. Concurrent requests share a 15-minute local cache."""
    path = data_dir / "news-cache.sqlite3"
    requested = time.time_ns()
    with _REFRESH_LOCK:
        cached = _read_cache(path)
        if cached:
            completed, snapshot = cached
            age = time.time_ns() - completed
            if 0 <= age < _CACHE_TTL_NS and (not refresh or completed > requested):
                return snapshot
        try:
            data = _fetch_news()
        except _SOURCE_ERRORS:
            # Another instance may have completed a refresh while this one was offline.
            cached = _read_cache(path) or cached
            if cached:
                source = "TapTap 官方动态" if cached[1]["sourceUrl"] == _PUBLISHER_URL else "官网新闻"
                return {**cached[1], "stale": True,
                        "message": f"{source}暂时无法更新，正在显示上次成功获取的缓存。"}
            return {"items": [], "sourceUrl": OFFICIAL_URL, "updatedAt": None, "stale": True,
                    "message": "官方新闻源暂时无法读取，本机尚无可用缓存。可打开官方来源浏览。"}
        completed = time.time_ns()
        updated = datetime.fromtimestamp(completed / 1_000_000_000, timezone.utc)
        data["updatedAt"] = updated.isoformat(timespec="seconds")
        data["stale"] = False
        try:
            return _write_cache(path, requested, completed, data)
        except (OSError, sqlite3.Error):
            data["message"] = (data.get("message", "") + "本次新闻已获取，但无法写入本机缓存。")
            return data
