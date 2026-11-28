# 시연 영상 — NVIDIA Auto Ontology 튜토리얼을 Ontological Studio로 따라 하기

2026-11-14. NVIDIA Auto Ontology README의 Quickstart(Wide World Importers)를 같은 PostgreSQL 원천에 두 제품을 붙여
한 단계씩 따라 하고 비교한다. 화면은 실제 실행 중에 찍었고, 영상 시간은 나레이션 길이로 정했다(벽시계 녹화가 아님).
결과물: `out/nvidia-auto-ontology-튜토리얼-studio로-따라하기.mp4` (6분 31초, 1920×1080, 자막 트랙 포함).

## 다시 만들기

```bash
# 0) 원천: NVIDIA 실행 환경의 PostgreSQL(:28930)에 auto-ontology-eval 의 seed_wwi.py 로 넣은 wideworldimporters
#    + 읽기 전용 계정 wwi_ro(비밀번호 파일 WWI_RO_PASS_FILE). NVIDIA 쪽은 os-nvidia-backend/nvidia-backend/run/start.sh
# 1) Studio 쪽 — 새 데이터 폴더. 데이터소스 5개 → 관계 제안 → 검토안 적용(review/build_b.py) → 질문 4개(질문마다 새 대화)
DEMO_USER_DATA=<새 폴더> node record_studio.js            # QUESTIONS_ONLY=1 이면 같은 폴더에서 질문 장면만 다시
# 2) NVIDIA 쪽 — 연결·컴파일·용어·그래프·Chat 질문 4개 (CHROME_PATH 에 Chrome for Testing)
CHROME_PATH=<chrome> node record_nvidia.js
# 3) 슬라이드 — 숫자는 slides-data.json 에서만 온다
CHROME_PATH=<chrome> node make_slides.js
# 4) 나레이션(안치윤, ElevenLabs) → 합성
python3 gen_narration_elevenlabs.py --script narration.json --out-dir narration --env-file /Users/uengine/uengine-platform/.env
python3 build_video.py
```

나레이션은 화면에 실제로 나온 값(`capture/*/facts.json`)과 측정 결과로 썼고, codex(gpt-6-astra)로 윤문한 뒤 뜻이 바뀐 두 곳을 손으로 되돌렸다.
측정 스크립트와 원자료는 `/Users/uengine/worktrees/wwi-studio/`(scripts/, data/, runA/, runB/, nvidia/).

## 결과 요약

| 항목 | NVIDIA Auto Ontology 1.2.0 | Ontological Studio 0.1.2 (+feat/graph-editing) |
|---|---|---|
| 연결 | 연결 문자열 1개, 적재 28.2 s + 의미 컴파일 205.9 s | 데이터소스 5개(스키마별), 0.4 s, 행 복사 없음 |
| 개념 | 용어 51개 자동(그중 Archived 17), 조인 84개 | 자동 생성 없음 — 관계 제안 + 사람 검토 → 클래스 31·관계 69 (3.6 s 적용) |
| 조인 추론(업무 키 69개 기준) | 맞은 비율 82.5% · 찾은 비율 68.1%, 감사 열 조인 20개 중 13개는 원천에 없는 조인 | 기본값 24.2%·20.3%(측정 200번 한도), 한도 풀면 30.2%·52.2%, +AI 33.0%·52.2% |
| 튜토리얼 Q1 (정답 588.80) | GPT-4.1: 1,373.68 / 147.20 / 빈 결과 / 0.00 / 128 — 물을 때마다 다른 오답. GPT-6.1 sol: 답 없음, 441.60 | 영어·한국어 모두 588.80 (송장 3건 근거) |
| Q2 · ROAS | 정답 · 지어내지 않음 | 정답 · 광고비 없음을 밝히고 매출 제시 |
| 평가 세트 21문항 | GPT-4.1 14(부분 1), GPT-6.1 sol 14(부분 1) · 중앙값 9 s / 30 s | 12(부분 4) · 중앙값 41 s |
| 검토 없이 구축 에이전트에 맡김 | — | 11분·도구 145번, 앱 소스·웹(NVIDIA README) 조회, 표 6개 엔진 복사(228,265행)로 정답 |

모델이 다르다: NVIDIA 키가 없어 NVIDIA 는 OpenAI 모델(shim), Studio 질의 에이전트는 Claude Code(Opus).

## 이번에 드러난 Studio 결함 (고칠 곳)

1. 관계 제안(`resources/relinfer`): 측정 한도 200번이 이름 같은 `_archive` 쌍에 먼저 소진됨 · 1:1 확장 표를 부모로 고름(stockitemholdings, customertransactions) · 붙여 쓴 소문자 이름(salespersonpersonid) 토큰화 실패 · 뷰가 표의 사본으로 엮임 · `suggest.py` 가 options 를 받지 않음 · 거른 후보 표의 이유 칸이 한 글자 폭으로 눌림.
2. 표를 클래스로 바로 올리는 길이 없다: 같은 이름 가상 노드가 있으면 발행 실패 → 「발행 먼저 → 가상 노드」 순서로만 됨(review/build_b.py).
3. 발행의 제약이 키(없으면 첫 속성)를 text 로 선언 → 가상 노드의 정수 키 조인이 `integer = text` 로 전부 실패. 우회: 첫 속성을 텍스트 열로.
4. 발행의 `_declare_subtype` 표식 속성 `__ontology_publish_declare` 가 Ontological 예약어라 늘 실패(조용히) → 새 클래스가 `_Entity` 하위 타입이 안 됨 → resolve_entity·graph_stats 가 못 봄. 우회: 평범한 표식으로 먼저 선언.
5. 발행의 `_drop_stale_constraints` 가 다른 스키마의 제약까지 지움(구축 에이전트가 찾음).
6. 가상 노드 위 클래스가 `binding_kind: materialized` 로 기록 → 에이전트가 「원천을 조회하지 않았다」고 잘못 설명.
7. 가상 노드 Cypher 에 시간 제한·취소가 없음: 카티전 곱 질의가 10분 넘게 돌고 SIGINT 로도 안 멈춤(백엔드 종료로만), 에이전트 턴이 영영 멈춤.
8. Cypher 에 `date()` 없음, `:_Entity:X` 다중 라벨이 가상 관계에서 실패, `sum(toInteger())` bigint 캐스트 오류.
9. 구축 에이전트(Claude Code)가 샌드박스 밖으로 나감: 앱 소스 37번, 웹 검색, `~/.claude/projects/…/memory` 쓰기.
10. 질의 탭을 새로 열어도 같은 대화가 이어짐(새 대화는 사이드바 「+」).
