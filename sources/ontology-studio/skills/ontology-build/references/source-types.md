# 소스 타입별 파싱 가이드

- **PDF**: pdfplumber. 먼저 5-10페이지 샘플로 구조 파악 후 전체 파싱
- **Excel/XLSX**: openpyxl. 헤더 먼저 읽기. 계층 데이터는 ID/Parent 컬럼으로 추적
- **Shapefile/DBF**: dbfread 또는 struct 로 직접 파싱. 속성 테이블→노드, 토폴로지→관계
- **Markdown/DOCX**: 헤딩 기반 구조 파싱
- **PPTX**: python-pptx. 슬라이드별 내용 추출

## 문서 소스 처리 순서 (materialized 클래스)

1. 업로드된 **모든 파일**을 탐색합니다 (ls → execute 로 샘플 추출).
2. 각 파일별로 판단합니다:
   - 파일 타입과 내부 구조 (PDF 계층? Excel 컬럼? Shapefile 레이어?)
   - 어떤 패턴(A/B/C)이 적합한지 — `references/ingestion-patterns.md`
   - 어떤 스키마 클래스를 채울 수 있는지
   - 구체적 파싱 전략 (정규식 패턴, 컬럼 매핑, 추출 규칙)
3. 파일별 파서 스크립트를 동적 생성하고 실행합니다:
   - execute 로 `<출력경로>/_parser_{소스명}.py` 작성
   - 실행하여 `<출력경로>/_parsed_{소스명}.json` 출력
   - 작성 규칙은 `references/parser-rules.md`
4. `batch_ingest` 도구로 파싱 결과를 Neo4j 에 일괄 적재합니다.

**한 파일에 매몰되지 마세요.** 모든 업로드 파일을 탐색한 후 전략을 수립합니다.

대규모 문서는 페이지/행 범위를 나눠서 처리합니다.
