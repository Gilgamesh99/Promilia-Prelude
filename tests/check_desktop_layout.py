"""Exercise real Edge layout with local fixture data and Windows scrollbars enabled."""

import sys
import threading
from pathlib import Path
from types import SimpleNamespace

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from local_server import LocalServer


class DesktopFixture:
    store = SimpleNamespace(appearance=lambda: dict(theme="light", rail="expanded", material="glass"))
    cached = False
    sessions = []
    shots = []

    def handle(self, action, payload):
        if action == "state":
            return dict(version="0.0.1", game={}, settings={}, sessions=self.sessions, running=False)
        if action == "news":
            lead = dict(title="本周活动", category="活动", date="2026-12-09")
            article = dict(title="蓝色星原：旅谣近期版本更新和活动规则调整说明", category="综合",
                           date="2026-12-12", image="https://news.invalid/thumb.svg", url="https://news.invalid/")
            return dict(items=[article] * 10 + [lead], stale=self.cached)
        if action == "screenshots":
            return self.shots
        if action == "backgrounds.list":
            return {"items": [], "selection": "auto"}
        return {}


def resize(page, width, height):
    page.set_viewport_size(dict(width=width, height=height))
    # Edge can report the new inner size before the stylesheet uses the new viewport units.
    # The sidebar fills 100dvh in both desktop and drawer layouts.
    page.wait_for_function("""([w, h]) => innerWidth === w && innerHeight === h
        && document.getElementById("sidebar").offsetHeight === h""", arg=[width, height])


def layout(page):
    return page.evaluate("""() => {
        const root = document.documentElement;
        const panel = document.querySelector(".home-news-filters, .news-panel").getBoundingClientRect();
        return {x: panel.x, y: panel.y, width: panel.width, gutter: innerWidth - root.clientWidth,
                extra: root.scrollHeight - root.clientHeight, horizontal: root.scrollWidth - root.clientWidth};
    }""")


def check(page, server):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("https://news.invalid/**", lambda route: route.fulfill(
        content_type="image/svg+xml", body='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 180"/>'))
    page.set_default_timeout(10000)
    # Navigation includes a cold browser start on hosted Windows runners. Each view
    # below waits separately for its controls, and the home checks also wait for media.
    page.set_default_navigation_timeout(30000)
    tabs = page.locator(".home-news-tab")
    for cached in (False, True):
        server.app.cached = cached
        page.goto(server.url, wait_until="domcontentloaded")
        tabs.first.wait_for()
        page.evaluate("document.fonts.ready")
        for width, height in [(1264, 811), (1366, 768), (1280, 720), (960, 640), (1536, 826), (1920, 1040)]:
            resize(page, width, height)
            tabs.first.click()
            page.wait_for_function("""() => parseFloat(getComputedStyle(document.querySelector('#page-content')).paddingTop) > 0
                && document.querySelector('.home-news-feature .news-thumb')?.naturalWidth > 0""")
            initial = layout(page)
            assert not any(initial[k] for k in ("extra", "horizontal", "gutter")), (width, height, cached, initial)
            for selection in (1, 2, 0):
                tabs.nth(selection).click()
                page.evaluate("Promise.all(Array.from(document.images, img => img.decode().catch(() => null)))")
                box = layout(page)
                assert not any(box[k] for k in ("extra", "horizontal", "gutter")), (width, height, cached, box)
                assert box == initial, (width, height, cached, initial, box)
    resize(page, 1264, 811)
    tabs.first.press("ArrowRight")
    assert tabs.nth(1).get_attribute("aria-selected") == "true"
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
    page.locator(".home-news .more-link").click()
    page.locator(".news-list .article-row").first.wait_for()
    page.locator('.filter-chip[aria-pressed="true"]').wait_for()
    short = layout(page)
    assert page.locator(".news-list .article-row").count() == 1
    assert short["extra"] == short["gutter"] == 0, short
    page.locator('.filter-chip[data-category=""]').click()
    long = layout(page)
    assert long["extra"] > 0 and long["horizontal"] == 0, long
    assert page.evaluate("window.initialNewsBounds") == [short["x"], short["width"]], short
    assert (long["x"], long["width"]) == (short["x"], short["width"]), (short, long)
    page.locator(".news-list .article-row").last.scroll_into_view_if_needed()
    assert page.evaluate("window.scrollY > 0")
    server.app.shots = [dict(name=f"image-{i}.png", id=str(i)) for i in range(2)]
    page.route("**/api/media/**", lambda route: route.fulfill(
        content_type="image/svg+xml", body='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 180"/>'))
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
    page.goto(server.url + "/?history", wait_until="domcontentloaded")
    page.locator(".session-list").wait_for()
    for width, height in [(1264, 811), (820, 620), (390, 600)]:
        resize(page, width, height)
        page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
        assert page.evaluate("""() => scrollY > 0 && document.querySelector('.session-list')
            .getBoundingClientRect().bottom <= innerHeight && document.documentElement.scrollWidth <= innerWidth""")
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
    print("Verified home tabs, news filters, gallery focus, narrow windows and scrolling to recent sessions.")


if __name__ == "__main__":
    main()
