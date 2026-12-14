# 시연 영상 2판 — NVIDIA Auto Ontology 튜토리얼을 Ontological Studio로 따라 하기 (보완 후)

2026-11-15. 1판(`../nvidia-wwi-tutorial/`, 11-14)이 드러낸 Studio의 약점을 세 차례 고친 뒤, 같은 Wide World Importers 원천·같은 질문·같은 채점으로
다시 보여 준다. Studio 화면은 현재 빌드(`runtime/`, 0.1.2 + 보완 패치)로 새로 찍었고, **NVIDIA 쪽은 다시 돌리지 않았다** — 1판의 11-14 화면과 숫자를 그대로 쓴다
(영상에서도 NVIDIA 화면마다 「11-14 화면」 표시).

결과물: `out/nvidia-auto-ontology-튜토리얼-studio로-따라하기-2판.mp4` — 7분 39.5초(459.5 s), 1920×1080, H.264 + AAC, 자막 트랙(mov_text, kor) + 화면 자막,
`out/captions.srt`. 업로드하지 않았다.

## 다시 만들기

```bash
# 0) 원천: NVIDIA 실행 환경의 PostgreSQL(:28930) — PG 만 띄우면 된다(웹·모델은 필요 없음)
( cd /Users/uengine/worktrees/os-nvidia-backend/nvidia-backend/run && source ./env.sh && \
  "$PG_BIN/pg_ctl" -D "$NV_RUN/pgdata" -o "-p $PG_PORT -k $NV_RUN -c listen_addresses=127.0.0.1" -l "$NV_RUN/pg.log" start -w )
#    읽기 전용 계정 wwi_ro, 비밀번호 파일 /Users/uengine/worktrees/wwi-studio/wwi_ro.pass (WWI_RO_PASS_FILE 로 바꿀 수 있음)
# 1) Studio 녹화 — 반드시 새 데이터 폴더(있으면 멈춤). 데이터소스 5개 → 관계 제안 → 초안 만들기 → 그래프·정보 탭 → 질문 4개(탭마다 새 대화)
DEMO_USER_DATA=/Users/uengine/worktrees/wwi-studio/ud-v2video node record_studio.js
#    같은 폴더에서 일부만 다시: QUESTIONS_ONLY=1 [ONLY=q1en,q2]  ·  그래프 장면만: QUESTIONS_ONLY=1 GRAPH_ONLY=1
# 2) 숫자 — 측정 원자료에서 measured.json 과 slides-data.json 을 만든다(손으로 적은 숫자 없음)
python3 -I fill_slides_data.py
# 3) 슬라이드(1판과 같은 차트 모양)
CHROME_PATH=~/Library/Caches/ms-playwright/chromium_headless_shell-1254/chrome-headless-shell-mac-arm64/chrome-headless-shell node make_slides.js
# 4) 나레이션(안치윤 1PdAOcPlPTz12RwMyFVp, ElevenLabs) → 합성 → 숫자 대조
python3 gen_narration_elevenlabs.py --script narration.json --out-dir narration --env-file /Users/uengine/uengine-platform/.env
python3 build_video.py
python3 /Users/uengine/uengine-platform/.claude/skills/uengine-platform-demo/scripts/check_narration.py narration.json   # 금지 표현
python3 check_numbers.py                    # 나레이션·슬라이드의 모든 숫자 ↔ measured.json·facts.json
# 끝나면: 원천 PG 내리기(run/stop.sh 또는 pg_ctl stop), 시험 키체인 항목 지우기
security delete-generic-password -s "Ontological Studio Test ud-v2video Safe Storage"
```

녹화 해상도: 논리 1280×720, `--force-device-scale-factor=1.5` → 프레임 1920×1080(글씨 크게). 영상 시간은 나레이션 실측 길이로 정한다(정지 화면 concat,
장면 = 0.35 s + 나레이션 + 0.75 s). NVIDIA 프레임은 `capture/nvidia/`(1판에서 복사, `record_nvidia.js` 는 참고용으로만 둠).

나레이션은 화면에 실제로 나온 값(`capture/studio/facts.json`)과 측정 결과로 썼다. codex(`gpt-6-astra`)로 사본 폴더에서 윤문한 뒤 초안과 대조해
뜻이 바뀐 두 곳을 되돌렸다(장면 2: 「원천 데이터는 … 데이터베이스에서 가져왔습니다」 → 복사로 오해할 수 있어 「원천은 … 데이터베이스입니다」,
「수정 담당자는」 → 「고치는 쪽은」). 생성한 음성을 ElevenLabs 받아쓰기로 다시 읽어 숫자를 확인했고, 「삼십일 초가」가 「30일 초과」로 들리는 곳은
「삼십 초 남짓」으로 고쳐 다시 만들었다.

## 장면

| # | 시작 | 길이 s | 나레이션 s | 화면 |
|---|---|---|---|---|
| 1 | 0:00 | 19.4 | 18.3 | 슬라이드 title |
| 2 | 0:19 | 26.5 | 25.4 | 슬라이드 method(어떻게 쟀나) |
| 3 | 0:46 | 20.7 | 19.6 | 슬라이드 recap(1판의 약점 → 지금) |
| 4 | 1:07 | 18.0 | 16.9 | NVIDIA 용어·그래프 (11-14 재사용) |
| 5 | 1:25 | 14.8 | 13.7 | Studio 홈 → 데이터소스 연결 |
| 6 | 1:39 | 18.5 | 17.4 | Studio 관계 제안 (0.4초, 64개) |
| 7 | 1:58 | 26.0 | 24.9 | Studio 뷰·이력 표 20개 · 확인 못 한 후보 3개 · 감사 열 거름 |
| 8 | 2:24 | 29.8 | 28.7 | 슬라이드 relations(맞은 비율·찾은 비율 막대) |
| 9 | 2:54 | 24.8 | 23.7 | Studio 「온톨로지 초안 만들기」 계획 → 결과 |
| 10 | 3:18 | 21.1 | 20.0 | Studio 그래프 · 정보 탭 |
| 11 | 3:40 | 22.6 | 21.5 | 슬라이드 ontology(초안 vs 검토본) |
| 12 | 4:02 | 22.2 | 21.1 | NVIDIA Q1 영어(빈 결과)·한국어(128) (11-14 재사용) |
| 13 | 4:24 | 23.9 | 22.8 | Studio Q1 한국어 |
| 14 | 4:48 | 25.6 | 24.5 | Studio Q1 영어 |
| 15 | 5:14 | 25.0 | 23.9 | Studio Q2 · ROAS |
| 16 | 5:39 | 22.2 | 21.1 | 슬라이드 tutorial |
| 17 | 6:01 | 28.9 | 27.8 | 슬라이드 eval(21문항 막대) |
| 18 | 6:30 | 24.5 | 23.4 | 슬라이드 time(질문당 시간 막대 + 도구 호출) |
| 19 | 6:55 | 20.8 | 19.7 | 슬라이드 stability |
| 20 | 7:15 | 24.2 | 23.1 | 슬라이드 open(남은 일) |

## 숫자 (모두 `measured.json` ← 원자료 `/Users/uengine/worktrees/wwi-studio/`)

| 항목 | NVIDIA (11-14, 재사용) | Studio 1판 (11-14) | Studio 지금 (3회차, r3) | 원자료 |
|---|---|---|---|---|
| 조인 추론, 업무 키 69개 — 맞은 비율 / 찾은 비율 | 82.5% / 68.1% | 24.2% / 20.3% | 100% (64/64) / 92.8% | r3/join-score-r3.json |
| 「확인 못 한 후보」 | — | — | 3개, 모두 맞음 | 같은 파일 unverified |
| 관계 제안 시간 | — | — | 0.41 s (elapsed_ms 408) | 같은 파일 |
| 온톨로지 | 용어 51개 자동(승인 대기) | 검토안을 우회 순서로만 적용 | 초안 31 클래스 · 64 관계 1.9 s · 검토본 31 · 69 를 호출 한 번에 2.0 s | r3/summary-r3.json |
| Q1 (정답 588.80) | GPT-4.1: 물을 때마다 다른 오답(빈 결과·147.20·0.00·128), GPT-6.1 sol: 답 없음 / 441.60 | 영어·한국어 정답 | 검토본: 영어·한국어 정답 · 초안: 한국어 정답, 영어 부분(세전 값을 앞세움) | r3/summary-r3.json tutorial_manual · 1판 slides-data |
| 평가 세트 21문항 정답 | GPT-4.1 14 · GPT-6.1 sol 14 (한 번씩) | 12 (한 번) | 초안 16·14·16 (평균 15.3) · 검토본 16·16·15 (평균 15.7) | nvidia/judge-*.json · runB/judge-studio.json · r3/agg-*-r3.json |
| 질문당 시간(중앙값) | 9.1 s / 29.8 s | 40.7 s | 초안 16.5 s · 검토본 15.8 s (63개 답) | nvidia/answers-gpt41.json · frontier-eval23.json · runB/answers-studio.json · r3/summary-r3.json |
| 질문당 도구 호출 | — | 9.1 (11-14) → 11.8 (1회차) | 2.1 | runB/answers-studio.json · r1/metrics-draft-r1.json · r3/agg-*-r3.json |
| 멈춤 · 시간 초과 · 작업 폴더 밖 접근 | — | 멈춤 있었음(1판) | 0 · 0 · 0 (3회차 134문항, 1·2회차도 멈춤·시간 초과 0) | r3/agg-*-r3.json · r1·r2 summary |

주의: 「도구 호출 11.8 → 2.1」 의 11.8 은 11-14 가 아니라 1회차(r1) 초안 25문항 평균이다. 11-14(runB) 는 9.1번이었다 — 슬라이드는 셋 다 보여 주고,
나레이션은 「아홉 번에서 열두 번쯤 → 두 번 남짓」 이라고 말한다.
모델이 다르다: NVIDIA 는 OpenAI 모델(shim: GPT-4.1, GPT-6.1 sol), Studio 질의 에이전트는 Claude Code. 고치는 쪽은 벤치마크 DB·정답을 보지 않았고
집계 결과와 일반적인 실패 유형만 전달받았다.

## 이번 녹화에서 화면에 나온 것 (`capture/studio/facts.json`)

- 연결: 데이터소스 5개, 표 51개. 관계 제안: 「테이블 51개를 재고 값 겹침을 100번 확인했습니다 · 0.4초」, 64개 모두 체크, 뷰·이력 표 20개,
  확인 못 한 후보 3개(체크 안 됨, specialdeals 의 빈 열 3개), 거른 후보 119개.
- 초안: 「클래스 31개 · 관계 64개 · 뺀 표 20개」 → 「클래스 31개 · 관계 64개를 만들고 발행함」 1.97 s, 「검토 대기(미인증)」. 스키마 이름은 화면 기본값
  「application · purchasing · sales · warehouse · website 초안」. API 로 다시 읽으니 31개 클래스 모두 설명·동의어 있음, certified=false.
- Q1 한국어 19.2 s / 영어 18.6 s: 둘 다 「세전 $512.00, 세금 포함 $588.80」 — 두 값을 이름 붙여 내놓고 세전 값을 먼저 말함
  (예상: 한국어 정답·영어 부분 정답. 화면에서는 두 언어의 답 모양이 같았다).
- Q2 30.8 s: Air cushion machine (Blue) 매출 1위, 고객 수 1위는 다른 품목. ROAS 19.2 s: 광고비 없음 → 답할 수 없음, 같은 달 매출 4,544.00(세전)·5,225.60 제시.

## 남은 화면 결함 (영상에 보임)

- 거른 후보 표의 첫 칸(대상 열)이 좁게 눌려 글자가 세로로 쌓인다(장면 7 끝 프레임).
- 초안을 만든 뒤 계획 표가 다시 계산돼 「클래스 0개 · 관계 0개」·「이미 있음」 으로 바뀐다 — 혼동을 피하려고 그 프레임은 영상에서 뺐다(결과 문구 프레임만 씀).
