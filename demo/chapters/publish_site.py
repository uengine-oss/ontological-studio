#!/usr/bin/env python3
"""올린 영상을 홈페이지 튜토리얼에 넣고 바로 커밋·푸시한다.

    python3 publish_site.py <홈페이지 worktree> <slug> [...]          (--en: 영문 튜토리얼, videos-en.json)

out/youtube.json 의 id·길이를 <worktree>/tools/os-docs/videos.json 에 옮기고 튜토리얼을 다시 빌드한 뒤,
장마다 커밋 하나로 origin/main 에 올린다. worktree 는 origin/main 에서 만든 것(로컬 checkout 은 쓰지 않는다).
"""
import json
import os
import subprocess
import sys

import build


def git(wt, *args, check=True):
    return subprocess.run(["git", "-C", wt, *args], check=check, capture_output=True, text=True)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    wt, slugs = args[0], args[1:]
    res = json.load(open(os.path.join(build.OUT, "youtube.json"), encoding="utf-8"))
    vfile = os.path.join(wt, "tools", "os-docs", "videos-en.json" if build.EN else "videos.json")
    for slug in slugs:
        git(wt, "fetch", "-q", "origin")
        git(wt, "rebase", "-q", "origin/main")
        videos = json.load(open(vfile, encoding="utf-8")) if os.path.exists(vfile) else {}
        videos[slug] = {"id": res[slug]["id"], "len": res[slug]["len"]}
        order = [s for s, _ in build.chapters()]
        videos = dict(sorted(videos.items(), key=lambda kv: order.index(kv[0])))
        with open(vfile, "w", encoding="utf-8") as f:
            json.dump(videos, f, ensure_ascii=False, indent=1)
            f.write("\n")
        subprocess.run([sys.executable, os.path.join(wt, "tools", "os-docs", "build.py"), *(["en"] if build.EN else [])],
                       check=True, capture_output=True)
        git(wt, "add", "tools/os-docs", "en/docs/ontological-studio" if build.EN else "docs/ontological-studio")
        info = build.chapter_info(slug)
        head = (f"Tutorial (EN) chapter {info['no']} video: {info['title']} (youtu.be/{res[slug]['id']})" if build.EN else
                f"튜토리얼 {info['no']}장 영상: {info['title']} (youtu.be/{res[slug]['id']})")
        msg = head + "\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
        git(wt, "commit", "-q", "-m", msg)
        for _ in range(3):
            if git(wt, "push", "-q", "origin", "HEAD:main", check=False).returncode == 0:
                break
            git(wt, "fetch", "-q", "origin")
            git(wt, "rebase", "-q", "origin/main")
        else:
            raise SystemExit(f"push failed: {slug}")
        print(f"{slug}: {git(wt, 'log', '--oneline', '-1').stdout.strip()}")


if __name__ == "__main__":
    main()
