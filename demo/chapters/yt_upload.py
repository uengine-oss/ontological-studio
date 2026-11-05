#!/usr/bin/env python3
"""장별 영상을 유튜브에 올린다 — YouTube Studio 를 띄운 Chrome 에 원격 디버깅(9555)으로 붙어서.

    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --user-data-dir=capture/yt-profile \\
        --remote-debugging-port=9555 https://studio.youtube.com          # 따로 둔 프로필, 한 번 로그인
    python3 build.py --upload                     # out/upload/<제목>.mp4 · 썸네일(제목 카드)
    python3 yt_upload.py cypher-basics [...]      # 공개 · 구독자 알림 끔 · 재생목록에 추가
    python3 yt_upload.py --unlisted …             # 일부 공개로 — 다 올린 뒤 yt_visibility.py 로 한꺼번에 공개

결과는 out/youtube.json {slug: {"id", "len", "title"}} — 홈페이지 tools/os-docs/videos.json 이 이것을 쓴다.
9333 은 이 PC 의 다른 Chrome 이 쓰므로 쓰지 않는다.
"""
import json
import os
import re
import sys

from playwright.sync_api import sync_playwright

import build

CDP = "http://127.0.0.1:9555"
CHANNEL = "UCWXNEfACspVtCa-hyYBC76g"  # uEngine
PLAYLIST = "Ontological Studio Tutorial" if build.EN else "Ontological Studio 튜토리얼"
RESULT = os.path.join(build.OUT, "youtube.json")
VISIBILITY = "UNLISTED" if "--unlisted" in sys.argv else "PUBLIC"
SHOTS = os.path.join(build.HERE, "capture", "yt")


def files(slug):
    info = build.chapter_info(slug)
    base = os.path.join(build.OUT, f"{info['no']:02d}-{slug}")
    meta = json.load(open(base + ".json", encoding="utf-8"))
    sheet = open(os.path.join(build.OUT, "youtube.md"), encoding="utf-8").read()
    title = build.youtube_title(info)
    desc = re.search(r"## " + re.escape(title) + r"\n.*?```\n(.*?)```", sheet, re.S).group(1).strip()
    return info, title, desc, os.path.join(build.OUT, "upload", title + ".mp4"), base + ".jpg", meta["seconds"]


def upload(pg, slug):
    info, title, desc, mp4, thumb, sec = files(slug)
    os.makedirs(SHOTS, exist_ok=True)
    shot = lambda name: pg.screenshot(path=os.path.join(SHOTS, f"{slug}-{name}.png"))
    pg.goto(f"https://studio.youtube.com/channel/{CHANNEL}/videos/upload?d=ud", wait_until="domcontentloaded")
    pg.locator("input[type=file]").first.set_input_files(mp4, timeout=60000)
    title_box = pg.locator("#title-textarea [contenteditable=true]").first
    title_box.wait_for(timeout=120000)
    pg.wait_for_timeout(1500)
    title_box.click(); pg.keyboard.press("Meta+A"); pg.keyboard.type(title)
    desc_box = pg.locator("#description-textarea [contenteditable=true]").first
    desc_box.click(); pg.keyboard.press("Meta+A"); pg.keyboard.type(desc)
    # 썸네일: 제목 카드 (채널이 맞춤 썸네일을 못 쓰면 건너뛴다)
    try:
        pg.locator("input#file-loader").first.set_input_files(thumb, timeout=5000)
        pg.wait_for_timeout(2000)
    except Exception as e:  # noqa: BLE001
        print(f"  썸네일 건너뜀: {str(e)[:80]}")
    # 재생목록
    pg.locator("ytcp-video-metadata-playlists ytcp-dropdown-trigger").first.click()
    dlg = pg.locator("ytcp-playlist-dialog tp-yt-paper-dialog:visible, ytcp-playlist-dialog:visible").first
    dlg.get_by_text(PLAYLIST, exact=True).first.click()
    pg.wait_for_timeout(500)
    dlg.get_by_role("button", name="완료").click()
    pg.wait_for_timeout(800)
    # 아동용 아님, 구독자 알림 끔(자세히 보기 안)
    pg.locator('tp-yt-paper-radio-button[name="VIDEO_MADE_FOR_KIDS_NOT_MFK"]').click()
    pg.locator("#toggle-button").first.click()
    pg.wait_for_timeout(800)
    # 구독자 알림 — 21편을 한꺼번에 올리므로 끈다 (지금 Studio 업로드 창에는 이 칸이 없다)
    notify = pg.locator("#notify-subscribers").first
    if notify.count():
        if notify.get_attribute("aria-checked") == "true":
            notify.click()
            pg.wait_for_timeout(400)
        print(f"  구독자 알림: {notify.get_attribute('aria-checked')}")
    else:
        print("  구독자 알림 칸 없음")
    shot("1-details")
    for _ in range(3):
        pg.locator("#next-button").click()
        pg.wait_for_timeout(1500)
    pg.locator(f'tp-yt-paper-radio-button[name="{VISIBILITY}"]').click()
    pg.wait_for_timeout(800)
    url = pg.locator("ytcp-video-info a, .video-url-fadeable a").first.get_attribute("href")
    vid = re.search(r"(?:youtu\.be/|v=)([\w-]{11})", url).group(1)
    shot("2-visibility")
    # 업로드가 끝나야 「게시」를 누를 수 있다
    done = pg.locator("#done-button")
    for _ in range(600):
        if done.get_attribute("aria-disabled") != "true":
            break
        pg.wait_for_timeout(1000)
    done.click()
    pg.wait_for_timeout(4000)
    shot("3-published")
    # 「동영상 게시됨」 또는 「동영상 처리 중」(SD 처리가 끝나면 공개된다) 안내 — 맨 위 창의 닫기
    for _ in range(30):
        notice = [d for d in pg.locator("tp-yt-paper-dialog:visible").all()
                  if d.inner_text().startswith(("동영상 처리 중", "동영상 게시됨"))]
        if notice:
            notice[0].get_by_role("button", name="닫기", exact=True).last.click()
            break
        pg.wait_for_timeout(1000)
    res = json.load(open(RESULT, encoding="utf-8")) if os.path.exists(RESULT) else {}
    res[slug] = {"id": vid, "len": f"{int(sec // 60)}:{int(sec % 60):02d}", "title": title, "visibility": VISIBILITY}
    json.dump(res, open(RESULT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{slug}: https://youtu.be/{vid}")


def main():
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(CDP)
        # a tab of our own: the Chrome is shared with other uploads, whose tabs we leave alone
        pg = browser.contexts[0].new_page()
        pg.on("dialog", lambda d: d.accept())  # 「페이지를 나가시겠습니까?」
        try:
            for slug in [a for a in sys.argv[1:] if not a.startswith("--")]:
                upload(pg, slug)
        finally:
            pg.close()


if __name__ == "__main__":
    main()
