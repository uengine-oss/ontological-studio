# 파서 작성 필수 규칙 (매우 중요 — 반드시 준수)

## content 수집이 핵심 (가장 중요한 규칙)

**모든 노드에 content 필드가 반드시 채워져야 합니다.** content 가 비어있으면 질의 응답 시 해당
노드의 정보를 활용할 수 없습니다.

구현 패턴 (2-pass 방식):

```
Pass 1: 전체 텍스트를 하나의 문자열로 수집 (모든 페이지 합치기)
Pass 2: 정규식으로 구조 단위를 분할하여 각 단위의 본문을 추출

구체적 코드 패턴:
  full_text = ''.join(page.extract_text() for page in pdf.pages)
  # 구조 헤딩 패턴으로 split
  parts = re.split(r'(제\d+조[^\n]*)', full_text)
  # parts = [앞부분, '제1조 목적', 본문1, '제2조 정의', 본문2, ...]
  # 짝수 인덱스 = 본문, 홀수 인덱스 = 헤딩
  for i in range(1, len(parts), 2):
      heading = parts[i]
      body = parts[i+1] if i+1 < len(parts) else ''
      content = (heading + ' ' + body).strip()[:2000]
      # 이 content를 노드에 저장
```

**금지 사항:**

- content 를 빈 문자열("")로 생성한 후 "나중에 채우겠다"는 방식 금지
- 노드 생성 시점에 content 를 확정하여 전달해야 함
- 하위 노드(항, 호 등)에도 해당 범위의 텍스트를 content 로 저장

## 노드 속성 규칙 (매우 중요)

- **모든 노드에 반드시 `name` 속성 필수**: `name` 은 그래프에서 노드를 표시하는 기본 레이블입니다.
  - `title` 이 아닌 **`name`** 을 사용하세요. `name` 이 없으면 그래프에서 UUID 가 표시됩니다.
  - 예: `{"name": "보험계약대출", "content": "..."}`
  - 예: `{"name": "제33조 보험계약대출", "number": 33, "content": "..."}`
- **제목에서 불필요한 메타정보 제거**: 줄 끝의 페이지 번호, 불필요한 공백
  - 정규식: `re.sub(r'\s+\d+\s*$', '', name).strip()`
- **구조 번호가 있으면 number 속성으로 분리 저장**: `{"name": "보험계약대출", "number": 33}`

## 구조 파싱 원칙 (패턴 A)

- **2-pass 방식 필수**: 먼저 전체 텍스트를 합친 후, 정규식으로 구조 단위를 분할
- **목차 vs 본문 구분**: 목차 페이지(줄 끝에 숫자만)는 건너뛰고, 본문 페이지부터 파싱
  - 목차 판별법: 페이지 내 대부분의 줄이 `제N조 제목 숫자` 패턴이면 목차
- **표(Table) 데이터**: `page.extract_tables()` 로 추출하고, 행을 별도 노드로 저장

## 데이터 품질 규칙

- **노드 ID는 의미 있게**: `{타입}_{번호}` 형태
- **관계 속성에 출처 정보 기록**: `{"source_page": 56}`
- **원문에 없는 개념은 노드로 만들지 않음**

## 파서 출력 포맷

```json
{"nodes": [{"id": "", "class": "", "properties": {}, "parent_id": ""}],
 "relationships": [{"from_id": "", "to_id": "", "type": "", "properties": {}}]}
```

## 파서 완성 후 자체 검증 (필수)

파서 실행 후 반드시 execute 로 출력 JSON 을 검증하세요:

```python
import json
data = json.load(open('<출력경로>/_parsed_xxx.json'))
nodes = data['nodes']
total = len(nodes)
has_content = sum(1 for n in nodes if n['properties'].get('content'))
print(f'Content coverage: {has_content}/{total} ({has_content*100//total}%)')
# content coverage가 80% 미만이면 파서를 수정하세요
```
