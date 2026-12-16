"""Exercise real Edge layout with local fixture data and Windows scrollbars enabled."""

from io import BytesIO
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from local_server import LocalServer


class DesktopFixture:
    def __init__(self):
        self.appearance = dict(theme="light", rail="compact", material="glass")
        self.store = SimpleNamespace(appearance=self.appearance.copy)

    deny_folder = False
    cached = False
    sessions = []
    shots = []
    offer = None
    calls = []

    def handle(self, action, payload):
        self.calls.append(action)
        if action == "folder.open":
            if payload.get("target") != "data":
                raise ValueError("意外的目录请求。")
            if self.deny_folder:
                raise PermissionError("无法打开文件资源管理器。")
            return {}
        if action == "appearance.set":
            self.appearance.update(payload)
            return self.appearance.copy()
        if action == "state":
            game = dict(version="1.0.0.30", gameExe="game", launcherExe="launcher") if self.offer else {}
            return dict(version="0.0.1", game=game, settings={}, sessions=self.sessions, running=False, appearance=self.appearance.copy())
        if action in ("updates.status", "updates.check") and self.offer:
            return dict(phase="idle", kind=self.offer, current="1.0.0.30", target="1.1.0.0", canStart=True)
        if action == "launch":
            return dict(message="模拟启动" + payload["target"])
        if action == "accounts.list":
            return dict(accounts=[])
        if action == "news":
            lead = dict(title="本周活动", category="活动", date="2026-12-09")
            article = dict(title="蓝色星原：旅谣近期版本更新和活动规则调整说明", category="综合",
                           date="2026-12-12", image="https://news.invalid/thumb.svg", url="https://news.invalid/")
            return dict(items=[article] * 10 + [lead], stale=self.cached)
        if action == "screenshots":
            return self.shots
        if action == "backgrounds.list":
            if not self.offer:
                return {"items": [], "selection": "auto"}
            media = dict(id="cover", kind="image", url="/api/media/background/cover", focus=dict(x=22, y=73))
            return dict(items=[media], selection="cover", activeId="cover")
        return {}


def resize(page, width, height):
    page.set_viewport_size(dict(width=width, height=height))
    # Edge can report the new inner size before the stylesheet uses the new viewport units.
    # The icon rail stays visible at every size, including narrow windows.
    page.wait_for_function("""([w, h]) => innerWidth === w && innerHeight === h
        && document.getElementById("sidebar").offsetHeight === h""", arg=[width, height])


def layout(page):
    return page.evaluate("""() => {
        const root = document.documentElement;
        const panel = document.querySelector("#home-stage .hero, .news-panel").getBoundingClientRect();
        return {x: panel.x, y: panel.y, width: panel.width, gutter: innerWidth - root.clientWidth,
                extra: root.scrollHeight - root.clientHeight, horizontal: root.scrollWidth - root.clientWidth};
    }""")


def check_icons(page, menu):
    rail = page.locator("#sidebar")
    assert menu.get_attribute("aria-expanded") == "false"
    assert rail.get_attribute("aria-modal") is None and not rail.evaluate("el => el.inert")
    assert 40 <= rail.bounding_box()["width"] <= 64
    assert rail.locator("a.nav-link").count() == 9
    assert not rail.locator("[title]:visible").count()
    assert rail.evaluate("""el => [...el.querySelectorAll('.nav-link:not([hidden]), #open-data, #toggle-rail')].every(link =>
        link.hasAttribute('aria-label') && link.querySelector('svg').getBoundingClientRect().width > 0 &&
        link.innerText.trim() === '' && getComputedStyle(link, '::after').content === 'none')""")


def check_cover(page, width, height):
    # Verify pixels, not just element bounds. The fixture has a transparent top strip.
    resize(page, width, height)
    with Image.open(BytesIO(page.screenshot())) as shot:
        for x in (width // 3, width - 5):
            assert shot.getpixel((x, 3))[:3] == (34, 102, 170), (width, height, x, shot.getpixel((x, 3)))


def check_frame(page, server):
    # Replay only the window handshake. Ordinary browser tabs must not show these controls.
    assert page.locator(".window-frame").count() == 0
    page.add_init_script("""(() => {
        const bridge = new EventTarget();
        bridge.postMessage = data => {
            if (data === "frame:ready") {
                bridge.dispatchEvent(new MessageEvent("message", {data: "frame:active"}));
                bridge.dispatchEvent(new MessageEvent("message", {data: "system-material:glass"}));
            }
        };
        window.chrome.webview = bridge;
    })()""")
    resize(page, 1264, 838)
    page.goto(server.url + "/?window=desktop", wait_until="domcontentloaded")
    page.locator(".frame-close").wait_for()
    page.locator("#wallpaper img.is-current").wait_for()
    page.locator("#toggle-rail[aria-expanded=false]").wait_for()
    colors = []
    for theme in ("light", "dark"):
        if theme == "dark":
            page.locator("#toggle-rail").click()
            page.locator("#open-appearance").click()
            page.locator("#appearance-flyout button[data-mode=dark]").click()
            page.keyboard.press("Escape")
            page.locator("#toggle-rail").click()
        page.locator(f"html[data-theme={theme}] body[data-nav=compact]").wait_for()
        # A solid blue wallpaper reveals masks clipped at the edges of their CSS boxes.
        with Image.open(BytesIO(page.screenshot())) as shot:
            w, h = shot.size
            assert shot.getpixel((w // 2, h // 2))[:3] == (34, 102, 170)
            for points in ([(x, 36) for x in range(w // 2, w - 1)],
                           [(w - 6, y) for y in range(34, h // 2)],
                           [(w // 2, y) for y in range(h // 2, h)]):
                samples = [shot.getpixel(p)[:3] for p in points]
                assert max(abs(a - b) for a, b in zip(samples[0], samples[-1])) > 40
                assert max(abs(a - b) for left, right in zip(samples, samples[1:]) for a, b in zip(left, right)) < 8
        base = None
        for route in ("home", "shots", "news", "accounts", "home"):
            page.locator(f"a.nav-link[data-page={route}]").click()
            page.locator(f"body[data-page={route}]").wait_for()
            assert page.locator("#sidebar .header-meta").count() == 1
            assert page.locator(".frame-controls").is_visible()
            if route == "news":
                page.locator(".news-list .article-row").last.wait_for()
                page.keyboard.press("PageDown")
                page.wait_for_function("() => document.querySelector('#canvas').scrollTop > 0")
                assert page.evaluate("document.querySelector('#canvas').scrollTop > 0 && window.scrollY === 0")
            else:
                assert page.locator("#canvas").evaluate("e => e.scrollTop === 0")
            style = page.evaluate("""() => {
                const close = document.querySelector(".frame-close");
                const r = close.getBoundingClientRect();
                const rail = getComputedStyle(document.querySelector("#sidebar"));
                return [rail.background, rail.color, getComputedStyle(close).color, r.y,
                        innerWidth - r.right];
            }""")
            assert style[-2:] == [0, 0]
            if base is None:
                base = style
            assert style == base, (route, theme, style, base)
        colors.append(base[1])
    assert colors[0] != colors[1]
    resize(page, 390, 740)
    page.locator("#toggle-rail").click()
    assert page.locator(".window-frame").evaluate("el => el.inert")
    page.keyboard.press("Escape")
    assert not page.locator(".window-frame").evaluate("el => el.inert")
    resize(page, 1264, 838)
    server.app.deny_folder = True
    for route in ("home", "shots", "home"):
        page.locator(f"a.nav-link[data-page={route}]").click()
        page.locator(f"body[data-page={route}]").wait_for()
        page.locator("#open-data").click()
        page.locator("#open-data:not([aria-busy])").wait_for()
        assert page.locator(".toast-error").count() == 1
    server.app.deny_folder = False
    page.locator("#open-data").click()
    page.locator(".toast-error").wait_for(state="detached")
    assert server.app.calls.count("folder.open") == 4


def check(page, server):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("https://news.invalid/**", lambda route: route.fulfill(
        content_type="image/svg+xml", body='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 180"/>'))
    page.route("**/api/media/**", lambda route: route.fulfill(
        content_type="image/svg+xml", body='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 180"/>'))
    page.route("**/api/media/background/cover", lambda route: route.fulfill(content_type="image/svg+xml", body=(
        '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="200">'
        '<rect x="55" width="8" height="30" fill="white"/><rect y="16" width="320" height="184" fill="#2266aa"/></svg>')))
    page.set_default_timeout(10000)
    # Navigation includes a cold browser start on hosted Windows runners. Each view
    # below waits separately for its controls, and the home checks also wait for media.
    page.set_default_navigation_timeout(30000)
    sizes = [(1264, 811), (1366, 768), (1280, 720), (960, 640), (1536, 826), (1920, 1040),
             (2560, 1080), (740, 810), (404, 301), (390, 844), (320, 412)]
    menu = page.locator("#toggle-rail")
    page.goto(server.url, wait_until="domcontentloaded")
    page.locator(".hero-play").filter(has_text="定位游戏").wait_for()
    page.locator(".hero-media-note").filter(has_text="纯色渐变").wait_for()
    assert page.locator("#wallpaper").get_attribute("data-kind") == "gradient"
    for offer in ("update", "preload"):
        server.app.offer = offer
        page.goto(server.url + "/?" + offer, wait_until="domcontentloaded")
        picture = page.locator("#wallpaper img.is-current")
        picture.wait_for()
        page.locator(".transfer-action").filter(has_text="更新游戏" if offer == "update" else "预下载").wait_for()
        page.evaluate("document.fonts.ready")
        assert picture.evaluate("img => getComputedStyle(img).objectFit === 'cover'")
        assert picture.evaluate("img => getComputedStyle(img).objectPosition === '22% 73%'")
        check_icons(page, menu)
        for width, height in [(1264, 838), (1184, 668)]:
            check_cover(page, width, height)
        page.locator('.nav-link[data-page="tools"]').hover()
        check_icons(page, menu)
        for width, height in sizes:
            resize(page, width, height)
            assert page.locator("#wallpaper").bounding_box() == dict(x=0, y=0, width=width, height=height)
            assert picture.evaluate("""img => {
                const r = img.getBoundingClientRect();
                return r.x <= 0 && r.y <= 0 && r.right >= innerWidth && r.bottom >= innerHeight;
            }"""), (width, height)
            box = layout(page)
            assert not any(box[k] for k in ("extra", "horizontal", "gutter")), (width, height, offer, box)
            assert page.evaluate("""() => ['#toggle-rail', '#open-backgrounds-home', '.hero-play', '.transfer-action',
                '.game-version', '.launch-options'].every(sel => {
                    const control = document.querySelector(sel);
                    const r = control.getBoundingClientRect();
                    return r.x >= 0 && r.y >= 0 && r.right <= innerWidth && r.bottom <= innerHeight &&
                        control.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2));
                })"""), (width, height, offer)
        menu.click()
        assert page.locator("#sidebar").get_attribute("aria-modal") == "true"
        assert page.locator("#canvas").evaluate("el => el.inert")
        assert page.locator('.nav-link[data-page="news"] span').is_visible()
        page.keyboard.press("Escape")
        assert menu.evaluate("el => el === document.activeElement")
        check_icons(page, menu)
        resize(page, 1264, 811)
        check_icons(page, menu)
        page.locator(".launch-options").press("ArrowUp")
        assert page.locator("#launch-menu :focus").inner_text() == "游戏版本管理"
        page.keyboard.press("Escape")
    page.locator(".hero-play").click()
    page.locator(".toast-success").filter(has_text="模拟启动game").wait_for()
    assert server.app.calls.count("launch") == 1
    menu.click()
    assert not page.locator("#sidebar [title]:visible").count()
    page.locator("#open-appearance").click()
    page.locator("#appearance-flyout").wait_for()
    page.keyboard.press("Escape")
    assert menu.get_attribute("aria-expanded") == "true"
    assert page.locator("#sidebar").get_attribute("aria-modal") is None
    page.locator("#open-commands").click()
    search = page.locator("#commands-dialog input")
    search.wait_for()
    page.keyboard.press("Escape")
    assert page.locator("#open-commands").evaluate("el => el === document.activeElement")
    menu.click()
    check_icons(page, menu)
    page.keyboard.press("Control+k")
    search.fill("背景库")
    search.press("Enter")
    page.locator(".framing-sample.has-art").wait_for()
    page.locator(".framing-panel [data-background-view]").click()
    page.locator(".background-preview").wait_for()
    assert picture.evaluate("img => { const s = getComputedStyle(img); return s.objectFit === 'contain' && (!s.objectViewBox || s.objectViewBox === 'none') && s.transform === 'none'; }")
    page.keyboard.press("Escape")
    page.locator(".background-preview").wait_for(state="detached")
    page.keyboard.press("Escape")
    page.locator(".background-library").wait_for(state="detached")
    assert page.locator("#open-backgrounds-home").evaluate("el => el === document.activeElement")
    check_cover(page, 1264, 811)
    assert "news" not in server.app.calls and "screenshots" not in server.app.calls
    assert "updates.check" in server.app.calls
    page.locator('.nav-link[data-page="home"]').press("ArrowDown")
    assert page.locator("#open-backgrounds-home").evaluate("el => el === document.activeElement")
    # Sample the new content before the browser can finish any one-frame transitions.
    page.evaluate("""() => {
        const observer = new MutationObserver(() => {
            const panel = document.querySelector(".news-panel");
            if (!panel) return;
            observer.disconnect();
            const {x, width} = panel.getBoundingClientRect();
            window.initialNewsBounds = [x, width];
        });
        observer.observe(document.querySelector("#page-content"), {childList: true, subtree: true});
    }""")
    page.locator('.nav-link[data-page="news"]').click()
    page.locator(".news-panel").wait_for()
    check_icons(page, menu)
    page.locator('.nav-link[data-page="news"]').hover()
    check_icons(page, menu)
    for cached in (False, True):
        if cached:
            server.app.cached = True
            page.reload(wait_until="domcontentloaded")
        page.locator(".news-list .article-row").first.wait_for()
        page.evaluate("Promise.all(Array.from(document.images, img => img.decode().catch(() => null)))")
        for width, height in sizes[:6]:
            resize(page, width, height)
            page.locator('.filter-chip[data-category="活动"]').click()
            short = layout(page)
            assert page.locator(".news-list .article-row").count() == 1
            assert short["extra"] == short["gutter"] == 0, short
            page.locator('.filter-chip[data-category=""]').click()
            long = layout(page)
            assert long["horizontal"] == 0 and (long["x"], long["width"]) == (short["x"], short["width"]), (short, long)
            if not cached and width == 1264:
                assert page.evaluate("window.initialNewsBounds") == [short["x"], short["width"]], short
    resize(page, 1264, 811)
    assert layout(page)["extra"] > 0
    page.locator(".news-list .article-row").last.scroll_into_view_if_needed()
    assert page.evaluate("window.scrollY > 0")
    menu.click()
    page.locator('.nav-link[data-page="shots"] span').wait_for()
    page.locator('.nav-link[data-page="shots"]').click()
    page.locator('body[data-page="shots"][data-nav="expanded"]').wait_for()
    menu.click()
    check_icons(page, menu)
    server.app.shots = [dict(name=f"image-{i}.png", id=str(i)) for i in range(2)]
    page.goto(server.url + "/?album#shots", wait_until="domcontentloaded")
    page.locator(".shot-tile").first.click()
    for button, key, counter in [("next", "ArrowLeft", "1 / 2"), ("prev", "ArrowRight", "2 / 2")]:
        control = page.locator(".viewer-" + button)
        if control.is_disabled():
            page.keyboard.press(key)
        control.click()
        assert control.is_disabled()
        page.keyboard.press(key)
        assert page.locator(".viewer-counter").inner_text() == counter
    page.keyboard.press("Escape")
    page.locator(".viewer-dialog").wait_for(state="detached")
    server.app.sessions = [dict(start="2026-12-01T12:00:00", duration=300)] * 4
    page.goto(server.url + "/?history#accounts", wait_until="domcontentloaded")
    page.locator(".session-list").wait_for()
    for width, height in [(1264, 811), (820, 620), (390, 600)]:
        resize(page, width, height)
        page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
        assert page.locator(".session-list li").count() == 4
        assert page.evaluate("""() => document.querySelector('.session-list')
            .getBoundingClientRect().bottom <= innerHeight && document.documentElement.scrollWidth <= innerWidth""")
    check_frame(page, server)
    assert not errors, errors


def main():
    with LocalServer(DesktopFixture(), ROOT / "web") as server, sync_playwright() as driver:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = driver.chromium.launch(channel="msedge", headless=True, ignore_default_args=["--hide-scrollbars"])
        try:
            check(browser.new_page(reduced_motion="reduce"), server)
        finally:
            browser.close()
            server.shutdown()
    print("Verified frame, themes, folder retries, background fades, update controls, navigation, news, gallery and history.")


if __name__ == "__main__":
    main()
