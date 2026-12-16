"""Actions used by the desktop interface."""

import logging
import platform
import shutil
import subprocess
import threading
import time
from pathlib import Path

from backgrounds import BackgroundLibrary
import game
from game_updates import GameUpdates
import native
import news
import records
import toolbox
from desktop_store import DesktopStore, focus_coordinates, path_preferences
from version import VERSION

DISCOVERY_KEYS = ("gameDir", "launcherDir", "screenshotDir")


class Application:
    def __init__(self, data_dir, *, offline=False):
        self.offline = offline
        self.data_dir = Path(data_dir)
        self.store = DesktopStore(self.data_dir)
        self.backgrounds = BackgroundLibrary(self.data_dir / "Backgrounds")
        self.lock = threading.RLock()
        self.process = None
        self.discovery = None
        self.discovery_paths = None
        self.discovery_time = 0
        self.updates = GameUpdates(self)

    def installation(self, settings, refresh=False):
        paths = tuple(settings.get(k) for k in DISCOVERY_KEYS)
        with self.lock:
            if (refresh or self.discovery is None or self.discovery_paths != paths
                    or time.monotonic() - self.discovery_time > 15):
                self.discovery = game.discover(settings)
                self.discovery_paths = paths
                self.discovery_time = time.monotonic()
            return self.discovery

    def active_account(self):
        return self.store.active_account()

    def gallery_settings(self):
        settings = self.store.settings()
        if not settings.get("screenshotDir"):
            # Resolve the game once per discovery, not once for every visible tile.
            return settings | {"screenshotDir": self.installation(settings)["screenshotExpectedDir"]}
        return settings

    def running(self):
        with self.lock:
            return self.process is not None

    def state(self, refresh=False):
        snapshot = self.store.state_snapshot()
        return snapshot | {"version": VERSION, "offline": self.offline,
                           "platform": platform.system(), "dataDir": str(self.data_dir),
                           "game": self.installation(snapshot["settings"], refresh), "running": self.running()}

    def watch(self, process, session):
        try:
            while True:
                try:
                    process.wait(timeout=12)
                    break
                except subprocess.TimeoutExpired:
                    if session is not None:
                        try:
                            self.store.tick_session(session)
                        except Exception:
                            logging.exception("Play session heartbeat failed")
        finally:
            try:
                if session is not None:
                    self.store.tick_session(session, finished=True)
            except Exception:
                logging.exception("Could not finish play session")
            finally:
                with self.lock:
                    self.process = None

    def launch(self, target):
        if target not in ("game", "launcher"):
            raise ValueError("启动目标无效。")
        with self.lock:
            if target == "game" and self.running():
                raise ValueError("游戏已在运行。")
            self.updates.guard()
            settings = self.store.settings()
            if target == "launcher":
                game.launch(settings, target)
                return {"target": target}
            account = self.active_account() or {}
            process = game.launch(settings, target)
            self.process = process
            result = {"target": target}
            try:
                session = self.store.start_session(account)
            except Exception:
                # The child is already running. Keep guarding it even if storage is unavailable.
                logging.exception("Could not start play session")
                session = None
                result["message"] = "游戏已启动，本次游玩时间无法写入本地数据库。"
            threading.Thread(target=self.watch, args=(process, session), daemon=True, name="game-session").start()
            return result

    def save_settings(self, payload):
        values = path_preferences(payload)
        with self.lock:
            current = self.store.settings()
            merged = current | values
            if any(merged[k] != current[k] for k in ("gameDir", "launcherDir")):
                self.updates.guard(changing=True)
            detected = game.discover(merged)
            for key, exe, label in (("gameDir", "gameExe", "游戏"), ("launcherDir", "launcherExe", "官方启动器")):
                if values.get(key) and not detected.get(exe):
                    raise ValueError("所选目录中找不到" + label + "程序。")
            if values.get("screenshotDir") and not Path(values["screenshotDir"]).is_dir():
                raise ValueError("所选截图目录不存在。")
            self.store.update_settings(values)
            self.discovery = detected
            self.discovery_paths = tuple(merged.get(k) for k in DISCOVERY_KEYS)
            self.discovery_time = time.monotonic()
        return self.state()

    def check_installation(self):
        info = self.installation(self.store.settings(), refresh=True)
        if not info.get("gameDir"):
            raise ValueError("请先选择游戏目录，再检查安装。")
        root = Path(info["gameDir"])
        if not root.is_dir():
            raise ValueError("游戏目录已移动或暂时不可用。")
        files = (("游戏程序", "AzurPromilia.exe", True), ("Unity 运行库", "UnityPlayer.dll", True),
                 ("游戏运行库", "GameAssembly.dll", True), ("版本索引", "_index/version", False))
        items = [{"name": label, "path": str(root / relative), "available": (root / relative).is_file(),
                  "required": required} for label, relative, required in files]
        data = root / "AzurPromilia_Data"
        for label, folder, required in (("随游戏安装的资源", "StreamingAssets", True), ("已下载的资源缓存", ".res", False)):
            path = data / folder
            items.append({"name": label, "path": str(path), "available": path.is_dir(), "required": required})
        return {"items": items, "freeBytes": shutil.disk_usage(root).free,
                "coreReady": all(item["available"] for item in items if item["required"])}

    def background_catalog(self, refresh=False):
        settings = self.store.settings()
        installation = self.installation(settings, refresh)
        rows = self.backgrounds.catalog(installation | {"artworkDir": settings["artworkDir"]}, refresh)
        if self.offline:
            return {key: row for key, row in rows.items() if "path" in row}
        return rows

    def background_listing(self, action, payload):
        if not isinstance(payload, dict):
            raise ValueError("操作参数无效。")
        refresh = action == "backgrounds.list" and payload.get("refresh") is True
        folder = None
        if action == "backgrounds.folder":
            if payload.get("clear") is True:
                folder = ""
            else:
                folder = native.pick_folder(self.store.settings()["artworkDir"], "关联已解包的游戏美术目录") or None
        with self.lock:
            if folder is not None:
                self.store.set_artwork_folder(folder)
                refresh = True
            rows = self.background_catalog(refresh)
            identifier = payload.get("id")
            frame = None
            if action == "backgrounds.select":
                if not isinstance(identifier, str) or (identifier != "auto" and identifier not in rows):
                    raise ValueError("这张背景暂不可用，请刷新背景库。")
                self.store.set_background(identifier)
            elif action == "backgrounds.frame":
                values = {key: value for key, value in payload.items() if key != "id"}
                reset = set(values) == {"reset"} and values["reset"] is True
                point = None if reset else focus_coordinates(values)
                frame = (*self.backgrounds.frame_key(rows, identifier), point)
            selection, frames, folder = self.store.background_state(frame)
        return self.backgrounds.describe(rows, selection, frames) | {"folder": folder}

    def background_file(self, identifier, preview=False):
        rows = self.background_catalog()
        if preview:
            return self.backgrounds.preview(rows, identifier)
        return self.backgrounds.media(rows, identifier)

    def handle(self, action, payload):
        if action.startswith(("accounts.", "records.")):
            return records.handle(self.data_dir, action, payload)
        if action.startswith("tools."):
            return toolbox.handle(self.store, action, payload)
        if action == "state":
            return self.state(bool(payload.get("refresh")))
        if action.startswith("updates."):
            if self.offline and action not in ("updates.status", "updates.recover", "updates.clear"):
                raise ValueError("离线模式下无法检查、下载或安装游戏更新。")
            return self.updates.handle(action.removeprefix("updates."), payload)
        if action == "backgrounds.cache":
            rows = self.background_catalog()
            identifier = payload.get("id")
            row = rows.get(identifier) if isinstance(identifier, str) else None
            if not row or not identifier.startswith("web.") or row["kind"] != "image" or "url" not in row:
                raise ValueError("请选择背景库中的官网静态原画。")
            self.backgrounds.media(rows, identifier)
            return {"id": identifier}
        if action in ("backgrounds.list", "backgrounds.select", "backgrounds.folder", "backgrounds.frame"):
            return self.background_listing(action, payload)
        if action == "installation.check":
            return self.check_installation()
        if action == "appearance.set":
            return self.store.set_appearance(payload)
        if action == "settings.save":
            return self.save_settings(payload)
        if action == "launch":
            return self.launch(payload.get("target"))
        if action == "news":
            if self.offline:
                return {"items": [], "offline": True, "message": "离线模式下不加载新闻和封面。"}
            return news.get_news(self.data_dir, bool(payload.get("refresh")))
        if action == "screenshots":
            return game.screenshots(self.gallery_settings())
        if action in ("shot.export", "shot.reveal"):
            identifier = payload.get("id")
            if not isinstance(identifier, str):
                raise ValueError("截图编号无效。")
            file = game.media_path(self.gallery_settings(), "shot", identifier)
            if not file:
                raise ValueError("截图已移动或删除，请刷新图库。")
            if action == "shot.export":
                return {"saved": native.export_image(Path(file))}
            return {"selected": native.reveal_image(Path(file))}
        if action == "folder.pick":
            return {"path": native.pick_folder(payload.get("initial"), payload.get("title"))}
        if action == "folder.open":
            target = payload.get("target")
            if target == "data":
                native.open_folder(self.data_dir)
            else:
                keys = {"game": "gameDir", "launcher": "launcherDir", "screenshots": "screenshotDir"}
                if not isinstance(target, str) or target not in keys:
                    raise ValueError("请选择有效的目录。")
                info = self.installation(self.store.settings())
                native.open_folder(info.get(keys[target]))
            return {}
        if action == "external.open":
            native.open_external(payload.get("url"))
            return {}
        if action == "file.export":
            return {"saved": native.export_file(payload.get("name"), payload.get("content"))}
        if action == "backup.export":
            return self.store.export()
        if action == "backup.import":
            with self.lock:
                if self.running():
                    raise ValueError("请先退出正在计时的游戏，然后恢复备份。")
                self.updates.guard(changing=True)
                self.store.restore(payload.get("backup"))
                self.discovery = None
            return {"restored": True}
        raise ValueError("此版本没有这项操作。")
