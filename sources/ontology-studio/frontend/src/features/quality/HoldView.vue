<template>
  <section class="hold" data-testid="quality-hold">
    <div class="checkup">
      <div>
        <b>🩺 지식 지도 점검</b>
        <p class="muted">빠진 값, 아무것과도 연결되지 않은 항목, 서로 다른 시스템의 같은 대상, 값이 엇갈리는 곳을 한 번에 찾아요.</p>
      </div>
      <button class="btn primary" data-testid="quality-checkup" :disabled="!!busy" @click="checkup">
        {{ busy === 'checkup' ? '점검 중…' : '지금 점검하기' }}</button>
    </div>
    <div v-if="report" class="report" data-testid="quality-checkup-report">
      <span class="pill" :class="report.missing_values ? 'bad' : 'ok'">✏️ 빠진 값 {{ report.missing_values }}</span>
      <span class="pill" :class="report.wrong_format ? 'bad' : 'ok'">🔢 형식 틀림 {{ report.wrong_format }}</span>
      <span class="pill" :class="report.unlinked ? 'bad' : 'ok'">🏝️ 연결 없음 {{ report.unlinked }}</span>
      <span class="pill" :class="report.link_rules ? 'bad' : 'ok'">📐 연결 규칙 위반 {{ report.link_rules }}</span>
      <span class="pill ok">🔗 같은 대상 자동 연결 {{ report.same_entity_linked }}</span>
      <span class="pill" :class="report.same_entity_to_confirm ? 'mid' : 'ok'">🙋 같은 대상인지 확인 {{ report.same_entity_to_confirm }}</span>
      <span class="pill" :class="report.value_conflicts ? 'bad' : 'ok'">⚖️ 값 충돌 {{ report.value_conflicts }}</span>
      <span class="pill mid">💡 채울 값 제안 {{ report.suggestions }}</span>
      <span v-if="report.resolved" class="pill ok">✓ 해결됨 {{ report.resolved }}</span>
      <button v-if="report.same_entity_to_confirm || report.suggestions" class="link" @click="$emit('go', 'review')">제안 확인하러 가기 →</button>
    </div>

    <div v-if="!items.length && !loading" class="empty" data-testid="quality-hold-empty">
      <div class="big">🗂️</div><p>보류된 항목이 없어요.</p>
    </div>

    <div v-for="g in groups" :key="g.id" class="group" :data-testid="`quality-hold-group-${g.id}`">
      <div class="g-head">
        <span class="g-icon">{{ g.icon }}</span>
        <div class="g-text"><b>{{ g.title }}</b> <span class="count">{{ g.items.length }}</span>
          <p class="muted">{{ g.hint }}</p></div>
        <button v-if="['retry', 'reextract'].includes(g.fix) && g.items.length > 1" class="btn" :disabled="!!busy"
                @click="retry(g.items)">모두 다시 시도</button>
      </div>
      <ul class="items">
        <li v-for="it in g.items.slice(0, g.limit)" :key="it.id" class="item" :data-testid="`quality-hold-item`">
          <div class="it-main">
            <span class="it-text">{{ holdText(schema, it) }}</span>
            <div class="it-actions">
              <template v-if="g.fix === 'add_relation'">
                <button class="btn primary" data-testid="quality-fix-add-relation" :disabled="!!busy" @click="addRelation(it)">
                  ‘{{ it.payload?.predicate }}’ 관계를 지도에 추가하고 넣기</button>
              </template>
              <template v-else-if="g.fix === 'enter_value'">
                <input v-model="values[it.id]" class="val" :placeholder="`${propLabel(it)} 입력`" data-testid="quality-fix-value" />
                <button class="btn primary" data-testid="quality-fix-save" :disabled="!!busy || !values[it.id]" @click="saveValue(it)">저장</button>
              </template>
              <template v-else-if="g.fix === 'pick_value'">
                <span class="muted">대표로 쓸 값:</span>
                <button v-for="(v, i) in it.payload?.values || []" :key="i" class="btn" data-testid="quality-fix-pick"
                        :disabled="!!busy" @click="pick(it, v)">{{ v.value }} <span class="muted">({{ v.source }})</span></button>
              </template>
              <template v-else-if="g.fix === 'reextract'">
                <button class="btn primary" data-testid="quality-fix-reextract" :disabled="!!busy" @click="retry([it])">
                  {{ busy === it.id ? '원문 다시 읽는 중…' : '원문에서 연결 다시 찾기' }}</button>
              </template>
              <template v-else-if="g.fix === 'force'">
                <button class="btn" :disabled="!!busy" @click="force(it)">그래도 넣기</button>
              </template>
              <template v-else>
                <button class="btn" data-testid="quality-fix-retry" :disabled="!!busy" @click="retry([it])">다시 시도</button>
              </template>
              <button class="btn ghost" :disabled="!!busy" title="이 항목은 넣지 않습니다" @click="discard(it)">버리기</button>
            </div>
          </div>
          <details class="it-detail">
            <summary>자세히</summary>
            <p class="tech">원인 코드 <code>{{ (it.reasons || [it.reason_code]).join(', ') }}</code> · 단계 <code>{{ it.stage }}</code> ·
              시도 {{ it.attempts }}회 · {{ fmtTime(it.first_seen) }}</p>
            <p v-if="it.detail" class="tech">{{ it.detail }}</p>
            <pre class="tech mono">{{ JSON.stringify(it.payload, null, 2) }}</pre>
          </details>
        </li>
      </ul>
      <button v-if="g.items.length > g.limit" class="link" @click="limits[g.id] = (limits[g.id] || 8) + 20">{{ g.items.length - g.limit }}건 더 보기</button>
    </div>
  </section>
</template>

<script setup>
import { computed, onMounted, reactive, ref, onBeforeUnmount } from 'vue'
import { fmtTime, groupOf, HOLD_GROUPS, holdText, propertyLabel } from './friendly'
import { useQualityApi } from './useQualityApi'

const props = defineProps({
  apiBase: { type: String, default: '' },
  schemaId: { type: String, required: true },
  schema: { type: Object, default: null },
})
const rawEmit = defineEmits(['notify', 'changed', 'go'])
// 비동기 호출이 끝나기 전에 사용자가 다른 화면으로 가면 이 화면은 이미 사라졌다 — 그 뒤엔 알리지 않는다.
let alive = true
onBeforeUnmount(() => { alive = false })
const emit = (...args) => { if (alive) rawEmit(...args) }
const { api, post } = useQualityApi(props.apiBase)

const items = ref([])
const loading = ref(false)
const busy = ref('')
const report = ref(null)
const values = reactive({})
const limits = reactive({})

const groups = computed(() => HOLD_GROUPS.map((g) => ({
  ...g, limit: limits[g.id] || 8,
  items: items.value.filter((it) => groupOf(it.reason_code).id === g.id),
})).filter((g) => g.items.length))

function propLabel(it) {
  const sh = it.payload?.shape || {}
  return propertyLabel(props.schema, sh.class, sh.property)
}

async function load() {
  loading.value = true
  try {
    items.value = (await api(`/api/quality/dlq?schema_id=${encodeURIComponent(props.schemaId)}&status=open`)).items
  } catch (err) {
    emit('notify', { text: err.message, error: true })
  } finally {
    loading.value = false
  }
}

async function run(key, fn, ok) {
  busy.value = key
  try {
    const out = await fn()
    const text = typeof ok === 'function' ? ok(out) : ok
    if (text) emit('notify', { text })
    await load()
    emit('changed')
    return out
  } catch (err) {
    emit('notify', { text: err.message, error: true })
    return null
  } finally {
    busy.value = ''
  }
}

const OUTCOME = {
  ingested: '지식 지도에 넣었어요', resolved: '해결됐어요', redriven: '다시 넣었어요',
  reextracted: '원문에서 연결을 찾았어요', queued_for_review: '찾은 연결을 확인하기로 보냈어요',
  queued_for_review_: '', still_failing: '아직 같은 문제가 있어요', skipped: '이미 처리됐어요',
  unsupported_stage: '자동으로 다시 시도할 수 없는 항목이에요',
}

function outcomeText(out) {
  const tally = {}
  for (const r of out.results || []) tally[r.outcome] = (tally[r.outcome] || 0) + 1
  return Object.entries(tally).map(([k, n]) => `${OUTCOME[k] || k}${n > 1 ? ` (${n}건)` : ''}`).join(' · ')
}

function checkup() {
  return run('checkup', async () => {
    report.value = await post('/api/quality/checkup', { schema_id: props.schemaId })
    return report.value
  }, (r) => `점검을 마쳤어요 — 고칠 것 ${r.missing_values + r.wrong_format + r.unlinked + r.link_rules + r.value_conflicts}건, 확인할 제안 ${r.same_entity_to_confirm + r.suggestions}건`)
}

function retry(list) {
  return run(list.length === 1 ? list[0].id : 'bulk',
    () => post('/api/quality/dlq/redrive', { ids: list.map((x) => x.id) }), outcomeText)
}

function addRelation(it) {
  const p = it.payload || {}
  return run(it.id, async () => {
    const res = await fetch(`${props.apiBase}/api/schema/relationships`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: p.predicate, from_class: p.subject?.class, to_class: p.object?.class,
        description: '', schema_name: props.schema?.name }),
    })
    if (!res.ok) throw new Error('관계를 추가하지 못했어요')
    return post('/api/quality/dlq/redrive', { ids: [it.id] })
  }, (out) => `‘${p.predicate}’ 관계를 지도에 추가했어요 — ${outcomeText(out)}`)
}

function saveValue(it) {
  const p = it.payload || {}
  return run(it.id, () => post('/api/quality/manual-value', {
    schema_id: props.schemaId, key: p.node?.key, name: p.node?.name, class_name: p.shape?.class,
    property: p.shape?.property, value: values[it.id],
  }), () => `${p.node?.name}의 ${propLabel(it)} 값을 넣었어요`)
}

function pick(it, v) {
  return run(it.id, () => post(`/api/quality/identity/conflicts/${it.id}/resolve`,
    { value: v.value, source: v.source, reviewer: 'studio-user' }),
  () => `대표 값으로 ${v.value} (${v.source}) 를 골랐어요. 원래 값은 그대로 남아요`)
}

function force(it) {
  return run(it.id, () => post(`/api/quality/candidates/${it.candidate_id}/decide`,
    { decision: 'approve', reviewer: 'studio-user' }), '확인하고 넣었어요')
}

function discard(it) {
  return run(it.id, () => post(`/api/quality/dlq/${it.id}/discard`), '버렸어요. 다시 넣지 않아요')
}

onMounted(load)
</script>

<style scoped>
.hold { padding: 20px 28px; overflow: auto; max-width: 1100px; }
.checkup { display: flex; justify-content: space-between; align-items: center; gap: 16px; border: 1px solid var(--accent); border-radius: 14px; padding: 16px 20px; background: var(--surface); }
.checkup b { font-size: 16px; }
.checkup p { margin: 4px 0 0; }
.report { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin: 12px 0 4px; }
.pill { border: 1px solid var(--border); border-radius: 999px; padding: 4px 12px; font-size: 14px; }
.pill.ok { border-color: var(--green); } .pill.mid { border-color: var(--yellow); } .pill.bad { border-color: var(--purple); }
.group { margin-top: 18px; border: 1px solid var(--border); border-radius: 14px; background: var(--surface); padding: 14px 18px; }
.g-head { display: flex; gap: 12px; align-items: flex-start; }
.g-icon { font-size: 24px; }
.g-text { flex: 1; }
.g-text b { font-size: 16px; }
.g-text p { margin: 3px 0 0; }
.count { display: inline-block; min-width: 22px; text-align: center; padding: 0 7px; border-radius: 10px; background: var(--purple); color: var(--bg); font-size: 12px; font-weight: 700; }
.items { list-style: none; padding: 0; margin: 10px 0 0; }
.item { border-top: 1px solid var(--border); padding: 10px 0; }
.it-main { display: flex; justify-content: space-between; gap: 12px; align-items: center; flex-wrap: wrap; }
.it-text { font-size: 15px; flex: 1; min-width: 280px; }
.it-actions { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.it-detail summary { cursor: pointer; color: var(--text-muted); font-size: 12px; margin-top: 4px; }
.btn { border: 1px solid var(--border); background: var(--surface2); color: var(--text); border-radius: 9px; padding: 7px 14px; cursor: pointer; font: inherit; font-size: 14px; }
.btn.primary { background: var(--accent); border-color: var(--accent); color: var(--bg); font-weight: 600; }
.btn.ghost { background: none; color: var(--text-muted); }
.btn:disabled { opacity: 0.5; cursor: default; }
.val { background: var(--bg); color: var(--text); border: 1px solid var(--border); border-radius: 8px; padding: 7px 10px; font: inherit; width: 140px; }
.link { background: none; border: none; color: var(--accent); cursor: pointer; font: inherit; font-size: 14px; }
.muted { color: var(--text-muted); font-size: 13px; }
.tech { font-size: 12px; color: var(--text-muted); margin: 4px 0; }
.tech code { background: var(--surface2); padding: 0 4px; border-radius: 3px; }
.mono { font-family: 'SF Mono', Menlo, monospace; white-space: pre-wrap; max-height: 200px; overflow: auto; }
.empty { text-align: center; padding: 50px 20px; color: var(--text-muted); }
.empty .big { font-size: 40px; }
</style>
