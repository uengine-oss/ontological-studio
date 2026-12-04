# 촬영 안내 — 「위험물 관리 법률」 소개 영상

무엇을 찍는지는 `scenario.md`(장면 S01~S21, §5 의 문장은 글자 그대로 쓴다), 어떻게 찍는지는 이 문서.

## 틀

- `lib.js` — `Rec`: Xvfb 화면 전체를 `capture/<stage>/raw.mp4` 로 찍고, `marks.jsonl`(scene·lapse/real·cut/uncut·end)과 `facts.json` 을 남긴다.
  보이는 커서로 누르고(`rec.click(page, locator)`) 타이핑한다(`rec.type(page, locator, text, {delay})`).
  `rec.launchStudio(userData)` → `{app, shell}`(홈 화면 = shell), `rec.openCard(제목, 주소 조각)` → 그 탭의 Page, `rec.launchWeb(url, {cookies})` → Platform.
- `bash run.sh <script.js> [인자]` — Xvfb(:95, `DEMO_DISPLAY` 로 바꿈)를 띄우고 실행.
- `python3 toframes.py <stage>` — raw.mp4 → `f/*.jpg` + `frames.jsonl` (합성 `build_video.py` 가 읽는다).
- 참고 스크립트(같은 화면을 예전에 찍은 것 — 선택자가 대부분 그대로다):
  - `~/ontologic-platform/demo/telecom-promo/rec-studio-setup.mjs`(데이터소스·시스템 등록), `rec-studio-build.mjs`(구축 브리프·구축),
    `rec-studio-use.mjs`(질의·액션·코드 앱 프롬프트·생성), `rec-studio-app.mjs`(발행 대화상자), `rec-platform.mjs`(Platform) — 웹 판(:27080)을 찍은 것.
  - `~/ontological-studio/demo/telecom-agents/record.js`(데스크톱 앱의 탭·Agent 만들기·코드 앱·승인 창), `demo/doc-build-ask/record.js`(문서 올리기·파일 보기).
- 화면 소스: Studio 화면 `sources/ontology-studio/frontend/src/` + 덧씌운 것 `overlay/studio-frontend/src/lite/`, 홈 `src/renderer/shell/`, Platform `~/ontologic-platform/web/src/`.

## 데이터와 서비스

- Studio 데이터 폴더: `~/.local/share/ontological-demo/hazmat-law/studio` (`DEMO_USER_DATA`). 이 폴더만 쓴다.
  장면 묶음을 찍기 **전에** 앱이 꺼진 상태에서 `cp -a studio studio.before-<stage>` 로 복사해 두고, 다시 찍을 때는 그 복사본으로 되돌린다
  (앱이 떠 있는 동안에는 복사하지 않는다 — PostgreSQL 이 돌고 있다).
- 이 프로젝트는 **문서만** 쓴다 — 데이터소스·업무 시스템은 등록하지 않는다(사용자 결정).
- 법령 본문: `~/hoseo/법규/*/*.txt` 19개. 인허가증 스캔본(사용자 제공): `example/permits/*.png`.

## 지킬 것

1. **실제 실행만.** 화면을 꾸미거나 DOM 을 고쳐 결과를 만들지 않는다(커서·기다림 표시 숨기기 정도만). 에이전트(구축·질의·코드 앱)는 실제 Claude Code 로 돈다.
2. 장면마다 `rec.scene('Sxx', 제목)` 으로 시작, 묶음 끝에 `rec.end()`. 에이전트가 일하는 구간은 `rec.lapse()`~`rec.real()`, 버릴 구간은 `rec.cut()`~`rec.uncut()`.
   시작 클릭과 완료 화면은 실속도로 남기고, 결과 화면은 읽을 수 있게 3~4초 머문다.
3. 장면마다 화면이 말한 값(이름·건수·번호·걸린 초·답의 글)을 `rec.fact(key, value)` 로 남긴다 — 나레이션은 이 값만 쓴다. 답·보고의 글은 통째로(잘라도 3000자).
4. 검증: 시나리오의 「검증」이 화면에 없으면 `rec.fail(page, 이유)` — 통과하지 못한 촬영은 쓰지 않는다. 찍은 뒤 `toframes.py` 로 풀고,
   장면마다 프레임 서너 장을 직접 열어(Read 로 jpg) 커서·글자·잘림·오류 토스트를 눈으로 확인한다.
5. 비밀번호·토큰은 `type=password` 입력란에만, `delay: 0`. facts·로그에 값을 쓰지 않는다.
6. 이 PC 의 다른 서비스는 건드리지 않는다: 운영 Studio(:27080)·Platform(:29080)·Supabase(:54321~)·Vault·Process GPT·Docker 컨테이너. `pkill -f node`/`kill -9` 금지 — 내 프로세스는 PID 로만 끝낸다.
   촬영이 끝나면 내가 띄운 Electron·Xvfb·ffmpeg 가 남지 않았는지 확인한다.
7. Studio·Platform 저장소의 제품 코드는 고치지 않는다(`demo/hazmat-law/` 안의 스크립트만 쓴다). 화면이 기대와 다르면 스크립트를 화면에 맞추고, 제품 결함이면 고치지 말고 보고한다.
8. 한 묶음이 길어도(구축 30분 등) 중간에 끊지 않는다. 실패하면 원인을 고쳐 복사본에서 다시 찍는다. 같은 원인으로 세 번 실패하면 멈추고 보고한다.

## 보고 (끝날 때)

- 찍은 stage 이름과 장면별 길이(실속도/빨리 보기 초), `facts.json` 의 핵심 값, 눈으로 확인한 프레임에서 본 것.
- 시나리오와 달라진 점(라벨·순서·문장), 다시 찍은 횟수와 이유, 제품에서 발견한 문제.
- 다음 묶음이 알아야 할 상태(프로젝트 id, 세션, 앱 id, 열려 있던 탭 등)와 만들어 둔 복사본 이름.
