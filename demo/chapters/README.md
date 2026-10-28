# 튜토리얼 장별 영상

홈페이지 튜토리얼(uengine.org/docs/ontological-studio, 원문은 홈페이지 저장소 `tools/os-docs/src/*.md`)의 장마다
영상 한 편(0~21장, 부록 제외). 나레이션은 안치윤(ElevenLabs), 자막은 영상에 입히고 `.srt` 도 따로 낸다.
유튜브 uEngine 채널 재생목록 「Ontological Studio 튜토리얼」 https://www.youtube.com/playlist?list=PLe1ESnWKzd-s (공개),
튜토리얼 각 장 요약 아래에 들어간다(홈페이지 `tools/os-docs/videos.json`).

```bash
bash prepare.sh                                  # 튜토리얼 원문·그림 → capture/site (홈페이지 origin/main)
DEMO_USER_DATA=<새 폴더> node capture.js            # 포털에서 장별 Cypher 를 실행한 화면 → capture/q
python3 build.py --frames <slug>                 # 장면 그림만 → capture/preview/<slug> (나레이션 없이 확인)
python3 build.py <slug> [...] | all              # 나레이션 + 영상 → out/<NN>-<slug>.mp4 · .srt · .json
```

`capture.js` 는 개발 실행(`electron .`, runtime/)으로 돈다 — `npm run build:runtime` 이 최신이어야 한다.
1장 화면(부팅·홈·릴리스 페이지)은 `capture_install.js` 와 `build.py` 의 `cap:` 그림.

올리기 — YouTube Studio 에 로그인한 Chrome(따로 둔 프로필 `capture/yt-profile`, 원격 디버깅 9555)에 붙어서:

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --user-data-dir=capture/yt-profile \
  --remote-debugging-port=9555 https://studio.youtube.com     # 로그인은 사람이
python3 build.py --upload                         # out/upload/<제목>.mp4 · 썸네일(제목 카드) · youtube.md
python3 yt_upload.py <slug>                       # 공개 · 아동용 아님 · 재생목록 → out/youtube.json
python3 publish_site.py <홈페이지 worktree> <slug>  # videos.json · 튜토리얼 빌드 · 장마다 커밋·푸시
python3 yt_reorder.py                             # 재생목록을 장 순서로
```

## 대본 쓰는 법 — `scripts/<slug>.json`

형식은 `build.py` 맨 위 설명, 본보기는 `scripts/cypher-basics.json`(7장, 2분 51초).

- **내용은 튜토리얼 원문 그대로.** 원문에 없는 기능·수치를 지어내지 않는다. 값(건수·이름)은 원문과 `capture/q/index.json`
  (실제 실행 결과의 행 수)에 맞춘다. 원문의 「따라 하기」 순서를 따라가고, 확인 문제가 있으면 문제 슬라이드(`"hold": 4`) 뒤에 정답.
- **길이**: 한 편 2~4분. 나레이션은 초당 약 8.5자 — 3분이면 1,500자 안팎. 장면은 1~3문장(40~110자), 장면당 그림 1~2장
  (그림은 장면 길이를 고르게 나눠 바뀌므로, 문장 순서를 그림 순서에 맞춘다).
- **처음과 끝**: 첫 장면은 `"@title"` — "N 장, 제목입니다. 이 장에서 할 일" (번호는 "칠 장"처럼 읽는 말로 쓰고 `say` 에
  `"칠 장": "7장"`). 끝 장면은 `"@next"` — "다음 장에서는 …" 한 문장.
- **말투**: 대학생에게 설명하듯 쉽고 또박또박. "~합니다/~하세요". 한 문장 60자 안쪽이 자막에 좋다.
- **읽는 말과 자막**: 나레이션은 소리 나는 대로 한글로 쓴다 — 사이퍼, 매치, 에이피아이, 이알피, 선전 골드라인 피씨비.
  자막은 `say`(장별)와 `build.py` 의 `SAY`(공통)로 바꿔 쓴다. 흔한 낱말 속에 들어갈 수 있는 짧은 말(예: "인", "뷰")은
  `say` 에 넣지 말고 "인 연산자"처럼 앞뒤를 붙여 넣는다. PO-001 같은 번호는 되도록 읽지 않는다("첫 발주").
- **그림 고르기** — 실제 화면이 먼저, 슬라이드는 개념·표·코드에만:
  - `q:<slug>#<n>` / `:edit` / `:full` / `:edit-full` — 그 장의 n번째 ```` ```cypher ```` 블록(0부터, 원문 순서)을 포털에서 실행한
    화면. 어느 블록이 찍혔는지는 `capture/q/index.json`.
  - `tut:<이름>` — 원문이 쓰는 그림 `img/<이름>.webp` (`capture/site/docs/ontological-studio/img/`)
  - `img:<경로>` — 홈페이지 개념도 (`capture/site/images/ontological-studio/os-concept-*.webp`, `…/ontological-db/odb-concept-*.webp` 등)
  - `demo:<폴더>:<장면>` — 시연 녹화(`../doc-build-ask`, `../golden-command-action`, `../app-actions`, `../ontology-app`)의
    장면 마지막 프레임. 장면마다 무엇이 보이는지는 그 폴더의 `narration.json`, 그림은 `capture/frames.json`.
  - `{"slide": {"title", "md"}}` — 표 8행, 코드 10줄 안쪽. 넘치면 `--frames` 가 「슬라이드가 넘침」을 알린다.
- **확인**: `python3 build.py --frames <slug>` 로 그린 `capture/preview/<slug>/*.png` 를 열어 본다.
