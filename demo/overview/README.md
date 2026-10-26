# 시연 영상 — Ontological Studio 한눈에 보기 (3분 26초)

홈페이지 제품 페이지의 주 영상. 기능 전체를 21장면으로 훑는다. 새로 녹화하지 않고, 이미 실제 실행으로 찍은 화면을 쓴다:

- `capture/tut/` — 튜토리얼 사이트(uengine-new.github.io `docs/ontological-studio`)를 만들며 패키지 앱(0.1)에서 찍은 화면(낮 테마)
- `../doc-build-ask`, `../golden-command-action`, `../app-actions` 의 capture — 각 시연 녹화의 장면 마지막 프레임(밤 테마)
- `capture/img/` — 홈페이지 개념도, `capture/ol-mark.png` — `src/renderer/brand-mark.svg` 를 그린 것

```bash
python3 gen_narration_elevenlabs.py --script narration.json --out-dir narration --env-file /Users/uengine/uengine-platform/.env
python3 build_video.py     # → out/ontological-studio-한눈에-보기.mp4 + captions.srt
```

장면별 그림은 `narration.json` 의 `images` 가 정한다(`tut:` · `demo:<폴더>:<장면>` · `img:` · `@title`/`@end`). 장면 길이는 나레이션 실측.
`out/youtube.txt` 에 제목·설명·챕터.
