// 여러 원천 조인 · `= (SELECT MAX(…))` 하위 쿼리 — Studio 의 데이터 패브릭 SQL 경로(브리지 text2sql/direct-sql)로
// 실습 원천(Oracle · PostgreSQL · MySQL)에 같은 질문을 두 모양으로 묻고 결과를 견준다:
//   하위 쿼리 모양   … AND h.c091 = (SELECT MAX(c091) FROM pers.tb33)
//   파생 테이블 모양 … JOIN (SELECT MAX(c091) AS d FROM pers.tb33) m ON h.c091 = m.d   (기대값 — 이미 맞게 나오던 모양)
// 결과를 JSON 과 HTML 로 남기고, HTML 을 헤드리스 Chromium 으로 찍는다(창을 띄우지 않는다).
//
//   node run_e2e.js --web <Studio 로컬 origin 포트> --label before|after [--chromium <실행 파일>] [--module <og_connectors 파일>]
// 데이터소스 이름은 실습 등록 그대로: org · toe · quota · code · hist(Oracle), plan · budget(PostgreSQL), pers · eapv(MySQL).
'use strict'
const fs = require('fs')
const path = require('path')
const crypto = require('crypto')
const { chromium } = require('playwright-core')

const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i > 0 ? process.argv[i + 1] : d }
const WEB = Number(arg('web'))
const LABEL = arg('label', 'after')
const OUT = __dirname

const CASES = [
  { id: 'C1', title: '두 원천 조인(구축 에이전트가 쓴 모양) — 정원(Oracle) × 현원(MySQL), 최신 기준일',
    engines: 'Oracle × MySQL',
    sub: 'SELECT count(*) AS n FROM quota.TB09 q JOIN pers.tb33 h ON h.c001 = q.C001 AND h.c012 = q.C012 AND h.c091 = (SELECT MAX(c091) FROM pers.tb33)',
    expect: 'SELECT count(*) AS n FROM quota.TB09 q JOIN pers.tb33 h ON h.c001 = q.C001 AND h.c012 = q.C012 JOIN (SELECT MAX(c091) AS d FROM pers.tb33) m ON h.c091 = m.d' },
  { id: 'C2', title: '한 원천 · 날짜 = MAX', engines: 'MySQL',
    sub: 'SELECT count(*) AS n FROM pers.tb33 h WHERE h.c091 = (SELECT MAX(c091) FROM pers.tb33)',
    expect: 'SELECT count(*) AS n FROM pers.tb33 h JOIN (SELECT MAX(c091) AS d FROM pers.tb33) m ON h.c091 = m.d' },
  { id: 'C3', title: '한 원천 · 숫자 = MIN', engines: 'MySQL',
    sub: 'SELECT count(*) AS n FROM pers.tb33 h WHERE h.c086 = (SELECT MIN(c086) FROM pers.tb33)',
    expect: 'SELECT count(*) AS n FROM pers.tb33 h JOIN (SELECT MIN(c086) AS v FROM pers.tb33) m ON h.c086 = m.v' },
  { id: 'C4', title: '한 원천 · 날짜 < MAX', engines: 'MySQL',
    sub: 'SELECT count(*) AS n FROM pers.tb33 h WHERE h.c091 < (SELECT MAX(c091) FROM pers.tb33)',
    expect: 'SELECT count(*) AS n FROM pers.tb33 h JOIN (SELECT MAX(c091) AS d FROM pers.tb33) m ON h.c091 < m.d' },
  { id: 'C5', title: '다른 원천의 MAX 를 MySQL 조건에 — 계획(PostgreSQL)의 최신 시행일 이전 현원', engines: 'MySQL ← PostgreSQL',
    sub: 'SELECT count(*) AS n FROM pers.tb33 h WHERE h.c091 <= (SELECT MAX(c004) FROM plan.tb41)',
    expect: 'SELECT count(*) AS n FROM pers.tb33 h JOIN (SELECT MAX(c004) AS d FROM plan.tb41) m ON h.c091 <= m.d' },
  { id: 'C6', title: '상관 하위 쿼리(부대별 최신 기준일) — 원래도 맞음', engines: 'MySQL',
    sub: 'SELECT count(*) AS n FROM pers.tb33 h WHERE h.c091 = (SELECT MAX(x.c091) FROM pers.tb33 x WHERE x.c001 = h.c001)',
    expect: 'SELECT count(*) AS n FROM pers.tb33 h JOIN (SELECT c001, MAX(c091) AS d FROM pers.tb33 GROUP BY c001) m ON m.c001 = h.c001 AND h.c091 = m.d' },
  { id: 'C7', title: '대조 — Oracle 한 원천 · 날짜 = MAX', engines: 'Oracle',
    sub: 'SELECT count(*) AS n FROM toe.TB05 t WHERE t.C004 = (SELECT MAX(C004) FROM toe.TB05)',
    expect: 'SELECT count(*) AS n FROM toe.TB05 t JOIN (SELECT MAX(C004) AS d FROM toe.TB05) m ON t.C004 = m.d' },
  { id: 'C8', title: '대조 — PostgreSQL 한 원천 · 정수 = MAX', engines: 'PostgreSQL',
    sub: 'SELECT count(*) AS n FROM budget.tb51 b WHERE b.c090 = (SELECT MAX(c090) FROM budget.tb51)',
    expect: 'SELECT count(*) AS n FROM budget.tb51 b JOIN (SELECT MAX(c090) AS y FROM budget.tb51) m ON b.c090 = m.y' },
]

async function sql(text) {
  const r = await fetch(`http://127.0.0.1:${WEB}/fabric-bridge/text2sql/direct-sql`, {
    method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ sql: text }),
  })
  const b = await r.json()
  if (b.status !== 'success') return { error: b.error_message || JSON.stringify(b) }
  return { n: Number(b.rows[0][0]), ms: b.execution_time_ms }
}

const esc = (s) => String(s).replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]))

async function main() {
  if (!WEB) throw new Error('--web <port>')
  const mod = arg('module')
  const module = mod && fs.existsSync(mod) ? { file: path.basename(mod), sha256: crypto.createHash('sha256').update(fs.readFileSync(mod)).digest('hex').slice(0, 16) } : null
  const rows = []
  for (const c of CASES) {
    const a = await sql(c.sub)
    const e = await sql(c.expect)
    rows.push({ ...c, actual: a, expected: e, same: !a.error && !e.error && a.n === e.n })
  }
  const result = { label: LABEL, at: new Date().toISOString(), module, cases: rows, passed: rows.filter((r) => r.same).length, total: rows.length }
  fs.writeFileSync(path.join(OUT, `results-${LABEL}.json`), JSON.stringify(result, null, 2))

  const head = LABEL === 'before' ? '고치기 전 — Ontological Studio 0.1.4 의 커넥터' : '고친 뒤 — 패치한 og_connectors'
  const html = `<!doctype html><meta charset="utf-8"><style>
body{font:14px/1.5 -apple-system,"Apple SD Gothic Neo",sans-serif;margin:24px;color:#1d2330}
h1{font-size:20px;margin:0 0 4px} .sub{color:#5b6475;margin-bottom:16px}
table{border-collapse:collapse;width:100%} th,td{border:1px solid #d8dde6;padding:6px 8px;vertical-align:top;text-align:left}
th{background:#f3f5f9;white-space:nowrap} td:last-child{white-space:nowrap} td.n{text-align:right;font-variant-numeric:tabular-nums;font-weight:600}
code{font:12px ui-monospace,Menlo,monospace;color:#39425a;white-space:pre-wrap;word-break:break-all}
.ok{color:#0b7a3e;font-weight:700} .bad{color:#c62828;font-weight:700} .sum{margin-top:12px;font-weight:600}
</style>
<h1>여러 원천 조인 · <code>= (SELECT MAX(…))</code> 하위 쿼리 — ${esc(head)}</h1>
<div class="sub">경로: Studio 데이터 패브릭 SQL(브리지 <code>/fabric-bridge/text2sql/direct-sql</code>, FABRIC_BRIDGE_SQL=true) · 원천: 실습 Oracle · PostgreSQL · MySQL(읽기 전용 계정) · ${esc(result.at)}${module ? ` · ${esc(module.file)} sha256 ${esc(module.sha256)}…` : ''}</div>
<table><tr><th>사례</th><th>원천</th><th>하위 쿼리 모양</th><th>행 수</th><th>파생 테이블 모양(기대)</th><th>행 수</th><th>판정</th></tr>
${rows.map((r) => `<tr><td><b>${r.id}</b> ${esc(r.title)}</td><td>${esc(r.engines)}</td><td><code>${esc(r.sub)}</code></td>
<td class="n">${r.actual.error ? `<span class="bad">${esc(r.actual.error)}</span>` : r.actual.n}</td><td><code>${esc(r.expect)}</code></td>
<td class="n">${r.expected.error ? `<span class="bad">${esc(r.expected.error)}</span>` : r.expected.n}</td>
<td>${r.same ? '<span class="ok">일치</span>' : '<span class="bad">틀림(오류 없이)</span>'}</td></tr>`).join('\n')}
</table><div class="sum">${result.passed} / ${result.total} 일치</div>`
  const htmlFile = path.join(OUT, `results-${LABEL}.html`)
  fs.writeFileSync(htmlFile, html)
  const browser = await chromium.launch({ headless: true, executablePath: arg('chromium') })
  const page = await browser.newPage({ viewport: { width: 1500, height: 900 }, deviceScaleFactor: 1 })
  await page.goto('file://' + htmlFile)
  await page.screenshot({ path: path.join(OUT, `${LABEL === 'before' ? '01' : '02'}-${LABEL}.png`), fullPage: true })
  await browser.close()
  console.log(JSON.stringify({ label: LABEL, passed: result.passed, total: result.total, cases: rows.map((r) => [r.id, r.actual.n ?? r.actual.error, r.expected.n ?? r.expected.error]) }))
}
main().catch((e) => { console.error(e); process.exit(1) })
