"""Offline directory of game tools and guides, with local bookmarks."""

import json
import re
import uuid
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import native


CATALOG = json.loads(Path(__file__).with_name("tool_catalog.json").read_text(encoding="utf-8"))
BY_ID = {entry["id"]: entry for entry in CATALOG}
CUSTOM_LIMIT = 200
KINDS = ("tool", "guide")


def _text(value, maximum, label):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= maximum:
        raise ValueError(f"{label}应为 1 至 {maximum} 个字符。")
    if re.search(r"[\x00-\x1f\x7f\ud800-\udfff\u202a-\u202e\u2066-\u2069]", value):
        raise ValueError(f"{label}含有无效字符。")
    return value.strip()


def website_url(value):
    text = _text(value, 2048, "网址")
    try:
        parts = urlsplit(text)
        host = (parts.hostname or "").encode("idna").decode("ascii").lower()
    except (ValueError, UnicodeError) as exc:
        raise ValueError("请输入有效的网址。") from exc
    if (parts.scheme != "https" or parts.netloc.lower() != (parts.hostname or "").lower()
            or len(host) > 253 or re.search(r"[\s\\]", text)
            or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}", host)):
        raise ValueError("请填写以 https:// 开头的完整网站地址，不要包含账号、密码或端口。")
    return urlunsplit(("https", host, parts.path or "/", parts.query, parts.fragment))


def _entry(fields):
    if not isinstance(fields, dict) or set(fields) != {"id", "title", "url", "description", "kind"}:
        raise ValueError("网站信息不完整。")
    key = fields["id"]
    if not isinstance(key, str) or not re.fullmatch(r"local-[a-f0-9]{32}", key) or fields["kind"] not in KINDS:
        raise ValueError("网站编号或分类无效。")
    return {"id": key, "title": _text(fields["title"], 40, "网站名称"),
            "kind": fields["kind"], "description": _text(fields["description"], 100, "功能说明"),
            "url": website_url(fields["url"])}


def saved(db):
    row = db.execute("SELECT value FROM desktop_settings WHERE name = 'toolbox'").fetchone()
    return json.loads(row[0]) if row else {"custom": [], "favorites": []}


def restore(db, data):
    if (not isinstance(data, dict) or set(data) != {"custom", "favorites"}
            or not isinstance(data["custom"], list) or not isinstance(data["favorites"], list)
            or len(data["custom"]) > CUSTOM_LIMIT or len(data["favorites"]) > CUSTOM_LIMIT + len(BY_ID)):
        raise ValueError("工具网站或收藏数据有误。")
    custom = [_entry(entry) for entry in data["custom"]]
    ids = set(BY_ID)
    urls = {website_url(entry["url"]) for entry in CATALOG}
    for entry in custom:
        if entry["id"] in ids or entry["url"] in urls:
            raise ValueError("已经收录了这个网址。")
        ids.add(entry["id"])
        urls.add(entry["url"])
    favorites = data["favorites"]
    if any(not isinstance(key, str) or key not in ids for key in favorites) or len(set(favorites)) != len(favorites):
        raise ValueError("收藏的网站编号无效。")
    encoded = json.dumps({"custom": custom, "favorites": favorites}, ensure_ascii=False)
    db.execute("INSERT OR REPLACE INTO desktop_settings(name, value) VALUES ('toolbox', ?)", (encoded,))


def _listing(data):
    favorites = set(data["favorites"])
    personal = [item | {"source": urlsplit(item["url"]).hostname, "topic": "自定义", "custom": True}
                for item in data["custom"]]
    return {"items": [item | {"favorite": item["id"] in favorites} for item in personal + CATALOG]}


def handle(store, action, payload):
    if not isinstance(payload, dict):
        raise ValueError("操作参数无效。")
    with store.transaction(write=action not in ("tools.list", "tools.open", "tools.alternate")) as db:
        data = saved(db)
        if action == "tools.list":
            return _listing(data)
        key = payload.get("id")
        rows = data["custom"]
        if action == "tools.save" and "id" not in payload:
            if len(rows) >= CUSTOM_LIMIT:
                raise ValueError(f"最多收录 {CUSTOM_LIMIT} 个自定义网站。")
            rows.insert(0, _entry(payload | {"id": "local-" + uuid.uuid4().hex}))
        else:
            if not isinstance(key, str):
                raise ValueError("请先选择网站。")
            item = BY_ID.get(key) or next((row for row in rows if row["id"] == key), None)
            if item is None:
                raise ValueError("网站已移除，请重新打开工具页。")
            if action == "tools.open" and set(payload) == {"id"}:
                url = website_url(item["url"])
            elif action == "tools.alternate" and set(payload) == {"id"} and item.get("alternate"):
                url = website_url(item["alternate"])
            elif action == "tools.favorite" and type(payload.get("favorite")) is bool:
                favorites = [entry for entry in data["favorites"] if entry != key]
                data["favorites"] = favorites + ([key] if payload["favorite"] else [])
            elif action == "tools.save" and key not in BY_ID:
                rows[rows.index(item)] = _entry(payload)
            elif action == "tools.delete" and key not in BY_ID:
                rows.remove(item)
                data["favorites"] = [entry for entry in data["favorites"] if entry != key]
            else:
                raise ValueError("无效的网站操作。")
        if action not in ("tools.open", "tools.alternate"):
            restore(db, data)
            return _listing(data)
    native.open_external(url)
    return {}
