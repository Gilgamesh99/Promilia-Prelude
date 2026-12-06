"""Public desktop homepage backgrounds for 《蓝色星原：旅谣》.

On 2026-12-06 the official homepage's index-CC_Zluxn.js and its rendered
<video loop> paired the MP4 src with this JPEG poster. The page overlays its
logo and controls separately. The 451-frame H.264 loop has a silent AAC track.
The main site at /home/ uses the full role backgrounds and world atlas table
in its 角色 and 文明 sections (App-DObhz4zt.js and WorldMap-DXa35LwK.js).

Keep the publisher's versioned URLs and measured SHA-256 digests together.
Recheck the public pages and original media when updating the catalogue.
"""

from pathlib import Path


TRUSTED_HOSTS = frozenset({"webstatic.manjuu.com"})
_HOME = "https://azurpromilia.manjuu.com/"
_MAIN = _HOME + "home/"
_CDN = "https://webstatic.manjuu.com/web/static/azurpromilia.manjuu.com/"
_ASSETS = _CDN + "assets/"
_MAIN_ASSETS = _CDN + "home/assets/"


def artwork(installation: dict, cache: Path) -> list[dict]:
    """Describe the official sources offline. The host caches selected assets."""
    main_page = {"sourceUrl": _MAIN, "referer": _MAIN}
    character = {
        **main_page,
        "source": "《蓝色星原：旅谣》官网 · 角色",
        "kind": "image",
        "mime": "image/png",
        "width": 3840,
        "height": 2160,
    }
    launch = {
        "source": "《蓝色星原：旅谣》官网 · 公测首页",
        "sourceUrl": _HOME,
        "referer": _HOME,
        "width": 3840,
        "height": 2160,
    }
    return [
        {
            **launch,
            "id": "web.home-kv",
            "title": "公测群像",
            "kind": "image",
            "mime": "image/jpeg",
            "url": _ASSETS + "kv_poster-DmJ_mC8Q.jpg",
            "size": 1_839_265,
            "sha256": "49a4f9faf7b521fe84f17dbd5cea233e449c6f09df88371b4578ee93a59915ce",
        },
        {
            **launch,
            "id": "web.home-kv-loop",
            "title": "公测群像（动态）",
            "kind": "video",
            "mime": "video/mp4",
            "url": _ASSETS + "kv-D8QVMDES.mp4",
            "posterId": "web.home-kv",
            "size": 31_586_393,
            "sha256": "b21e33f8396e559a16ad9ca48e7ece7debd09add5d2e61aa6d65c3e4d071b579",
            "duration": 15.033333,
        },
        {
            **character,
            "id": "web.tushan-xiaoyu",
            "title": "涂山小玉",
            "url": _MAIN_ASSETS + "background-BPOao-rT.png",
            "size": 7_057_753,
            "sha256": "d61680828a1a0db49e08e7f442b3845eb415b783e670c8bfa0d39eae1bd9a9af",
        },
        {
            **character,
            "id": "web.minamoto-chiyo",
            "title": "源千代",
            "url": _MAIN_ASSETS + "background-DHu48Cek.png",
            "size": 6_783_747,
            "sha256": "325615bc55ae35a3ca2c11f46f24e4bfe41759f4c1fc9bfe4d696fad58f08aec",
        },
        {
            **character,
            "id": "web.abby",
            "title": "阿比",
            "url": _MAIN_ASSETS + "background-DTLaY6DP.png",
            "size": 6_953_788,
            "sha256": "2050272a7e4442ca55979337670db4e4809812be1b5a72e73f8578a266b3cca6",
        },
        {
            **main_page,
            "id": "web.world-map",
            "title": "文明地图",
            "source": "《蓝色星原：旅谣》官网 · 文明",
            "kind": "image",
            "mime": "image/webp",
            "url": _MAIN_ASSETS + "world_bg-D3A0_Nr9.webp",
            "size": 2_848_824,
            "width": 1920,
            "height": 1080,
            "sha256": "f395e2db6bd3b70e570216edddbd8216a9462ab111c0614cdd7c826670b59773",
        },
    ]
