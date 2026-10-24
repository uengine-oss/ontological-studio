<template>
  <div class="widget-chart" data-testid="widget-chart">
    <div v-if="outcome && outcome.error" class="widget-error" data-testid="widget-error">
      {{ outcome.error }}
    </div>

    <div v-else-if="isEmpty" class="widget-empty">데이터가 없습니다.</div>

    <!-- KPI 는 축이 필요 없다. 점 하나에 축을 붙이면 정보량이 오히려 준다 (006 R1). -->
    <div v-else-if="kind === 'kpi' || kind === 'kpi_group'" class="kpi-wrap">
      <div v-for="k in kpis" :key="k.label" class="kpi">
        <div class="kpi-value">{{ fmt(k.value) }}</div>
        <div class="kpi-label">{{ k.label }}</div>
      </div>
    </div>

    <div v-else-if="useDom" class="table-wrap">
      <table class="widget-table">
        <thead>
          <tr><th v-for="c in outcome.columns" :key="c">{{ c }}</th></tr>
        </thead>
        <tbody>
          <tr v-for="(row, i) in outcome.rows" :key="i">
            <td v-for="c in outcome.columns" :key="c">{{ cell(row[c]) }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-else ref="host" class="echart-host"></div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch, nextTick } from 'vue'
import * as echarts from 'echarts'
import { DOM_KINDS, buildOption } from './charts/buildOption.js'
import { fmt } from './charts/palette.js'

const props = defineProps({
  widget: { type: Object, required: true },
  outcome: { type: Object, default: null },
})
const emit = defineEmits(['element-click'])

const host = ref(null)
let chart = null

const isEmpty = computed(() => !props.outcome || !(props.outcome.rows || []).length)
// 잘린 시계열은 서버가 표로 강등한다 — 잘린 추이는 없는 것보다 나쁘다 (G7).
const kind = computed(() =>
  props.outcome && props.outcome.fallback === 'table' ? 'table' : props.widget.widget_kind)
const useDom = computed(() => DOM_KINDS.has(kind.value))

const kpis = computed(() => {
  if (isEmpty.value) return []
  const row = props.outcome.rows[0]
  return Object.entries(row).map(([label, value]) => ({ label, value }))
})

const cell = (v) => (v === null || v === undefined ? '—' : String(v))

function render() {
  if (useDom.value || isEmpty.value) {
    dispose()
    return
  }
  const option = buildOption(props.widget, props.outcome)
  if (!option) return
  if (!chart) {
    if (!host.value) return
    chart = echarts.init(host.value)
    // 그려진 요소를 클릭하면 그 요소의 인스펙터가 열린다 (FR-041). componentType 으로
    // 축·계열·범례를 가른다.
    chart.on('click', (params) => {
      emit('element-click', {
        widgetId: props.widget.id,
        target: params.componentType === 'series' ? 'series' : params.componentType,
        seriesName: params.seriesName,
        name: params.name,
        // 이름만으로는 어느 행인지 모른다 — 지도 점의 name 은 좌표일 수도 있다.
        // 행을 지목해야 그 행의 **키**로 선택을 만들 수 있다.
        dataIndex: params.dataIndex,
      })
    })
    // E2E 가 데이터 점의 화면 좌표를 얻는 통로. `OntologyGraphPanel` 이 `__cy` 를
    // 노출한 것과 같은 이유다 — 픽셀을 찍어 맞히는 테스트는 조용히 빗나간다.
    host.value.__chart = chart
    chart.getZr().on('click', (e) => {
      if (!e.target) emit('element-click', { widgetId: props.widget.id, target: 'canvas' })
    })
  }
  chart.setOption(option, true)
  chart.resize()
}

function dispose() {
  if (chart) { chart.dispose(); chart = null }
}

const onResize = () => chart && chart.resize()

onMounted(async () => { await nextTick(); render(); window.addEventListener('resize', onResize) })
onBeforeUnmount(() => { window.removeEventListener('resize', onResize); dispose() })
watch(() => [props.widget, props.outcome], async () => { await nextTick(); render() }, { deep: true })

defineExpose({ resize: onResize })
</script>

<style scoped>
.widget-chart { width: 100%; height: 100%; display: flex; }
.echart-host { flex: 1; min-height: 0; }
.widget-error { padding: 12px; color: #ff8a80; font-size: 12px; line-height: 1.5; overflow: auto; }
.widget-empty { margin: auto; color: #6b7280; font-size: 13px; }
.kpi-wrap { display: flex; flex-wrap: wrap; gap: 16px; align-items: center;
  justify-content: center; width: 100%; }
.kpi { text-align: center; padding: 8px 14px; }
.kpi-value { font-size: 26px; font-weight: 600; color: #e8eaed; }
.kpi-label { font-size: 11px; color: #9aa0a6; margin-top: 4px; }
.table-wrap { width: 100%; overflow: auto; }
.widget-table { width: 100%; border-collapse: collapse; font-size: 11px; }
.widget-table th { position: sticky; top: 0; background: #1b2028; color: #9aa0a6;
  text-align: left; padding: 6px 8px; font-weight: 500; }
.widget-table td { padding: 5px 8px; color: #c8ccd1;
  border-top: 1px solid rgba(255,255,255,0.06); white-space: nowrap; }
</style>
