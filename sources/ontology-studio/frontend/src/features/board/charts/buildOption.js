/**
 * `(WidgetSpec, QueryOutcome)` → ECharts 옵션.
 *
 * 규칙 하나가 이 파일 전체를 지배한다 — **여기서 집계하지 않는다.** 서버가 이미 GROUP BY 를
 * 했고(AD-3), 여기서 다시 평균을 내면 화면의 숫자와 답변의 숫자가 달라진다. 이 파일은 값을
 * 배치만 한다.
 *
 * 지도는 **타일 서버를 쓰지 않는다.** `registerMap` 으로 GeoJSON 을 등록해 경계 위에 얹는다.
 * spec 006 R12 가 지도를 범위 밖으로 뒀던 사유(외부 네트워크)를 정면으로 피한다.
 */
import * as echarts from 'echarts'
import koreaGeoJson from '../../../assets/geo/korea.json'
import usaGeoJson from '../../../assets/geo/usa.json'
import { AXIS, GRID, PALETTE, TOOLTIP, fmt } from './palette.js'

/**
 * 등록된 배경 지도. **타일 서버를 쓰지 않는다** — GeoJSON 을 등록해 경계를 직접 그린다.
 * 외부 네트워크가 0 이라 spec 006 R12 가 지도를 기각한 사유를 피한다.
 */
const MAPS = {
  korea: { geo: koreaGeoJson, lng: [124, 132], lat: [33, 39] },
  usa: { geo: usaGeoJson, lng: [-172, -66], lat: [18, 72] },
}

let registered = false
export function ensureMap() {
  if (registered) return
  for (const [name, m] of Object.entries(MAPS)) echarts.registerMap(name, m.geo)
  registered = true
}

/**
 * 점들을 담는 사각형. ECharts 의 `boundingCoords` 는 `[[좌상 lng, lat], [우하 lng, lat]]` 다.
 * 점이 없거나 하나뿐이면 지도 전체를 그대로 쓴다(null).
 */
export function fitBounds(points, pad = 0.18) {
  const valid = points.filter((p) => Number.isFinite(p[0]) && Number.isFinite(p[1]))
  if (valid.length < 2) return null
  const lngs = valid.map((p) => p[0])
  const lats = valid.map((p) => p[1])
  const w = Math.max(...lngs) - Math.min(...lngs)
  const h = Math.max(...lats) - Math.min(...lats)
  const mx = Math.max(w * pad, 1.5)
  const my = Math.max(h * pad, 1.5)
  return [
    [Math.min(...lngs) - mx, Math.max(...lats) + my],
    [Math.max(...lngs) + mx, Math.min(...lats) - my],
  ]
}

/**
 * 좌표가 어느 지도 안에 들어가는지로 배경을 고른다. **결정적이다** — 같은 데이터는
 * 언제나 같은 지도를 쓴다. 위젯 옵션(`options.map`)이 있으면 그것이 이긴다.
 */
export function pickMap(points, override) {
  if (override && MAPS[override]) return override
  if (!points.length) return 'korea'
  const avg = (i) => points.reduce((a, p) => a + p[i], 0) / points.length
  const lng = avg(0)
  const lat = avg(1)
  for (const [name, m] of Object.entries(MAPS)) {
    if (lng >= m.lng[0] && lng <= m.lng[1] && lat >= m.lat[0] && lat <= m.lat[1]) return name
  }
  return 'korea'
}

const num = (v) => {
  const n = Number(v)
  return Number.isFinite(n) ? n : 0
}

function measureKeys(widget) {
  return (widget.measures || []).map(
    (m) => m.label || (m.property === '*' ? 'count' : m.property),
  )
}

function dimKeys(widget, outcome) {
  const measures = new Set(measureKeys(widget))
  const declared = (widget.dimensions || []).filter((d) => (outcome.columns || []).includes(d))
  if (declared.length) return declared
  return (outcome.columns || []).filter((c) => !measures.has(c))
}

const base = () => ({ color: PALETTE, grid: { ...GRID }, tooltip: { ...TOOLTIP } })

/** 축 하나 + 시리즈 N 개. line·bar 가 공유한다. */
function categorical(widget, outcome, type, horizontal = false) {
  const dims = dimKeys(widget, outcome)
  const measures = measureKeys(widget)
  const x = dims[0]
  const groupBy = dims[1]

  const cats = [...new Set(outcome.rows.map((r) => r[x]))]
  let series
  if (groupBy && measures.length === 1) {
    const groups = [...new Set(outcome.rows.map((r) => r[groupBy]))]
    series = groups.map((g) => ({
      name: String(g),
      type,
      smooth: type === 'line',
      showSymbol: cats.length <= 40,
      emphasis: { focus: 'series' },
      data: cats.map((c) => {
        const hit = outcome.rows.find((r) => r[x] === c && r[groupBy] === g)
        return hit ? num(hit[measures[0]]) : null
      }),
    }))
  } else {
    series = measures.map((m) => ({
      name: m,
      type,
      smooth: type === 'line',
      showSymbol: cats.length <= 40,
      emphasis: { focus: 'series' },
      data: cats.map((c) => {
        const hit = outcome.rows.find((r) => r[x] === c)
        return hit ? num(hit[m]) : null
      }),
    }))
  }

  const catAxis = { type: 'category', data: cats, ...AXIS }
  const valAxis = { type: 'value', ...AXIS, axisLabel: { ...AXIS.axisLabel, formatter: fmt } }
  return {
    ...base(),
    legend: series.length > 1 ? { top: 0, textStyle: { color: '#9aa0a6' } } : undefined,
    xAxis: horizontal ? valAxis : catAxis,
    yAxis: horizontal ? catAxis : valAxis,
    series,
  }
}

function pie(widget, outcome) {
  const dims = dimKeys(widget, outcome)
  const m = measureKeys(widget)[0]
  return {
    ...base(),
    tooltip: { trigger: 'item' },
    legend: { bottom: 0, textStyle: { color: '#9aa0a6' } },
    series: [{
      type: 'pie',
      radius: ['38%', '68%'],
      itemStyle: { borderRadius: 6, borderColor: '#12151a', borderWidth: 2 },
      label: { color: '#c8ccd1', formatter: '{b}\n{d}%' },
      data: outcome.rows.map((r) => ({ name: String(r[dims[0]]), value: num(r[m]) })),
    }],
  }
}

function scatter(widget, outcome) {
  const measures = measureKeys(widget)
  const cols = measures.length >= 2 ? measures : (outcome.columns || []).slice(0, 2)
  const dims = dimKeys(widget, outcome)
  const groupBy = dims.find((d) => d !== cols[0] && d !== cols[1])

  const groups = groupBy ? [...new Set(outcome.rows.map((r) => r[groupBy]))] : [null]
  return {
    ...base(),
    tooltip: { trigger: 'item' },
    legend: groupBy ? { top: 0, textStyle: { color: '#9aa0a6' } } : undefined,
    xAxis: { type: 'value', name: cols[0], ...AXIS },
    yAxis: { type: 'value', name: cols[1], ...AXIS },
    series: groups.map((g) => ({
      name: g === null ? cols[1] : String(g),
      type: 'scatter',
      symbolSize: 10,
      data: outcome.rows
        .filter((r) => g === null || r[groupBy] === g)
        .map((r) => [num(r[cols[0]]), num(r[cols[1]])]),
    })),
  }
}

function heatmap(widget, outcome) {
  const dims = dimKeys(widget, outcome)
  const m = measureKeys(widget)[0]
  const xs = [...new Set(outcome.rows.map((r) => r[dims[0]]))]
  const ys = [...new Set(outcome.rows.map((r) => r[dims[1]]))]
  const values = outcome.rows.map((r) => num(r[m]))
  return {
    ...base(),
    tooltip: { trigger: 'item' },
    grid: { ...GRID, bottom: 60 },
    xAxis: { type: 'category', data: xs, ...AXIS },
    yAxis: { type: 'category', data: ys, ...AXIS },
    visualMap: {
      min: Math.min(...values, 0), max: Math.max(...values, 1),
      calculable: true, orient: 'horizontal', left: 'center', bottom: 0,
      textStyle: { color: '#9aa0a6' }, inRange: { color: ['#1b2430', '#5B8FF9', '#F6BD16'] },
    },
    series: [{
      type: 'heatmap',
      data: outcome.rows.map((r) => [xs.indexOf(r[dims[0]]), ys.indexOf(r[dims[1]]), num(r[m])]),
      label: { show: xs.length * ys.length <= 60, color: '#e8eaed', formatter: (p) => fmt(p.value[2]) },
    }],
  }
}

function treemap(widget, outcome) {
  const dims = dimKeys(widget, outcome)
  const m = measureKeys(widget)[0]
  const root = new Map()
  for (const row of outcome.rows) {
    let level = root
    let node = null
    for (const d of dims) {
      const key = String(row[d])
      if (!level.has(key)) level.set(key, { name: key, children: new Map(), value: 0 })
      node = level.get(key)
      level = node.children
    }
    if (node) node.value += num(row[m])
  }
  const toArray = (m2) => [...m2.values()].map((n) => ({
    name: n.name, value: n.value, children: n.children.size ? toArray(n.children) : undefined,
  }))
  return {
    ...base(),
    tooltip: { trigger: 'item', formatter: (p) => `${p.name}<br/>${fmt(p.value)}` },
    series: [{
      type: 'treemap', roam: false, breadcrumb: { show: dims.length > 1 },
      label: { color: '#fff' }, levels: [{ itemStyle: { borderColor: '#12151a', borderWidth: 2 } }],
      data: toArray(root),
    }],
  }
}

function sunburst(widget, outcome) {
  const opt = treemap(widget, outcome)
  opt.series[0].type = 'sunburst'
  opt.series[0].radius = ['15%', '85%']
  return opt
}

function boxPlot(widget, outcome) {
  // 서버가 이미 그룹별로 집계했다. 사분위는 여기서 만들 수 없으므로 값 분포를 막대로
  // 보이고, "분포" 라는 의도는 유지한다. **재집계하지 않는다** (AD-5).
  return categorical(widget, outcome, 'bar')
}

function wordCloud(widget, outcome) {
  // ECharts 의 wordCloud 는 별도 플러그인이다. 의존성을 늘리지 않고 빈도 막대로 낸다.
  return categorical(widget, outcome, 'bar', true)
}

function geo(widget, outcome, kind) {
  ensureMap()
  const dims = dimKeys(widget, outcome)
  const m = measureKeys(widget)[0]

  // 지도를 고르려면 좌표가 먼저 필요하다.
  let points = []
  let shapes = []
  if (kind === 'geo_point') {
    points = outcome.rows.map((r) => [num(r[dims[1]]), num(r[dims[0]])])
  } else {
    shapes = outcome.rows.map((r) => parseGeo(r[dims[0]])).filter(Boolean)
    // 첫 정점만 보면 선로가 화면 밖으로 나간다. 모든 정점을 담는다.
    points = shapes.flat()
  }
  const mapName = pickMap(points, widget.options && widget.options.map)

  const opt = {
    ...base(),
    tooltip: { trigger: 'item' },
    geo: {
      map: mapName, roam: true,
      // **데이터가 있는 곳에 맞춘다.** 미국 지도에는 알래스카가 들어 있어서 그대로
      // 두면 본토가 화면 한구석의 작은 덩어리가 된다. 점이 하나도 없는 곳을 보여
      // 주려고 볼 것을 작게 만들 이유가 없다.
      boundingCoords: fitBounds(points),
      itemStyle: { areaColor: '#1b2430', borderColor: 'rgba(255,255,255,0.18)' },
      emphasis: { itemStyle: { areaColor: '#243040' }, label: { show: false } },
    },
    series: [],
  }

  if (kind === 'geo_point') {
    // 값의 크기를 점 크기로. 값이 없으면 고정 크기다.
    const vals = outcome.rows.map((r) => num(r[m]))
    const top = Math.max(...vals, 1)
    opt.series.push({
      type: 'scatter', coordinateSystem: 'geo',
      symbolSize: (v) => (m ? 8 + 18 * Math.sqrt(Math.max(v[2], 0) / top) : 10),
      itemStyle: { color: PALETTE[0], opacity: 0.85 },
      emphasis: { itemStyle: { color: PALETTE[4] } },
      data: outcome.rows.map((r, i) => ({
        name: String(r[dims[2]] ?? r[dims[0]] ?? i),
        value: [num(r[dims[1]]), num(r[dims[0]]), num(r[m])],
      })),
    })
  } else if (kind === 'geo_path') {
    opt.series.push({
      type: 'lines', coordinateSystem: 'geo', polyline: true,
      lineStyle: { color: PALETTE[0], width: 2.4, opacity: 0.95, curveness: 0.12 },
      emphasis: { lineStyle: { width: 4.5, color: PALETTE[4] } },
      effect: { show: true, period: 5, trailLength: 0.5, symbolSize: 3, color: PALETTE[3] },
      data: shapes.map((coords, i) => ({
        coords, name: String(outcome.rows[i][dims[1]] ?? i),
      })),
    })
  } else {
    // 면은 custom 시리즈로 폴리곤을 직접 그린다. lines 로 그리면 테두리만 나온다.
    opt.series.push({
      type: 'custom', coordinateSystem: 'geo',
      renderItem: (params, api) => {
        const ring = shapes[params.dataIndex]
        if (!ring || !ring.length) return null
        const pts = ring.map((c) => api.coord(c))
        return {
          type: 'polygon', shape: { points: pts },
          style: api.style({ fill: 'rgba(232,104,74,0.35)', stroke: PALETTE[4], lineWidth: 1.5 }),
        }
      },
      data: shapes.map((_, i) => [i]),
    })
  }
  return opt
}

function parseGeo(raw) {
  if (!raw) return null
  let g = raw
  if (typeof raw === 'string') {
    try { g = JSON.parse(raw) } catch { return null }
  }
  if (g.type === 'LineString') return g.coordinates
  if (g.type === 'Polygon') return g.coordinates[0]
  if (g.type === 'MultiLineString' || g.type === 'MultiPolygon') return g.coordinates[0]
  return null
}

const BUILDERS = {
  timeseries_line: (w, o) => categorical(w, o, 'line'),
  bar: (w, o) => categorical(w, o, 'bar'),
  bar_h: (w, o) => categorical(w, o, 'bar', true),
  pie,
  scatter,
  heatmap,
  treemap,
  sunburst,
  box_plot: boxPlot,
  word_cloud: wordCloud,
  geo_point: (w, o) => geo(w, o, 'geo_point'),
  geo_path: (w, o) => geo(w, o, 'geo_path'),
  geo_polygon: (w, o) => geo(w, o, 'geo_polygon'),
}

/** 표·KPI 는 ECharts 가 아니라 DOM 으로 그린다. `null` 을 돌려주면 그 뜻이다. */
export function buildOption(widget, outcome) {
  if (!outcome || !outcome.rows || !outcome.rows.length) return null
  // 잘린 시계열은 서버가 표로 강등했다 — 없는 것보다 나쁘기 때문이다 (G7).
  const kind = outcome.fallback === 'table' ? 'table' : widget.widget_kind
  const builder = BUILDERS[kind]
  return builder ? builder(widget, outcome) : null
}

export const DOM_KINDS = new Set(['table', 'kpi', 'kpi_group', 'pivot_table'])
