<template>
  <div class="gallery" data-testid="board-gallery">
    <header class="gl-head">
      <div>
        <h3>대시보드</h3>
        <p class="gl-sub">발행된 온톨로지로 만든 화면들입니다.</p>
      </div>
      <div class="gl-actions">
        <button class="gl-btn" data-testid="gallery-new" @click="$emit('new')">
          + 새 대시보드
        </button>
      </div>
    </header>

    <!-- 온톨로지에서 바로 만들기. 골든 퀘스천이 있으면 그것이 순서의 근거가 된다. -->
    <section class="gl-compose" data-testid="gallery-compose">
      <div class="gl-compose-text">
        <strong>온톨로지에서 자동 구성</strong>
        <span>클래스를 훑어 위젯을 정하고, 골든 퀘스천 순서로 배치합니다.</span>
      </div>
      <select v-model="model" class="gl-select" data-testid="compose-model">
        <option v-for="m in models" :key="m.schema_id" :value="m.name">{{ m.name }}</option>
      </select>
      <button class="gl-btn primary" data-testid="compose-run"
              :disabled="composing || !model" @click="$emit('compose', model)">
        {{ composing ? '구성 중…' : '대시보드도 같이 생성' }}
      </button>
    </section>

    <!-- 자동 구성 실행 로그. 무엇을 보고 무엇을 골랐는지 흐른다. -->
    <section v-if="log.length" class="gl-log" data-testid="compose-log">
      <div v-for="(e, i) in log" :key="i" class="gl-log-line" :class="e.kind">
        <template v-if="e.kind === 'tool_start'">
          ⚙ {{ e.name }}<span v-if="e.argsText"> · {{ e.argsText }}</span>
        </template>
        <template v-else-if="e.kind === 'tool_result'">↳ {{ e.content }}</template>
        <template v-else-if="e.kind === 'error'">{{ e.message }}</template>
        <template v-else>{{ e.text }}</template>
      </div>
    </section>

    <p v-if="loading" class="gl-empty">불러오는 중…</p>
    <p v-else-if="!items.length" class="gl-empty" data-testid="gallery-empty">
      아직 대시보드가 없습니다. 위에서 자동 구성하거나 새로 만드세요.
    </p>

    <ul v-else class="gl-list">
      <li v-for="d in items" :key="d.id" class="gl-card"
          :data-testid="'gallery-item-' + d.id" @click="$emit('open', d.id)">
        <div class="gl-card-main">
          <span class="gl-name">{{ d.name }}</span>
          <span class="gl-meta">위젯 {{ d.widgets }}개 · {{ when(d.updated_at) }}</span>
        </div>
        <button class="gl-del" title="삭제" :data-testid="'gallery-delete-' + d.id"
                @click.stop="confirmDelete(d)">×</button>
      </li>
    </ul>

    <div v-if="pending" class="gl-confirm" data-testid="gallery-confirm">
      <div class="gl-confirm-card">
        <p>«{{ pending.name }}» 을 지웁니다. 되돌릴 수 없습니다.</p>
        <div class="gl-confirm-actions">
          <button class="gl-btn" @click="pending = null">취소</button>
          <button class="gl-btn danger" data-testid="gallery-delete-ok"
                  @click="doDelete">삭제</button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'

const props = defineProps({
  items: { type: Array, default: () => [] },
  models: { type: Array, default: () => [] },
  loading: { type: Boolean, default: false },
  composing: { type: Boolean, default: false },
  log: { type: Array, default: () => [] },
})
const emit = defineEmits(['open', 'new', 'compose', 'delete'])

const model = ref(props.models.length ? props.models[0].name : '')
const pending = ref(null)

// 부모가 모델을 늦게 채우므로 처음 값이 오면 고른다.
const stop = ref(false)
setTimeout(() => {
  if (!model.value && props.models.length) model.value = props.models[0].name
  stop.value = true
}, 400)

const confirmDelete = (d) => { pending.value = d }
function doDelete() {
  emit('delete', pending.value.id)
  pending.value = null
}

function when(iso) {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString('ko-KR', { month: 'numeric', day: 'numeric',
    hour: '2-digit', minute: '2-digit' })
}
</script>

<style scoped>
.gallery { flex: 1; overflow: auto; padding: 22px 28px; }
.gl-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }
.gl-head h3 { margin: 0; font-size: 16px; color: #e8eaed; }
.gl-sub { margin: 4px 0 0; font-size: 12px; color: #6b7280; }
.gl-actions { display: flex; gap: 8px; }
.gl-btn { font-size: 12px; padding: 6px 12px; background: #232a34; color: #c8ccd1;
  border: 1px solid rgba(255,255,255,0.12); border-radius: 5px; cursor: pointer;
  white-space: nowrap; }
.gl-btn.primary { background: #2f6feb; color: #fff; border-color: #2f6feb; }
.gl-btn.danger { color: #ff8a80; }
.gl-btn:disabled { opacity: 0.45; cursor: not-allowed; }
.gl-compose { display: flex; align-items: center; gap: 12px; margin: 18px 0 0;
  padding: 14px 16px; border-radius: 8px; background: #171b22;
  border: 1px solid rgba(91,143,249,0.28); }
.gl-compose-text { display: flex; flex-direction: column; gap: 3px; flex: 1; min-width: 0; }
.gl-compose-text strong { font-size: 13px; color: #e8eaed; }
.gl-compose-text span { font-size: 11px; color: #6b7280; }
.gl-select { font-size: 12px; padding: 5px 8px; background: #1b2028; color: #e8eaed;
  border: 1px solid rgba(255,255,255,0.12); border-radius: 4px; max-width: 220px; }
.gl-log { margin-top: 10px; padding: 10px 14px; border-radius: 6px; background: #12151a;
  border: 1px solid rgba(255,255,255,0.07); max-height: 170px; overflow: auto; }
.gl-log-line { font-size: 11px; line-height: 1.6; color: #9aa0a6;
  white-space: pre-wrap; word-break: break-word; }
.gl-log-line.tool_result { color: #5AD8A6; }
.gl-log-line.error { color: #ff8a80; }
.gl-empty { margin: 40px 0; font-size: 13px; color: #4b5563; text-align: center; }
.gl-list { list-style: none; margin: 20px 0 0; padding: 0; display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 12px; }
.gl-card { display: flex; align-items: center; gap: 8px; padding: 14px 16px;
  border-radius: 8px; background: #171b22; border: 1px solid rgba(255,255,255,0.08);
  cursor: pointer; }
.gl-card:hover { border-color: rgba(91,143,249,0.5); background: #1b2028; }
.gl-card-main { display: flex; flex-direction: column; gap: 4px; flex: 1; min-width: 0; }
.gl-name { font-size: 13px; color: #e8eaed; overflow: hidden;
  text-overflow: ellipsis; white-space: nowrap; }
.gl-meta { font-size: 10px; color: #6b7280; }
.gl-del { width: 22px; height: 22px; line-height: 1; background: transparent; color: #4b5563;
  border: none; cursor: pointer; font-size: 16px; flex: none; }
.gl-del:hover { color: #ff8a80; }
.gl-confirm { position: absolute; inset: 0; background: rgba(0,0,0,0.55); display: flex;
  align-items: center; justify-content: center; z-index: 60; }
.gl-confirm-card { padding: 20px; border-radius: 8px; background: #171b22;
  border: 1px solid rgba(255,255,255,0.12); }
.gl-confirm-card p { margin: 0 0 14px; font-size: 12px; color: #c8ccd1; }
.gl-confirm-actions { display: flex; justify-content: flex-end; gap: 8px; }
</style>
