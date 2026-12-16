"""Local preferences, play sessions and transactional JSON backups."""

import re
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

import records
import toolbox

PATH_KEYS = ("gameDir", "launcherDir", "screenshotDir", "artworkDir")
BACKUP_FORMAT = "promilia-prelude/backup"
APPEARANCE = {"theme": ("light", "dark", "system"), "rail": ("expanded", "compact"), "material": ("glass", "solid")}
DEFAULT_APPEARANCE = {name: choices[0] for name, choices in APPEARANCE.items()}


@lru_cache(maxsize=4096)
def iso_time(seconds):
    return datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat(timespec="seconds")


def path_preferences(values):
    if not isinstance(values, dict) or set(values) - set(PATH_KEYS):
        raise ValueError("目录设置格式无效。")
    result = {}
    for name, value in values.items():
        if not isinstance(value, str) or len(value) > 32767 or any(ord(c) < 32 for c in value):
            raise ValueError("目录路径包含无效字符。")
        value = value.strip().strip('"').strip()
        if value and not Path(value).is_absolute():
            raise ValueError("请选择完整的目录路径。")
        if name == "artworkDir" and value and Path(value).parent == Path(value):
            raise ValueError("请选择存放美术文件的子目录。")
        result[name] = value
    return result


def background_preference(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,95}", value):
        raise ValueError("背景编号无效。")
    return value


def focus_coordinates(point):
    if (not isinstance(point, dict) or set(point) != {"x", "y"}
            or any(type(value) is not int or not 0 <= value <= 100 for value in point.values())):
        raise ValueError("构图坐标须为 0 至 100 的整数。")
    return point["x"], point["y"]


def frame_rows(groups):
    if not isinstance(groups, dict):
        raise ValueError("背景构图格式无效。")
    for identifier, assets in groups.items():
        if background_preference(identifier) == "auto" or not isinstance(assets, dict) or not assets:
            raise ValueError("备份中的背景构图来源无效。")
        for digest, point in assets.items():
            if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ValueError("备份中的背景素材摘要无效。")
            x, y = focus_coordinates(point)
            yield identifier, digest, x, y


def appearance_preferences(values):
    if not isinstance(values, dict) or any(key not in APPEARANCE or value not in APPEARANCE[key]
                                           for key, value in values.items()):
        raise ValueError("外观设置无效。")
    return values


class DesktopStore:
    def __init__(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / "prelude.sqlite3"
        with closing(self.connect()) as db, db:
            db.execute("PRAGMA journal_mode = WAL")
            db.execute("CREATE TABLE IF NOT EXISTS desktop_settings (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.execute("""CREATE TABLE IF NOT EXISTS play_sessions (
                id INTEGER PRIMARY KEY, started INTEGER NOT NULL, last_seen INTEGER NOT NULL,
                ended INTEGER, account_id TEXT, account_name TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS background_frames (
                background_id TEXT NOT NULL, sha256 TEXT NOT NULL,
                x INTEGER NOT NULL CHECK(typeof(x) = 'integer' AND x BETWEEN 0 AND 100),
                y INTEGER NOT NULL CHECK(typeof(y) = 'integer' AND y BETWEEN 0 AND 100),
                PRIMARY KEY (background_id, sha256))""")
            records.initialize(db)
            # An interrupted launch is measured up to its last confirmed heartbeat.
            db.execute("UPDATE play_sessions SET ended = last_seen WHERE ended IS NULL")

    def connect(self):
        db = sqlite3.connect(self.path, timeout=12)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    @contextmanager
    def transaction(self, write=False):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    @staticmethod
    def preferences(db):
        result = dict.fromkeys(PATH_KEYS, "")
        result.update((r[0], r[1]) for r in db.execute("SELECT name, value FROM desktop_settings") if r[0] in result)
        return result

    def settings(self):
        with self.transaction() as db:
            return self.preferences(db)

    @staticmethod
    def write_settings(db, values):
        db.executemany("INSERT OR REPLACE INTO desktop_settings(name, value) VALUES (?, ?)", values.items())

    @staticmethod
    def saved_appearance(db):
        result = DEFAULT_APPEARANCE.copy()
        for name, value in db.execute("SELECT name, value FROM desktop_settings"):
            if name in APPEARANCE and value in APPEARANCE[name]:
                result[name] = value
        return result

    def appearance(self):
        with self.transaction() as db:
            return self.saved_appearance(db)

    def set_appearance(self, values):
        values = appearance_preferences(values)
        with self.transaction(write=True) as db:
            self.write_settings(db, values)
            return self.saved_appearance(db)

    def update_settings(self, values):
        with self.transaction(write=True) as db:
            self.write_settings(db, path_preferences(values))

    @staticmethod
    def saved_background(db):
        row = db.execute("SELECT value FROM desktop_settings WHERE name = 'background'").fetchone()
        return row[0] if row else "auto"

    def background(self):
        with self.transaction() as db:
            return self.saved_background(db)

    def set_background(self, identifier):
        with self.transaction(write=True) as db:
            self.write_settings(db, {"background": background_preference(identifier)})

    @staticmethod
    def saved_frames(db):
        groups = {}
        for identifier, digest, x, y in db.execute(
                "SELECT background_id, sha256, x, y FROM background_frames ORDER BY background_id, sha256"):
            groups.setdefault(identifier, {})[digest] = {"x": x, "y": y}
        return groups

    def background_state(self, frame=None):
        """Read the gallery preferences in the same transaction as any framing change."""
        with self.transaction(write=frame is not None) as db:
            if frame is not None:
                identifier, digest, point = frame
                if point is None:
                    db.execute("DELETE FROM background_frames WHERE background_id = ? AND sha256 = ?",
                               (identifier, digest))
                else:
                    db.execute("INSERT OR REPLACE INTO background_frames (background_id, sha256, x, y) VALUES (?, ?, ?, ?)",
                               (identifier, digest, *point))
            return self.saved_background(db), self.saved_frames(db), self.preferences(db)["artworkDir"]

    def set_artwork_folder(self, folder):
        values = path_preferences({"artworkDir": folder})
        with self.transaction(write=True) as db:
            if not folder and self.saved_background(db).startswith("local."):
                values["background"] = "auto"
            self.write_settings(db, values)

    def start_session(self, account):
        now = int(time.time())
        with self.transaction(write=True) as db:
            row = db.execute("""INSERT INTO play_sessions(started, last_seen, account_id, account_name)
                VALUES (?, ?, ?, ?)""", (now, now, account.get("id"), account.get("name", "")))
            return row.lastrowid

    def tick_session(self, session_id, finished=False):
        now = int(time.time())
        with self.transaction(write=True) as db:
            db.execute("""UPDATE play_sessions SET last_seen = max(last_seen, ?),
                ended = CASE WHEN ? THEN max(last_seen, ?) ELSE NULL END WHERE id = ? AND ended IS NULL""",
                       (now, finished, now, session_id))

    @staticmethod
    def session_list(db):
        result = []
        for row in db.execute("SELECT * FROM play_sessions ORDER BY started DESC, id DESC"):
            end = row["ended"]
            until = end if end is not None else max(row["last_seen"], int(time.time()))
            result.append({"start": iso_time(row["started"]), "end": iso_time(end) if end is not None else None,
                           "duration": max(0, until - row["started"]), "account": row["account_name"],
                           "accountId": row["account_id"]})
        return result

    def sessions(self):
        with self.transaction() as db:
            return self.session_list(db)

    def active_account(self):
        with self.transaction() as db:
            return records.active_account(db)

    def state_snapshot(self):
        """Read the desktop state in one consistent SQLite snapshot."""
        with self.transaction() as db:
            return {"settings": self.preferences(db), "appearance": self.saved_appearance(db),
                    "sessions": self.session_list(db), "activeAccount": records.active_account(db)}

    def export(self):
        with self.transaction() as db:
            sessions = self.session_list(db)
            for entry in sessions:
                if entry["end"] is None:
                    start = datetime.fromisoformat(entry["start"]).timestamp()
                    entry["end"] = iso_time(start + entry["duration"])
            return {"format": BACKUP_FORMAT, "version": 1, "exportedAt": iso_time(time.time()),
                    "settings": self.preferences(db), "background": self.saved_background(db),
                    "backgroundFrames": self.saved_frames(db), "appearance": self.saved_appearance(db),
                    "toolbox": toolbox.saved(db), "sessions": sessions, "records": records.export_archive(db)}

    def restore(self, archive):
        if (not isinstance(archive, dict) or archive.get("format") != BACKUP_FORMAT
                or type(archive.get("version")) is not int or archive["version"] != 1):
            raise ValueError("请选择星原序曲导出的版本 1 完整备份。")
        background = background_preference(archive.get("background", "auto"))
        appearance = DEFAULT_APPEARANCE | appearance_preferences(archive.get("appearance", {}))
        prefs = path_preferences(archive.get("settings"))
        prefs.setdefault("artworkDir", "")
        if set(prefs) != set(PATH_KEYS) or not isinstance(archive.get("records"), dict):
            raise ValueError("备份缺少目录设置或账号档案。")
        sessions = archive.get("sessions")
        if not isinstance(sessions, list) or len(sessions) > 250000:
            raise ValueError("游玩记录格式无效。")
        restored_sessions = []
        for row in sessions:
            try:
                start = datetime.fromisoformat(row["start"])
                end = datetime.fromisoformat(row["end"])
                if start.tzinfo is None or end.tzinfo is None or end < start:
                    raise ValueError
                account, account_id = row.get("account", ""), row.get("accountId")
                if not isinstance(account, str) or len(account) > 512:
                    raise ValueError
                if account_id is not None and (not isinstance(account_id, str) or len(account_id) > 512):
                    raise ValueError
                started, ended = int(start.timestamp()), int(end.timestamp())
                # Reject times that cannot be read back before replacing the old data.
                iso_time(started)
                iso_time(ended)
                restored_sessions.append((started, ended, ended, account_id, account))
            except (AttributeError, KeyError, OSError, OverflowError, TypeError, ValueError) as exc:
                raise ValueError("备份内的游玩时间或账号信息无效。") from exc
        with self.transaction(write=True) as db:
            records.restore_archive(db, archive["records"])
            toolbox.restore(db, archive.get("toolbox", {"custom": [], "favorites": []}))
            self.write_settings(db, prefs | {"background": background} | appearance)
            db.execute("DELETE FROM background_frames")
            db.executemany("INSERT INTO background_frames (background_id, sha256, x, y) VALUES (?, ?, ?, ?)",
                           frame_rows(archive.get("backgroundFrames", {})))
            db.execute("DELETE FROM play_sessions")
            # Export orders simultaneous starts by descending session ID.
            db.executemany("""INSERT INTO play_sessions(started, last_seen, ended, account_id, account_name)
                VALUES (?, ?, ?, ?, ?)""", reversed(restored_sessions))
