<template>
  <section class="deck" data-testid="quality-review">
    <div class="deck-top">
      <div class="progress" data-testid="quality-review-progress">
        <template v-if="items.length">확인할 내용 <b>{{ index + 1 }}</b> / {{ items.length }}</template>
        <template v-else>확인할 내용 0</template>
      </div>
      <div class="chips">
        <button v-for="f in FILTERS" :key="f.key" class="chip" :class="{ active: filter === f.key }"
                @click="filter = f.key">{{ f.label }}</button>
      </div>
      <div class="spacer"></div>
      <button class="link" @click="showList = !showList">{{ showList ? '목록 닫기' : '전체 목록' }}</button>
    </div>

    <div v-if="showList && items.length" class="list">
      <button v-for="(c, i) in items" :key="c.id" class="list-row" :class="{ active: i === index }"
              @click="index = i; showList = false">
        <span class="conf" :class="conf(c).cls"></span>{{ sentenceText(schema, c) }}
      </button>
    </div>

    <div v-if="!loading && !items.length" class="empty" data-testid="quality-review-empty">
      <div class="big">🎉</div>
      <p>지금은 확인할 내용이 없어요.</p>
      <button class="btn" @click="$emit('go', 'build')">온톨로지 구축으로</button>
    </div>

    <article v-else-if="current" class="card" data-testid="quality-card">
      <div class="kind">{{ kindWord(current) }}</div>
      <h3 class="sentence" data-testid="quality-sentence">
        <span class="a">{{ s.a }}</span>
        <span v-if="s.verb" class="verb">{{ s.verb }}</span>
        <span class="b">{{ s.b }}</span>
      </h3>
      <p class="why" data-testid="quality-why">
        <span class="conf-badge" :class="conf(current).cls">{{ conf(current).label }}</span>
        {{ whyAsked(current) }}
      </p>

      <div class="evidence" data-testid="quality-evidence">
        <div class="ev-label">{{ evidenceLabel }}</div>
        <p class="ev-text">
          <template v-for="(part, j) in highlight(ev)" :key="j">
            <mark v-if="part.hit">{{ part.text }}</mark><span v-else>{{ part.text }}</span>
          </template>
        </p>
      </div>

      <div v-if="editing" class="edit" data-testid="quality-edit-form">
        <template v-if="current.kind === 'relation'">
          <label>누가 <input v-model="edit.subjectName" /></label>
          <label>어떤 관계
            <select v-model="edit.predicate">
              <option v-for="r in relations" :key="r.name" :value="r.name">{{ r.description || r.name }}</option>
            </select>
          </label>
          <label>누구에게/무엇을 <input v-model="edit.objectName" /></label>
        </template>
        <label v-else-if="current.kind === 'property'">값 <input v-model="edit.value" data-testid="quality-edit-value" /></label>
        <template v-else-if="current.kind === 'entity'">
          <label>이름 <input v-model="edit.subjectName" /></label>
        </template>
        <template v-else-if="current.kind === 'tbox'">
          <label>이름 <input v-model="edit.tboxName" /></label>
          <label>설명 <input v-model="edit.tboxDescription" /></label>
        </template>
        <div class="row">
          <button class="btn" data-testid="quality-edit-save" :disabled="busy" @click="decide('edit')">이렇게 고쳐서 넣기</button>
          <button class="btn ghost" @click="editing = false">취소</button>
        </div>
      </div>

      <div v-else class="actions">
        <button class="btn yes" data-testid="quality-yes" :disabled="busy" @click="decide('approve')">
          ✓ {{ labels.yes }} <kbd>Y</kbd></button>
        <button v-if="labels.edit" class="btn ghost" data-testid="quality-fix" :disabled="busy" @click="startEdit">
          ✎ {{ labels.edit }} <kbd>E</kbd></button>
        <button class="btn no" data-testid="quality-no" :disabled="busy" @click="decide('reject')">
          ✕ {{ labels.no }} <kbd>N</kbd></button>
        <button class="btn ghost" :disabled="busy" @click="skip">나중에 <kbd>→</kbd></button>
      </div>

      <details class="detail" data-testid="quality-details" @toggle="onDetails">
        <summary>자세히 보기 — 점수, 주변 지식 지도, 원인 코드</summary>
        <div class="bars">
          <div v-for="b in bars" :key="b.label" class="bar">
            <span class="bl">{{ b.label }}</span>
            <span class="track"><span class="fill" :class="b.cls" :style="{ width: `${Math.round((b.value ?? 0) * 100)}%` }"></span></span>
            <span class="bv">{{ b.value == null ? '—' : b.value.toFixed(2) }}</span>
            <span class="bh">{{ b.hint }}</span>
          </div>
        </div>
        <p class="tech">종류 <code>{{ current.kind }}</code> · 술어 <code>{{ current.predicate || '-' }}</code>
          · 원인 <code>{{ (current.reasons || []).join(', ') || '-' }}</code> · S_c <code>{{ (current.s_c || 0).toFixed(3) }}</code></p>
        <GraphMini v-if="detailsOpen && current.kind !== 'tbox'" :nodes="hood.nodes" :edges="hood.edges" :candidate="current" />
      </details>
    </article>
  </section>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import GraphMini from './GraphMini.vue'
import { confidence, decisionLabels, sentence, sentenceText, whyAsked } from './friendly'
import { useQualityApi } from './useQualityApi'

const props = defineProps({
  apiBase: { type: String, default: '' },
  schemaId: { type: String, required: true },
  schema: { type: Object, default: null },
  policy: { type: Object, default: () => ({}) },
})
const rawEmit = defineEmits(['notify', 'changed', 'go'])
// 비동기 호출이 끝나기 전에 사용자가 다른 화면으로 가면 이 화면은 이미 사라졌다 — 그 뒤엔 알리지 않는다.
let alive = true
onBeforeUnmount(() => { alive = false })
const emit = (...args) => { if (alive) rawEmit(...args) }
const { api, post } = useQualityApi(props.apiBase)

const FILTERS = [
  { key: '', label: '전체' }, { key: 'relation', label: '관계' }, { key: 'property', label: '값' },
  { key: 'entity', label: '항목' }, { key: 'identity', label: '같은 대상' }, { key: 'tbox', label: '새 종류' },
]
const items = ref([])
const index = ref(0)
const filter = ref('')
const loading = ref(false)
const busy = ref(false)
const editing = ref(false)
const showList = ref(false)
const detailsOpen = ref(false)
const hood = ref({ nodes: [], edges: [] })
const edit = reactive({})

const current = computed(() => items.value[index.value] || null)
const s = computed(() => (current.value ? sentence(props.schema, current.value) : {}))
const labels = computed(() => (current.value ? decisionLabels(current.value) : {}))
const ev = computed(() => (current.value?.evidence || [])[0] || {})
const relations = computed(() => props.schema?.relationships || [])
const conf = (c) => confidence(c.s_c, props.policy, c.reasons)
const evidenceLabel = computed(() => {
  const doc = ev.value.doc
  if (!doc || ['same_as', 'graph', 'kge', 'schema', 'identity'].includes(doc)) return '판단 근거'
  if (ev.value.row) return `원본 표 ${doc} ${ev.value.row}번째 줄`
  return `원문 — ${doc}`
})

function kindWord(c) {
  return { relation: '관계', property: '값', entity: '항목', identity: '같은 대상인가요?', tbox: '새 종류 제안' }[c.kind] || c.kind
}

function highlight(e) {
  const text = e.sentence && e.start == null ? e.sentence : (e.text || '')
  const base = e.chunk_start || 0
  if (e.start == null || e.end == null) return [{ text, hit: false }]
  const a = Math.max(0, e.start - base)
  const b = Math.min(text.length, e.end - base)
  if (a >= b) return [{ text, hit: false }]
  // 긴 원문은 근거 주변만 보여 준다 — 전체는 '자세히 보기' 가 아니라 원문 파일에 있다.
  const from = Math.max(0, text.lastIndexOf('\n', a - 1) + 1, a - 220)
  const to = Math.min(text.length, b + 220)
  return [
    { text: (from > 0 ? '… ' : '') + text.slice(from, a), hit: false },
    { text: text.slice(a, b), hit: true },
    { text: text.slice(b, to) + (to < text.length ? ' …' : ''), hit: false },
  ]
}

const bars = computed(() => {
  const sc = current.value?.scores || {}
  const w = sc.policy?.w || []
  return [
    { label: '여러 번 읽어도 같은가', value: sc.s_llm, cls: '', hint: `가중치 ${w[0] ?? '-'} · 3회 중 ${sc.freq != null ? Math.round(sc.freq * 3) : '-'}회` },
    { label: '원문에 근거가 있는가', value: sc.s_ground, cls: '', hint: `가중치 ${w[1] ?? '-'} · 이름 일치 ${sc.lexical ?? '-'}` },
    { label: '지식 지도와 맞는가', value: sc.s_graph, cls: '', hint: `가중치 ${w[2] ?? '-'}${sc.kge != null ? ` · 임베딩 ${sc.kge}` : ''}` },
    { label: '규칙을 지켰는가', value: (sc.g_onto ?? 1) * (sc.m_vocab ?? 1), cls: '', hint: '' },
    { label: '종합 점수', value: sc.s_c ?? current.value?.s_c, cls: conf(current.value || {}).cls, hint: `바로 넣는 기준 ${props.policy.auto_threshold ?? 0.85}` },
  ]
})

async function load() {
  loading.value = true
  try {
    const q = new URLSearchParams({ schema_id: props.schemaId, status: 'pending', kind: filter.value, limit: '300' })
    items.value = (await api(`/api/quality/candidates?${q}`)).items
    if (index.value >= items.value.length) index.value = Math.max(0, items.value.length - 1)
  } catch (err) {
    emit('notify', { text: err.message, error: true })
  } finally {
    loading.value = false
  }
}

function startEdit() {
  const c = current.value
  Object.assign(edit, {
    subjectName: c.subject?.name || '', objectName: c.object?.name || '', predicate: c.predicate || '',
    value: c.value ?? '', tboxName: c.object?.name || '', tboxDescription: c.object?.description || '',
  })
  editing.value = true
}

async function decide(decision) {
  const c = current.value
  if (!c || busy.value) return
  const body = { decision, reviewer: 'studio-user' }
  if (decision === 'edit') {
    if (c.kind === 'relation') body.edit = { subject: { name: edit.subjectName }, object: { name: edit.objectName }, predicate: edit.predicate }
    else if (c.kind === 'property') body.edit = { value: edit.value }
    else if (c.kind === 'entity') body.edit = { subject: { name: edit.subjectName } }
    else body.edit = { tbox: { name: edit.tboxName, description: edit.tboxDescription } }
  }
  busy.value = true
  try {
    const out = await post(`/api/quality/candidates/${c.id}/decide`, body)
    const text = sentenceText(props.schema, c)
    emit('notify', {
      text: decision === 'reject' ? `넣지 않았어요: ${text}`
        : out.applied === 'schema' ? `지식 지도에 새 종류를 추가했어요: ${text}`
          : `지식 지도에 넣었어요: ${text}`,
    })
    editing.value = false
    items.value.splice(index.value, 1)
    if (index.value >= items.value.length) index.value = Math.max(0, items.value.length - 1)
    emit('changed')
  } catch (err) {
    emit('notify', { text: `넣을 수 없어요 — ${err.message}`, error: true })
  } finally {
    busy.value = false
  }
}

function skip() {
  if (items.value.length) index.value = (index.value + 1) % items.value.length
}

async function onDetails(e) {
  detailsOpen.value = e.target.open
  if (detailsOpen.value) await loadHood()
}

async function loadHood() {
  hood.value = { nodes: [], edges: [] }
  const c = current.value
  if (!c || c.kind === 'tbox') return
  try {
    hood.value = await api(`/api/quality/candidates/${c.id}/neighborhood`)
  } catch {
    hood.value = { nodes: [], edges: [] }
  }
}

function onKey(e) {
  if (editing.value || ['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target?.tagName)) return
  if (e.key === 'y' || e.key === 'Y') decide('approve')
  else if (e.key === 'n' || e.key === 'N') decide('reject')
  else if ((e.key === 'e' || e.key === 'E') && labels.value.edit) startEdit()
  else if (e.key === 'ArrowRight') skip()
}

watch(filter, () => { index.value = 0; load() })
watch(current, () => { editing.value = false; if (detailsOpen.value) loadHood() })
onMounted(() => { load(); window.addEventListener('keydown', onKey) })
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
defineExpose({ load })
</script>

<style scoped>
.deck { padding: 20px 28px; overflow: auto; max-width: 980px; }
.deck-top { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; margin-bottom: 14px; }
.progress { font-size: 15px; }
.progress b { font-size: 18px; }
.chips { display: flex; gap: 6px; flex-wrap: wrap; }
.chip { border: 1px solid var(--border); background: none; color: var(--text-muted); border-radius: 999px; padding: 3px 11px; cursor: pointer; font: inherit; font-size: 13px; }
.chip.active { color: var(--text); border-color: var(--accent); }
.spacer { flex: 1; }
.link { background: none; border: none; color: var(--accent); cursor: pointer; font: inherit; font-size: 14px; }
.list { border: 1px solid var(--border); border-radius: 10px; max-height: 260px; overflow: auto; margin-bottom: 14px; }
.list-row { display: flex; gap: 8px; align-items: center; width: 100%; text-align: left; background: none; border: none; border-bottom: 1px solid var(--border); padding: 8px 12px; color: var(--text); cursor: pointer; font: inherit; font-size: 14px; }
.list-row.active { background: var(--surface2); }
.conf { width: 8px; height: 8px; border-radius: 50%; background: var(--purple); flex: none; }
.conf.mid { background: var(--yellow); } .conf.high { background: var(--green); }
.card { border: 1px solid var(--border); border-radius: 16px; padding: 24px 28px; background: var(--surface); }
.kind { font-size: 13px; color: var(--text-muted); margin-bottom: 8px; }
.sentence { font-size: 26px; line-height: 1.4; margin: 0 0 12px; display: flex; flex-wrap: wrap; gap: 10px; align-items: baseline; }
.sentence .a, .sentence .b { font-weight: 700; }
.sentence .verb { color: var(--accent); font-weight: 600; font-size: 22px; }
.why { font-size: 16px; margin: 0 0 16px; display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.conf-badge { font-size: 13px; padding: 2px 10px; border-radius: 999px; border: 1px solid var(--purple); color: var(--purple); }
.conf-badge.mid { border-color: var(--yellow); color: var(--yellow); }
.conf-badge.high { border-color: var(--green); color: var(--green); }
.evidence { border-left: 3px solid var(--accent); padding: 8px 14px; background: var(--bg); border-radius: 6px; margin-bottom: 18px; }
.ev-label { font-size: 12px; color: var(--text-muted); margin-bottom: 4px; }
.ev-text { margin: 0; font-size: 15px; line-height: 1.7; white-space: pre-wrap; }
.ev-text mark { background: color-mix(in srgb, var(--yellow) 40%, transparent); color: inherit; border-radius: 3px; padding: 0 2px; }
.actions, .row { display: flex; gap: 10px; flex-wrap: wrap; }
.btn { border: 1px solid var(--border); background: var(--surface2); color: var(--text); border-radius: 10px; padding: 10px 18px; cursor: pointer; font: inherit; font-size: 15px; }
.btn.yes { background: var(--green); border-color: var(--green); color: #fff; font-weight: 600; }
.btn.no { border-color: var(--purple); color: var(--purple); background: none; }
.btn.ghost { background: none; }
.btn:disabled { opacity: 0.5; cursor: default; }
kbd { font-size: 11px; opacity: 0.7; border: 1px solid currentColor; border-radius: 4px; padding: 0 4px; margin-left: 4px; }
.edit { display: flex; flex-direction: column; gap: 10px; margin-bottom: 8px; }
.edit label { display: flex; flex-direction: column; gap: 4px; font-size: 13px; color: var(--text-muted); }
.edit input, .edit select { background: var(--bg); color: var(--text); border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px; font: inherit; font-size: 15px; }
.detail { margin-top: 20px; border-top: 1px dashed var(--border); padding-top: 12px; }
.detail summary { cursor: pointer; color: var(--text-muted); font-size: 14px; }
.bars { display: flex; flex-direction: column; gap: 6px; margin: 12px 0; }
.bar { display: grid; grid-template-columns: 170px 1fr 44px minmax(0, 1.3fr); gap: 10px; align-items: center; font-size: 13px; }
.track { height: 8px; background: var(--surface2); border-radius: 4px; overflow: hidden; }
.fill { display: block; height: 100%; background: var(--accent); }
.fill.high { background: var(--green); } .fill.mid { background: var(--yellow); } .fill.low { background: var(--purple); }
.bh { color: var(--text-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tech { font-size: 12px; color: var(--text-muted); }
.tech code { background: var(--surface2); padding: 0 4px; border-radius: 3px; }
.empty { text-align: center; padding: 60px 20px; color: var(--text-muted); }
.empty .big { font-size: 44px; }
</style>
