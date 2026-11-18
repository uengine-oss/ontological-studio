// Korean mode for the portal. The portal is Ontological's own console and is written in English;
// lite-i18n.js loads this when the portal's language is 'ko'. Like src/renderer/i18n/translate.js in
// the other direction, it translates what reaches the screen — text nodes, title / placeholder /
// aria-label, alert — and keeps doing so as the page changes. Prose (Help, the benchmark notes) is
// swapped as whole blocks, since its sentences run across <b> and <code>.
// What the console shows from the database (type and property names, rows, queries) is left alone:
// inside DATA only whole sentences are translated, never a single word.
;(function () {
  'use strict'

  // never touched: code and what the user types
  const HARD = 'script, style, textarea, pre, code, .code, [contenteditable], #cy-pop, .nl-q, .nl-err'
  // the database's own words: only multi-word entries apply here
  const DATA = '.tbl-wrap, .chips, #hierarchy, #insp-title, #insp-body .kv, .qtext, .row .q, .legend, #graph-select, ' +
    '#db-info b, .err-box .msg, .tn, .pn, .pt, .pc, .mt, [data-sub], #dz-graph, .pdesc b, .kind, .ph, #evo-list, .asof-badge'

  const EXACT = {
    // rail, sidebar
    'Database schema': '데이터베이스 스키마',
    'Saved queries': '저장한 질의',
    'Query log': '질의 로그',
    'Schema changes — rename, re-parent, retype without a migration': '스키마 변경 — 마이그레이션 없이 이름·부모·타입 변경',
    'Help': '도움말',
    'Benchmark — against Neo4j, Apache AGE and TypeDB': '벤치마크 — Neo4j, Apache AGE, TypeDB 와 비교',
    'connection': '연결 상태',
    'active graph': '현재 그래프',
    'Entity types': '엔티티 타입',
    'click to query': '클릭하면 질의',
    'Relationship types': '관계 타입',
    'Property keys': '속성 키',
    'Type hierarchy': '타입 계층',
    'subtypes are matched automatically': '하위 타입도 자동으로 일치',
    'refresh': '새로고침',
    'not connected': '연결되지 않음',
    'abstract — matches subtypes only': '추상 타입 — 하위 타입만 일치',
    'no entity types yet': '아직 엔티티 타입이 없습니다',
    'no relationship types yet': '아직 관계 타입이 없습니다',
    'no types': '타입 없음',
    'no queries yet': '아직 질의가 없습니다',
    'remove': '삭제',
    'star a frame to save its query': '결과 프레임의 ★ 을 누르면 질의가 저장됩니다',
    // schema designer (sidebar)
    'Schema designer': '스키마 디자이너',
    'Ask': '묻기',
    'plain words → checked proposals': '평범한 말 → 검증된 제안',
    'e.g. Put a DerivativeLinkedSecurity type between Product and ELS, and rename Trade.amount to notional':
      '예) Product 와 ELS 사이에 DerivativeLinkedSecurity 타입을 넣고, Trade.amount 이름을 notional 로 바꿔줘',
    'Propose changes': '변경 제안 받기',
    'Change plan': '변경 계획',
    'nothing runs until you press Run': '실행을 누르기 전에는 아무것도 실행되지 않습니다',
    'Review impact': '영향 검토',
    'Run': '실행',
    'Clear': '비우기',
    'batch': '배치',
    'Add as JSON': 'JSON 으로 추가',
    'Add to plan': '계획에 추가',
    'History': '이력',
    'no schema changes yet': '아직 스키마 변경이 없습니다',
    'thinking…': '생각하는 중…',
    'not valid JSON': '올바른 JSON 이 아닙니다',
    'Nothing staged. Click a property or a type on the map, drag a card onto a new parent, or ask in plain words above.':
      '대기 중인 변경이 없습니다. 지도에서 속성이나 타입을 클릭하거나, 카드를 새 부모 위로 끌어 놓거나, 위에서 평범한 말로 요청하세요.',
    'catalog insert — new type, no rows': '카탈로그 추가 — 새 타입, 행 없음',
    'depends on an earlier change in this plan — reviewed when it runs': '이 계획의 앞선 변경에 의존 — 실행할 때 검토합니다',
    'Retry validate': '검증 다시 시도',
    'Abort': '중단',
    // plan item status
    'staged': '대기 중',
    'reviewed': '검토됨',
    'running': '실행 중',
    'done': '완료',
    'blocked': '차단됨',
    'failed': '실패',
    'invalid': '유효하지 않음',
    'aborted': '중단됨',
    // schema map
    'Schema map': '스키마 지도',
    'extends': '상속',
    'to remove': '제거 예정',
    'name · type · column': '이름 · 타입 · 컬럼',
    'click a property or a type · drag a card onto a new parent': '속성이나 타입을 클릭 · 카드를 새 부모 위로 끌어 놓기',
    'inherited': '상속됨',
    'click for changes': '클릭해서 변경',
    'temporal — history kept': '시간 타입 — 이력 보존',
    'new': '신규',
    'no own properties': '직접 선언한 속성 없음',
    'Rename': '이름 변경',
    'new name': '새 이름',
    'Change type': '타입 변경',
    'Make required': '필수로 지정',
    'Drop property': '속성 삭제',
    'Rename type': '타입 이름 변경',
    'Add property': '속성 추가',
    'name:type  e.g. rating:int': '이름:타입  예) rating:int',
    'New subtype': '하위 타입 추가',
    'type name': '타입 이름',
    'Insert type above': '위에 타입 끼워 넣기',
    'Remove parent': '부모 제거',
    'Add parent': '부모 추가',
    // query box, time travel
    'MATCH (n) RETURN n LIMIT 25          —  ⌘/Ctrl + Enter to run': 'MATCH (n) RETURN n LIMIT 25          —  ⌘/Ctrl + Enter 로 실행',
    'Time travel — run the same query as of another instant': '시간 여행 — 같은 질의를 다른 시점 기준으로 실행',
    'Run (Ctrl/Cmd + Enter)': '실행 (Ctrl/Cmd + Enter)',
    'Time travel': '시간 여행',
    'valid at': '유효 시점',
    'as known at': '기록 시점',
    'now — e.g. 2026-08-15': '현재 — 예) 2026-08-15',
    'now': '현재',
    'the query text does not change — the instant is a session setting': '질의문은 그대로이고, 시점은 세션 설정입니다',
    'no temporal types in this graph — enable with og_enable_temporal(graph, type)':
      '이 그래프에는 시간 타입이 없습니다 — og_enable_temporal(graph, type) 으로 켜세요',
    'clear': '해제',
    // result frames
    'save query': '질의 저장',
    'close': '닫기',
    'running…': '실행 중…',
    'no rows': '행 없음',
    'unknown error': '알 수 없는 오류',
    'Did you mean': '혹시 이것인가요',
    'no graph in this result — return nodes or relationships to draw one': '이 결과에는 그래프가 없습니다 — 그리려면 노드나 관계를 반환하세요',
    'fit to view': '화면에 맞추기',
    'pause layout': '레이아웃 일시정지',
    'expand neighbours': '이웃 펼치기',
    'history': '이력',
    'Result': '결과',
    'Error': '오류',
    'Graph': '그래프',
    'Table': '표',
    'Plan': '실행 계획',
    'Diagnosis': '진단',
    'Schema': '스키마',
    'Storage': '저장소',
    'Timeline': '타임라인',
    'Usage': '사용법',
    'usage': '사용법',
    'parameters': '매개변수',
    'no parameters set': '설정된 매개변수가 없습니다',
    'parameters cleared': '매개변수를 지웠습니다',
    'usage — :param name => value': '사용법 — :param 이름 => 값',
    'raw SQL': '원시 SQL',
    'diagnostics': '진단',
    'compiled SQL': '컴파일된 SQL',
    'Compile check': '컴파일 검사',
    'query compiles': '질의가 컴파일됩니다',
    'Pattern walk': '패턴 단계별 확인',
    'Estimate': '추정',
    'machine-readable schema — this is what an agent sees': '기계가 읽는 스키마 — 에이전트가 보는 그대로입니다',
    // benchmark page
    'Benchmark — Ontological Studio': '벤치마크 — Ontological Studio',
    'Benchmark': '벤치마크',
    'dataset size': '데이터셋 크기',
    'checking…': '확인 중…',
    'No results to display.': '표시할 결과가 없습니다.',
    'no benchmark results found — run bench/harness.py': '벤치마크 결과가 없습니다 — bench/harness.py 를 실행하세요',
    'Latency, all queries': '지연 시간, 전체 질의',
    'Median of the timed runs, five start nodes, warm cache. The floor row is what an empty query costs on the same client — Neo4j’s bolt round trip is several times psql’s, and at one hop that is most of its number.':
      '측정 실행의 중앙값, 시작 노드 5개, 웜 캐시. 하한선 행은 같은 클라이언트에서 빈 질의 하나에 드는 비용입니다 — Neo4j 의 bolt 왕복은 psql 의 몇 배이고, 1홉에서는 그것이 수치의 대부분입니다.',
    'protocol floor': '프로토콜 하한선',
    'Load and page accesses': '적재와 페이지 접근',
    'Load is each system’s own practical bulk path — SQL for the PostgreSQL systems, batched UNWIND over bolt for Neo4j, one relation per query for TypeDB — so it says what it costs to get a graph in, not how fast each engine writes. Columns that read another system’s database load nothing and are left blank. Page counts exist only inside PostgreSQL.':
      '적재는 각 시스템의 실용적인 일괄 적재 경로입니다 — PostgreSQL 계열은 SQL, Neo4j 는 bolt 위의 배치 UNWIND, TypeDB 는 질의당 관계 하나 — 따라서 엔진의 쓰기 속도가 아니라 그래프를 넣는 데 드는 비용을 보여 줍니다. 다른 시스템의 데이터베이스를 읽는 열은 적재하지 않으므로 비워 둡니다. 페이지 수는 PostgreSQL 안에서만 셉니다.',
    'load time': '적재 시간',
    'edges / second': '초당 엣지',
    'measured in:': '측정 실행:',
    'median': '중앙값',
    'min': '최소',
    'runs': '실행 횟수',
    'pages': '페이지',
    'this database': '이 데이터베이스',
    'storage path': '저장소 경로',
    'native property graph': '네이티브 속성 그래프',
    'Cypher on PostgreSQL': 'PostgreSQL 위의 Cypher',
    'explicit depths, no *1..n': '깊이를 명시, *1..n 없음',
    'typed entity–relation': '타입 있는 엔티티–관계',
    'recursive CTE': '재귀 CTE',
    'plain SQL floor': '순수 SQL 하한선',
    '1 hop': '1홉',
    '2 hops': '2홉',
    '3 hops': '3홉',
    'property scan': '속성 스캔',
  }

  // where the same English means something else: [css selector, English, Korean]
  const CONTEXT = [
    ['#db-info', 'engine', '엔진'],
    ['#db-info', 'database', '데이터베이스'],
    // designer.js describe(): "Rename <b>T.p</b> → <b>n</b>", "<b>T</b> also becomes a <b>P</b>", …
    ['.pdesc', 'New type', '새 타입'],
    ['.pdesc', 'Rename', '이름 변경'],
    ['.pdesc', 'Rename type', '타입 이름 변경'],
    ['.pdesc', 'also becomes a', '→ 상위 타입 추가:'],
    ['.pdesc', 'no longer extends', '→ 상위 타입 제거:'],
    ['.pdesc', 'Drop', '속성 삭제'],
    ['.pdesc', 'Change', '타입 변경'],
    ['.pdesc', 'to', '→'],
    ['.pdesc', 'Make', '필수로 지정'],
    ['.pdesc', 'required', ''],
    ['.pdesc', 'Add', '속성 추가'],
  ]

  // whole text: [regex, replacement — a string, or (match, tr) => string]
  const PATTERNS = [
    [/^under (.+)$/, '(상위: $1)'],
    [/^⏱ (.+)$/, (m) => '⏱ ' + m[1].replace(/\bvalid /, '유효 ').replace(/\bknown /, '기록 ')],
    [/^(\d+) rows?$/, '$1행'],
    [/^(\d+) nodes · (\d+) relationships$/, '노드 $1 · 관계 $2'],
    [/^server ([\d.]+) ms · round trip ([\d.]+) ms$/, '서버 $1 ms · 왕복 $2 ms'],
    [/^columns: (.*)$/, '컬럼: $1'],
    [/^(\d+) changes$/, '변경 $1건'],
    [/^schema version (\d+)$/, '스키마 버전 $1'],
    [/^schema v(\d+)$/, '스키마 v$1'],
    [/^(\d+) releases$/, '릴리스 $1건'],
    [/^(\d+) slices$/, '구간 $1개'],
    [/^(\d+) rows, cost (\d+)$/, '$1행, 비용 $2'],
    [/^(.+) — values are not shown$/, '$1 — 값은 표시하지 않습니다'],
    [/^\$(\w+) set for this page — not saved, not shown$/, '$$$1 을(를) 이 페이지에 설정했습니다 — 저장하지 않고 표시하지 않습니다'],
    [/^after (.+?) — ([\s\S]*)$/, '$1 이후 — $2'],
    [/^temporal types: (.+) — the query text does not change; the instant is a session setting$/, '시간 타입: $1 — 질의문은 그대로이고, 시점은 세션 설정입니다'],
    [/^\+ (\d+) inherited · (.*)$/, '+ 상속 $1개 · $2'],
    [/^planned at run time \(([\s\S]*)\)$/, '실행 시점에 계획 ($1)'],
    [/^(\d+) of (\d+) proposals pass the catalog check · (.+) · (\d+) ms — review below before running$/,
      '제안 $2개 중 $1개가 카탈로그 검사 통과 · $3 · $4 ms — 실행 전에 아래에서 검토하세요'],
    // benchmark
    [/^([\d,]+) nodes$/, '노드 $1개'],
    [/^([\d,]+) edges, average degree ([\d.]+)$/, '엣지 $1개, 평균 차수 $2'],
    [/^(.+) — systems disagreed, those timings are void$/, '$1 — 시스템 간 답이 달라 해당 시간은 무효입니다'],
    [/^all (\d+) systems returned identical answers$/, '시스템 $1개가 모두 같은 답을 반환했습니다'],
    [/^· integrity violations: (\d+)$/, '· 무결성 위반: $1'],
    [/^(.+) — median latency$/, (m, tr) => `${tr(m[1])} — 지연 시간 중앙값`],
    [/^(.+) — pages$/, (m, tr) => `${tr(m[1])} — 페이지`],
    [/^(.+) — (.+)$/, (m, tr) => (EXACT[m[2]] ? `${m[1]} — ${EXACT[m[2]]}` : undefined)],
    [/^Distinct nodes within three hops of one node, ([\d,]+) nodes \/ ([\d,]+) edges\. Lower is better\.$/,
      '한 노드에서 3홉 안에 있는 서로 다른 노드 수, 노드 $1개 / 엣지 $2개. 낮을수록 좋습니다.'],
    [/^(?:One bar runs|(\d+) bars run) off the plot: ([\s\S]+)\. The axis stops at (.+) so the rest stay readable\.$/,
      (m, tr) => `막대 ${m[1] || 1}개가 그래프 밖으로 나갑니다: ${m[2].replace(/\(([^)]+)\)/g, (_, n) => `(${tr(n)})`).replace(/ at /g, ' — ')}. ` +
        `나머지를 읽기 쉽도록 축은 ${m[3]} 에서 멈춥니다.`],
  ]

  // pieces of a longer text node (audit rows, impact lines, inline counts)
  const INLINE = [
    [/\berror ·/g, '오류 ·'],
    [/\b(\d+) rows ·/g, '$1행 ·'],
    [/→ (\d+) rows\b/g, '→ $1행'],
    [/\b([\d,]+) \/ ([\d,]+) rows rewritten\b/g, '$1 / $2행 다시 씀'],
    [/· catalog$/g, '· 카탈로그만'],
    [/\b([\d,]+) rows in scope\b/g, '범위 내 $1행'],
    [/\brewrites rows in batches\b/g, '행을 배치로 다시 씀'],
    [/\bcatalog only — no row rewritten\b/g, '카탈로그만 — 다시 쓰는 행 없음'],
    [/\b(\d+) value\(s\) will not convert\b/g, '값 $1개는 변환되지 않음'],
    [/\bvalidation found (\d+) violation\(s\)/g, '검증에서 위반 $1건 발견'],
    [/ · ids /g, ' · id '],
  ]

  const HELP = `
      <h3>시작하기</h3>
      <pre class="snippet" data-run="MATCH (n) RETURN n LIMIT 25">MATCH (n) RETURN n LIMIT 25</pre>
      <h3>상속</h3>
      <p>레이블은 모든 하위 타입과 일치합니다. 상위 타입으로 질의하면 계층 전체가 답합니다 —
         다중 레이블을 따로 관리할 필요가 없습니다.</p>
      <pre class="snippet" data-run="MATCH (v:Vehicle) RETURN v.model, labels(v)">MATCH (v:Vehicle) RETURN v.model, labels(v)</pre>
      <h3>관계 벡터 검색</h3>
      <p>임베딩은 노드뿐 아니라 관계에도 저장됩니다.</p>
      <pre class="snippet" data-run="MATCH (a)-[r:CITES]->(b)&#10;RETURN a, r, b, vector.similarity(r.context_emb, $q) AS score&#10;ORDER BY score DESC LIMIT 10">MATCH (a)-[r:CITES]->(b)
RETURN a, r, b, vector.similarity(r.context_emb, $q) AS score
ORDER BY score DESC LIMIT 10</pre>
      <h3>SQL 보기</h3>
      <p>모든 읽기 질의는 PostgreSQL 이 스스로 실행 계획을 세우는 평범한 SQL 로 컴파일됩니다.
         결과 프레임의 <b>SQL</b> 탭을 열거나 다음을 실행하세요:</p>
      <pre class="snippet" data-run=":sql SELECT og_cypher_sql('default', 'MATCH (n) RETURN n')">:sql SELECT og_cypher_sql('default','MATCH (n) RETURN n')</pre>
      <h3>시간 여행</h3>
      <p>실행 버튼 옆의 시계를 열고 <b>유효 시점</b>(valid at) 과/또는 <b>기록 시점</b>(as known at) 을 정한 뒤
         같은 질의를 실행하세요. 시점은 세션 설정이라 컴파일된 SQL 은 똑같습니다 — 각 프레임 상태줄의
         지문(fingerprint)이 이를 보여 줍니다.</p>
      <h3>스키마 변경</h3>
      <p>⇄ 디자이너는 스키마를 지도로 그립니다. 속성이나 타입을 클릭하거나, 카드를 새 부모 위로 끌어 놓거나,
         원하는 변경을 평범한 말로 설명하세요 — 변경은 대기열에 올라 지도에 그려지고, 영향을 검토한 뒤
         단계별로 실행됩니다. 이름 변경과 부모 변경은 카탈로그만 고치고 행을 다시 쓰지 않으며, 각 변경은
         다시 쓴 행 수를 보고합니다.</p>
      <h3>얼마나 빠른가요?</h3>
      <p><a href="/benchmark.html">벤치마크 보고서</a>는 한 대의 머신에서 이 데이터베이스를 Neo4j, Apache AGE,
         TypeDB 와 비교합니다 — 시간을 보고하기 전에 모든 시스템의 답이 같은지 먼저 확인합니다.</p>
      <h3>명령어</h3>
      <ul class="cmds">
        <li><code>:schema</code> — 기계가 읽는 스키마</li>
        <li><code>:sql &lt;statement&gt;</code> — SQL 직접 실행</li>
        <li><code>:explain &lt;cypher&gt;</code> — 컴파일된 SQL + 실행 계획</li>
        <li><code>:why &lt;cypher&gt;</code> — 결과가 비는 이유 진단</li>
        <li><code>:changes</code> — 기록된 스키마 변경</li>
        <li><code>:snapshot [version | instant]</code> — 그 시점의 카탈로그</li>
        <li><code>:param name =&gt; value</code> — 이 페이지의 질의에 쓸 <code>$name</code> 설정 (저장하지 않음)</li>
        <li><code>:clear</code> — 결과 스트림 비우기</li>
      </ul>`

  const BENCH_LEDE = `
    같은 그래프, 같은 네 가지 질문, 한 대의 머신 — 시간을 보고하기 <em>전에</em> 모든 시스템의 답이 같은지
    먼저 확인합니다. 이 페이지의 숫자는 <code>bench/results/</code> 에서 그대로 읽어 옵니다. 손으로 옮겨 적은
    숫자가 없으므로 측정값과 어긋날 수 없습니다.`

  const BENCH_NOTES = `
    <h2>숫자가 말하는 것</h2>
    <article>
      <h3>탐색에서는 Neo4j 가 넘어야 할 기준이다</h3>
      <p>
        3홉 질문에 Neo4j 는 <b data-metric="neo4j-3hop"></b>, 우리는 <b data-metric="og-3hop"></b> 로
        Neo4j 가 <b data-metric="og-vs-neo4j"></b> 빠르며, 지연 시간이 규모에 거의 반응하지 않습니다.
        1홉과 2홉에서는 이 벤치마크가 엔진을 전혀 보지 못합니다: 측정 시간이 프로토콜 하한선, 즉 같은
        클라이언트로 <em>빈</em> 질의를 보내는 비용에 머물러 있습니다. 전송 방식이 다른 시스템끼리 비교하기
        전에 각 표의 하한선 행부터 읽으세요.
      </p>
    </article>
    <article>
      <h3>Apache AGE 는 저장소가 아니라 <code>*1..n</code> 에서 무너진다</h3>
      <p>
        AGE 와의 큰 격차는 실제이지만 저장소 결과는 아닙니다. 같은 질문을 고정 길이 패턴의 합집합 —
        TypeQL 이 TypeDB 에 강제하는 바로 그 방식 — 으로 물으면 AGE 는 <b data-metric="age-3hop"></b> 대신
        <b data-metric="age-explicit-3hop"></b> 만에 답하며, <b data-metric="age-vle-factor"></b> 차이입니다.
        1홉과 속성 스캔 시간은 여기 있는 모든 시스템과 겨룰 만합니다. 무너지는 것은 가변 길이 경로
        연산자입니다: 확장이 플래너가 들여다볼 수 없는 함수 스캔 안에서 돌고, 끝 노드를 정점 테이블 전체
        스캔과 다시 조인합니다.
      </p>
      <p class="aside">
        AGE 는 설치된 그대로는 엣지 끝점이나 속성에 인덱스를 만들지 않습니다. 이 표의 모든 시스템에는 각자의
        문서가 권하는 인덱스를 주었습니다. 인덱스 없이 AGE 를 벤치마크하면 잘못된 설정을 측정하는 것입니다.
      </p>
    </article>
    <article>
      <h3>TypeDB 는 찾기는 가장 빠르고 쓰기는 가장 느리다</h3>
      <p>
        TypeDB 는 여기서 단일 홉이 가장 빠르고 속성 조회도 가장 빠른 축입니다 — <code>@key</code> 조회는
        곧바로 속성 객체로 갑니다. 탐색에서는 타입 시스템이 더 이상 도움이 되지 않습니다: TypeQL 에는
        <code>*1..n</code> 이 없어서 제한된 깊이를 자기 접두부를 다시 걷는 논리합으로 써야 합니다.
        백만 엣지 그래프 적재에 TypeDB 는 <b data-metric="typedb-load"></b>, Neo4j 는
        <b data-metric="neo4j-load"></b> 이 걸렸습니다.
      </p>
    </article>
    <article>
      <h3>순수 SQL 하한선은 여전히 넘기 어렵다</h3>
      <p>
        인덱스 있는 테이블 두 개와 재귀 CTE — 질의 엔진도, 스키마도, Cypher 도 없이 — 가 거의 모든 칸에서
        이깁니다. 그 행은 일부러 표에 넣었습니다. 이 비교의 모든 것은 다른 제품이 아니라 그 행에 대해
        스스로를 정당화해야 합니다.
      </p>
    </article>
    <h2>이 결과가 보여 주지 않는 것</h2>
    <ul class="caveats">
      <li>머신 한 대, 프로세스 하나, <b>동시성 없음</b> — 모든 질의는 혼자 실행됐습니다.</li>
      <li>한 가지 그래프 모양의 두 규모: 균등 무작위, 고정 평균 차수. 허브도, 치우침도 없습니다.</li>
      <li>읽기 질의 네 개. 측정 중 쓰기 없음, 최단 경로 없음, LDBC SNB 없음.</li>
      <li>커뮤니티판과 기본 설정. 이 작업에 맞춰 튜닝한 엔진은 없습니다.</li>
      <li>내내 웜 캐시. 콜드 스타트는 측정하지 않았습니다.</li>
      <li>
        일부 시스템은 같은 시드 그래프로 따로 실행해 측정했습니다 — TypeDB 적재만 몇 분이 걸립니다. 같은
        머신, 같은 엣지 목록, 같은 방법이지만 같은 시각은 아닙니다. 각 표에 열마다 어느 실행에서 왔는지
        적어 두었습니다.
      </li>
    </ul>
    <p class="more">
      전체 방법, 질의문, 페이지 수, 그리고 AGE 결과 뒤의 <code>EXPLAIN</code> 출력:
      <code>docs/benchmark.md</code>. 측정 도구는 <code>bench/harness.py</code> 이며, 시스템들의 답이
      다르면 스스로 그 시간을 무효로 합니다.
    </p>`

  // static prose, swapped once: [selector, Korean HTML]
  const BLOCKS = [
    ['.panel[data-panel="help"] .help', HELP],
    ['main > h1', 'Ontological 대 Neo4j, Apache AGE, TypeDB'],
    ['main > .lede', BENCH_LEDE],
    ['main > .notes', BENCH_NOTES],
  ]

  const cache = new Map()
  function core(s) {
    if (Object.prototype.hasOwnProperty.call(EXACT, s)) return EXACT[s]
    for (const [re, to] of PATTERNS) {
      const m = s.match(re)
      if (!m) continue
      const out = typeof to === 'function' ? to(m, tr) : s.replace(re, to)
      if (out !== undefined) return out
    }
    return undefined
  }
  /** Korean for this text, keeping the surrounding whitespace; the text itself when there is none. */
  function tr(s, inline = true) {
    if (typeof s !== 'string' || !/[A-Za-z]/.test(s)) return s
    const key = (inline ? '1' : '0') + s
    if (cache.has(key)) return cache.get(key)
    const [, lead, body, tail] = s.match(/^(\s*)([\s\S]*?)(\s*)$/)
    let out = core(body)
    if (out === undefined && inline) {
      out = INLINE.reduce((acc, [re, to]) => acc.replace(re, to), body)
      if (out === body) out = undefined
    }
    out = out === undefined ? s : lead + out + tail
    cache.set(key, out)
    return out
  }

  const ATTRS = ['title', 'placeholder', 'aria-label']
  function text(node) {
    const el = node.parentElement
    const v = node.nodeValue
    if (!el || !/[A-Za-z]/.test(v) || el.closest(HARD)) return
    const body = v.trim()
    let out
    for (const [sel, en, ko] of CONTEXT) if (en === body && el.closest(sel)) { out = v.replace(body, ko); break }
    if (out === undefined) {
      if (el.closest(DATA) && !/\s/.test(body)) return
      out = tr(v, !el.closest(DATA))
    }
    if (out !== v) node.nodeValue = out
  }
  function attrs(el) {
    for (const a of ATTRS) {
      const v = el.getAttribute(a)
      if (v && /[A-Za-z]/.test(v)) { const out = tr(v, false); if (out !== v) el.setAttribute(a, out) }
    }
  }
  function walk(node) {
    if (node.nodeType === 3) return text(node)
    if (node.nodeType !== 1) return
    attrs(node)
    if (node.matches(HARD)) return
    for (let c = node.firstChild; c; c = c.nextSibling) walk(c)
  }

  // the benchmark fills numbers into its prose (fillMetrics); keep any it already put there
  for (const [sel, html] of BLOCKS) {
    const el = document.querySelector(sel)
    if (!el) continue
    const filled = [...el.querySelectorAll('[data-metric]')].map((m) => [m.dataset.metric, m.textContent])
    el.innerHTML = html
    for (const [k, v] of filled) if (v) el.querySelectorAll(`[data-metric="${k}"]`).forEach((m) => { m.textContent = v })
  }
  document.title = tr(document.title)
  document.documentElement.lang = 'ko'
  const orig = window.alert
  window.alert = function (msg, ...rest) { return orig.call(window, tr(String(msg)), ...rest) }
  walk(document.body)
  new MutationObserver((list) => {
    for (const m of list) {
      if (m.type === 'characterData') text(m.target)
      else if (m.type === 'attributes') attrs(m.target)
      else m.addedNodes.forEach(walk)
    }
  }).observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS })

  window.osPortalKo = { tr }
})()
