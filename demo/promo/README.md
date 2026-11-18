# 홍보 영상 — Ontological Studio 소개 (약 7분, 자막만)

관심 고객에게 제품의 목적과 기능을 한 편으로 보여 주는 영상. 온톨로지(잇기 · 구축 · 질의)에 비중을 두고,
액션은 「이미 있는 시스템과 에이전트를 온톨로지의 행위로 엮는 오케스트레이션」으로 소개한다. 나레이션 없이
화면에 자막을 입히고 `.srt` 도 영상에 넣는다. 화면은 전부 설치 빌드(패키지 앱)의 실제 실행이다.

| 장 | 그림 출처 |
|---|---|
| 왜 온톨로지인가 | 슬라이드 (`script.json`) |
| 설치와 시작 · 데이터 패브릭 · 근거가 보이는 답 | `record.js` — 첫 실행, 홈, 데이터소스, 가상 그래프, 포털(Cypher · 그래프 · EXPLAIN FABRIC · 자연어), 질의·액션 |
| 온톨로지 구축 · 질의 | `../doc-build-ask` 녹화 |
| 액션 | `../golden-command-action` 녹화 |
| 온톨로지 앱 | `../ontology-app` · `../app-actions` 녹화 |

```bash
npx electron-builder --linux dir --config electron-builder.yml       # 설치 빌드 → dist/linux-unpacked (macOS: npm run pack)
export DEMO_APP=$PWD/dist/linux-unpacked/ontology-studio-lite DEMO_SCALE=1.5   # 1280×720 화면을 1920×1080 으로 찍는다
# 녹화마다 새 데이터 폴더. doc-build-ask 는 그 폴더에 studio.env 가 있어야 한다 (resources/studio.env.example)
DEMO_USER_DATA=<새 폴더> node demo/promo/record.js        # 화면이 없는 Linux: xvfb-run -a -s "-screen 0 1920x1080x24" node …
DEMO_USER_DATA=<새 폴더> node demo/doc-build-ask/record.js   # golden-command-action · app-actions · ontology-app 도 같은 식으로
python3 demo/promo/build_video.py --frames                # 장면마다 첫 그림 → out/preview/ (확인용)
python3 demo/promo/build_video.py                         # → out/ontological-studio-소개.mp4 · captions.srt · chapters.txt
```

장면의 길이는 자막을 읽는 시간(초당 약 7자)으로 정하고, 에이전트가 일하는 구간은 「실제 m:ss → ×N 빨리 보기」로 넘긴다.
`out/chapters.txt` 는 유튜브 설명에 붙일 챕터 목록이다.
