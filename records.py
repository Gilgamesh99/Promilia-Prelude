"""Account-scoped local records. Times without an offset use UTC+08:00."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import uuid
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path


KINDS = ("observations", "events", "dust")
ACCOUNT_FORMAT = "promilia-prelude/accounts"
RECORD_FORMAT = "promilia-prelude/records"
ACCOUNT_FIELDS = ("name", "region", "uid", "note")
FIELDS = {
    "observations": ("pool", "time", "item", "rarity", "count", "note", "source"),
    "events": ("title", "start", "end", "status", "note"),
    "dust": ("period", "stage", "date", "stars", "score", "result", "note", "source",
             "total_stars", "observed_stars", "observed_at", "rotation_end_time"),
}
SEARCH_FIELDS = {
    "observations": ("pool", "item", "note"),
    "events": ("title", "status", "note"),
    "dust": ("period", "stage", "result", "note"),
}
SORT = {"observations": "time", "events": "start", "dust": "date"}
BEIJING = timezone(timedelta(hours=8))
MAX_SAFE = 2**53 - 1
IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,80}\Z")
UID = re.compile(r"[0-9]{1,24}\Z")
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
CLOCK = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?(?:Z|[+-][0-9]{2}:[0-9]{2})?\Z")


def initialize(db: sqlite3.Connection) -> None:
    """Create record tables without changing the caller's transaction boundaries."""
    statements = (
        """CREATE TABLE IF NOT EXISTS accounts (
            id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL, region TEXT NOT NULL,
            uid TEXT NOT NULL, note TEXT NOT NULL)""",
        "CREATE UNIQUE INDEX IF NOT EXISTS accounts_identity ON accounts(region, uid) WHERE uid <> ''",
        """CREATE TABLE IF NOT EXISTS records_selection (
            slot INTEGER PRIMARY KEY CHECK (slot = 1),
            account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE)""",
        """CREATE TABLE IF NOT EXISTS observations (
            account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            id TEXT NOT NULL, pool TEXT NOT NULL, time TEXT NOT NULL, item TEXT NOT NULL,
            rarity INTEGER, count INTEGER, note TEXT NOT NULL, source TEXT,
            PRIMARY KEY (account_id, id))""",
        """CREATE TABLE IF NOT EXISTS events (
            account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            id TEXT NOT NULL, title TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL,
            status TEXT NOT NULL, note TEXT NOT NULL, PRIMARY KEY (account_id, id))""",
        """CREATE TABLE IF NOT EXISTS dust (
            account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            id TEXT NOT NULL, period TEXT NOT NULL, stage TEXT NOT NULL, date TEXT NOT NULL,
            stars INTEGER, score INTEGER, result TEXT NOT NULL, note TEXT NOT NULL,
            source TEXT, total_stars INTEGER, observed_stars INTEGER, observed_at REAL, rotation_end_time INTEGER,
            PRIMARY KEY (account_id, id))""",
    )
    for statement in statements:
        db.execute(statement)
    columns = {row[1] for row in db.execute("PRAGMA table_info(dust)")}
    snapshot_columns = (("source", "TEXT"), ("total_stars", "INTEGER"), ("observed_stars", "INTEGER"),
                        ("observed_at", "REAL"), ("rotation_end_time", "INTEGER"))
    for name, storage in snapshot_columns:
        if name not in columns:
            try:
                db.execute(f"ALTER TABLE dust ADD COLUMN {name} {storage}")
            except sqlite3.OperationalError:
                # Another connection can finish the same upgrade first.
                if name not in {row[1] for row in db.execute("PRAGMA table_info(dust)")}:
                    raise
    for kind in KINDS:
        db.execute(f"CREATE INDEX IF NOT EXISTS {kind}_history ON {kind}(account_id, {SORT[kind]} DESC)")


def _mapping(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label}须为 JSON 对象。")
    return value


def _array(value, label):
    if not isinstance(value, list):
        raise ValueError(f"{label}须为数组。")
    return value


def _text(value, label, *, required=False, limit=120):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ValueError(f"{label}须为文本。")
    value = value.strip()
    if required and not value:
        raise ValueError(f"请填写{label}。")
    if len(value) > limit or any(ord(c) < 32 and c not in "\n\r\t" for c in value):
        raise ValueError(f"{label}最长 {limit} 字，请检查输入。")
    return value


def _integer(value, label, minimum=0, maximum=MAX_SAFE, *, optional=False):
    if optional and (value is None or value == ""):
        return None
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,16}", value):
        value = int(value)
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{label}须为 {minimum} 至 {maximum} 的整数。")
    return value


def _uid(value, *, required=False):
    if type(value) is int:
        value = str(_integer(value, "UID", 1))
    value = _text(value, "UID", required=required, limit=24)
    if value and (not UID.fullmatch(value) or not value.strip("0")):
        raise ValueError("UID 须为 1 至 24 位数字，且不能全为零。")
    return value


def _id(value):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise ValueError("档案或记录标识无效。")
    return value


def _stable_id(*parts):
    # An explicit new ID allows two genuine, otherwise identical observations.
    return uuid.uuid5(uuid.NAMESPACE_URL, json.dumps(parts, ensure_ascii=True, sort_keys=True)).hex


def _day(value, label, *, required=False):
    value = _text(value, label, required=required, limit=10)
    if value:
        try:
            if not DATE.fullmatch(value):
                raise ValueError
            date.fromisoformat(value)
        except ValueError:
            raise ValueError(f"{label}须为有效日期，格式为 YYYY-MM-DD。") from None
    return value


def _time(value, *, required):
    value = _text(value, "观测时间", required=required, limit=40)
    if not value:
        return ""
    try:
        if not CLOCK.fullmatch(value):
            raise ValueError
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.tzinfo is not None:
            stamp = stamp.astimezone(BEIJING).replace(tzinfo=None)
        return stamp.isoformat(timespec="seconds")
    except (ValueError, OverflowError):
        raise ValueError("观测时间无效，可使用带时区的 ISO 时间或北京时间。") from None


def _account(raw):
    row = _mapping(raw, "账号档案")
    return {
        "name": _text(row.get("name"), "档案名称", required=True, limit=64),
        "region": _text(row.get("region"), "区服", limit=48), "uid": _uid(row.get("uid")),
        "note": _text(row.get("note"), "备注", limit=2000),
    }


def _public_count(value, label):
    if type(value) is not int or not 0 <= value <= MAX_SAFE:
        raise ValueError(f"{label} 须为非负安全整数。")
    return value


def _raw_id(value, label):
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value):
        return value
    return str(_public_count(value, label))


def _public_source(raw):
    # https://promilia.wiki/help/data-import.schema.json, definitions.gachaRow.
    row = _mapping(raw, "观测来源")
    out = {"pool_id": _public_count(row.get("pool_id"), "pool_id"),
           "record_id": _raw_id(row.get("record_id"), "record_id"),
           "reward_index": _public_count(row.get("reward_index"), "reward_index")}
    for field in ("item_type", "item_id"):
        if field in row:
            out[field] = _raw_id(row[field], field)
    if "gacha_time_raw" in row:
        out["gacha_time_raw"] = _public_count(row["gacha_time_raw"], "gacha_time_raw")
    return out


def _source_id(source):
    # Preserve the exact batch identifier, even when its decimal spelling has leading zeros.
    return _stable_id("yoyo-data/1", source["pool_id"], source["record_id"], source["reward_index"])


def _from_public(source):
    stamp = source.get("gacha_time_raw", 0)
    moment = ""
    if stamp:
        try:
            moment = (datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=stamp)).astimezone(BEIJING).replace(tzinfo=None).isoformat()
        except (ValueError, OverflowError):
            pass  # Preserve the original even when it cannot be placed on the calendar.
    return {"pool": f"观测池 #{source['pool_id']}", "time": moment,
            "item": f"物品 #{source['item_id']}" if "item_id" in source else "物品待核",
            "rarity": None, "count": None, "note": "", "source": source}


def _record(kind, raw):
    row = _mapping(raw, "记录")
    note = _text(row.get("note"), "备注", limit=2000)
    if kind == "observations":
        source = _public_source(row["source"]) if row.get("source") is not None else None
        return {"pool": _text(row.get("pool"), "观测池", required=True),
                "time": _time(row.get("time"), required=source is None),
                "item": _text(row.get("item"), "观测物品", required=True),
                "rarity": _integer(row.get("rarity"), "星级", 1, 5, optional=True),
                "count": _integer(row.get("count", 1), "观测次数", 1, 1000000, optional=True),
                "note": note, "source": source}
    if kind == "events":
        start = _day(row.get("start"), "开始日期")
        end = _day(row.get("end"), "结束日期")
        if start and end and start > end:
            raise ValueError("结束日期须晚于或等于开始日期。")
        status = row.get("status", "待参与")
        if status not in ("待参与", "进行中", "已完成"):
            raise ValueError("活动进度须为待参与、进行中或已完成。")
        return {"title": _text(row.get("title"), "活动名称", required=True),
                "start": start, "end": end, "status": status, "note": note}
    source = row.get("source")
    stars = _integer(row.get("stars"), "星数", 0, MAX_SAFE if source == "yoyo-data" else 999, optional=True)
    score = _integer(row.get("score"), "成绩", optional=True)
    result = _text(row.get("result"), "战果", limit=240)
    if source not in (None, "yoyo-data"):
        raise ValueError("日渡尘影记录来源无效。")
    total_stars = _integer(row.get("total_stars"), "轮换总星数", optional=True)
    observed_stars = _integer(row.get("observed_stars"), "已观测星数", optional=True)
    observed_at = row.get("observed_at")
    if observed_at is not None and (type(observed_at) not in (int, float) or not 0 <= observed_at <= 8_640_000_000_000):
        raise ValueError("观测时间须为有效的 Unix 秒数。")
    ends = _integer(row.get("rotation_end_time"), "轮换截止时间", 0, 8_640_000_000_000, optional=True)
    if stars is None and score is None and not result and total_stars is None and observed_stars is None:
        raise ValueError("请至少记录星数、成绩或战果中的一项。")
    return {"period": _text(row.get("period"), "期数", required=True),
            "stage": _text(row.get("stage"), "关卡", required=True),
            "date": _day(row.get("date"), "挑战日期", required=source is None),
            "stars": stars, "score": score, "result": result, "note": note, "source": source,
            "total_stars": total_stars, "observed_stars": observed_stars,
            "observed_at": observed_at, "rotation_end_time": ends}


def _read_account(db, account_id):
    row = db.execute("SELECT id, name, region, uid, note FROM accounts WHERE id = ?", (_id(account_id),)).fetchone()
    if row is None:
        raise ValueError("找不到该账号档案，请刷新页面。")
    return dict(row)


def _active(db):
    row = db.execute("SELECT account_id FROM records_selection WHERE slot = 1").fetchone()
    return row[0] if row else None


def _select(db, account_id):
    db.execute("INSERT INTO records_selection (slot, account_id) VALUES (1, ?) "
               "ON CONFLICT(slot) DO UPDATE SET account_id = excluded.account_id", (account_id,))


def _ensure_active(db, preferred=None):
    if _active(db) is None:
        row = db.execute("SELECT id FROM accounts ORDER BY rowid LIMIT 1").fetchone()
        if row:
            _select(db, preferred or row[0])


def _account_list(db):
    accounts = [dict(r) for r in db.execute("SELECT id, name, region, uid, note FROM accounts ORDER BY rowid")]
    counts = {a["id"]: dict.fromkeys(KINDS, 0) for a in accounts}
    for kind in KINDS:
        for owner, n in db.execute(f"SELECT account_id, count(*) FROM {kind} GROUP BY account_id"):
            counts[owner][kind] = n
    for account in accounts:
        account["counts"] = counts[account["id"]]
    return {"accounts": accounts, "activeId": _active(db)}


def _delete_preview(db, owner):
    account = _read_account(db, owner)
    digest = hashlib.sha256(json.dumps(account, sort_keys=True).encode("ascii"))
    count = 0
    # Stream the target profile only. Replacing or editing a row can keep its count unchanged.
    for kind in KINDS:
        digest.update(kind.encode("ascii"))
        rows = db.execute(f"SELECT {_columns(kind)} FROM {kind} WHERE account_id = ? ORDER BY id", (owner,))
        for row in rows:
            digest.update(json.dumps(tuple(row), separators=(",", ":")).encode("ascii"))
            count += 1
    return {"name": account["name"], "count": count, "token": digest.hexdigest()}


def _insert_account(db, account_id, fields):
    db.execute("INSERT INTO accounts (id, name, region, uid, note) VALUES (?, ?, ?, ?, ?)",
               (account_id, *(fields[k] for k in ACCOUNT_FIELDS)))


def _same_uid(db, fields):
    if not fields["uid"]:
        return None
    return db.execute("SELECT id FROM accounts WHERE ltrim(uid, '0') = ? AND region = ?",
                      (fields["uid"].lstrip("0"), fields["region"])).fetchone()


def _public_row(row):
    values = dict(row)
    if values.get("source") is not None:
        values["source"] = json.loads(values["source"])
    return values


def _record_values(kind, fields):
    values = dict(fields)
    if values.get("source") is not None:
        values["source"] = json.dumps(values["source"], separators=(",", ":"))
    return tuple(values[k] for k in FIELDS[kind])


def _columns(kind):
    return ", ".join(("id", *FIELDS[kind]))


def _get_record(db, kind, owner, record_id):
    row = db.execute(f"SELECT {_columns(kind)} FROM {kind} WHERE account_id = ? AND id = ?",
                     (owner, _id(record_id))).fetchone()
    return _public_row(row) if row else None


def _write_record(db, kind, owner, record_id, fields, *, update=False):
    values = _record_values(kind, fields)
    if update:
        assignments = ", ".join(f"{k} = ?" for k in FIELDS[kind])
        db.execute(f"UPDATE {kind} SET {assignments} WHERE account_id = ? AND id = ?", (*values, owner, record_id))
    else:
        marks = ", ".join("?" for _ in range(len(values) + 2))
        db.execute(f"INSERT INTO {kind} (account_id, {_columns(kind)}) VALUES ({marks})", (owner, record_id, *values))


def _record_id(kind, raw, fields):
    source = fields.get("source")
    if kind == "observations" and source:
        record_id = _source_id(source)
        if "id" in raw and _id(raw["id"]) != record_id:
            raise ValueError("观测标识与来源不一致。")
        return record_id
    return _id(raw["id"]) if "id" in raw else _stable_id(kind, fields)


def _insert_record(db, kind, owner, raw, *, strict=False, duplicate_ok=True):
    fields = _record(kind, raw)
    record_id = _record_id(kind, raw, fields)
    source = fields.get("source") if kind == "observations" else None
    existing = _get_record(db, kind, owner, record_id)
    if existing:
        if strict or (not duplicate_ok and any(existing[k] != v for k, v in fields.items())):
            raise ValueError("同一标识对应多条记录，请检查文件或刷新页面。")
        if kind == "observations" and bool(source) != bool(existing.get("source")):
            raise ValueError("观测标识与本机记录来源冲突。")
        if source:
            previous = existing["source"]
            for key in previous.keys() & source.keys():
                left, right = previous[key], source[key]
                if key in ("item_type", "item_id"):
                    left, right = left.lstrip("0") or "0", right.lstrip("0") or "0"
                if left != right:
                    raise ValueError("同一条观测来源含有矛盾字段，请核对文件。")
            merged = source | previous
            if merged != previous:
                before, after = _from_public(previous), _from_public(merged)
                for key in ("time", "item"):
                    if existing[key] == before[key]:
                        existing[key] = after[key]
                existing["source"] = merged
                _write_record(db, kind, owner, record_id, existing, update=True)
        elif kind == "dust" and existing["source"] == fields["source"] == "yoyo-data":
            from abyss_import import snapshot_time_fields

            identity = ("period", "stage", "stars", "total_stars", "observed_stars")
            if any(existing[k] != fields[k] for k in identity):
                raise ValueError("同一日渡快照标识对应不同的期次或战果，请核对文件。")
            observed = existing["observed_at"] if existing["observed_at"] is not None else fields["observed_at"]
            ends = existing["rotation_end_time"] if existing["rotation_end_time"] is not None else fields["rotation_end_time"]
            if (observed, ends) != (existing["observed_at"], existing["rotation_end_time"]):
                previous = snapshot_time_fields(existing["observed_at"], existing["rotation_end_time"])
                updated = snapshot_time_fields(observed, ends)
                updated["date"] = existing["date"] or updated["date"]
                if existing["note"] != previous["note"]:
                    updated["note"] = existing["note"]
                existing.update(updated)
                _write_record(db, kind, owner, record_id, existing, update=True)
        return existing, False
    _write_record(db, kind, owner, record_id, fields)
    return {"id": record_id, **fields}, True


def _draw_totals(pools):
    totals = {}
    for key in ("drawsMin", "drawsMax"):
        values = [pool[key] for pool in pools]
        totals[key] = None if None in values else sum(values)
    return totals


def _observation_stats(rows):
    from observation_analysis import analyze_observations

    analysis = analyze_observations(rows)
    latest = max((row["time"][:10] for row in rows if row["time"]), default=None)
    anchor = date.fromisoformat(latest) if latest else datetime.now(BEIJING).date()
    start = date.fromordinal(max(1, anchor.toordinal() - 6))
    dates = [(start + timedelta(days=i)).isoformat() for i in range((anchor - start).days + 1)]
    daily = {day: [] for day in dates}
    explicit = dict.fromkeys(dates, 0)
    batches = defaultdict(list)
    rarities = Counter()
    for row in rows:
        source = row["source"]
        # One reward file batch can contain both dated and undated reward rows.
        key = (source["pool_id"], source["record_id"]) if source else row["id"]
        batches[key].append(row)
        rarities[str(row["rarity"]) if row["rarity"] is not None else "unknown"] += 1
    confirmed = undated = 0
    for batch in batches.values():
        annotated = {row["count"] for row in batch if row["count"] is not None}
        explicit_count = annotated.pop() if len(annotated) == 1 else 0
        confirmed += explicit_count
        days = {row["time"][:10] for row in batch if row["time"]}
        if len(days) != 1:
            undated += 1
            continue
        day = days.pop()
        if day in daily:
            daily[day].extend(batch)
            explicit[day] += explicit_count
    trend = []
    for day, entries in daily.items():
        pools = analyze_observations(entries)["pools"] if entries else []
        trend.append({"date": day, "count": explicit[day], "unknown": sum(r["count"] is None for r in entries),
                      **_draw_totals(pools)})
    return {"total": len(rows), "pools": sorted({row["pool"] for row in rows}), "rarities": dict(rarities),
            "latest": latest, "trend": trend, "undatedBatches": undated, "analysis": analysis,
            "confirmed": confirmed, "unknown": sum(r["count"] is None for r in rows), **_draw_totals(analysis["pools"])}


def _page_window(params, total):
    size = _integer(params.get("pageSize", 20), "每页条数", 1, 100)
    pages = max(1, (total + size - 1) // size)
    page = min(pages, _integer(params.get("page", 1), "页码", 1))
    return page, pages, size


def _list_observations(db, owner, params, query):
    from observation_analysis import enrich_observation

    cursor = db.execute(f"SELECT {_columns('observations')} FROM observations WHERE account_id = ? "
                        "ORDER BY time DESC, rowid DESC", (owner,))
    rows = [enrich_observation(_public_row(row)) for row in cursor]
    stats = _observation_stats(rows)
    pool = _text(params.get("pool"), "观测池")
    query = query.casefold()
    if pool:
        rows = [row for row in rows if row["pool"] == pool]
    if query:
        rows = [row for row in rows if any(query in row[k].casefold() for k in SEARCH_FIELDS["observations"])]
    total = len(rows)
    page, pages, size = _page_window(params, total)
    return {"records": rows[(page - 1) * size:page * size], "page": page, "pages": pages, "total": total, "stats": stats}


def _list_records(db, kind, owner, params):
    query = _text(params.get("query"), "搜索词")
    if kind == "observations":
        return _list_observations(db, owner, params, query)
    conditions = ["account_id = ?"]
    values = [owner]
    if query:
        conditions.append("(" + " OR ".join(f"instr(lower({col}), lower(?)) > 0" for col in SEARCH_FIELDS[kind]) + ")")
        values.extend([query] * len(SEARCH_FIELDS[kind]))
    where = " AND ".join(conditions)
    total = db.execute(f"SELECT count(*) FROM {kind} WHERE {where}", values).fetchone()[0]
    page, pages, size = _page_window(params, total)
    rows = db.execute(f"SELECT {_columns(kind)} FROM {kind} WHERE {where} ORDER BY {SORT[kind]} DESC, "
                      "rowid DESC LIMIT ? OFFSET ?", (*values, size, (page - 1) * size))
    if kind == "events":
        counts = dict(db.execute("SELECT status, count(*) FROM events WHERE account_id = ? GROUP BY status", (owner,)))
        stats = {"total": sum(counts.values()), "statuses": counts}
    else:
        stats = dict(db.execute("""SELECT count(*) AS total, count(DISTINCT period) AS periods,
            max(stars) AS bestStars, max(score) AS bestScore FROM dust WHERE account_id = ?""", (owner,)).fetchone())
    return {"records": [_public_row(row) for row in rows], "page": page, "pages": pages, "total": total, "stats": stats}


def _rows(db, kind, owner):
    cursor = db.execute(f"SELECT {_columns(kind)} FROM {kind} WHERE account_id = ? ORDER BY rowid", (owner,))
    return [_public_row(row) for row in cursor]


def export_archive(db: sqlite3.Connection) -> dict:
    """Read all profiles and records in the caller's snapshot."""
    accounts = []
    for row in db.execute("SELECT id, name, region, uid, note FROM accounts ORDER BY rowid"):
        account = dict(row)
        account["records"] = {kind: _rows(db, kind, account["id"]) for kind in KINDS}
        accounts.append(account)
    return {"format": ACCOUNT_FORMAT, "version": 1, "activeId": _active(db), "accounts": accounts}


def _header(doc, format_name):
    if doc.get("format") != format_name or type(doc.get("version")) is not int or doc["version"] != 1:
        raise ValueError("文件格式或版本不受支持，请选择本应用导出的相应 JSON 文件。")


def _public_header(doc):
    if type(doc.get("schema_version")) is not int or doc["schema_version"] != 1:
        raise ValueError("星原档案室文件须使用 yoyo-data 版本 1。")
    for field in ("characters", "items", "gacha"):
        _array(doc.get(field), field)
    uid = _mapping(doc.get("account"), "来源账号").get("uid")
    if isinstance(uid, str) and not UID.fullmatch(uid):
        raise ValueError("来源文件 UID 的十进制格式无效。")
    return _uid(uid, required=True)


def _verify_owner(db, account, *, uid, region="", identity=None, bind=False):
    different_uid = account["uid"] and uid and account["uid"].lstrip("0") != uid.lstrip("0")
    if different_uid or (region and account["region"] and account["region"] != region):
        raise ValueError("文件的 UID 或区服与此档案不符，请切换到对应账号。")
    if uid and not account["uid"]:
        if not bind:
            raise ValueError("请核对并确认绑定文件中的 UID 后再导入。")
        if _same_uid(db, {"uid": uid, "region": account["region"]}):
            raise ValueError("此区服的 UID 已绑定其他档案，请切换账号。")
        db.execute("UPDATE accounts SET uid = ? WHERE id = ?", (uid, account["id"]))
    elif not uid and identity != account["id"]:
        raise ValueError("文件未提供 UID，档案标识与此账号不符。")


def _batch(db, kind, owner, rows, *, public=False, strict=False):
    inserted = skipped = 0
    for index, raw in enumerate(rows, 1):
        try:
            if public:
                raw = _from_public(_public_source(raw))
            if strict:
                _id(_mapping(raw, "记录").get("id"))
            _, added = _insert_record(db, kind, owner, raw, strict=strict)
        except ValueError as error:
            raise ValueError(f"第 {index} 条记录：{error}") from None
        inserted += int(added)
        skipped += int(not added)
    return {"inserted": inserted, "skipped": skipped}


def _import_accounts(db, archive, *, replace=False):
    doc = _mapping(archive, "账号档案文件")
    _header(doc, ACCOUNT_FORMAT)
    accounts = _array(doc.get("accounts"), "账号档案")
    active = doc.get("activeId")
    if "activeId" not in doc or (accounts and active is None) or (not accounts and active is not None):
        raise ValueError("账号文件中的当前档案标识无效。")
    if active is not None:
        _id(active)
    if replace:
        db.execute("DELETE FROM accounts")
    inserted = skipped = added_records = skipped_records = 0
    resolved = {}
    for index, raw in enumerate(accounts, 1):
        try:
            fields = _account(raw)
            external_id = _id(raw.get("id"))
            uid_match = _same_uid(db, fields)
            found_id = db.execute("SELECT id FROM accounts WHERE id = ?", (external_id,)).fetchone()
            if found_id and uid_match and found_id[0] != uid_match[0]:
                raise ValueError("账号标识与 UID 指向不同档案。")
            match = found_id or uid_match
            if match:
                owner = match[0]
                if replace:
                    raise ValueError("档案标识或 UID 重复。")
                _verify_owner(db, _read_account(db, owner), uid=fields["uid"], region=fields["region"], identity=external_id, bind=True)
                skipped += 1
            else:
                owner = external_id
                _insert_account(db, owner, fields)
                inserted += 1
            resolved[external_id] = owner
            sections = _mapping(raw.get("records"), "档案记录")
            for kind in KINDS:
                rows = _array(sections.get(kind), kind)
                result = _batch(db, kind, owner, rows, strict=replace)
                added_records += result["inserted"]
                skipped_records += result["skipped"]
        except ValueError as error:
            raise ValueError(f"第 {index} 个档案：{error}") from None
    if active is not None and active not in resolved:
        raise ValueError("文件中找不到指定的当前档案。")
    _ensure_active(db, resolved.get(active))
    return {"inserted": inserted, "skipped": skipped, "recordsInserted": added_records, "recordsSkipped": skipped_records}


def restore_archive(db: sqlite3.Connection, archive: dict) -> None:
    """Replace all record data in the caller's transaction; any error must roll it back."""
    _import_accounts(db, archive, replace=True)


def _import_records(db, kind, account, payload):
    doc = _mapping(payload.get("document"), "导入文件")
    bind = payload.get("bindUid") is True
    if doc.get("format") == "yoyo-data":
        uid = _public_header(doc)
        _verify_owner(db, account, uid=uid, bind=bind)
        if kind == "observations":
            return _batch(db, kind, account["id"], doc["gacha"], public=True)
        if kind == "dust":
            from abyss_import import parse_abyss
            return _batch(db, kind, account["id"], parse_abyss(doc))
        raise ValueError("星原档案室文件可在观测或日渡尘影页面导入。")
    _header(doc, RECORD_FORMAT)
    if doc.get("kind") != kind:
        raise ValueError("文件中的记录类型与当前页面不符。")
    identity = _mapping(doc.get("account"), "来源账号")
    _verify_owner(db, account, uid=_uid(identity.get("uid")), region=_text(identity.get("region"), "来源区服", limit=48),
                  identity=_id(identity.get("id")), bind=bind)
    return _batch(db, kind, account["id"], _array(doc.get("records"), "记录"))


def _accounts_action(db, action, payload):
    if action == "list":
        return _account_list(db)
    if action == "export":
        return export_archive(db)
    if action == "import":
        return _import_accounts(db, payload.get("document"))
    if action == "create":
        fields = _account(payload)
        owner = _id(payload["id"]) if "id" in payload else _stable_id("account", fields)
        existing = db.execute("SELECT id FROM accounts WHERE id = ?", (owner,)).fetchone()
        if existing:
            account = _read_account(db, owner)
            if any(account[key] != value for key, value in fields.items()):
                raise ValueError("档案标识已被使用，请刷新页面。")
        elif _same_uid(db, fields):
            raise ValueError("此区服的 UID 已建档，请切换到已有档案。")
        else:
            _insert_account(db, owner, fields)
        _ensure_active(db, owner)
        return {"id": owner, "activeId": _active(db)}
    owner = _id(payload.get("id"))
    if action == "deletePreview":
        return _delete_preview(db, owner)
    if action == "delete":
        if "confirmation" in payload and payload["confirmation"] != _delete_preview(db, owner)["token"]:
            raise ValueError("档案或关联记录已更新，请重新确认删除。")
        count = db.execute("DELETE FROM accounts WHERE id = ?", (owner,)).rowcount
        _ensure_active(db)
        return {"deleted": count, "activeId": _active(db)}
    account = _read_account(db, owner)
    if action == "switch":
        _select(db, owner)
        return {"activeId": owner}
    if action == "update":
        fields = _account(account | payload)
        match = _same_uid(db, fields)
        if match and match[0] != owner:
            raise ValueError("此区服的 UID 已建档，请切换到已有档案。")
        db.execute("UPDATE accounts SET name = ?, region = ?, uid = ?, note = ? WHERE id = ?",
                   (*(fields[k] for k in ACCOUNT_FIELDS), owner))
        return {"id": owner, "activeId": _active(db)}
    raise ValueError("未知的账号操作。")


def _records_action(db, action, payload):
    kind = payload.get("kind")
    if kind not in KINDS:
        raise ValueError("请选择观测、活动或日渡尘影记录。")
    owner = payload.get("accountId", _active(db))
    if owner is None:
        raise ValueError("请先创建账号档案。")
    account = _read_account(db, owner)
    if action == "list":
        return _list_records(db, kind, owner, payload)
    if action == "export":
        identity = {key: account[key] for key in ("id", "name", "region", "uid")}
        return {"format": RECORD_FORMAT, "version": 1, "kind": kind, "account": identity, "records": _rows(db, kind, owner)}
    if action == "import":
        return _import_records(db, kind, account, payload)
    if action == "delete":
        count = db.execute(f"DELETE FROM {kind} WHERE account_id = ? AND id = ?", (owner, _id(payload.get("id")))).rowcount
        return {"deleted": count}
    row = _mapping(payload.get("record"), "记录")
    if action == "create":
        record, _ = _insert_record(db, kind, owner, row, duplicate_ok=False)
        return record
    if action == "update":
        record_id = _id(payload.get("id"))
        old = _get_record(db, kind, owner, record_id)
        if not old:
            raise ValueError("记录已删除或属于其他档案，请刷新页面。")
        fields = _record(kind, old | row)
        if fields.get("source") != old.get("source"):
            raise ValueError("原始记录来源无法更改。")
        if kind == "dust" and old["source"] == "yoyo-data":
            evidence = ("period", "stage", "date", "stars", "total_stars", "observed_stars", "observed_at", "rotation_end_time")
            if any(fields[key] != old[key] for key in evidence):
                raise ValueError("轮换快照的原始期次、星数和观测时间无法更改。")
        _write_record(db, kind, owner, record_id, fields, update=True)
        return {"id": record_id, **fields}
    raise ValueError("未知的记录操作。")


def handle(data_dir: Path, action: str, payload: dict):
    """Dispatch accounts.* and records.* actions against the shared local SQLite file."""
    _mapping(payload, "请求内容")
    if not isinstance(action, str) or action.count(".") != 1:
        raise ValueError("未知的操作。")
    namespace, operation = action.split(".")
    supported = ("list", "export", "import", "create", "update", "delete", "switch")
    if namespace not in ("accounts", "records") or (operation not in supported and action != "accounts.deletePreview"):
        raise ValueError("未知的操作。")
    directory = Path(data_dir)
    directory.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(directory / "prelude.sqlite3", timeout=12)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            initialize(db)
            with db:
                db.execute("BEGIN" if operation in ("list", "export", "deletePreview") else "BEGIN IMMEDIATE")
                dispatch = _accounts_action if namespace == "accounts" else _records_action
                return dispatch(db, operation, payload)
        except sqlite3.IntegrityError:
            raise ValueError("档案 UID 或记录标识重复，请检查输入。") from None
        except sqlite3.OperationalError as error:
            if "locked" in str(error).lower() or "busy" in str(error).lower():
                raise ValueError("本地数据库正忙，请稍后重试。") from None
            raise
