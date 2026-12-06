"""Read the abyss summary from an existing yoyo-data v1 export.

Public references for the envelope, validator and star display
https://promilia.wiki/help/data-import.md
https://promilia.wiki/help/data-import.schema.json
https://promilia.wiki/_next/static/chunks/8593-d2db0570fa9afbbe.js
https://promilia.wiki/_next/static/chunks/6170-c983819a0d9e7496.js
"""

import json
import re
from datetime import datetime, timedelta
from hashlib import sha256


_MAX_SAFE = 2**53 - 1
_MAX_UNIX_SECONDS = 8_640_000_000_000  # Upper bound in the published JSON Schema.
_BEIJING_EPOCH = datetime(1970, 1, 1, 8)


def _object(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label}须为 JSON 对象。")
    return value


def _require_arrays(section, names):
    for name in names:
        if not isinstance(section.get(name), list):
            raise ValueError(f"导出文件缺少 {name} 数组，或该字段格式有误。")


def _identifier(value, label, max_digits):
    if type(value) is int and 0 < value <= _MAX_SAFE:
        return str(value)
    if isinstance(value, str) and len(value) <= max_digits and re.fullmatch(r"[0-9]+", value):
        digits = value.lstrip("0")
        if digits:
            return digits
    raise ValueError(f"{label}须为正整数或最多 {max_digits} 位的十进制数字串，超出安全整数范围时请使用字符串。")


def _stars(value, label):
    if type(value) is not int or not 0 <= value <= _MAX_SAFE:
        raise ValueError(f"{label}须为非负安全整数。")
    return value


def _star_counts(abyss):
    overview = abyss.get("overview")
    total = None
    if overview is not None and "total_star" in _object(overview, "轮换概览 overview"):
        total = _stars(overview["total_star"], "总星数 total_star")

    rows = abyss.get("rotation_mode_info", [])
    if not isinstance(rows, list):
        raise ValueError("轮换明细 rotation_mode_info 须为数组。")
    observed = None
    for index, row in enumerate(rows, 1):
        _object(row, f"轮换明细第 {index} 项")
        if "star_num" in row:
            stars = _stars(row["star_num"], f"轮换明细第 {index} 项的星数 star_num")
            observed = stars if observed is None else observed + stars
    if observed is not None and observed > _MAX_SAFE:
        raise ValueError("轮换明细的已观测星数合计超出安全整数范围。")
    return total, observed


def _timestamp(value, *, deadline=False):
    if deadline and value is None:
        return None
    types = (int,) if deadline else (int, float)
    if type(value) not in types or not 0 <= value <= _MAX_UNIX_SECONDS:
        label = "截止时间 rotation_mode_end_time" if deadline else "观测时间 observedAt"
        raise ValueError(f"{label}须为有效的 Unix 秒数。")
    return value or None


def _beijing_time(seconds):
    if seconds is None:
        return ""
    try:
        return (_BEIJING_EPOCH + timedelta(seconds=int(seconds))).isoformat(sep=" ", timespec="seconds")
    except OverflowError:
        # The export allows dates beyond Python's four-digit calendar years.
        return ""


def snapshot_time_fields(observed_at, end_time):
    """Format source timestamps identically for an import and a later enrichment."""
    notes = []
    observed_time = _beijing_time(observed_at)
    for label, seconds, clock in (("观测时间", observed_at, observed_time),
                                  ("期次截止", end_time, _beijing_time(end_time))):
        if seconds is not None:
            notes.append(f"{label}（北京时间）{clock}" if clock else f"{label}（Unix 秒）{seconds}")
    return {"observed_at": observed_at, "rotation_end_time": end_time,
            "date": observed_time[:10], "note": "。".join(notes)}


def parse_abyss(document: dict) -> list[dict]:
    """Return a period summary, or [] if the file supplies no observed period.

    Only the envelope and fields used by this importer are read. Each summary is
    identified by its account, rotation and two independently evidenced counts.
    Observation and expiry times are metadata and do not create new scores.
    """
    _object(document, "导出文件")
    version = document.get("schema_version")
    if document.get("format") != "yoyo-data" or type(version) is not int or version != 1:
        raise ValueError("请选择格式为 yoyo-data、版本为 1 的导出文件。")
    account = _object(document.get("account"), "来源账号 account")
    uid = _identifier(account.get("uid"), "来源账号 UID", 24)
    _require_arrays(document, ("characters", "items", "gacha"))
    if "promilia" not in document:
        return []
    extension = _object(document["promilia"], "promilia 扩展分区")
    version = extension.get("schema_version")
    revision = extension.get("export_revision", 1)
    if type(version) is not int or version != 1 or type(revision) is not int or revision not in (1, 2, 3):
        raise ValueError("不支持此 promilia 扩展版本或导出修订号。")
    _require_arrays(extension, ("shops", "inventory", "currencies", "handbook"))
    coverage = _object(extension.get("coverage"), "扩展观测范围 coverage")
    observed_at = None
    if "abyss" in coverage:
        entry = _object(coverage["abyss"], "日渡观测范围 coverage.abyss")
        status = entry.get("status")
        if status == "unobserved":
            return []
        if status != "observed":
            raise ValueError("日渡观测状态须为 observed 或 unobserved。")
        if "observedAt" in entry:
            observed_at = _timestamp(entry["observedAt"])
    if "abyss" not in extension:
        return []
    abyss = _object(extension["abyss"], "日渡尘影 abyss 分区")
    total, observed = _star_counts(abyss)
    end_time = _timestamp(abyss.get("rotation_mode_end_time"), deadline=True)
    if "rotation_id" not in abyss:
        if total is None and observed is None and end_time is None:
            return []
        raise ValueError("日渡数据缺少期次标识 rotation_id，无法确定对应的轮换期次。")
    period = _identifier(abyss["rotation_id"], "期次标识 rotation_id", 120)

    identity = ["yoyo-data/1/abyss", uid, period, total, observed]
    digest = sha256(json.dumps(identity, separators=(",", ":")).encode("ascii")).hexdigest()
    results = []
    if total is not None:
        results.append(f"明确总星数 {total} 星")
    if observed is not None:
        results.append(f"已观测星数 {observed} 星")
    return [{
        "id": f"yoyo-abyss-{digest}", "source": "yoyo-data", "period": period, "stage": "轮换概览",
        "stars": total, "score": None,
        "total_stars": total, "observed_stars": observed,
        "result": "，".join(results) or "星数未观测",
        **snapshot_time_fields(observed_at, end_time),
    }]
