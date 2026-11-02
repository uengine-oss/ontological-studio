#!/usr/bin/env python3
"""재생목록 「Ontological Studio 튜토리얼」을 장 순서로 — 유튜브 재생목록 화면의 「맨 아래로 이동」을 장 순서대로.

    python3 yt_reorder.py            (yt_upload.py 와 같은 Chrome, 원격 디버깅 9555)
"""
import re
import sys

from playwright.sync_api import sync_playwright

EN = "--en" in sys.argv
PLAYLIST_URL = "https://www.youtube.com/playlist?list=" + ("PLGO5TfttbwsI" if EN else "PLe1ESnWKzd-s")


def chapter(title):
    m = re.search(r"Chapter (\d+)" if EN else r"튜토리얼 (\d+)장", title)
    return int(m.group(1)) if m else 0  # 소개(Introduction)는 0장


def titles(pg):
    return [t.strip() for t in pg.locator("ytd-playlist-video-renderer #video-title").all_inner_texts()]


def main():
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp("http://127.0.0.1:9555")
        pg = browser.contexts[0].new_page()
        pg.goto(PLAYLIST_URL, wait_until="domcontentloaded")
        pg.locator("ytd-playlist-video-renderer").first.wait_for(timeout=30000)
        pg.wait_for_timeout(2000)
        order = sorted(titles(pg), key=chapter)
        if titles(pg) == order:
            print("이미 장 순서"); return
        for t in order:
            if titles(pg)[-1] == t:  # 이미 맨 아래 — 메뉴에 「맨 아래로 이동」이 없다
                continue
            item = pg.locator("ytd-playlist-video-renderer").filter(has=pg.locator("#video-title", has_text=t)).first
            item.scroll_into_view_if_needed()
            item.hover()
            item.locator("#menu button").last.click()
            move = pg.locator("ytd-menu-service-item-renderer:visible", has_text="맨 아래로 이동").first
            move.wait_for(timeout=5000)
            move.click()
            pg.wait_for_timeout(1500)
        pg.reload(wait_until="domcontentloaded")
        pg.locator("ytd-playlist-video-renderer").first.wait_for(timeout=30000)
        pg.wait_for_timeout(2000)
        now = titles(pg)
        print("장 순서" if now == order else "순서가 다름", [chapter(t) for t in now])
        pg.close()


if __name__ == "__main__":
    main()
