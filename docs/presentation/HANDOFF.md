# 발표 자료 작업 인수인계 (2026-12-16 기준)

Ontological Studio 소개 발표(대본 + HTML 슬라이드 + 시연 시나리오) 작업을 다른 PC의 Claude Code 세션에서 이어 가기 위한 문서입니다. 새 세션에서는 아래 「새 세션 시작 프롬프트」를 그대로 붙여 넣으세요.

## 1. 원본은 아티팩트

| 항목 | 값 |
|---|---|
| 아티팩트 | 「Ontological Studio 소개 발표」 https://claude.ai/artifact/BSajjLWqEPHi9PGemvynti |
| slug | `548dc597-94f5-40a8-91de-bd730b650e5b` (공개 범위: 소유자만) |
| 형식 | Claude 아티팩트 「Slides」 유형. `project/deck.json`(순서·섹션·글꼴), `project/deck.css`, `project/slides/<id>.html` 23장 |
| 마지막 확인 버전 | `1797428761-6b44` |

- 아티팩트가 최신 원본입니다. 사용자가 편집기에서 직접 고치기도 하므로(표지·21장 이미지 등), 수정 전에는 항상 `get_artifact` → `list_files` → `read_file`로 최신 버전을 다시 읽고 그 위에서 고칩니다.
- 한 파일 수정은 `edit_version`(path 지정), 여러 파일은 `publish_files`(mode `patch`, base_version = 최신 버전).
- 슬라이드 하나 = `<section>` + 발표 노트 `<aside>` + 손으로 적은 쪽 번호 `<p class="pg">NN</p>`. 장을 넣거나 빼면 뒤쪽 쪽 번호를 모두 다시 매깁니다.
- 슬라이드 뷰어는 `<li>`의 font-size를 무시합니다. 크기는 `<ul>`에 지정합니다.
- 아티팩트 댓글 처리 흐름: `read_comments` → 수정 → `reply_comment` → `resolve_comment`.

## 2. 이 폴더 구성

| 경로 | 내용 |
|---|---|
| `source/project/` | 아티팩트 원본 사본(버전 `1797428761-6b44`). 로컬 렌더링·빌드용 |
| `index.html`, `script.ko.md` | 오프라인 발표용 HTML(←/→, N 대본, F 전체 화면)과 대본. `tools/build_local.py`로 재생성 |
| `fonts/`, `img/` | G마켓 산스·Freesentation 웹 글꼴, 스크린샷·표지 배경·로고 |
| `tools/render.js` | 슬라이드를 1920×1080 PNG로 렌더링하고 넘침을 검사(`tools/shots/`, git 제외) |
| `tools/build_local.py` | `source/project` → `index.html`, `script.ko.md` |
| `demo-scenario.ko.md` | 시연 진행 순서·입력 문장·대응 (13장 시작하기 → 14장 시연 → 15장 활용) |
| `demo-kit/` | 시연 자료: 실습 문서, 골든 퀘스천·정답표, 예제 DB(sample.sql·services.sql·fabric.cypher) |
| `pptx-animation-prompt.md` | PPT로 내보낸 파일에 등장 애니메이션을 덧붙이는 프롬프트 |

### 도구 실행

```bash
# 저장소 루트에서
npm install                     # node_modules/playwright-core 필요
npx playwright install chromium # 또는 CHROME_PATH=<크롬 실행 파일> 지정
node docs/presentation/tools/render.js              # 전체
node docs/presentation/tools/render.js easy-start   # 특정 슬라이드
python3 docs/presentation/tools/build_local.py      # index.html·script.ko.md 재생성
```

아티팩트에서 받은 최신 파일을 `source/project/`에 덮어쓴 뒤 실행합니다. 사용자가 편집기에서 넣은 이미지(`/_blob/5999…`, `/_blob/8297…`, `/_blob/fd66…`)는 로컬에 없어 렌더링에서 빈칸으로 나옵니다.

## 3. 덱 구성 (23장)

| 섹션 | 장 |
|---|---|
| 시장의 흐름(제언) | 1 표지 · 2 trend-shift · 3 trend-gap · 4 trend-cause · 5 trend-market |
| 의도와 역할 | 6 intent · 7 role-layer · 8 product-family |
| 주요 기능 | 9 f-build · 10 f-connect · 11 f-ask · 12 f-act · 13 easy-start(시작하기) · 14 demo |
| 활용 | 15 use-cases · 16 use-telecom |
| 차별점과 실측 | 17 adv-why · 18 adv-proof |
| 도입 전/후 | 19 ba-split · 20 cmp-numbers |
| 앞으로의 변화 | 21 future-roadmap(Studio·Platform 두 카드) · 22 future-vision · 23 close |

스타일: ~/지능형용접공정최적화_MultiAIAgent_개념설명.pptx를 따름(보라 #67519E, 제목 G마켓 산스, 본문 Freesentation, 오른쪽 위 uEngine 로고, 왼쪽 아래 섹션 이름 + 오른쪽 아래 쪽 번호).

## 4. 지금까지 결정된 것 (사용자 지시)

- 대본·화면 문구는 업무용 한자어(실행·수정·삭제), 구어체(돌리기·고치기) 금지. 최종 답변은 한국어.
- 「역으로 질문하는 부분」, 「현재 한계」 장은 넣지 않음. 시연 시간(15분)은 말하지 않음. 홈페이지 같은 문구 지양.
- 표지 키커: 「AI 에이전트를 위한 온톨로지 제작 도구」(「제품 소개」, 「…플랫폼」은 Ontologic Platform과 겹쳐 제외).
- 21장 로드맵: Studio(지금)·Platform(확장) 두 카드만. 엔진(Ontological DB)은 「고도화」로 표시하지 않음.
- 13장: 설치 설명이 아니라 「얼마나 간단하게 시작하는지」를 강조. 제목 「온톨로지, 전문가 없이 문서 한 장으로 시작합니다」.
- 윤문은 https://github.com/epoko77-ai/im-not-ai (`python3 -I prepare_monolith_input.py`, `verify_gates.py --before A --after B --genre report`) 기준으로 함.
- 제목 글꼴 이름은 **「Gmarket Sans TTF」**(영문). 한글 이름 「G마켓 산스 TTF」는 슬라이드 유형이 거부해(글꼴 이름 규칙 `/^[A-Za-z][A-Za-z0-9 _-]…/`) PPT 내보내기에서 Noto Sans KR로 바뀜.
- PPT 내보내기는 애니메이션·전환을 쓰지 않음(export.js에 `<p:timing>` 없음). 애니메이션이 필요하면 아티팩트 Present, 웹 페이지 내보내기, 또는 `pptx-animation-prompt.md`로 후처리.

## 5. 확인을 기다리는 것

- PPT를 다시 내보내 제목이 G마켓 산스로 나오는지 (사용자 확인 대기). 본문 Freesentation도 Mac 설치 이름이 다르면 같은 방식으로 맞춰야 함.
- 6장의 「시작 조건」 칩이 13장과 겹침 → 뺄지 제안해 둠.
- 표지·21장 여백 이미지: 사용자가 생성해 편집기에서 넣는 중. 21장용 프롬프트에서 노트북·서버를 뺄지 제안해 둠.

## 6. 새 세션 시작 프롬프트

```
docs/presentation/HANDOFF.md를 읽고 Ontological Studio 소개 발표 작업을 이어서 해줘.
원본은 아티팩트(slug 548dc597-94f5-40a8-91de-bd730b650e5b)이고, 고치기 전에는 항상 최신 버전을 다시 읽어.
로컬 렌더링 확인은 docs/presentation/tools/render.js, 오프라인 사본은 tools/build_local.py로 만들어.
답변은 한국어로, 화면 문구는 업무용 한자어로 써.
```
