#!/usr/bin/env python3
"""올린 영상의 공개 범위를 한꺼번에 바꾼다 — 일부 공개로 다 올린 뒤 튜토리얼과 같이 공개할 때.

    python3 yt_visibility.py [--en] [--to PUBLIC|UNLISTED|PRIVATE] [slug …]     (slug 없으면 out/youtube.json 전부)

YouTube Studio 의 동영상 세부정보 화면에서 「공개 상태」 → 선택 → 「완료」 → 「저장」. 결과는 youtube.json 의 visibility 에.
"""
import json
import os
import sys

from playwright.sync_api import sync_playwright

import build

RESULT = os.path.join(build.OUT, "youtube.json")
LABEL = {"PUBLIC": "공개", "UNLISTED": "일부 공개", "PRIVATE": "비공개"}


def set_visibility(pg, vid, to):
    pg.goto(f"https://studio.youtube.com/video/{vid}/edit", wait_until="domcontentloaded")
    vis = pg.locator("ytcp-video-metadata-visibility").first
    vis.wait_for(timeout=60000)
    pg.wait_for_timeout(2500)
    now = lambda: pg.locator("#visibility-text").first.inner_text().strip()
    if now() == LABEL[to]:
        return f"{now()} (already)"
    vis.click()
    pg.locator(f'tp-yt-paper-radio-button[name="{to}"]').first.click()
    pg.wait_for_timeout(500)
    pg.locator("tp-yt-paper-dialog:visible").last.get_by_role("button", name="완료").click()
    pg.wait_for_timeout(1000)
    save = pg.locator("ytcp-button#save, #save").first
    save.click()
    for _ in range(60):  # 저장이 끝나면 「저장」이 다시 비활성
        if save.get_attribute("aria-disabled") == "true" or save.is_disabled():
            break
        pg.wait_for_timeout(1000)
    pg.wait_for_timeout(1500)
    return now()


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    to = "PUBLIC"
    if "--to" in sys.argv:
        to = sys.argv[sys.argv.index("--to") + 1]
        args = [a for a in args if a != to]
    res = json.load(open(RESULT, encoding="utf-8"))
    slugs = args or list(res)
    with sync_playwright() as p:
        pg = p.chromium.connect_over_cdp("http://127.0.0.1:9555").contexts[0].new_page()
        pg.on("dialog", lambda d: d.accept())
        for slug in slugs:
            now = set_visibility(pg, res[slug]["id"], to)
            res[slug]["visibility"] = to
            json.dump(res, open(RESULT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            print(f"{slug}: {res[slug]['id']} → {now}")
        pg.close()


if __name__ == "__main__":
    main()
