// 2nd edition slides (title, how it was measured, what the 1st edition found, the scoreboards, what is still open) —
// HTML rendered to 1920×1080 PNGs. Numbers come from slides-data.json (written by fill_slides_data.py from the
// measurement files), never typed into the HTML. Same chart style as the 1st edition.
//   CHROME_PATH=<chrome for testing> node make_slides.js     → capture/slides/*.png + frames.json
'use strict'
const path = require('path')
const fs = require('fs')
const ROOT = path.resolve(__dirname, '..', '..')
const { chromium } = require(path.join(ROOT, 'node_modules', 'playwright-core'))
const HERE = __dirname
const OUT = path.join(HERE, 'capture', 'slides')
const D = JSON.parse(fs.readFileSync(path.join(HERE, 'slides-data.json'), 'utf8'))

// product colours, validated as a pair in the 1st edition (dataviz validate_palette on #fcfcfb). "Studio 1판" is the
// same product at an earlier state, so it keeps Studio's hue with a 45° hatch (secondary encoding) instead of a new
// hue; every bar is labelled by name and value.
const NV = '#76b900', ST = '#00938a'
const HATCH = `repeating-linear-gradient(45deg, ${ST} 0 6px, #cfe9e6 6px 12px)`
const fill = (p) => (p === 'nvidia' ? NV : p === 'studio_before' ? HATCH : ST)
const css = `
  * { box-sizing: border-box; margin: 0; padding: 0 }
  body { width: 1920px; height: 1080px; background: #fcfcfb; color: #1d1d1b; font-family: 'Apple SD Gothic Neo', sans-serif;
         padding: 80px 120px 220px; display: flex; flex-direction: column }  /* bottom 220px: the burned-in caption sits there */
  .kicker { font-size: 30px; color: #6b6a63; letter-spacing: .02em; margin-bottom: 16px }
  h1 { font-size: 60px; font-weight: 800; line-height: 1.2; margin-bottom: 36px }
  h1 small { display: block; font-size: 36px; font-weight: 500; color: #4a4943; margin-top: 18px }
  .tag { display: inline-block; padding: 6px 18px; border-radius: 10px; font-size: 26px; font-weight: 700; color: #fff }
  .nv { background: ${NV} } .st { background: ${ST} } .stb { background: ${HATCH}; color: #1d1d1b }
  .grid { display: grid; gap: 28px 48px }
  .fact { font-size: 34px; line-height: 1.45 }
  .fact b { font-size: 64px; font-weight: 800; display: block }
  .muted { color: #6b6a63 }
  table { border-collapse: collapse; font-size: 30px; width: 100% }
  th, td { padding: 14px 18px; border-bottom: 2px solid #e8e7e2; text-align: left; vertical-align: top }
  th { font-size: 26px; color: #4a4943; font-weight: 700 }
  td.ok { color: #1d6b2a; font-weight: 700 } td.bad { color: #b3261e; font-weight: 700 } td.part { color: #8a5a00; font-weight: 700 }
  .bars { display: flex; flex-direction: column; gap: 16px }
  .bar-row { display: grid; grid-template-columns: 470px 1fr; align-items: center; gap: 20px; font-size: 30px }
  .bar-track { height: 48px; position: relative }
  .bar { height: 48px; border-radius: 0 4px 4px 0; position: relative }
  .bar span { position: absolute; left: calc(100% + 14px); top: 4px; font-size: 32px; font-weight: 800; color: #1d1d1b; white-space: nowrap }
  .panel h2 { font-size: 34px; margin-bottom: 22px }
  ul { padding-left: 36px } li { font-size: 31px; line-height: 1.5; margin-bottom: 8px }
  .cards { display: grid; grid-template-columns: 1fr 1fr; gap: 48px }
  .card { border: 3px solid #e8e7e2; border-radius: 18px; padding: 36px 40px; background: #fff }
  .card h2 { font-size: 36px; margin-bottom: 20px }
  .card .big { font-size: 76px; font-weight: 800; line-height: 1.1 }
  .card .big small { font-size: 34px; font-weight: 600; color: #4a4943; margin-left: 10px }
  .rows { display: flex; flex-direction: column; gap: 22px }
  .row { display: grid; grid-template-columns: 400px 1fr; gap: 32px; font-size: 32px; line-height: 1.45; padding-bottom: 18px; border-bottom: 2px solid #e8e7e2 }
  .row b { font-size: 34px }
  .foot { margin-top: auto; font-size: 24px; color: #6b6a63; line-height: 1.5 }
  table.tut th .tag { font-size: 21px; white-space: nowrap; padding: 6px 12px }
  .legend { display: flex; gap: 28px; font-size: 26px; color: #4a4943; margin-bottom: 26px; align-items: center }
  .legend i { display: inline-block; width: 30px; height: 22px; border-radius: 3px; margin-right: 10px; vertical-align: -3px }
`
const page = (body) => `<!doctype html><html lang="ko"><head><meta charset="utf-8"><style>${css}</style></head><body>${body}</body></html>`
const bars = (rows, max, unit = '%', o = {}) => `<div class="bars">${rows.map((r) => `
  <div class="bar-row" style="${o.label ? `grid-template-columns:${o.label}px 1fr` : ''}"><div>${r.label}</div><div class="bar-track">
    <div class="bar" style="width:${(r.value / max) * (o.scale || 74)}%;background:${fill(r.product)}"><span>${r.text || r.value + unit}</span></div>
  </div></div>`).join('')}</div>`
const legend = () => `<div class="legend"><span><i style="background:${NV}"></i>NVIDIA (11-14 결과 재사용)</span>
  <span><i style="background:${HATCH}"></i>Studio 1판 (11-14)</span><span><i style="background:${ST}"></i>Studio 지금 (보완 후 3회차)</span></div>`
const mark = (v) => {
  if (!v) return '<td class="muted">—</td>'
  if (v.ok === 'partial') return `<td class="part">△ ${v.text}</td>`
  return v.ok ? `<td class="ok">✓ ${v.text}</td>` : `<td class="bad">✗ ${v.text}</td>`
}

const SLIDES = {
  title: () => page(`
    <div class="kicker">${D.date} · ${D.edition} · 같은 원천 · 같은 질문 · 같은 채점</div>
    <h1 style="font-size:76px;margin-top:110px">NVIDIA Auto Ontology 튜토리얼을<br>Ontological Studio로 따라 하기
      <small>2판 — 1판에서 드러난 약점을 세 차례 고친 뒤, Wide World Importers 예제로 다시</small></h1>
    <div style="display:flex;gap:20px;margin-top:24px"><span class="tag nv">NVIDIA Auto Ontology ${D.nvidia_version} · 11-14 결과</span><span class="tag st">Ontological Studio ${D.studio_version}</span></div>
    <div class="foot">${D.models_note}</div>`),
  method: () => page(`
    <div class="kicker">어떻게 쟀나</div>
    <h1>같은 원천, 같은 질문, 같은 채점으로 세 번 다시 쟀습니다</h1>
    <div class="rows">${D.method.map((r) => `<div class="row"><b>${r[0]}</b><div>${r[1]}</div></div>`).join('')}</div>
    <div class="foot">${D.models_note}</div>`),
  recap: () => page(`
    <div class="kicker">1판(11-14)에서 드러난 Studio의 약점 → 세 차례 보완</div>
    <h1>무엇이 문제였고, 무엇을 고쳤나</h1>
    <table><tr><th style="width:28%">1판의 약점</th><th style="width:34%">그때 화면에서</th><th><span class="tag st">지금</span></th></tr>
    ${D.recap.map((r) => `<tr><td><b>${r[0]}</b></td><td class="muted">${r[1]}</td><td>${r[2]}</td></tr>`).join('')}</table>
    <div class="foot">NVIDIA의 강점은 그대로입니다 — 연결만 하면 용어와 조인이 자동으로 생깁니다(11-14, 용어 51개).</div>`),
  relations: () => page(`
    <div class="kicker">원천 DB가 선언한 외래 키 중 업무 키 ${D.rel.truth}개를 정답으로 채점 · NVIDIA는 다시 돌리지 않음</div>
    <h1>조인(관계) 자동 추론 — 1판과 지금</h1>
    ${legend()}
    <div class="grid" style="grid-template-columns:1fr 1fr">
      <div class="panel"><h2>제안한 것 중 맞은 비율</h2>${bars(D.rel.precision, 100, '%', { label: 360, scale: 52 })}</div>
      <div class="panel"><h2>정답 중 찾아낸 비율</h2>${bars(D.rel.recall, 100, '%', { label: 360, scale: 52 })}</div>
    </div>
    <ul style="margin-top:40px">${D.rel.notes.map((n) => `<li>${n}</li>`).join('')}</ul>`),
  ontology: () => page(`
    <div class="kicker">표 → 클래스 · 관계 — 1판에는 없던 길</div>
    <h1>온톨로지를 만드는 두 가지 길</h1>
    <div class="cards">
      <div class="card"><h2>자동 초안 — 「온톨로지 초안 만들기」 한 번</h2>
        <div class="big">${D.ontology.draft.classes}<small>클래스</small> · ${D.ontology.draft.relationships}<small>관계</small></div>
        <ul style="margin-top:24px"><li>${D.ontology.draft.seconds}초 만에 만들고 발행</li><li>이름 · 동의어 · 설명을 함께 적음</li>
        <li>모두 <b>검토 대기(미인증)</b> — 사람이 확인하고 인증</li><li>이력 표 · 뷰 ${D.ontology.draft.skipped}개는 클래스로 만들지 않음</li></ul></div>
      <div class="card"><h2>사람 검토본 — 목록을 호출 한 번에</h2>
        <div class="big">${D.ontology.review.classes}<small>클래스</small> · ${D.ontology.review.relationships}<small>관계</small></div>
        <ul style="margin-top:24px"><li>${D.ontology.review.seconds}초 만에 만들고 발행</li><li>1판에서는 「발행 먼저 → 가상 노드」 우회 순서로만 됐음</li>
        <li>클래스는 모두 가상 노드 — 데이터는 원천에 두고 질의할 때 읽음</li></ul></div>
    </div>
    <div class="foot">3회차 측정. 이 영상의 녹화에서 초안을 만드는 데 걸린 시간도 2초가 안 됐습니다.</div>`),
  tutorial: () => page(`
    <div class="kicker">튜토리얼 질문 · 같은 원천에서 직접 SQL로 낸 정답과 대조</div>
    <h1>튜토리얼 질문 결과</h1>
    <table class="tut" style="font-size:27px"><tr><th style="width:21%">질문</th><th>정답</th><th><span class="tag nv">NVIDIA · ${D.nv_model}</span></th><th><span class="tag nv">NVIDIA · ${D.nv_frontier}</span></th><th><span class="tag st">Studio 자동 초안</span></th><th><span class="tag st">Studio 사람 검토본</span></th></tr>
    ${D.tutorial.map((r) => `<tr><td>${r.q}</td><td>${r.gold}</td>${mark(r.nv)}${mark(r.nvf)}${mark(r.draft)}${mark(r.review)}</tr>`).join('')}</table>
    <div class="foot">${D.tutorial_note}</div>`),
  eval: () => page(`
    <div class="kicker">NVIDIA auto-ontology-eval 의 Wide World Importers 평가 세트 중 정답 SQL이 성립하는 ${D.eval.n}문항</div>
    <h1>평가 세트 — 정답 행과 같은 결과를 낸 문항 수</h1>
    ${legend()}
    ${bars(D.eval.bars, D.eval.n, '')}
    <ul style="margin-top:40px">${D.eval.notes.map((n) => `<li>${n}</li>`).join('')}</ul>`),
  time: () => page(`
    <div class="kicker">평가 세트 ${D.eval.n}문항 · 질문당 걸린 시간(중앙값)</div>
    <h1>답하는 데 걸린 시간</h1>
    ${legend()}
    ${bars(D.time.bars, 45, '')}
    <div style="margin-top:40px;font-size:32px"><b>Studio 질문당 도구 호출</b>&nbsp;&nbsp;${D.time.tools.map((t) => `${t[0]} <b>${t[1]}번</b>`).join('&nbsp;&nbsp;→&nbsp;&nbsp;')}</div>
    <ul style="margin-top:24px">${D.time.notes.map((n) => `<li>${n}</li>`).join('')}</ul>`),
  stability: () => page(`
    <div class="kicker">세 차례 측정 내내</div>
    <h1>멈추지 않고, 밖으로 나가지 않는다</h1>
    <div class="grid" style="grid-template-columns:repeat(3,1fr);margin-bottom:44px">
      ${D.stability.facts.map((f) => `<div class="fact"><b>${f[0]}</b>${f[1]}</div>`).join('')}
    </div>
    <ul>${D.stability.notes.map((n) => `<li>${n}</li>`).join('')}</ul>`),
  open: () => page(`
    <div class="kicker">남은 일</div>
    <h1>아직 풀지 못한 것</h1>
    <div class="rows">${D.open.map((r) => `<div class="row"><b>${r[0]}</b><div>${r[1]}</div></div>`).join('')}</div>
    <div class="foot">NVIDIA 쪽은 11-14 결과를 재사용했습니다. ${D.models_note}</div>`),
}

;(async () => {
  fs.rmSync(OUT, { recursive: true, force: true })
  fs.mkdirSync(OUT, { recursive: true })
  const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH })
  const p = await (await browser.newContext({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 })).newPage()
  const frames = {}
  let over = 0
  for (const [name, make] of Object.entries(SLIDES)) {
    await p.setContent(make(), { waitUntil: 'load' })
    await p.waitForTimeout(300)
    // nothing may spill past the slide (the footer sits at the bottom with margin-top:auto)
    const o = await p.evaluate(() => document.documentElement.scrollHeight > 1080 || document.documentElement.scrollWidth > 1920)
    if (o) { over++; console.warn(`slide ${name} overflows 1920×1080`) }
    const file = `${name}.png`
    await p.screenshot({ path: path.join(OUT, file) })
    frames[name] = { frames: [{ full: file }] }
  }
  fs.writeFileSync(path.join(OUT, 'frames.json'), JSON.stringify(frames, null, 1))
  await browser.close()
  console.log('slides:', Object.keys(frames).join(' '), over ? `(${over} overflow)` : '(no overflow)')
})().catch((e) => { console.error(e); process.exit(1) })
