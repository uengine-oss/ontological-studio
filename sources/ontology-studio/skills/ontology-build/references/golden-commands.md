# 골든 커맨드 → 키네틱 액션 (spec 014)

골든 퀘스천이 "이 온톨로지로 **답할** 수 있어야 하는 질문"이라면, 골든 커맨드는 "이 온톨로지로
**실행할** 수 있어야 하는 지시"입니다.

> "온도가 80도를 넘는 설비를 점검 모드로 바꿔 줘 (사유 포함)"
> "방금 점검 전환을 취소해 줘"

골든 커맨드 하나가 액션 하나가 되는 것이 보통입니다. **취소·되돌리기 커맨드는 새 액션이 아닙니다**
— 앞 커맨드 액션의 단계별 `compensation` 으로 실현합니다 (질의·액션 모드가 `compensate_run` 으로
부릅니다). 리포트에는 그 커맨드를 "앞 액션의 보상"으로 적습니다.

## 0. 시스템에서 인스턴스 적재 (`[인스턴스 원천]` · `system_query`)

문서·데이터소스 없이 `[연결 시스템]` 만 주어졌으면(프롬프트에 `[인스턴스 원천] 등록 시스템의 조회 API`),
인스턴스는 **등록 시스템의 읽기 API** 에서 옵니다 (예: PriMES 기준정보 고객·품목·BOM, 설비, 금형 조회).
지어낸 샘플 데이터를 넣지 않습니다.

1. **GET 목록 operation 고르기** — 고른 시스템마다 `system_operations(name)` 에서 `method` 가 GET 이고
   경로에 `{…}` 가 없는 목록 조회(예: `listCustomers`, `getProducts`, `listMolds`)를 고릅니다. 상세 조회
   (`/{id}`)는 목록에 없는 필드가 꼭 필요할 때만 씁니다.
2. **읽기** — `system_query(system, operation_id, path_params, query)`. 결과의 `fields` 로 필드를 보고
   `rows` 로 값을 봅니다. 페이지 파라미터가 있으면(`page`·`size`) 크게 잡고, `truncated` 면 페이지를 나눕니다.
   행이 많으면 `save_path="/workspace/output/<system>_<op>.json"` 으로 **전체를 저장**하고 `execute` 의
   파이썬으로 `{"nodes": [...], "relationships": [...]}` 를 만들어 `batch_ingest(<파일 경로>)` 합니다.
   `system_query` 는 GET 만 됩니다 — 쓰기 operation 은 `not_readonly` 로 거절됩니다(쓰기는 오직 액션).
3. **매핑** — 응답 필드를 클래스 속성에 대응시킵니다 (Phase 1 스키마를 필드에서 정합니다).
   - **숫자는 숫자로** 둡니다 (재고·타수·수량·온도). 문자열로 바꾸면 `>` 필터가 조용히 틀립니다.
   - 시스템 레코드의 **`id` 를 속성으로 남깁니다**(예 `id`). 액션이 `path.id` 에 `$this.id` 를 씁니다.
     업무 키(`code`·`productCode`·`moldNo`)가 있으면 그것을 키 속성(`name`·`key_property`)으로 씁니다.
   - 필드가 다른 엔티티의 코드를 가리키면(BOM 의 부모·자품목, 금형의 품목) 관계로 만듭니다.
4. **적재** — `batch_ingest(..., schema_name)` 로 **그래프 실체화(materialized)** 클래스에 넣습니다.
   가상 바인딩이 아닙니다 — 액션의 대상은 그래프 인스턴스여야 하기 때문입니다.
5. `graph_stats()` 로 클래스별 건수가 시스템 응답 건수와 맞는지 확인합니다.

## 1. 전제 — 대상은 그래프 인스턴스다

kinetic-action 은 **그래프에 있는 인스턴스**를 대상으로 plan 을 만듭니다. 골든 커맨드가 거는
클래스는 **materialized**(인스턴스를 그래프에 적재한 클래스)여야 합니다. 가상(virtual) 데이터소스
클래스는 대상이 될 수 없습니다 — 커맨드가 그런 클래스를 가리키면 그 사실을 알리고, 대상 정보를
문서·표 또는 등록 시스템의 조회 API(0절)에서 적재하는 방법을 제안하세요.

대상 필터에 쓸 속성(예: `temp`, `plant`, `status`)이 **클래스 속성으로 있고 값이 적재돼 있는지**
먼저 확인합니다. 커맨드의 조건("80도를 넘는")에 쓰일 속성은 숫자형으로 적재합니다 — 문자열
"85" 로 적재하면 `>` 필터가 조용히 틀립니다. `table_ingest` 는 CSV 값을 **문자열로** 넣으므로, 대상
클래스의 원천이 표라면 파서로 `{"nodes": [...]}` JSON 을 만들어 숫자는 숫자로 적고 `batch_ingest` 로
적재하세요. 키 속성(예: `code`)도 노드 속성으로 넣어야 plan 의 대상 키가 됩니다.

## 2. 등록된 시스템 탐색

1. `system_list()` — 등록된 시스템(마이크로서비스). `[연결 시스템]` 이 주어졌으면 그 시스템부터
   봅니다. 비어 있거나 kinetic-action 에 닿지 못하면 **액션을 지어내지 말고** 「시스템 등록」
   화면에서 서비스를 등록하라고 알린 뒤 골든 커맨드 단계를 건너뜁니다.
2. 시스템마다 `system_operations(name)` — operation 의 method·path·parameters·request_body_schema.
3. 커맨드를 **업무 흐름**으로 풀어 봅니다. "점검 모드로 바꿔" 는 보통 한 시스템만의 일이 아닙니다:
   - 생산관리(MES): 설비 상태를 바꾼다
   - 설비보전(CMMS): 정비 작업지시를 만든다
   - 생산계획(APS): 그 설비에 잡힌 일정을 다른 설비로 옮긴다
   operation 의 summary·경로·본문으로 판단하고, 어느 시스템도 맞지 않는 단계는 만들지 않습니다.

## 3. 단계(steps)와 보상(compensation) 설계

`action_create(..., steps=<JSON 배열>)` 로 만듭니다. 단계는 **실행 순서**입니다 — 앞 단계의
결과(예: 작업지시 id)를 뒤 단계가 쓰거나, 실패 시 뒤에서부터 되돌리기 쉬운 순서로 둡니다.

```json
[{"name": "mes", "title": "MES 설비 상태 변경", "system": "mock-mes", "operation_id": "setEquipmentStatus",
  "arg_mapping": {"path.code": "$this.code", "body.status": "MAINTENANCE",
                  "body.reason": "$params.reason", "body.requestedBy": "$actor.sub"},
  "compensation": {"system": "mock-mes", "operation_id": "setEquipmentStatus",
                   "arg_mapping": {"path.code": "$this.code", "body.status": "$before.status",
                                   "body.reason": "$cancel.reason"}}},
 {"name": "cmms", "title": "정비 작업지시 생성", "system": "mock-cmms", "operation_id": "createWorkOrder",
  "arg_mapping": {"body.equipmentCode": "$this.code", "body.reason": "$params.reason",
                  "body.requestedBy": "$actor.sub"},
  "compensation": {"system": "mock-cmms", "operation_id": "cancelWorkOrder",
                   "arg_mapping": {"path.id": "$steps.cmms.response.id", "body.reason": "$cancel.reason"}}}]
```

- `name` 은 영문 소문자 slug(`^[a-z][a-z0-9_]*$`), 액션 안에서 유일. 보통 시스템 약칭.
- **arg_mapping 키는 operation 에서 옵니다**: path 파라미터 → `path.<이름>`, query → `query.<이름>`,
  header → `header.<이름>`, 본문 속성 → `body.<속성>`. 필수(required) 인자를 빠뜨리지 않습니다.
- 값 표현식: `$this.<속성>` · `$this.$key` · `$params.<이름>` · `$actor.<클레임>` · `$run.id` ·
  `$plan.id` · `$before.<속성>` · `$steps.<앞 단계>.response.<경로>` · `$cancel.reason`(보상만).
  `$` 없는 문자열은 리터럴, 숫자·불리언 리터럴은 `{"$literal": 3}`.
- **보상 operation 고르기** — 의미로 고릅니다:
  - 같은 시스템의 `cancel*` · `revert*` · `restore*` · `undo*` · `delete*` operation 이 있으면 그것
    (예: `createWorkOrder` ↔ `cancelWorkOrder`, `createReschedule` ↔ `revertReschedule`).
  - 상태를 덮어쓰는 operation 이면 **같은 operation 으로 원래 값을 다시 씁니다** — 원래 값은
    `$before.<속성>` (실행 직전 스냅숏).
  - 앞 단계가 **만든** 리소스를 지우거나 취소할 때는 그 id 를 `$steps.<단계>.response.id` 로.
  - 보상할 방법이 없는 단계(알림 발송 등)는 `compensation` 을 두지 않고, 액션 설명에 "이 단계는
    되돌리지 않는다" 고 적습니다.
- **배열(품목 행)** — 키의 숫자 세그먼트는 배열 인덱스입니다: `body.lines.0.productCode`,
  `body.lines.0.qty`, 둘째 행은 `body.lines.1.…`. 응답 쪽도 같습니다: `$steps.wo.response.workOrders.0.woNo`.
  배열·객체를 통째로 넣을 때는 `{"$literal": [...]}`.
- **파라미터**(`parameters`): 커맨드에 사람이 주는 값(사유 등)만. "(사유 포함)" 이면
  `{"type":"object","properties":{"reason":{"type":"string","description":"전환 사유"}},"required":["reason"]}`.

### 3.1 다른 엔티티를 기준으로 레코드를 만드는 액션 — 대상 고르기

"수주 등록", "발주", "작업지시" 처럼 **새 레코드를 만드는** 커맨드는 그 레코드가 아직 없으므로 대상이 될
수 없습니다. 대상은 **안정적인 기준정보 인스턴스**로 잡고 나머지는 파라미터로 받습니다.

| 커맨드 | 대상 클래스 (`$this`) | 파라미터 (`$params`) |
|---|---|---|
| 수주 등록 | `Customer`(고객) | 품목코드·수량·납기 → `body.lines.0.productCode` · `body.lines.0.qty` |
| 자재 발주 | 자재 `Product`(품목) | 수량·납기·공급사 |
| 금형 장착 + 작업지시 | `Mold`(금형) | 설비코드·수량 — 1단계 장착, 2단계 작업지시 |

- 앞 단계가 만든 레코드의 id·번호는 `$steps.<단계>.response.<경로>` 로 뒤 단계와 보상에 넘깁니다
  (예: `path.id` ← `$steps.order.response.id`, `$steps.wo.response.workOrders.0.woNo`).
- **보상을 반드시 둡니다**: 만든 것은 취소·삭제(`cancel*`·`delete*`), 장착은 해제(`unmount*`),
  상태 변경은 `$before.<속성>` 으로 원복.
- dry-run 의 `where` 는 기준정보 키로 겁니다 (예: `[{"prop":"code","op":"=","value":"C-001"}]`).

## 4. 정책·승인·기록

- **policy** — 규칙이 없으면 아무도 실행할 수 없습니다(기본 거부). 기본값:
  - 역할: 운영자 역할(예: `plant_operator`)과 관리자 역할(예: `kinetic_approver`) 두 규칙.
  - 클래스에 공장·담당 속성(`plant`·`owner`·`site` 등)이 있으면 운영자 규칙에
    `"when": "target.plant == actor.plant"` 로 **담당 범위만** 허용합니다.
  - 이 선택을 액션 `description` 에 한 문장으로 적습니다 (예: "운영자는 담당 공장 설비만").
  사용자가 다른 역할을 말했으면 그것을 씁니다. 골든 커맨드 없이 정의를 요청받았으면 누가(roles) 어떤
  대상에(when) 쓸 수 있는지 사용자에게 확인하세요.
- **confirm_threshold** — 한 번에 바뀌는 대상이 이 수를 넘으면 사람 승인. 일상 조작은 1~3,
  되돌리기 어려운 조작은 0(항상 승인).
- **max_targets** — 커맨드가 상식적으로 걸 최대 대상 수(보통 20~50).
- **writeback_property** — 성공 시 대상 노드에 첫 단계 응답의 `status` 를 기록할 속성(보통
  `status`). 그래야 질의가 바뀐 상태를 바로 봅니다. 취소하면 `$before` 값으로 되돌아갑니다.
- `golden_command` 에 커맨드 **원문**을 넣습니다 — 다듬지 않습니다.

`action_create` 의 `warnings`(시스템·operation 없음, 보상 없는 단계)를 읽고 고칩니다.

## 5. 검증 — dry-run plan

1. `schema_publish(schema_name)` — 발행해야 실행기가 액션을 압니다.
2. 커맨드마다 `action_dry_run(class, action, where, params)` — 커맨드의 조건을 구조화 필터로
   옮겨 plan 만 만듭니다(실행하지 않습니다). 예: "80도를 넘는" → `[{"prop":"temp","op":">","value":80}]`,
   params `{"reason": "과열 점검"}`.
3. `verified: true`(허용 1건 이상)면 검증 기록이 남습니다. 허용 0건이면 원인을 봅니다:
   필터 속성·값(적재됐는지, 숫자형인지), 정책의 `when`(판정 주체의 클레임과 맞는지), 거부 사유
   (`denied_reasons`). 고쳤으면 다시 발행·dry-run 합니다(최대 3회).
4. 취소 커맨드는 dry-run 하지 않습니다 — 앞 액션의 모든 단계에 `compensation` 이 있는지로
   검증합니다(보상 없는 단계가 있으면 "부분 취소만 가능" 으로 적습니다).

**실행·승인은 하지 않습니다.** 빌드 모드에는 그 도구가 없고, 그것이 정상입니다.

## 6. 리포트

`ontology_build_report` 에 `golden_commands` 를 넣습니다 (`references/validation.md` 6절).
`command` 는 사용자가 입력한 원문 그대로, `verified` 는 dry-run 결과 그대로 적습니다 — 화면은
저장소의 검증 기록으로 이 값을 다시 확인합니다.

## 마지막 단계 — 검증은 맨 끝에 다시

`action_create` 로 액션을 **고치면 검증 기록이 지워집니다**(정의가 바뀌었으니 예전 dry-run 은 무효).
그러니 액션 정의를 모두 마친 뒤 **맨 마지막에** 커맨드마다 `schema_publish` → `action_dry_run` 을 다시 부르고,
보고서의 `golden_commands` 는 그 결과로 적습니다. 리포트를 쓰기 전에 `action_list` 로 `verified_at` 이
비어 있는 액션이 없는지 확인하세요.

## 정책의 역할 이름 — 지어내지 않는다

정책 `roles` 에는 프롬프트의 `[실행 역할]` 목록에 있는 이름만 씁니다. 목록에 없는 이름(예: `operator`)을 쓰면
어떤 사용자에게도 규칙이 맞지 않아 아무도 실행하지 못하고 dry-run 도 권한 거부됩니다. 공장·부서 같은 범위 조건은
목록에 적힌 클레임(예: `actor.plant`)과 대상 속성을 비교하는 `when` 식으로 씁니다.
