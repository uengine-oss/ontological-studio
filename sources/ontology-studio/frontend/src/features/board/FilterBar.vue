<template>
  <div class="filter-bar" data-testid="filter-bar">
    <div class="fb-head">
      <span class="fb-title">필터</span>
      <select class="fb-add" data-testid="filter-add" :value="''" @change="onAdd">
        <option value="" disabled>+ 필터 추가</option>
        <optgroup v-for="g in candidates" :key="g.class_name" :label="g.class_name">
          <option v-for="p in g.properties" :key="g.class_name + '.' + p.name"
                  :value="g.class_name + '|' + p.name">
            {{ p.name }} ({{ p.role === 'temporal' ? '기간' : '범주' }})
          </option>
        </optgroup>
      </select>
    </div>

    <div v-if="!filters.length" class="fb-empty">
      기간·지역 같은 필터를 추가하면 대시보드 전체에 걸립니다.
    </div>

    <div v-for="f in filters" :key="f.id" class="fb-item" :data-testid="'filter-' + f.property">
      <span class="fb-label">{{ f.label || f.property }}</span>

      <template v-if="f.kind === 'time'">
        <input class="fb-input" type="text" placeholder="2025-01" :value="rangeAt(f, 0)"
               :data-testid="'filter-from-' + f.property"
               @change="setRange(f, 0, $event.target.value)" />
        <span class="fb-tilde">~</span>
        <input class="fb-input" type="text" placeholder="2025-12" :value="rangeAt(f, 1)"
               :data-testid="'filter-to-' + f.property"
               @change="setRange(f, 1, $event.target.value)" />
      </template>

      <select v-else class="fb-input" :value="f.value ?? ''"
              :data-testid="'filter-value-' + f.property"
              @change="setValue(f, $event.target.value)">
        <option value="">(전체)</option>
        <option v-for="o in f.options" :key="String(o)" :value="o">{{ o }}</option>
      </select>

      <!-- 안 걸리는 위젯이 있는데 표시가 없으면 사용자는 필터가 고장 났다고 생각한다. -->
      <span class="fb-scope" :class="{ partial: scopeOf(f).missing }"
            :title="scopeTitle(f)" :data-testid="'filter-scope-' + f.property">
        {{ scopeOf(f).hit }}/{{ scopeOf(f).total }} 위젯
      </span>
      <button class="fb-x" title="제거" @click="$emit('remove', f.id)">×</button>
    </div>

    <div v-if="selection" class="fb-item selection" data-testid="cross-filter">
      <span class="fb-label">선택</span>
      <span class="fb-sel">{{ selection.label || selection.value }}</span>
      <span class="fb-sel-src">{{ selection.source_class }}.{{ selection.property }}</span>
      <button class="fb-x" title="선택 해제" data-testid="clear-selection"
              @click="$emit('clear-selection')">×</button>
    </div>
  </div>
</template>

<script setup>
const props = defineProps({
  filters: { type: Array, default: () => [] },
  candidates: { type: Array, default: () => [] },
  scopes: { type: Object, default: () => ({}) },
  selection: { type: Object, default: null },
})
const emit = defineEmits(['add', 'change', 'remove', 'clear-selection'])

function onAdd(event) {
  const [cls, prop] = (event.target.value || '').split('|')
  event.target.value = ''
  if (cls && prop) emit('add', { class_name: cls, property: prop })
}

const rangeAt = (f, i) => (Array.isArray(f.value) ? f.value[i] || '' : '')

function setRange(f, i, raw) {
  const next = Array.isArray(f.value) ? [...f.value] : ['', '']
  next[i] = raw
  emit('change', { id: f.id, value: next[0] || next[1] ? next : null })
}
const setValue = (f, raw) => emit('change', { id: f.id, value: raw || null })

const scopeOf = (f) => props.scopes[f.id] || { hit: 0, total: 0, missing: 0 }
function scopeTitle(f) {
  const s = scopeOf(f)
  if (!s.names || !s.names.length) return '모든 위젯에 걸립니다.'
  return `걸리지 않는 위젯: ${s.names.join(', ')}`
}
</script>

<style scoped>
.filter-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px;
  padding: 7px 12px; border-bottom: 1px solid rgba(255,255,255,0.08); background: #151920; }
.fb-head { display: flex; align-items: center; gap: 6px; }
.fb-title { font-size: 10px; color: #6b7280; text-transform: uppercase; letter-spacing: 0.5px; }
.fb-add { font-size: 11px; padding: 3px 6px; background: #232a34; color: #c8ccd1;
  border: 1px solid rgba(255,255,255,0.12); border-radius: 4px; max-width: 130px; }
.fb-empty { font-size: 11px; color: #4b5563; }
.fb-item { display: flex; align-items: center; gap: 5px; padding: 3px 7px;
  background: #1b2028; border: 1px solid rgba(255,255,255,0.08); border-radius: 5px; }
.fb-item.selection { border-color: rgba(91,143,249,0.5); background: rgba(91,143,249,0.1); }
.fb-label { font-size: 11px; color: #9aa0a6; }
.fb-input { font-size: 11px; padding: 2px 5px; background: #12151a; color: #e8eaed;
  border: 1px solid rgba(255,255,255,0.12); border-radius: 3px; width: 108px; }
.fb-tilde { color: #6b7280; font-size: 10px; }
.fb-sel { font-size: 11px; color: #5B8FF9; font-weight: 600; }
.fb-sel-src { font-size: 9px; color: #6b7280; }
.fb-scope { font-size: 9px; padding: 1px 5px; border-radius: 3px;
  background: rgba(90,216,166,0.15); color: #5AD8A6; }
.fb-scope.partial { background: rgba(246,189,22,0.18); color: #f6bd16; }
.fb-x { width: 18px; height: 18px; line-height: 1; background: transparent; color: #6b7280;
  border: none; cursor: pointer; font-size: 14px; }
.fb-x:hover { color: #ff8a80; }
</style>
