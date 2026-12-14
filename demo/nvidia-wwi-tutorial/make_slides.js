// The video's own slides (title, the data, the scoreboards, the summary) — HTML rendered to 1920×1080 PNGs.
// Numbers come from slides-data.json (filled from the measured results), never typed into the HTML.
//   CHROME_PATH=<chrome for testing> node make_slides.js     → capture/slides/*.png + frames.json
'use strict'
const path = require('path')
const fs = require('fs')
const ROOT = path.resolve(__dirname, '..', '..')
const { chromium } = require(path.join(ROOT, 'node_modules', 'playwright-core'))
const HERE = __dirname
const OUT = path.join(HERE, 'capture', 'slides')
const D = JSON.parse(fs.readFileSync(path.join(HERE, 'slides-data.json'), 'utf8'))

// product colours, validated as a pair (dataviz validate_palette: all checks pass on #fcfcfb; values are labelled)
const NV = '#76b900', ST = '#00938a'
const css = `
  * { box-sizing: border-box; margin: 0; padding: 0 }
  body { width: 1920px; height: 1080px; background: #fcfcfb; color: #1d1d1b; font-family: 'Apple SD Gothic Neo', sans-serif;
         padding: 90px 120px; display: flex; flex-direction: column }
  .kicker { font-size: 30px; color: #6b6a63; letter-spacing: .02em; margin-bottom: 18px }
  h1 { font-size: 64px; font-weight: 800; line-height: 1.2; margin-bottom: 40px }
  h1 small { display: block; font-size: 36px; font-weight: 500; color: #4a4943; margin-top: 18px }
  .tag { display: inline-block; padding: 6px 18px; border-radius: 10px; font-size: 26px; font-weight: 700; color: #fff }
  .nv { background: ${NV} } .st { background: ${ST} }
  .grid { display: grid; gap: 28px 48px }
  .fact { font-size: 36px; line-height: 1.5 }
  .fact b { font-size: 56px; font-weight: 800; display: block }
  .muted { color: #6b6a63 }
  table { border-collapse: collapse; font-size: 32px; width: 100% }
  th, td { padding: 16px 20px; border-bottom: 2px solid #e8e7e2; text-align: left; vertical-align: top }
  th { font-size: 28px; color: #4a4943; font-weight: 700 }
  td.ok { color: #1d6b2a; font-weight: 700 } td.bad { color: #b3261e; font-weight: 700 }
  .bars { display: flex; flex-direction: column; gap: 14px }
  .bar-row { display: grid; grid-template-columns: 430px 1fr; align-items: center; gap: 20px; font-size: 30px }
  .bar-track { height: 46px; position: relative }
  .bar { height: 46px; border-radius: 0 4px 4px 0; position: relative }
  .bar span { position: absolute; left: calc(100% + 14px); top: 4px; font-size: 32px; font-weight: 800; color: #1d1d1b; white-space: nowrap }
  .panel h2 { font-size: 34px; margin-bottom: 22px }
  ul { padding-left: 36px } li { font-size: 34px; line-height: 1.55; margin-bottom: 10px }
  .cols { display: grid; grid-template-columns: repeat(3, 1fr); gap: 40px }
  .col h2 { font-size: 34px; margin-bottom: 18px; padding-bottom: 10px; border-bottom: 4px solid #1d1d1b }
  .col li { font-size: 29px }
  .foot { margin-top: auto; font-size: 24px; color: #6b6a63 }
`
const page = (body) => `<!doctype html><html lang="ko"><head><meta charset="utf-8"><style>${css}</style></head><body>${body}</body></html>`
const bars = (rows, max, unit = '%') => `<div class="bars">${rows.map((r) => `
  <div class="bar-row"><div>${r.label}</div><div class="bar-track">
    <div class="bar" style="width:${(r.value / max) * 82}%;background:${r.product === 'nvidia' ? NV : ST}"><span>${r.text || r.value + unit}</span></div>
  </div></div>`).join('')}</div>`
const mark = (v) => (v && v.ok ? `<td class="ok">✓ ${v.text}</td>` : v ? `<td class="bad">✗ ${v.text}</td>` : '<td class="muted">—</td>')

const SLIDES = {
  title: () => page(`
    <div class="kicker">${D.date} · 같은 원천 · 같은 질문</div>
    <h1 style="font-size:78px;margin-top:120px">NVIDIA Auto Ontology 튜토리얼을<br>Ontological Studio로 따라 하기
      <small>Wide World Importers 예제를 두 제품에서 나란히</small></h1>
    <div style="display:flex;gap:20px;margin-top:30px"><span class="tag nv">NVIDIA Auto Ontology ${D.nvidia_version}</span><span class="tag st">Ontological Studio ${D.studio_version}</span></div>
    <div class="foot">${D.models_note}</div>`),
  steps: () => page(`
    <div class="kicker">NVIDIA README · Quickstart</div>
    <h1>튜토리얼이 하는 일, 그리고 Studio에서 대응하는 단계</h1>
    <table><tr><th style="width:8%">단계</th><th style="width:46%"><span class="tag nv">NVIDIA Auto Ontology</span></th><th><span class="tag st">Ontological Studio</span></th></tr>
    ${D.steps.map((s, i) => `<tr><td>${i + 1}</td><td>${s[0]}</td><td>${s[1]}</td></tr>`).join('')}</table>`),
  data: () => page(`
    <div class="kicker">예제 원천 — Microsoft Wide World Importers (PostgreSQL 판)</div>
    <h1>도매 판매 회사 한 곳의 업무 데이터</h1>
    <div class="grid" style="grid-template-columns:repeat(3,1fr)">
      ${D.data.map((f) => `<div class="fact"><b>${f[0]}</b>${f[1]}</div>`).join('')}
    </div>
    <div class="foot">${D.data_note}</div>`),
  relations: () => page(`
    <div class="kicker">원천 DB가 선언한 외래 키 98개(업무 69 · 감사 열 29)를 정답으로 채점</div>
    <h1>조인(관계) 자동 추론</h1>
    <div class="grid" style="grid-template-columns:1fr 1fr">
      <div class="panel"><h2>업무 키 — 제안한 것 중 맞은 비율</h2>${bars(D.rel.precision, 100)}</div>
      <div class="panel"><h2>업무 키 — 정답 중 찾아낸 비율</h2>${bars(D.rel.recall, 100)}</div>
    </div>
    <ul style="margin-top:44px">${D.rel.notes.map((n) => `<li>${n}</li>`).join('')}</ul>`),
  tutorial: () => page(`
    <div class="kicker">튜토리얼 질문 · 같은 원천에서 직접 SQL로 낸 정답과 대조</div>
    <h1>튜토리얼 질문 결과</h1>
    <table><tr><th>질문</th><th>정답</th><th><span class="tag nv">NVIDIA · ${D.nv_model}</span></th>${D.has_frontier ? `<th><span class="tag nv">NVIDIA · ${D.nv_frontier}</span></th>` : ''}<th><span class="tag st">Studio</span></th></tr>
    ${D.tutorial.map((r) => `<tr><td>${r.q}</td><td>${r.gold}</td>${mark(r.nv)}${D.has_frontier ? mark(r.nvf) : ''}${mark(r.st)}</tr>`).join('')}</table>
    <div class="foot">${D.tutorial_note}</div>`),
  eval: () => page(`
    <div class="kicker">NVIDIA auto-ontology-eval 의 Wide World Importers 평가 세트 41문항 중 정답 SQL이 성립하는 ${D.eval.n}문항</div>
    <h1>평가 세트 — 정답 행과 같은 결과를 낸 문항</h1>
    ${bars(D.eval.bars, D.eval.n, '')}
    <ul style="margin-top:44px">${D.eval.notes.map((n) => `<li>${n}</li>`).join('')}</ul>`),
  agent: () => page(`
    <div class="kicker">사람 검토 없이 — Studio 구축 에이전트에 데이터소스 다섯 개와 질문 두 개만 줬을 때</div>
    <h1>그대로 맡기면 무슨 일이 생기나</h1>
    <div class="grid" style="grid-template-columns:repeat(4,1fr);margin-bottom:40px">
      ${D.agent.facts.map((f) => `<div class="fact"><b>${f[0]}</b>${f[1]}</div>`).join('')}
    </div>
    <ul>${D.agent.notes.map((n) => `<li>${n}</li>`).join('')}</ul>`),
  summary: () => page(`
    <div class="kicker">정리</div>
    <h1>무엇이 달랐나</h1>
    <div class="cols">${D.summary.map((c) => `<div class="col"><h2>${c.title}</h2><ul>${c.items.map((i) => `<li>${i}</li>`).join('')}</ul></div>`).join('')}</div>`),
}

;(async () => {
  fs.rmSync(OUT, { recursive: true, force: true })
  fs.mkdirSync(OUT, { recursive: true })
  const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH })
  const p = await (await browser.newContext({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 })).newPage()
  const frames = {}
  for (const [name, make] of Object.entries(SLIDES)) {
    if (name === 'eval' && !D.eval) continue
    await p.setContent(make(), { waitUntil: 'load' })
    await p.waitForTimeout(300)
    // nothing may spill past the slide
    const over = await p.evaluate(() => document.documentElement.scrollHeight > 1080 || document.documentElement.scrollWidth > 1920)
    if (over) console.warn(`slide ${name} overflows 1920×1080`)
    const file = `${name}.png`
    await p.screenshot({ path: path.join(OUT, file) })
    frames[name] = { frames: [{ full: file }] }
  }
  fs.writeFileSync(path.join(OUT, 'frames.json'), JSON.stringify(frames, null, 1))
  await browser.close()
  console.log('slides:', Object.keys(frames).join(' '))
})().catch((e) => { console.error(e); process.exit(1) })
