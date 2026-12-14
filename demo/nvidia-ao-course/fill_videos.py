#!/usr/bin/env python3
"""업로드가 끝난 뒤: 유튜브 ID 를 교재의 videos.json 에 채우고 교재를 다시 빌드한다(커밋·푸시는 하지 않는다).

    python3 ~/.claude/skills/tutorial-video-studio/scripts/yt/upload.py --manifest out/videos.json --unlisted   # → out/results.json
    python3 ~/.claude/skills/tutorial-video-studio/scripts/check_youtube_ids.py out/results.json
    python3 fill_videos.py out/results.json        # tools/industry-docs/nvidia-auto-ontology/videos.json · docs/ 다시 빌드

results.json 이 없을 때(업로드 전)는 --pending 으로 id 가 빈 자리표시를 만든다 — 빌드는 HTML 주석만 남긴다.
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.environ.get("SITE_DIR", "/Users/uengine/worktrees/site-nvidia-ao")
VJ = os.path.join(SITE, "tools", "industry-docs", "nvidia-auto-ontology", "videos.json")


def mmss(sec):
    return f"{int(sec // 60)}:{int(round(sec % 60)):02d}"


def main():
    manifest = json.load(open(os.path.join(HERE, "out", "videos.json"), encoding="utf-8"))
    lens = {v["key"]: mmss(v["seconds"]) for v in manifest["videos"]}
    if sys.argv[1:] == ["--pending"]:
        data = {k: {"id": "", "len": l} for k, l in lens.items()}
    else:
        res = json.load(open(sys.argv[1], encoding="utf-8"))
        data = {k: {"id": res[k]["id"], "len": lens[k]} for k in lens if k in res and res[k].get("id")}
        missing = [k for k in lens if k not in data]
        if missing:
            print("아직 ID 가 없는 장:", missing)
            data.update({k: {"id": "", "len": lens[k]} for k in missing})
    json.dump(data, open(VJ, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    subprocess.run([sys.executable, os.path.join(SITE, "tools", "industry-docs", "build.py"), "nvidia-auto-ontology"], check=True, cwd=SITE)
    print(f"{VJ} — {sum(1 for v in data.values() if v['id'])}/{len(data)}편 ID")


if __name__ == "__main__":
    main()
