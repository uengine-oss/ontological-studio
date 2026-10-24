# Ontology Studio 스킬

이 폴더의 각 하위 폴더가 **스킬 패키지 하나**입니다. 같은 폴더를 세 곳이 씁니다:

1. 스튜디오 백엔드가 런타임에 읽는 지시문 원천
2. 사용자가 자기 Claude Code 로 복사하는 스킬
3. Claude Code UI 로 설치하는 플러그인

가공한 사본을 따로 두지 않습니다. 한 곳을 고치면 세 곳 모두에 반영됩니다.

| 스킬 | 하는 일 | 권한 |
|---|---|---|
| `ontology-build` | 문서·데이터소스에서 온톨로지 스키마 설계, 그래프 구축, 검증 | 쓰기 |
| `ontology-answer` | 구축된 온톨로지 조회, 근거와 함께 답변 | 읽기 전용 |
| `ontology-brief-draft` | 소스를 살펴보고 구축 의도·Golden Question **초안** 제안 | 읽기 전용 |
| `ontology-act` | 인스턴스에 키네틱 액션을 계획 → 사람 승인·확인 → 실행 → 취소 시 역순 보상 (spec 014). 스튜디오 「질의·액션」에서는 답변 지시문과 합쳐 쓴다 | 외부 시스템 쓰기 (승인 도구 없음) |

`ontology-brief-draft` 는 `ontology-build` 앞에 오는 단계입니다. 무엇을 물어야 할지 모르는
상태에서 소스만 고르면, 그 소스로 **답할 수 있는** 질문을 먼저 제안합니다. 스튜디오에서는
「온톨로지 구축」 1단계에서 소스를 고르는 순간 자동으로 돌고, 결과는 3단계의 빈 칸에 초안으로
채워집니다. 단독으로도 씁니다:

```
/ontology-brief-draft
소스: desktop_pg_demo 의 manufacturing 스키마
```

---

## 먼저 — 스튜디오 백엔드가 필요합니다

**스킬만으로는 동작하지 않습니다.** 그래프 조작·데이터소스 조회 도구는 Ontology Studio 백엔드가
MCP 로 제공합니다. 스킬은 "무엇을 어떤 순서로 할지" 이고, 도구는 백엔드에서 옵니다.

빠지는 것은 스튜디오 **화면**입니다. 백엔드만 띄우고 스킬은 자기 에이전트에서 쓰는 구성이 이
패키지가 노리는 사용법입니다.

```bash
# ontologic 체크아웃에서
./start-all-services.sh
# 또는 ontology-studio 백엔드만
cd ontology-studio && uv run uvicorn backend.src.main:app --port 8000
```

백엔드가 `127.0.0.1:8000` 이 아닌 곳에 있으면 아래 `ONTOLOGY_STUDIO_URL` 로 알려 줍니다.

---

## 설치 — 두 가지 방법

### A. 폴더 복사

```bash
cp -r skills/ontology-answer      ~/.claude/skills/
cp -r skills/ontology-build       ~/.claude/skills/
cp -r skills/ontology-brief-draft ~/.claude/skills/
```

폴더 안에 `.claude-plugin/plugin.json` 이 있어서 Claude Code 는 이것을 `<name>@skills-dir`
플러그인으로 로드합니다. 즉 `.mcp.json` 도 함께 따라오므로 **복사 한 번으로 도구 연결까지** 됩니다.

프로젝트 범위로 쓰려면 `~/.claude/skills/` 대신 그 프로젝트의 `.claude/skills/` 에 두고,
Claude Code 가 묻는 워크스페이스 신뢰를 수락합니다.

### B. 마켓플레이스 설치

```
/plugin marketplace add uengine-oss/ontology-studio
/plugin install ontology-answer@ontology-studio
/plugin install ontology-build@ontology-studio
```

두 방법은 **같은 폴더**를 설치하므로 결과가 같습니다.

---

## 도구 연결 확인

Claude Code 를 새로 띄우고:

```
/mcp
```

`ontology-studio-answer`(또는 `-build`)가 연결됨으로 보이면 됩니다.

백엔드 주소가 다르면:

```bash
export ONTOLOGY_STUDIO_URL=http://127.0.0.1:9100
```

`localhost` 대신 `127.0.0.1` 을 쓰세요. `localhost` 는 `::1` 로 먼저 풀리는데 백엔드가 IPv4 로만
바인딩하면 원인 불명의 연결 오류가 납니다. 백엔드의 `BACKEND_HOST=0.0.0.0` 은 **바인드 주소**이지
접속 주소가 아니므로 그대로 넣지 마세요.

**연결이 안 된 상태에서 스킬을 쓰면** 스킬이 도구가 없다는 것을 알리고 멈춥니다. 추측으로 답을
지어내지 않습니다 — 온톨로지가 만들어졌다고 오해하는 것이 가장 나쁜 실패이기 때문입니다.

---

## 두 스킬을 함께 설치했다면

`ontology-build` 는 쓰기 도구를, `ontology-answer` 는 읽기 전용 도구를 각자의 MCP 엔드포인트에서
받습니다. 둘 다 설치하면 한 세션에 쓰기 도구가 올라와 있을 수 있습니다.

질의만 할 때 읽기 전용을 보장하려면 **`ontology-answer` 만 설치**하세요. 각 스킬의 본문에도 자기
권한 경계가 적혀 있지만, 도구 자체를 주지 않는 것이 확실합니다.

---

## 쓰는 법

### 질의

```
EQ-CNC-001 설비의 가동 일수를 알려줘
```

Claude 가 `ontology-answer` 를 스스로 고릅니다. 직접 부르려면 `/ontology-answer`.

### 구축

```
/ontology-build
```

구축 의도·골든 퀘스천·대상 소스가 없으면 스킬이 **먼저 묻습니다.** 처음부터 다 주면 묻지 않고
요약만 하고 진행합니다:

```
/ontology-build
의도: 보험 약관에서 보장 항목과 면책 조항의 관계를 찾고 싶다
골든 퀘스천:
1. 보험계약대출의 이자율은 어떻게 정해지나?
2. 면책 사유에 해당하는 조항은 무엇인가?
소스: ./uploads/약관.pdf
```

작업 디렉터리 아래 `uploads/` 에서 읽고 `output/` 에 씁니다. 다른 경로를 쓰려면 요청에 적어 주세요.

---

## 갱신과 제거

| | 갱신 | 제거 |
|---|---|---|
| 폴더 복사 | `rm -rf ~/.claude/skills/<name>` 후 다시 복사 | `rm -rf ~/.claude/skills/<name>` |
| 마켓플레이스 | `/plugin marketplace update ontology-studio` | `/plugin uninstall <name>@ontology-studio` |

폴더 복사를 갱신할 때 **덮어쓰기만 하면 안 됩니다.** 참조 자료 파일이 줄어든 버전에서 옛 파일이
남아 본문이 가리키지 않는 문서가 떠돕니다.

버전은 `SKILL.md` 의 프론트매터에서 확인합니다:

```bash
head -6 ~/.claude/skills/ontology-build/SKILL.md
```

---

## 폴더 구조

```
skills/<name>/
├── SKILL.md                 # 프론트매터 + 지시문 (항상 읽힘)
├── references/*.md          # 세부 지침 (본문이 지목할 때 읽힘)
├── .claude-plugin/plugin.json
└── .mcp.json
```

`SKILL.md` 는 "언제 쓰는가 / 전제 / 권한 경계 / 입력 / 작업 경로 / 워크플로우 / 완료 기준" 을 담고,
길어지는 세부(인제스천 패턴, 파서 규칙, 소스 타입별 가이드, 검증 절차)는 `references/` 에 있습니다.
본문이 각 참조 자료를 **언제 읽을지** 지목합니다.

스킬을 추가하려면 이 폴더에 같은 구조의 폴더를 하나 만들면 됩니다. 코드 변경은 필요 없습니다 —
스튜디오는 폴더를 스캔해서 목록을 만듭니다.
