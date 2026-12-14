// Results video slides: how Ontological Studio closed its gap with NVIDIA Auto Ontology on WWI over evaluations r1..r8.
// HTML + inline SVG rendered at a low logical resolution (1280×720, device scale 1.5 → 1920×1080 PNG) so text stays large.
// Every number comes from data.json (the evaluator's aggregates) — none is typed into the markup.
//   CHROME_PATH=<chrome-headless-shell> node make_slides.js     → capture/slides/*.png + frames.json
//   ONLY=joins,eval node make_slides.js                          → just those slides (frames.json is merged)
// Chart method: dataviz skill — one axis per chart, palette = reference slots 1·2 (validated, light surface #fcfcfb),
// NVIDIA is a gray reference line (the subject is Studio: emphasis form), selective direct labels + legend.
'use strict'
const path = require('path')
const fs = require('fs')
const ROOT = path.resolve(__dirname, '..', '..')
const { chromium } = require(path.join(ROOT, 'node_modules', 'playwright-core'))
const HERE = __dirname
const OUT = path.join(HERE, 'capture', 'slides')
const D = JSON.parse(fs.readFileSync(path.join(HERE, 'data.json'), 'utf8'))

const C = {
  surface: '#fcfcfb', ink: '#0b0b0b', ink2: '#52514e', muted: '#898781', grid: '#e1e0d9', axis: '#c3c2b7',
  s1: '#2a78d6', s2: '#eb6834', ref: '#898781', s1track: '#cde2fb', band: '#f0efec',
}
const css = `
  * { box-sizing: border-box; margin: 0; padding: 0 }
  body { width: 1280px; height: 720px; background: ${C.surface}; color: ${C.ink};
         font-family: 'Pretendard', 'Apple SD Gothic Neo', system-ui, sans-serif;
         padding: 34px 64px 150px; display: flex; flex-direction: column; overflow: hidden; word-break: keep-all }  /* bottom 150px: burned-in caption */
  .kicker { font-size: 17px; color: ${C.ink2}; margin-bottom: 8px; letter-spacing: .01em }
  h1 { font-size: 34px; font-weight: 800; line-height: 1.25; margin-bottom: 18px; letter-spacing: -.01em }
  h1 small { display: block; font-size: 21px; font-weight: 500; color: ${C.ink2}; margin-top: 10px }
  .muted { color: ${C.muted} } .ink2 { color: ${C.ink2} }
  .foot { margin-top: auto; font-size: 14px; color: ${C.ink2}; line-height: 1.45 }
  .rows { display: flex; flex-direction: column }
  .row { display: grid; grid-template-columns: 380px 1fr; gap: 24px; font-size: 19px; line-height: 1.45; padding: 10px 0; border-bottom: 1px solid ${C.grid} }
  .row:first-child { border-top: 1px solid ${C.grid} }
  .row b { font-weight: 700 }
  .row.head { font-size: 15px; color: ${C.ink2}; font-weight: 700; padding: 6px 0; border-top: none }
  .tiles { display: grid; gap: 20px }
  .tile { border: 1px solid ${C.grid}; border-radius: 12px; padding: 18px 22px; background: #fff }
  .tile .label { font-size: 16px; color: ${C.ink2}; margin-bottom: 10px }
  .tile .value { font-size: 44px; font-weight: 700; line-height: 1.1 }
  .tile .value small { font-size: 20px; font-weight: 500; color: ${C.ink2}; margin-left: 4px }
  .tile .sub { font-size: 15px; color: ${C.ink2}; margin-top: 8px; line-height: 1.4 }
  .who { display: flex; align-items: baseline; gap: 10px; font-size: 17px; color: ${C.ink2}; margin-top: 10px }
  .who .v { font-size: 30px; font-weight: 700; color: ${C.ink} }
  .sw { display: inline-block; width: 12px; height: 12px; border-radius: 3px; margin-right: 6px; vertical-align: 0 }
  .key { display: inline-block; width: 22px; height: 0; border-top: 2px solid; margin-right: 6px; vertical-align: 4px }
  .legend { display: flex; flex-wrap: wrap; gap: 6px 22px; font-size: 15px; color: ${C.ink2}; margin-bottom: 6px; align-items: center }
  .chip { display: inline-block; padding: 5px 12px; border-radius: 999px; border: 1px solid ${C.grid}; background: #fff; font-size: 16px; margin: 0 6px 8px 0 }
  .cards { display: grid; gap: 16px }
  .card { border: 1px solid ${C.grid}; border-radius: 12px; padding: 16px 18px; background: #fff }
  .card h2 { font-size: 19px; margin-bottom: 8px; font-weight: 700 }
  .card p { font-size: 16px; line-height: 1.5; color: ${C.ink} }
  .card .q { font-size: 15px; color: ${C.ink2}; margin-bottom: 8px }
  .meter { display: grid; grid-template-columns: 250px 1fr 110px; align-items: center; gap: 16px; font-size: 17px; padding: 9px 0 }
  .meter .track { height: 12px; border-radius: 6px; background: ${C.s1track}; position: relative; overflow: hidden }
  .meter .fill { position: absolute; left: 0; top: 0; bottom: 0; border-radius: 6px; background: ${C.s1} }
  .meter .fig { font-size: 20px; font-weight: 700; text-align: right; font-variant-numeric: tabular-nums }
  .meter .fig small { font-size: 14px; font-weight: 500; color: ${C.ink2} }
  svg text { font-family: 'Pretendard', 'Apple SD Gothic Neo', system-ui, sans-serif }
`
const page = (body) => `<!doctype html><html lang="ko"><head><meta charset="utf-8"><style>${css}</style></head><body>${body}</body></html>`
const fmt1 = (v) => (Number.isInteger(v) ? String(v) : v.toFixed(1))
const avg = (v) => v.toFixed(1)  // averaged over runs: always one decimal (15.0, not 15)
const R = D.rounds.filter((r) => r !== 'before')

// ── one-axis line/dot chart in SVG ──────────────────────────────────────────────────────────────────────────────
// series: [{ color, pts: {round: y | [lo, hi]}, line: bool }]; refs: [{ y, text, at: 'left'|'right' }];
// labels: [{ round, y, text, dx, dy, anchor, weight }]; band: round to highlight. Labels carry a surface-colour halo so a
// gridline never runs through their glyphs.
function chart(o) {
  const W = o.w, H = o.h, m = { l: 46, r: o.right || 150, t: 16, b: 34 }
  const pw = W - m.l - m.r, ph = H - m.t - m.b
  const xs = o.rounds
  const X = (r) => m.l + (xs.indexOf(r) + 0.5) * (pw / xs.length)
  const Y = (v) => m.t + ph - ((v - o.yMin) / (o.yMax - o.yMin)) * ph
  let s = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" xmlns="http://www.w3.org/2000/svg">`
  if (o.band) {
    const bw = pw / xs.length
    s += `<rect x="${X(o.band) - bw / 2}" y="${m.t}" width="${bw}" height="${ph}" fill="${C.band}" rx="4"/>`
  }
  for (const t of o.ticks) {
    s += `<line x1="${m.l}" x2="${m.l + pw}" y1="${Y(t)}" y2="${Y(t)}" stroke="${t === o.yMin ? C.axis : C.grid}" stroke-width="1"/>`
    s += `<text x="${m.l - 10}" y="${Y(t) + 5}" font-size="14" fill="${C.muted}" text-anchor="end" style="font-variant-numeric:tabular-nums">${t}${o.unit || ''}</text>`
  }
  for (const r of xs) s += `<text x="${X(r)}" y="${H - 10}" font-size="15" fill="${r === o.band ? C.ink : C.ink2}" font-weight="${r === o.band ? 700 : 400}" text-anchor="middle">${D.round_label[r]}</text>`
  for (const ref of o.refs || []) {
    s += `<line x1="${m.l}" x2="${m.l + pw}" y1="${Y(ref.y)}" y2="${Y(ref.y)}" stroke="${C.ref}" stroke-width="2"/>`
    const at = ref.at === 'left' ? { x: m.l + 8, a: 'start' } : { x: m.l + pw + 10, a: 'start' }
    s += `<text x="${at.x}" y="${Y(ref.y) + (ref.dy ?? (ref.at === 'left' ? -8 : 5))}" font-size="15" fill="${C.ink2}" stroke="${C.surface}" stroke-width="5" paint-order="stroke" stroke-linejoin="round" text-anchor="${at.a}">${ref.text}</text>`
  }
  for (const se of o.series) {
    const pts = xs.filter((r) => se.pts[r] != null).map((r) => [r, se.pts[r]])
    if (se.line) {
      const d = pts.map(([r, v], i) => `${i ? 'L' : 'M'}${X(r).toFixed(1)},${Y(Array.isArray(v) ? v[0] : v).toFixed(1)}`).join(' ')
      s += `<path d="${d}" fill="none" stroke="${se.color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`
    }
    for (const [r, v] of pts) {
      if (Array.isArray(v) && v.length === 2 && v[0] !== v[1]) {
        const lo = Math.min(...v), hi = Math.max(...v)
        s += `<rect x="${X(r) - 6}" y="${Y(hi) - 6}" width="12" height="${Y(lo) - Y(hi) + 12}" rx="6" fill="${se.color}" stroke="${C.surface}" stroke-width="2"/>`
      } else {
        const y = Array.isArray(v) ? v[0] : v
        s += `<circle cx="${X(r)}" cy="${Y(y)}" r="${se.r || 5}" fill="${se.color}" stroke="${C.surface}" stroke-width="2"/>`
      }
    }
  }
  for (const l of o.labels || []) {
    s += `<text x="${X(l.round) + (l.dx || 0)}" y="${Y(l.y) + (l.dy || 0)}" font-size="${l.size || 16}" font-weight="${l.weight || 700}" fill="${l.fill || C.ink}" stroke="${C.surface}" stroke-width="5" paint-order="stroke" stroke-linejoin="round" text-anchor="${l.anchor || 'middle'}">${l.text}</text>`
  }
  return s + '</svg>'
}

const J = D.joins, E = D.eval, S = D.seconds
const joinsPanel = (k, title, w) => chart({
  w, h: 350, rounds: D.rounds, yMin: 0, yMax: 100, ticks: [0, 25, 50, 75, 100], unit: '%', right: 112,
  series: [{ color: C.s1, line: true, pts: Object.fromEntries(D.rounds.map((r) => [r, J[r][k]])) }],
  refs: [{ y: J.nvidia[k], text: `NVIDIA ${J.nvidia[k]}%`, dy: k === 'precision' ? 18 : 5 }],
  labels: [
    { round: 'before', y: J.before[k], text: `${J.before[k]}%`, dy: 26 },
    { round: 'r1', y: J.r1[k], text: `${J.r1[k]}%`, dx: -12, dy: k === 'precision' ? 5 : -10, anchor: 'end' },
    ...(k === 'recall' ? [{ round: 'r2', y: J.r2[k], text: `${J.r2[k]}%`, dy: -12 }] : []),
    { round: 'r8', y: J.r8[k], text: `${J.r8[k]}%`, dx: 12, dy: k === 'precision' ? -6 : -8, anchor: 'start' },
  ],
}) + `<div style="font-size:18px;font-weight:700;margin:0 0 0 46px">${title}</div>`

const evalChart = (w, h, band) => {
  const pts = (k) => Object.fromEntries(R.map((r) => [r, E[r][k]]))
  const before = { color: C.ref, line: false, pts: { before: E.before } }
  return chart({
    w, h, rounds: D.rounds, yMin: 0, yMax: E.n, ticks: [0, 5, 10, 15, 21], right: band ? 92 : 150, band,
    series: [before, { color: C.s2, line: true, pts: pts('review') }, { color: C.s1, line: true, pts: pts('draft') }],
    refs: [{ y: E.nvidia, text: `NVIDIA ${E.nvidia}`, at: 'left' }],
    labels: [
      { round: 'before', y: E.before, text: `Studio ${E.before}`, dy: 26, weight: 500, fill: C.ink2 },
      { round: 'r1', y: E.r1.draft, text: fmt1(E.r1.draft), dy: -12 },
      { round: 'r1', y: E.r1.review, text: fmt1(E.r1.review), dy: 26 },
      { round: 'r2', y: E.r2.draft, text: `${E.r2.draft} · 둘 다`, dx: 10, dy: 24, anchor: 'start' },
      ...(band ? [] : [{ round: 'r5', y: E.r5.draft, text: avg(E.r5.draft), dy: -13 }]),
      { round: 'r6', y: E.r6.draft, text: avg(E.r6.draft), dy: 28 },
      { round: 'r8', y: E.r8.draft, text: band ? avg(E.r8.draft) : `${avg(E.r8.draft)} · 둘 다`, dx: 14, dy: 6, anchor: 'start' },
    ],
  })
}
const evalLegend = `<div class="legend">
  <span><span class="key" style="border-color:${C.s1}"></span>자동 초안(사람 손 안 댐)</span>
  <span><span class="key" style="border-color:${C.s2}"></span>사람 검토본</span>
  <span><span class="key" style="border-color:${C.ref}"></span>NVIDIA (11-14 값, 다시 돌리지 않음)</span>
  <span><span class="sw" style="background:${C.ref};border-radius:50%"></span>Studio 11-14</span></div>`

const speedChart = (w) => chart({
  w, h: 372, rounds: D.rounds, yMin: 0, yMax: 45, ticks: [0, 10, 20, 30, 40], unit: '초', right: 168,
  series: [{ color: C.s1, line: false, pts: { before: S.before, r2: S.r2, r3: S.r3, r5: S.r5, r6: S.r6, r7: S.r7, r8: S.r8 } }],
  refs: [
    { y: S.nvidia_gpt41, text: `NVIDIA · GPT-4.1 ${S.nvidia_gpt41}초` },
    { y: S.nvidia_other, text: `NVIDIA · 다른 모델 ${S.nvidia_other}초` },
  ],
  labels: [
    { round: 'before', y: S.before, text: `${S.before}초`, dy: -13 },
    { round: 'r2', y: S.r2[0], text: `${S.r2[0]}초`, dy: -13 },
    { round: 'r3', y: S.r3[0], text: `${S.r3[0]}초`, dy: -13 },
    { round: 'r5', y: Math.max(...S.r5), text: `${S.r5[0]}–${S.r5[1]}초`, dy: -14 },
    { round: 'r8', y: Math.max(...S.r8), text: `${Math.min(...S.r8)}–${Math.max(...S.r8)}초`, dy: -14 },
  ],
})

const SLIDES = {
  title: () => page(`
    <div class="kicker">2026-11-16 · Wide World Importers · 평가 r1 ~ r8</div>
    <h1 style="font-size:46px;margin-top:40px">NVIDIA Auto Ontology와의 격차를<br>여덟 번의 평가로 좁히다
      <small>Ontological Studio 데스크톱 — 스스로 찾는 조인 · 믿을 수 있는 답 · 모를 때는 모른다고</small></h1>
    <div class="tiles" style="grid-template-columns:repeat(3,1fr);margin-top:22px">
      <div class="tile"><div class="label">제안한 조인 중 맞은 비율</div><div class="value">${J.before.precision}% → ${J.r8.precision}%</div>
        <div class="sub">NVIDIA ${J.nvidia.precision}%</div></div>
      <div class="tile"><div class="label">평가 ${E.n}문항 중 맞힌 수 (자동 초안)</div><div class="value">${E.before} → ${avg(E.r8.draft)}</div>
        <div class="sub">NVIDIA ${E.nvidia}</div></div>
      <div class="tile"><div class="label">처음 보는 새 질문 ${D.fresh.n}개 (r8)</div><div class="value">${avg(D.fresh.draft)} · ${avg(D.fresh.review)}</div>
        <div class="sub">자동 초안 · 사람 검토본</div></div>
    </div>`),
  method: () => page(`
    <div class="kicker">어떻게 쟀나</div>
    <h1>같은 원천, 같은 질문, 같은 채점 — 여덟 번</h1>
    <div class="rows">
      <div class="row"><b>원천</b><div>Wide World Importers — 도매 회사의 데이터베이스. 처음부터 끝까지 같은 원천</div></div>
      <div class="row"><b>질문과 채점</b><div>평가 질문 ${E.n}개 + 튜토리얼 질문 ${D.tutorial_questions.n}개. 정답과 같은 결과를 냈는지로 채점, 여러 번 물은 회차는 평균</div></div>
      <div class="row"><b>두 가지 온톨로지</b><div>자동 초안(사람이 손대지 않음) · 사람이 검토한 온톨로지</div></div>
      <div class="row"><b>NVIDIA</b><div>11-14 에 잰 값을 그대로 씀 — 다시 돌리지 않음</div></div>
      <div class="row"><b>재는 쪽과 고치는 쪽</b><div>평가 에이전트가 따로 잰다. 고치는 쪽은 정답도 NVIDIA 의 답도 보지 않고, 합계와 일반화한 실패 유형만 받음</div></div>
    </div>
    <div class="foot">회차 이름 — r1 ~ r8 은 <b>평가</b> 차례입니다. 설계 문서(docs/design/nvidia-gap-closure.md)의 「n회차」는 <b>고친</b> 차례라 번호가 어긋납니다:
      r5 앞의 조율이 5·6회차, r6 · r7 · r8 앞의 조율이 7 · 8 · 9회차입니다.</div>`),
  start: () => {
    // one bar per product on the tile's own scale (one axis per tile), value at the bar tip, names in ink beside a swatch;
    // the full scale spans 62% of the track so the tip label always fits inside the tile
    const bar = (who, color, v, max, text) => `<div class="sbar"><div><span class="sw" style="background:${color}"></span>${who}</div>
      <div class="strack"><div class="sfill" style="width:${(v / max) * 62}%;background:${color}"></div><b style="left:calc(${(v / max) * 62}% + 10px)">${text}</b></div></div>`
    return page(`
    <style>.sbar { display: grid; grid-template-columns: 92px 1fr; align-items: center; gap: 10px; font-size: 16px; color: ${C.ink2}; margin: 8px 0 }
      .strack { position: relative; height: 14px } .sfill { height: 14px; border-radius: 0 4px 4px 0 }
      .strack b { position: absolute; top: -7px; font-size: 22px; color: ${C.ink}; white-space: nowrap }
      .grp { font-size: 14px; color: ${C.muted}; margin-top: 10px }</style>
    <div class="kicker">출발점 — 11-14 비교</div>
    <h1>세 가지 모두 뒤처져 있었습니다</h1>
    <div class="tiles" style="grid-template-columns:repeat(3,1fr)">
      <div class="tile"><div class="label">조인 (%)</div>
        <div class="grp">제안한 조인 중 맞은 비율</div>
        ${bar('Studio', C.s1, J.before.precision, 100, J.before.precision + '%')}${bar('NVIDIA', C.ref, J.nvidia.precision, 100, J.nvidia.precision + '%')}
        <div class="grp">정답 중 찾아낸 비율</div>
        ${bar('Studio', C.s1, J.before.recall, 100, J.before.recall + '%')}${bar('NVIDIA', C.ref, J.nvidia.recall, 100, J.nvidia.recall + '%')}</div>
      <div class="tile"><div class="label">평가 ${E.n}문항 중 맞힌 수</div>
        <div class="grp">&nbsp;</div>
        ${bar('Studio', C.s1, E.before, E.n, String(E.before))}${bar('NVIDIA', C.ref, E.nvidia, E.n, String(E.nvidia))}</div>
      <div class="tile"><div class="label">질문당 걸린 시간(중앙값, 초) — 짧을수록 좋음</div>
        <div class="grp">&nbsp;</div>
        ${bar('Studio', C.s1, S.before, 45, S.before + '초')}${bar('NVIDIA', C.ref, S.nvidia_gpt41, 45, S.nvidia_gpt41 + '초 · GPT-4.1')}
        <div class="sub" style="font-size:14px;color:${C.ink2};margin-top:6px">NVIDIA 다른 모델은 ${S.nvidia_other}초</div></div>
    </div>
    <div class="foot">조인은 원천이 선언한 외래 키 가운데 업무 키를 정답으로 채점. 막대는 칸마다 자기 눈금(0 ~ 100%, 0 ~ ${E.n}문항, 0 ~ 45초).</div>`)
  },
  joins: () => page(`
    <div class="kicker">스스로 찾는 조인 · 원천이 선언한 외래 키 중 업무 키로 채점</div>
    <h1>r1 에서 이미 NVIDIA 를 넘고, r3 부터는 제안이 모두 맞았습니다</h1>
    <div class="legend"><span><span class="key" style="border-color:${C.s1}"></span>Studio</span><span><span class="key" style="border-color:${C.ref}"></span>NVIDIA (11-14 값)</span></div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:16px">
      <div>${joinsPanel('precision', '제안한 조인 중 맞은 비율', 568)}</div>
      <div>${joinsPanel('recall', '정답 중 찾아낸 비율', 568)}</div>
    </div>`),
  'joins-how': () => page(`
    <div class="kicker">스스로 찾는 조인 · 무엇을 규칙으로 옮겼나</div>
    <h1>데이터 팀이 경험으로 아는 것을 규칙으로</h1>
    <div class="rows">
      <div class="row head"><div>데이터 팀이 아는 것</div><div>Studio 가 하는 일</div></div>
      <div class="row"><b>이력·사본 테이블, 뷰는 조인의 끝이 아니다</b><div>측정에서 빼고 「이력」 「뷰」로 표시</div></div>
      <div class="row"><b>누가 고쳤는지 적는 감사 열은 업무 조인이 아니다</b><div>거른 후보로 — 켜야 할 때만 옵션으로</div></div>
      <div class="row"><b>열 이름을 붙여 쓴다</b><div>테이블 이름 · 키 이름에서 얻은 낱말로 나눠 읽기 — 앞에 남는 말은 역할</div></div>
      <div class="row"><b>1:1 로 붙은 확장 테이블이 있다</b><div>부모로는 본 테이블을 고른다</div></div>
      <div class="row"><b>이름이 그럴듯해도 틀릴 수 있다</b><div>원천에서 값이 실제로 이어지는지 확인 — 확인 못 한 후보는 따로 모아 사람에게</div></div>
    </div>`),
  eval: () => page(`
    <div class="kicker">믿을 수 있는 답 · 평가 ${E.n}문항, 정답과 같은 결과를 낸 수 (여러 번 물은 회차는 평균)</div>
    <h1>r3 부터 NVIDIA 를 앞섰습니다 — r6 초안만 14 로 같아졌습니다</h1>
    ${evalLegend}
    ${evalChart(1152, 372)}
    <div class="foot">튜토리얼 질문 ${D.tutorial_questions.n}개는 ${D.tutorial_questions.from_round} 부터 두 온톨로지 모두 ${D.tutorial_questions.draft}/${D.tutorial_questions.n}.
      r2 검토본 ${E.r2.review} 은 두 번 잰 ${E.r2.review_runs.join(' · ')} 의 평균.</div>`),
  'answer-shape': () => page(`
    <div class="kicker">믿을 수 있는 답 · 무엇을 바꿨나</div>
    <h1>바꾼 것은 답의 모양입니다</h1>
    <div class="rows">
      <div class="row head"><div>이럴 때</div><div>첫 문장은</div></div>
      <div class="row"><b>언제나</b><div>답이 먼저, 근거는 한 문장. 질의문은 달라고 할 때만</div></div>
      <div class="row"><b>금액의 정의가 둘 (세전 · 세후)</b><div>두 값을 이름 붙여 나란히</div></div>
      <div class="row"><b>같은 측정값이 단계마다 (주문 · 송장)</b><div>단계마다 값을, 단계 이름을 붙여서</div></div>
      <div class="row"><b>기간을 묻는다</b><div>어느 날짜에서 어느 날짜까지인지 밝힌다 — 늦었나를 물으면 예정 → 실제</div></div>
      <div class="row"><b>답을 내보내기 전</b><div>이것이 첫 문장에서 빠졌으면 한 번 고쳐 쓰게 한다</div></div>
    </div>`),
  'cant-tell': () => page(`
    <div class="kicker">모를 때는 모른다고</div>
    <h1>정할 수 없으면 정하지 않고, 밝힙니다</h1>
    <div class="cards" style="grid-template-columns:repeat(2,1fr)">
      <div class="card"><div class="q">「가장 큰 고객은?」 — 기준이 없는 최상급</div><h2>두 기준으로 각각, 전체에서 따로</h2>
        <p>매출 기준 1위와 수량 기준 1위를 함께. 둘째 기준을 첫 기준의 상위 몇 개 안에서만 찾지 않는다</p></div>
      <div class="card"><div class="q">「매출은?」 — 온톨로지에 정의가 없는 지표</div><h2>무엇으로 해석했는지 밝힌다</h2>
        <p>예: 송장 금액을 매출로 보았다고 첫머리에</p></div>
      <div class="card"><div class="q">자동 초안의 측정값 메모</div><h2>금액 열 사이의 식을 값으로 확인</h2>
        <p>맞는 식만 적고 몇 행이 맞았는지까지 — 확인하지 못하면 그 이유를</p></div>
      <div class="card"><div class="q">원천에 없는 데이터</div><h2>지어내지 않는다</h2>
        <p>답할 수 없다고 말하고, 있는 값만 보여 준다</p></div>
    </div>`),
  dip: () => page(`
    <div class="kicker">숨기지 않는 것 · r6 의 하락</div>
    <h1>새 규칙이 한쪽에선 너무 많이, 한쪽에선 너무 적게 걸렸습니다</h1>
    ${evalLegend}
    <div style="display:grid;grid-template-columns:700px 1fr;gap:24px;align-items:start">
      <div>${evalChart(700, 350, 'r6')}</div>
      <div class="cards">
        <div class="card"><h2>너무 많이 걸림</h2><p>단계를 고르는 규칙이 사는 쪽 주문과 파는 쪽 주문(거래의 반대편)을 한 흐름의 단계로 묶음</p></div>
        <div class="card"><h2>너무 적게 걸림</h2><p>걸려야 할 질문에서 한 단계만 고름</p></div>
        <div class="card"><h2>r7 · r8 — 일부 회복</h2><p>한 흐름일 때만 단계로, 정하지 못하면 단계마다. 자동 초안 ${avg(E.r6.draft)} → ${avg(E.r8.draft)}</p></div>
      </div>
    </div>`),
  speed: () => page(`
    <div class="kicker">질문당 걸린 시간(중앙값) · 두 값은 자동 초안 · 검토본, 범위는 보고된 그대로 · r1 · r4 는 이 지표 없음</div>
    <h1>${S.before}초에서 13초 안팎으로 — NVIDIA GPT-4.1 의 ${S.nvidia_gpt41}초보다는 아직 느립니다</h1>
    <div style="display:grid;grid-template-columns:860px 1fr;gap:24px;align-items:start">
      <div>${speedChart(860)}</div>
      <div class="tiles">
        <div class="tile"><div class="label">질문당 도구 호출(번)</div><div class="value" style="font-size:40px">${D.tools_per_question.r1} → 약 ${D.tools_per_question.late}</div>
          <div class="sub">r1 → r3 이후</div></div>
        <div class="tile"><div class="label">속도 조율</div><div class="sub" style="font-size:17px;color:${C.ink}">여기서 더 밀지 않기로 결정 — 남은 조율은 정확성과 답의 모양</div></div>
      </div>
    </div>`),
  fresh: () => {
    const F = D.fresh
    const m = (name, v, n) => `<div class="meter"><div>${name}</div><div class="track"><div class="fill" style="width:${(v / n) * 100}%"></div></div><div class="fig">${avg(v)}<small> / ${n}</small></div></div>`
    return page(`
    <div class="kicker">일반화 확인 · ${F.round} 에서, 어느 회차도 본 적 없는 새 질문 ${F.n}개 — 평가 에이전트가 쓰고 채점</div>
    <h1>처음 보는 새 질문 ${F.n}개도 거의 다 맞혔습니다 — 과적합 신호 없음</h1>
    <div style="display:grid;grid-template-columns:1fr 430px;gap:36px;align-items:start">
      <div>
        <div style="font-size:16px;color:${C.ink2};font-weight:700;margin-bottom:2px">새 질문 ${F.n}개</div>
        ${m('자동 초안', F.draft, F.n)}${m('사람 검토본', F.review, F.n)}
        <div style="font-size:16px;color:${C.ink2};font-weight:700;margin:14px 0 2px">평가 ${E.n}문항 (같은 ${F.round})</div>
        ${m('자동 초안', E.r8.draft, E.n)}${m('사람 검토본', E.r8.review, E.n)}
      </div>
      <div>
        <div style="font-size:16px;color:${C.ink2};font-weight:700;margin-bottom:10px">유형 ${F.types.length}가지 · 한국어 ${F.korean}개</div>
        <div>${F.types.map((t) => `<span class="chip">${t}</span>`).join('')}</div>
      </div>
    </div>
    <div class="foot"><b>단서</b> — ${F.caveat}.</div>`)
  },
  remaining: () => page(`
    <div class="kicker">남은 일</div>
    <h1>아직 풀지 못한 것</h1>
    <div class="rows">
      <div class="row"><b>모호한 질문 ${D.remaining.ambiguous_of_21.join('~')}개 (${E.n}문항 중)</b><div>질문은 여러 가지로 읽히는데 정답은 한 가지 해석만 받음 —
        ${D.remaining.ambiguous_kinds.join(' · ')}</div></div>
      <div class="row"><b>엉뚱한 곳에 걸리는 판정 단서</b><div>새로 넣은 단서가 다른 질문에 걸린다. 지금은 에이전트가 무시하지만 단서가 늘수록 위험이 커짐</div></div>
      <div class="row"><b>속도</b><div>NVIDIA · GPT-4.1 ${S.nvidia_gpt41}초 대 Studio 약 13초 — 더 밀지 않기로 결정</div></div>
    </div>
    <div class="foot">최상급의 기준을 무엇으로 앞세울지처럼 질문 자체가 모호한 것은 정답에 맞춰 고치지 않았습니다 — 고치면 기대 답에 맞추는 것이 됩니다.</div>`),
  how: () => page(`
    <div class="kicker">어떻게 만들었나</div>
    <h1>재는 쪽과 고치는 쪽을 나누고, 계층을 지켰습니다</h1>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:28px">
      <div class="card" style="padding:18px 20px">
        <h2 style="margin-bottom:14px">일하는 방식</h2>
        <div style="display:grid;grid-template-columns:1fr 150px 1fr;align-items:center;gap:8px">
          <div class="tile" style="padding:12px 14px"><b style="font-size:17px">평가 에이전트</b><div class="sub">Fable · 설계 · 채점 · 새 질문</div></div>
          <div style="text-align:center;font-size:14px;color:${C.ink2};line-height:1.35">합계와<br>일반화한 실패 유형만<div style="font-size:22px;color:${C.ink}">→</div></div>
          <div class="tile" style="padding:12px 14px"><b style="font-size:17px">구현 에이전트</b><div class="sub">Opus · 패치 · 시험</div></div>
        </div>
        <p style="margin-top:14px;font-size:16px">구현 쪽은 정답 · NVIDIA 의 답 글을 보지 않음. 규칙에 평가 데이터의 이름을 넣지 않음</p>
      </div>
      <div class="card" style="padding:18px 20px">
        <h2 style="margin-bottom:14px">질의와 관계 추론이 가는 길</h2>
        <div style="font-size:16px;line-height:1.9">
          <div>질의 에이전트 → <b>Studio</b> → <b>Bolt</b> (데이터 패브릭 모드) → 원천 데이터베이스</div>
          <div>관계 제안 → <b>Legacy Modernizer 마이크로서비스</b> (robo-data-catalog)</div>
        </div>
        <p style="margin-top:10px;font-size:16px">원천 SQL 도 Bolt 의 패브릭 문장으로만 — 원천에 직접 보내지 않음</p>
      </div>
    </div>
    <div style="display:flex;gap:10px;margin-top:22px">
      <span class="chip" style="font-size:18px">스스로 찾는 조인</span><span class="chip" style="font-size:18px">믿을 수 있는 답</span><span class="chip" style="font-size:18px">모를 때는 모른다고</span></div>`),
}

;(async () => {
  fs.mkdirSync(OUT, { recursive: true })
  const only = process.env.ONLY ? process.env.ONLY.split(',') : null
  const fpath = path.join(OUT, 'frames.json')
  const frames = only && fs.existsSync(fpath) ? JSON.parse(fs.readFileSync(fpath, 'utf8')) : {}
  const tpath = path.join(OUT, 'texts.json')
  const texts = only && fs.existsSync(tpath) ? JSON.parse(fs.readFileSync(tpath, 'utf8')) : {}
  const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH })
  const p = await (await browser.newContext({ viewport: { width: 1280, height: 720 }, deviceScaleFactor: 1.5 })).newPage()
  let over = 0
  for (const [name, make] of Object.entries(SLIDES)) {
    if (only && !only.includes(name)) continue
    await p.setContent(make(), { waitUntil: 'load' })
    await p.evaluate(() => document.fonts.ready)
    // nothing may spill past the slide or into the caption band (bottom 150px)
    const o = await p.evaluate(() => {
      const bad = []
      if (document.documentElement.scrollHeight > 720 || document.documentElement.scrollWidth > 1280) bad.push('page')
      for (const el of document.body.querySelectorAll('*')) {
        const r = el.getBoundingClientRect()
        if (r.width && r.bottom > 720 - 150 + 1 && !el.closest('.foot')) bad.push(`${el.tagName}.${el.className?.baseVal ?? el.className} bottom ${Math.round(r.bottom)}`)
        if (el.scrollWidth > el.clientWidth + 1 && getComputedStyle(el).overflow !== 'visible') bad.push(`${el.tagName} h-overflow`)
      }
      const foot = document.querySelector('.foot')
      if (foot && foot.getBoundingClientRect().bottom > 720 - 150 + 40) bad.push('foot too low')
      return bad.slice(0, 5)
    })
    if (o.length) { over++; console.warn(`slide ${name}: ${o.join('; ')}`) }
    const file = `${name}.png`
    await p.screenshot({ path: path.join(OUT, file) })
    frames[name] = { frames: [{ full: file }] }
    // rendered text (HTML + SVG labels) for check_numbers.py
    texts[name] = await p.evaluate(() => document.body.innerText + '\n' + [...document.querySelectorAll('svg text')].map((t) => t.textContent).join('\n'))
  }
  fs.writeFileSync(fpath, JSON.stringify(frames, null, 1))
  fs.writeFileSync(tpath, JSON.stringify(texts, null, 1))
  await browser.close()
  console.log('slides:', Object.keys(frames).join(' '), over ? `(${over} with layout warnings)` : '(no overflow)')
})().catch((e) => { console.error(e); process.exit(1) })
