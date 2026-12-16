"""Analyze known pools and rewards over the recorded part of each history.

Official limited spirit rules:
https://azurpromilia.manjuu.com/home/news/detail/913161199422672896/.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Iterable


HIGHEST_RARITY = 5
_BEIJING = timezone(timedelta(hours=8))
_SCOPE = "仅统计当前档案已登记的观测。游戏内实时保底请在游戏中核对。"

# Specific release banners. A new numeric ID does not establish a pool's type.
_POOLS = {
    "1001": ("桃笺为契", "弦定观测 · 限定角色"),
    "2001": ("绯影入怀", "羁点观测 · 限定灵子"),
    "8001": ("始源观测", "新手"),
    "9001": ("恒常观测", "常驻角色"),
    "10001": ("恒序观测", "常驻灵子"),
}

# Only catalogued (item_type, item_id) pairs have an interpretation. String IDs
# preserve precision. Heroes and spirits occupy separate numeric namespaces.
_HEROES = {
    "16001": (None, 5), "17001": (None, 5), "18001": (None, 5),
    "19001": (None, 5), "199999": (None, 5),
    "101003": ("寒悠悠", 4), "101007": ("芃芃", 4), "101008": ("佩佩", 5),
    "101010": ("涂山小玉", 5), "101014": ("兰香子", 5), "102001": ("莉莉", 4),
    "103002": ("红宝石", 5), "107001": ("西芙莉雅", 4), "107002": ("米砂", 5),
    "107003": ("阿比", 5), "108001": ("忒拉拉", 4), "108002": ("璐璐卡", 5),
    "108003": ("米蒂", 4), "108005": ("卡塔露", 4), "109001": ("末音", 5),
    "109002": ("夏儿", 5), "111001": ("法兰塔", 5), "112001": ("姬瑟贝露", 5),
    "112002": ("艾妮丝", 4), "199001": ("星临者（女）", 4),
    "199002": ("星临者（男）", 4), "199003": ("诺诺", 4), "199008": ("枫糖", 4),
}
_SPIRITS = {
    "10001": ("汁石就是力量", 4), "10008": ("可以吃吗", 4), "10011": ("功夫是这样的！", 4),
    "10014": ("怀疑", 3), "10015": ("黯星花", 3), "10018": ("飞行试验", 4),
    "10021": ("修行中", 5), "10032": ("唤灵", 5), "10034": ("五谷丰登", 3),
    "10037": ("厨房的秘密", 5), "10044": ("狩猎姿态", 4), "10047": ("传承", 3),
    "10048": ("璇枢", 3), "10050": ("魂引", 3), "10052": ("小小木雕", 3),
    "10055": ("远古秘钥", 3), "10056": ("淳朴之音", 3), "10057": ("命土", 3),
    "10058": ("往事", 3), "10059": ("禁呪", 3), "10060": ("宵祝", 3),
    "10061": ("残局", 3), "10062": ("分道扬镳", 3), "10063": ("屋嘟娃娃", 3),
    "10066": ("森境之灵", 3), "10067": ("水境之灵", 3), "10068": ("苍鹰图腾", 3),
    "10069": ("狼魂图腾", 3), "10070": ("夜鸮图腾", 3), "10071": ("羽夜的思念", 5),
    "10073": ("岚境之灵", 3), "10074": ("焰境之灵", 3), "10076": ("碧空之下", 5),
    "10078": ("星晚的追忆", 4), "10083": ("一梦千约", 5), "10084": ("风语之愿", 4),
    "10094": ("陪伴", 4), "10095": ("甜点时光", 4), "10098": ("此身为枪", 4),
    "10101": ("归来", 4), "10107": ("药草大丰收", 4), "10120": ("来者何人", 4),
    "10121": ("折纸寄情", 4), "10122": ("花之舞", 5), "10123": ("桃芳春笺", 4),
    "10130": ("女仆的疗养日", 4), "10132": ("暗中观察", 4), "10146": ("新生", 5),
    "10147": ("充能时间", 5), "10149": ("失控飞行", 4), "10154": ("月下秘仪", 5),
    "10155": ("恶作剧前奏", 4), "10170": ("攀高的幼崽", 4), "10175": ("一点都不痛", 4),
    "10196": ("热火朝天", 5), "10197": ("安睡吧，宝贝", 4), "10198": ("星之种", 4),
    "10200": ("未来之星", 4), "10216": ("耕种之时", 4), "10217": ("编织温暖", 4),
    "10218": ("点滴积累", 5), "10219": ("迫不及待", 5), "10220": ("捕捉「闪亮」", 5),
    "10221": ("利箭锋芒", 5), "10222": ("拉锯！战！", 4), "10223": ("嘟噜的自我修养", 4),
    "10224": ("加大火力", 4), "10225": ("美味稍等片刻", 4), "10237": ("碧水激浪", 5),
    "10238": ("破坏大王", 5), "10239": ("猛攻对决", 5), "10240": ("林间舞会", 5),
    "10241": ("夜栖鸮语", 5), "10248": ("精打细算", 4), "10252": ("今日风平浪静", 4),
    "10253": ("星之意志", 4), "10255": ("彻底清理！", 5),
}
_REWARDS = {"1": _HEROES, "9": _SPIRITS}


def _code(value: object) -> str:
    if type(value) is int and value >= 0:
        return str(value)
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        return value.lstrip("0") or "0"
    return ""


def enrich_observation(row: dict) -> dict:
    """Return a display copy. User-entered fields and original source survive export."""
    result = row.copy()
    source = row.get("source")
    if not isinstance(source, dict):
        return result
    pool_id = _code(source.get("pool_id"))
    pool = _POOLS.get(pool_id)
    if pool and row.get("pool") in (None, "", f"观测池 #{source.get('pool_id')}"):
        result["pool"] = pool[0]
    item_id = source.get("item_id")
    reward = _REWARDS.get(_code(source.get("item_type")), {}).get(_code(item_id))
    if reward:
        if reward[0] is not None and row.get("item") in (None, "", "物品待核", f"物品 #{item_id}"):
            result["item"] = reward[0]
        if row.get("rarity") is None:
            result["rarity"] = reward[1]
    return result


@dataclass(frozen=True)
class _Batch:
    time: str | None
    low: int
    high: int | None
    hits: int
    # Suffix after the latest possible / guaranteed five-star within this batch.
    # possible_tail=None means every reward is confirmed below five stars.
    possible_tail: int | None
    guaranteed_tail: int | None


@lru_cache(maxsize=256)
def public_time(stamp: int) -> str:
    """Format one Unix timestamp shared by all rewards in a draw."""
    if not stamp:
        return ""
    try:
        return (datetime(1970, 1, 1, 8) + timedelta(seconds=stamp)).isoformat(timespec="seconds")
    except OverflowError:
        return ""  # Retain the raw timestamp outside Python's calendar.


def _moment(row: dict) -> str | None:
    source = row.get("source") or {}
    stamp = source.get("gacha_time_raw")
    try:
        if type(stamp) is int and stamp > 0:
            return public_time(stamp) or None
        elif row.get("time"):
            moment = datetime.fromisoformat(row["time"].replace("Z", "+00:00"))
        else:
            return None
        if moment.tzinfo is not None:
            moment = moment.astimezone(_BEIJING).replace(tzinfo=None)
        return moment.isoformat(timespec="seconds")
    except (ValueError, OverflowError, TypeError):
        return None


def _stars(row: dict) -> int | None:
    value = row.get("rarity")
    return value if type(value) is int and 1 <= value <= HIGHEST_RARITY else None


def _public_batch(rows: list[dict], notes: set[str]) -> _Batch:
    # Duplicates in overlapping exports provide evidence for a single index.
    # A missing field can be completed, while contradicting evidence stays open.
    slots = defaultdict(list)
    for row in rows:
        slots[_code(row["source"].get("reward_index"))].append(row)
    times = {time for row in rows if (time := _moment(row)) is not None}
    time = next(iter(times)) if len(times) == 1 else None
    grades = {}
    for index, variants in slots.items():
        if len(variants) == 1:
            grades[index] = _stars(variants[0])
            continue
        stars = {star for row in variants if (star := _stars(row)) is not None}
        conflict = len(stars) > 1 or any(
            len({_code(r["source"].get(field)) for r in variants} - {""}) > 1
            for field in ("item_type", "item_id")
        )
        if conflict:
            notes.add("有重复索引的奖励信息冲突。")
        # A name conflict can still leave a common, independently known grade.
        grade_known = len(stars) == 1 and (not conflict or all(_stars(r) is not None for r in variants))
        grades[index] = next(iter(stars)) if grade_known else None
    if None in grades.values():
        notes.add("部分奖励星级待核。")
    hits = sum(star == HIGHEST_RARITY for star in grades.values())
    if any(index not in _TEN_INDICES for index in grades):
        notes.add("有超出已知结构的奖励索引，批次抽数上限待核。")
        return _Batch(time, 1, None, hits, 0, None)
    if grades.keys() == {"0"}:
        star = grades["0"]
        # An isolated index zero registers one visible draw, regardless of gaps
        # in the rest of the account history.
        return _Batch(time, 1, 1, hits, 0 if star in (None, HIGHEST_RARITY) else None, 0)
    if len(grades) < 10:
        notes.add("十连索引有缺项，抽数只给登记范围。")
    # The published in-batch order is 9 through 0. An absent slot might be gold.
    candidates = [i for i in range(10) if grades.get(str(i)) in (None, HIGHEST_RARITY)]
    guaranteed = [int(i) for i, star in grades.items() if star == HIGHEST_RARITY]
    return _Batch(time, len(grades), 10, hits, min(candidates, default=None),
                  min(guaranteed, default=None))


_TEN_INDICES = frozenset(map(str, range(10)))


def _manual_batch(row: dict, notes: set[str]) -> _Batch:
    count = row.get("count")
    count = count if type(count) is int and count >= 1 else None
    star = _stars(row)
    hit = int(star == HIGHEST_RARITY)
    if count is None:
        notes.add("有手工登记的抽数待核。")
    elif count > 1:
        notes.add("手工多抽登记只给出一项奖励，其余星级和位次待核。")
    if star is None:
        notes.add("部分奖励星级待核。")
    can_hit = hit or star is None or count != 1
    return _Batch(_moment(row), count or 1, count, hit, 0 if can_hit else None,
                  count - 1 if hit and count is not None else None)


def _upper_sum(values: Iterable[int | None]) -> int | None:
    total = 0
    for value in values:
        if value is None:
            return None
        total += value
    return total


def _since_gold(batches: list[_Batch]) -> tuple[int | None, int | None, str | None]:
    hits = [b for b in batches if b.hits]
    if not hits:
        return None, None, None
    latest_hit = max((b.time for b in hits if b.time is not None), default=None)
    gold_time = latest_hit if all(b.time is not None for b in hits) else None
    # A known-time candidate can finish last within its second. Undated batches
    # can finish on either side of it. Record IDs do not order simultaneous draws.
    possible = [b for b in batches if b.possible_tail is not None]
    latest_possible = max((b.time for b in possible if b.time is not None), default=None)
    tails = [b.possible_tail for b in possible if b.time is None]
    if latest_possible is not None:
        after = sum(b.low for b in batches if b.time is not None and b.time > latest_possible)
        tails.append(after + min(b.possible_tail for b in possible if b.time == latest_possible))
    low = min(tails)
    guaranteed_tails = [b.guaranteed_tail for b in hits if b.time in (None, latest_hit)]
    max_tail = None if None in guaranteed_tails else max(guaranteed_tails)
    optional = (b.high for b in batches if not b.hits and
                (b.time is None or latest_hit is None or b.time >= latest_hit))
    return low, _upper_sum((max_tail, _upper_sum(optional))), gold_time


def analyze_observations(rows: Iterable[dict]) -> dict:
    """Summarize one account's registered rows, independently for each banner."""
    return analyze_enriched(map(enrich_observation, rows))


def analyze_enriched(rows: Iterable[dict], *, on_batch=None) -> dict:
    """Optionally pass each resolved batch and its draw bounds to the daily totals."""
    groups = defaultdict(list)
    manual = []
    aliases = defaultdict(set)
    for row in rows:
        source = row.get("source")
        if source is None:
            manual.append(row)
            continue
        pool_id = _code(source.get("pool_id"))
        groups[pool_id].append(row)
        aliases[row["pool"]].add(pool_id)
    for pool_id, (name, _) in _POOLS.items():
        aliases[name].add(pool_id)
    for row in manual:
        ids = aliases[row["pool"]]
        # Distinct raw pool IDs remain distinct, even when given identical names.
        key = next(iter(ids)) if len(ids) == 1 else "manual:" + row["pool"]
        groups[key].append(row)

    pools = []
    for key, entries in groups.items():
        notes = set()
        batches = []
        public = defaultdict(list)
        manual_ids = set()
        names = set()
        for row in entries:
            names.add(row["pool"])
            source = row.get("source")
            if source is not None:
                # The export treats the decimal record_id string as an opaque key.
                public[str(source["record_id"])].append(row)
            elif row.get("id") is None or row["id"] not in manual_ids:
                batch = _manual_batch(row, notes)
                batches.append(batch)
                if on_batch is not None:
                    on_batch([row], batch.low, batch.high)
                manual_ids.add(row.get("id"))
        for rewards in public.values():
            batch = _public_batch(rewards, notes)
            batches.append(batch)
            if on_batch is not None:
                on_batch(rewards, batch.low, batch.high)
        known = _POOLS.get(key)
        if known is None:
            notes.add("该池类型待核。")
        pool = known[0] if known and known[0] in names else min(names)
        times = [b.time for b in batches if b.time is not None]
        if len(times) != len(batches):
            notes.add("部分批次时间缺失或有冲突。")
        if len(times) != len(set(times)):
            notes.add("同秒批次的先后待核。")
        low, high, gold_time = _since_gold(batches)
        if low is None:
            notes.add("尚无已确认的五星记录。")
        pools.append({"pool": pool, "poolId": None if key.startswith("manual:") else key,
                      "poolType": known[1] if known else None,
                      "drawsMin": sum(b.low for b in batches),
                      "drawsMax": _upper_sum(b.high for b in batches),
                      "sinceGoldMin": low, "sinceGoldMax": high, "lastGoldTime": gold_time,
                      "goldCount": sum(b.hits for b in batches), "note": "".join(sorted(notes))})
    pools.sort(key=lambda p: (p["pool"], p["poolId"] or ""))
    return {"highestRarity": HIGHEST_RARITY, "pools": pools, "note": _SCOPE}
