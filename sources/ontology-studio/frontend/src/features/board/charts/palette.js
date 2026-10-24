/**
 * 차트 팔레트와 공통 옵션.
 *
 * robo-data-frontend 의 `src/shared/charts/` 와 `workflows/ontology/model/ontologyChart.ts`
 * 에서 가져온 시각 언어를 따른다 (원본 커밋 ba69462).
 *
 * **원본과 동기화하지 않는다.** 데이터 계약이 다르기 때문이다 — 저쪽은
 * `{labels, values}` 를 받고 여기는 `{columns, rows}` 와 WidgetSpec 을 받는다.
 * 갈라지는 것을 전제로 이식했다.
 */

export const PALETTE = [
  '#5B8FF9', '#5AD8A6', '#5D7092', '#F6BD16', '#E8684A',
  '#6DC8EC', '#9270CA', '#FF9D4D', '#269A99', '#FF99C3',
]

export const GRID = { left: 48, right: 20, top: 28, bottom: 40, containLabel: true }

export const TOOLTIP = {
  trigger: 'axis',
  axisPointer: { type: 'shadow' },
  backgroundColor: 'rgba(28,32,38,0.92)',
  borderWidth: 0,
  textStyle: { color: '#e8eaed', fontSize: 12 },
}

export const AXIS = {
  axisLine: { lineStyle: { color: 'rgba(255,255,255,0.18)' } },
  axisLabel: { color: '#9aa0a6', fontSize: 11 },
  splitLine: { lineStyle: { color: 'rgba(255,255,255,0.06)' } },
}

/** 숫자를 사람이 읽는 형태로. 큰 수는 축약한다. */
export function fmt(value) {
  if (value === null || value === undefined || value === '') return '—'
  const n = Number(value)
  if (Number.isNaN(n)) return String(value)
  const abs = Math.abs(n)
  if (abs >= 1e8) return (n / 1e8).toFixed(1) + '억'
  if (abs >= 1e4) return (n / 1e4).toFixed(1) + '만'
  if (Number.isInteger(n)) return n.toLocaleString('ko-KR')
  return n.toFixed(abs < 1 ? 3 : 2)
}
