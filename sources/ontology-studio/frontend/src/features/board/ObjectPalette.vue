<template>
  <div class="palette" data-testid="object-palette">
    <div class="palette-head">
      <h4>온톨로지 객체</h4>
      <button class="mini" :disabled="loading" data-testid="palette-refresh"
              @click="$emit('refresh')">새로고침</button>
    </div>

    <!-- 확장이 꺼져 있으면 가상 클래스를 못 읽는다. 빈 차트로 두지 않고 말한다 (FR-004). -->
    <div v-if="health && !health.datasource_expansion" class="notice" data-testid="expansion-off">
      데이터소스 확장이 꺼져 있습니다. 가상 클래스는 데이터를 읽을 수 없습니다
      (<code>MCP_ALLOW_DATASOURCE_EXPANSION=false</code>).
    </div>
    <div v-if="health && health.mcp !== 'ok'" class="notice error" data-testid="mcp-down">
      MCP 에 연결하지 못했습니다. {{ health.error }}
    </div>
    <div v-if="note" class="notice" data-testid="palette-note">{{ note }}</div>

    <p class="hint">클래스를 오른쪽 캔버스로 끌어다 놓으면 위젯이 자동으로 정해집니다.</p>

    <ul class="class-list">
      <li
        v-for="c in classes"
        :key="c.schema_name + '/' + c.class_name"
        class="class-item"
        :class="{ virtual: c.binding_kind === 'virtual', disabled: isDisabled(c) }"
        :draggable="!isDisabled(c)"
        :data-testid="'class-' + c.class_name"
        :title="tooltip(c)"
        @dragstart="onDragStart($event, c)"
        @dblclick="!isDisabled(c) && $emit('add', c)"
      >
        <span class="class-text">
          <span class="class-name">{{ displayName(c) }}</span>
          <span v-if="displayName(c) !== c.class_name" class="class-id">{{ c.class_name }}</span>
        </span>
        <span class="badges">
          <!-- 가상 클래스는 인스턴스가 0건인 것이 정상이다. 0 을 보여주지 않는다. -->
          <span v-if="c.binding_kind === 'virtual'" class="badge virtual">가상</span>
          <span v-else class="badge">{{ c.property_names ? c.property_names.length : 0 }}속성</span>
          <span v-if="c.orphaned" class="badge warn" title="발행 레지스트리에 없습니다">고아</span>
        </span>
      </li>
    </ul>
    <p v-if="!loading && !classes.length" class="empty">발행된 클래스가 없습니다.</p>
  </div>
</template>

<script setup>
import { displayName, subtitle } from './label.js'

const props = defineProps({
  classes: { type: Array, default: () => [] },
  health: { type: Object, default: null },
  note: { type: String, default: '' },
  loading: { type: Boolean, default: false },
})
defineEmits(['add', 'refresh'])

const isDisabled = (c) =>
  c.binding_kind === 'virtual' && props.health && !props.health.datasource_expansion

function tooltip(c) {
  const parts = [c.description || c.class_name]
  const sub = subtitle(c)
  if (sub && sub !== c.description) parts.push(sub)
  if (c.binding_kind === 'virtual' && c.source) {
    parts.push(`데이터소스: ${c.source.datasource} · ${c.source.schema}.${c.source.table}`)
  }
  if (isDisabled(c)) parts.push('데이터소스 확장이 꺼져 있어 사용할 수 없습니다.')
  return parts.join('\n')
}

function onDragStart(event, c) {
  if (isDisabled(c)) { event.preventDefault(); return }
  // 검증된 드롭 페이로드. 받는 쪽이 형태를 확인한다.
  event.dataTransfer.setData('application/json', JSON.stringify({
    kind: 'ontology-class', class_name: c.class_name, schema_name: c.schema_name,
  }))
  event.dataTransfer.effectAllowed = 'copy'
}
</script>

<style scoped>
.palette { display: flex; flex-direction: column; height: 100%; overflow: hidden; }
.palette-head { display: flex; align-items: center; justify-content: space-between;
  padding: 10px 12px; border-bottom: 1px solid rgba(255,255,255,0.08); }
.palette-head h4 { margin: 0; font-size: 13px; color: #e8eaed; }
.mini { font-size: 11px; padding: 3px 8px; background: #232a34; color: #c8ccd1;
  border: 1px solid rgba(255,255,255,0.12); border-radius: 4px; cursor: pointer; }
.hint { margin: 8px 12px; font-size: 11px; color: #6b7280; line-height: 1.5; }
.notice { margin: 8px 12px; padding: 8px 10px; font-size: 11px; line-height: 1.5;
  background: rgba(246,189,22,0.12); color: #f6bd16; border-radius: 4px; }
.notice.error { background: rgba(232,104,74,0.14); color: #ff8a80; }
.notice code { font-size: 10px; }
.class-list { list-style: none; margin: 0; padding: 0 8px 12px; overflow: auto; flex: 1; }
.class-item { display: flex; align-items: center; justify-content: space-between; gap: 8px;
  padding: 7px 10px; margin-bottom: 4px; border-radius: 5px; cursor: grab;
  background: #1b2028; border: 1px solid rgba(255,255,255,0.06); }
.class-item:hover { background: #232a34; border-color: rgba(91,143,249,0.4); }
.class-item.disabled { opacity: 0.45; cursor: not-allowed; }
.class-text { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
.class-name { font-size: 12px; color: #e8eaed; }
.class-id { font-size: 9px; color: #5f6672; font-family: ui-monospace, monospace; }
.badges { display: flex; gap: 4px; }
.badge { font-size: 9px; padding: 2px 5px; border-radius: 3px; background: #2b3341; color: #9aa0a6; }
.badge.virtual { background: rgba(93,112,146,0.35); color: #a6b4cc; }
.badge.warn { background: rgba(246,189,22,0.2); color: #f6bd16; }
.empty { margin: 12px; font-size: 12px; color: #6b7280; }
</style>
