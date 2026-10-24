<template>
  <div class="inspector" data-testid="widget-inspector">
    <div v-if="!widget" class="empty">위젯을 클릭하면 여기서 세부를 고칩니다.</div>

    <template v-else>
      <div class="head">
        <h4>{{ label }}</h4>
        <span v-if="label !== widget.class_name" class="cls">{{ widget.class_name }}</span>
        <span v-if="widget.pinned" class="pin" data-testid="pinned-badge" title="수동으로 정했습니다">고정됨</span>
      </div>

      <!-- 자동으로 정해진 위젯은 왜 그 모양인지 말할 수 있어야 신뢰된다 (FR-022). -->
      <div class="reason" data-testid="widget-reason">
        <span class="rule">{{ widget.rule }}</span>{{ widget.reason }}
      </div>

      <label class="field">
        <span>위젯 종류</span>
        <select :value="widget.widget_kind" data-testid="inspector-kind"
                @change="set('widget_kind', $event.target.value)">
          <option v-for="k in KINDS" :key="k" :value="k">{{ k }}</option>
        </select>
      </label>

      <label v-if="widget.time_grain" class="field">
        <span>시간 입도</span>
        <select :value="widget.time_grain" data-testid="inspector-grain"
                @change="set('time_grain', $event.target.value)">
          <option v-for="g in GRAINS" :key="g" :value="g">{{ g }}</option>
        </select>
      </label>

      <div class="field">
        <span>축 · 그룹</span>
        <div v-for="(d, i) in widget.dimensions" :key="'d' + i" class="row">
          <select :value="d" :data-testid="'inspector-dim-' + i"
                  @change="setDim(i, $event.target.value)">
            <option v-for="p in axisCandidates" :key="p.name" :value="p.name">
              {{ p.name }} ({{ p.role }})
            </option>
          </select>
          <button class="x" title="제거" @click="removeDim(i)">×</button>
        </div>
        <button class="mini" data-testid="inspector-add-dim" @click="addDim">+ 축 추가</button>
      </div>

      <div class="field">
        <span>지표</span>
        <div v-for="(m, i) in widget.measures" :key="'m' + i" class="row">
          <select :value="m.property" :data-testid="'inspector-measure-' + i"
                  @change="setMeasure(i, 'property', $event.target.value)">
            <option value="*">* (건수)</option>
            <option v-for="p in numericCandidates" :key="p.name" :value="p.name">{{ p.name }}</option>
          </select>
          <select :value="m.agg" :data-testid="'inspector-agg-' + i"
                  @change="setMeasure(i, 'agg', $event.target.value)">
            <option v-for="a in AGGS" :key="a" :value="a">{{ a }}</option>
          </select>
          <button class="x" title="제거" @click="removeMeasure(i)">×</button>
        </div>
        <button class="mini" data-testid="inspector-add-measure" @click="addMeasure">+ 지표 추가</button>
      </div>

      <div class="actions">
        <button class="mini" data-testid="inspector-reset" @click="$emit('reset', widget.id)">
          자동 추천으로 되돌리기
        </button>
        <button class="mini danger" data-testid="inspector-remove" @click="$emit('remove', widget.id)">
          위젯 삭제
        </button>
      </div>
    </template>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { displayName } from './label.js'

const KINDS = ['kpi', 'kpi_group', 'table', 'bar', 'bar_h', 'pie', 'timeseries_line',
  'box_plot', 'treemap', 'sunburst', 'word_cloud', 'heatmap', 'scatter',
  'pivot_table', 'geo_point', 'geo_path', 'geo_polygon']
const GRAINS = ['hour', 'day', 'month', 'quarter', 'year']
const AGGS = ['count', 'sum', 'avg', 'min', 'max']

const props = defineProps({
  widget: { type: Object, default: null },
  profile: { type: Object, default: null },
})
const emit = defineEmits(['change', 'reset', 'remove'])

const label = computed(() => displayName({
  class_name: props.widget && props.widget.class_name,
  description: props.profile && props.profile.description,
}))
const properties = computed(() => (props.profile && props.profile.properties) || [])
const axisCandidates = computed(() =>
  properties.value.filter((p) => p.role !== 'unknown'))
const numericCandidates = computed(() =>
  properties.value.filter((p) => p.role === 'numeric'))

// 손을 대는 순간 pinned 가 된다 — 자동 추천이 다시 덮지 않는다 (FR-043).
const set = (field, value) => emit('change', { field, value })

function setDim(i, value) {
  const next = [...props.widget.dimensions]
  next[i] = value
  set('dimensions', next)
}
const removeDim = (i) => set('dimensions', props.widget.dimensions.filter((_, j) => j !== i))
function addDim() {
  const used = new Set(props.widget.dimensions)
  const free = axisCandidates.value.find((p) => !used.has(p.name))
  if (free) set('dimensions', [...props.widget.dimensions, free.name])
}
function setMeasure(i, key, value) {
  const next = props.widget.measures.map((m, j) => (j === i ? { ...m, [key]: value } : m))
  set('measures', next)
}
const removeMeasure = (i) => set('measures', props.widget.measures.filter((_, j) => j !== i))
function addMeasure() {
  const free = numericCandidates.value[0]
  set('measures', [...props.widget.measures,
    { property: free ? free.name : '*', agg: free ? 'avg' : 'count' }])
}
</script>

<style scoped>
.inspector { padding: 12px; overflow: auto; height: 100%; }
.empty { color: #6b7280; font-size: 12px; margin-top: 20px; text-align: center; }
.head { display: flex; align-items: center; gap: 8px; }
.head h4 { margin: 0 0 6px; font-size: 13px; color: #e8eaed; }
.cls { font-size: 9px; color: #5f6672; font-family: ui-monospace, monospace; }
.pin { font-size: 9px; padding: 2px 5px; border-radius: 3px;
  background: rgba(91,143,249,0.2); color: #5B8FF9; }
.reason { font-size: 11px; color: #9aa0a6; line-height: 1.55; margin-bottom: 12px;
  padding: 8px 10px; background: #1b2028; border-radius: 4px; }
.rule { display: inline-block; margin-right: 6px; padding: 1px 5px; border-radius: 3px;
  background: #2b3341; color: #5AD8A6; font-weight: 600; font-size: 10px; }
.field { display: block; margin-bottom: 12px; }
.field > span { display: block; font-size: 10px; color: #6b7280; margin-bottom: 4px;
  text-transform: uppercase; letter-spacing: 0.4px; }
select { width: 100%; padding: 5px 6px; font-size: 11px; background: #1b2028; color: #e8eaed;
  border: 1px solid rgba(255,255,255,0.12); border-radius: 4px; }
.row { display: flex; gap: 4px; margin-bottom: 4px; }
.x { width: 22px; background: #232a34; color: #9aa0a6; border: 1px solid rgba(255,255,255,0.12);
  border-radius: 4px; cursor: pointer; }
.mini { font-size: 10px; padding: 4px 8px; background: #232a34; color: #c8ccd1;
  border: 1px solid rgba(255,255,255,0.12); border-radius: 4px; cursor: pointer; }
.mini.danger { color: #ff8a80; }
.actions { display: flex; gap: 6px; margin-top: 16px;
  padding-top: 12px; border-top: 1px solid rgba(255,255,255,0.08); }
</style>
