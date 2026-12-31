<template>
  <header class="fds-head">
    <div class="fds-head-text">
      <div class="fds-kicker">Neo4j load</div>
      <h1>{{ ontology.name }}</h1>
      <div class="fds-sub">클래스 {{ ontology.classes.length }} · 적재됨 {{ loadedCount }}</div>
    </div>
    <div class="fds-head-actions">
      <button class="fds-btn fds-btn-primary" :disabled="!!busy || running || !picked.length || !available" @click="estimate">
        {{ busy === 'estimate' ? '행 수 확인 중…' : '선택한 클래스 적재' }}
      </button>
      <template v-if="dropping">
        <span class="fds-hint">Neo4j의 적재본만 삭제합니다. 원천은 변경되지 않습니다.</span>
        <button class="fds-btn fds-btn-danger" :disabled="!!busy" @click="drop({ classes: pickedLoaded })">삭제 실행</button>
        <button class="fds-btn" @click="dropping = false">취소</button>
      </template>
      <button v-else class="fds-btn fds-btn-ghost-danger" :disabled="!!busy || running || !pickedLoaded.length" @click="dropping = true">적재본 삭제</button>
    </div>
  </header>

  <div v-if="error" class="fds-banner" role="alert">
    <LiteIcon name="alert" class="fds-inline-icon" />
    <div class="fds-banner-body"><b>{{ error }}</b></div>
    <button class="fds-btn fds-btn-sm" @click="error = ''">닫기</button>
  </div>

  <div class="fds-scroll">
    <p class="fdl-intro">
      테이블의 행을 Neo4j에 복사하여 관계와 경로를 Cypher로 조회할 수 있게 합니다. 적재한 뒤 원천에서 변경된 내용은 다시 적재해야 반영됩니다.
      개인정보로 지정된 속성은 적재하지 않으며, 이 데이터베이스의 다른 데이터는 변경하지 않습니다.
    </p>
    <p v-if="!available" class="fds-err">데이터소스 SQL 조회(FABRIC_BRIDGE_SQL)가 중지되어 있어 적재할 수 없습니다.</p>

    <!-- before it starts: how many rows, how long -->
    <section v-if="plan" class="fds-card fds-card-accent">
      <div class="fds-card-head"><span class="fds-card-title">적재 확인</span></div>
      <dl class="fdl-facts">
        <div><dt>클래스</dt><dd>{{ plan.classes.length }}</dd></div>
        <div><dt>관계</dt><dd>{{ plan.relations.length }}</dd></div>
        <div><dt>행</dt><dd>{{ plan.rows === null ? '확인하지 못함' : num(plan.rows) }}</dd></div>
        <div><dt>예상 시간</dt><dd>{{ plan.rows === null ? '확인하지 못함' : duration(plan.seconds) }}</dd></div>
      </dl>
      <label v-if="plan.confirm" class="fdl-accept">
        <input v-model="accepted" type="checkbox">
        <span v-if="plan.rows === null">행 수를 확인하지 못한 테이블이 있습니다. 시간이 오래 걸릴 수 있음을 확인했습니다.</span>
        <span v-else>{{ num(plan.limit) }}행을 넘는 적재입니다. 원천과 Neo4j에 부하가 발생할 수 있음을 확인했습니다.</span>
      </label>
      <div class="fds-form-actions">
        <button class="fds-btn" @click="plan = null">취소</button>
        <button class="fds-btn fds-btn-primary" :disabled="!!busy || (plan.confirm && !accepted)" @click="start">적재 실행</button>
      </div>
    </section>

    <!-- the load under way, or the last one -->
    <section v-if="job" class="fds-card" aria-live="polite">
      <div class="fds-card-head">
        <span class="fds-card-title">{{ JOB[job.state] }}</span>
        <span class="fds-hint">{{ duration(job.seconds) }}</span>
        <span class="fds-grow" />
        <button v-if="running" class="fds-btn fds-btn-sm" :disabled="busy === 'cancel'" @click="cancel">적재 취소</button>
      </div>
      <div v-if="job.error" class="fds-stmt-err">{{ job.error }}</div>
      <table v-if="job.state !== 'done'" class="fds-grid">
        <tbody>
          <tr v-for="s in job.steps" :key="s.kind + s.name + s.from + s.to">
            <td><span :class="s.kind === 'class' ? 'fds-node-chip' : 'fds-rel-chip'">{{ s.name }}</span></td>
            <td class="fdl-bar-cell"><div class="fdl-bar" :class="s.state"><i :style="{ width: share(s) + '%' }" /></div></td>
            <td class="fds-right fds-mono">{{ num(s.state === 'done' ? s.rows : s.done || 0) }}<template v-if="s.expected && s.state !== 'done'"> / {{ num(s.expected) }}</template></td>
            <td class="fds-hint">{{ stepText(s) }}</td>
          </tr>
        </tbody>
      </table>
    </section>

    <section v-if="ontology.classes.length" class="fds-card">
      <div class="fds-card-head">
        <span class="fds-card-title">클래스</span>
        <span class="fds-hint">조회 위치가 원천이면 조회할 때마다 테이블을 읽고, 적재본이면 적재한 시각의 값을 읽습니다.</span>
      </div>
      <table class="fds-grid">
        <thead>
          <tr>
            <th class="fdl-check"><input type="checkbox" :checked="allPicked" :disabled="running" aria-label="전체 선택" @change="pickAll($event.target.checked)"></th>
            <th>클래스</th><th>테이블</th><th class="fds-right">적재된 행</th><th>적재 시각</th><th>조회 위치</th><th>비고</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="c in ontology.classes" :key="c.class">
            <td class="fdl-check"><input v-model="picks[c.class]" type="checkbox" :disabled="!!c.reason && !c.loaded || running" :aria-label="c.class"></td>
            <td><span class="fds-node-chip">{{ c.class }}</span></td>
            <td class="fds-mono fds-dim">{{ c.datasource }}.{{ c.table }}</td>
            <td class="fds-right fds-mono">{{ has(c) ? num(c.loaded.rows) : '–' }}</td>
            <td class="fdl-when">{{ has(c) ? when(c.loaded.at) : '–' }}</td>
            <td>
              <select v-if="has(c)" class="fdl-read" :value="c.read" :disabled="!!busy" :aria-label="`${c.class} 조회 위치`" @change="setRead(c, $event.target.value)">
                <option value="source">원천</option>
                <option value="copy">적재본</option>
              </select>
              <span v-else class="fds-dim">원천</span>
            </td>
            <td class="fdl-notes"><div v-for="n in notes(c)" :key="n.text" :class="{ 'fdl-warn': n.warn }">{{ n.text }}</div></td>
          </tr>
        </tbody>
      </table>
    </section>

    <section v-if="ontology.relations.length" class="fds-card">
      <div class="fds-card-head">
        <span class="fds-card-title">관계</span>
        <span class="fds-hint">양쪽 클래스를 적재하면 함께 적재합니다.</span>
      </div>
      <table class="fds-grid">
        <thead><tr><th>관계</th><th>연결 클래스</th><th class="fds-right">적재된 관계</th><th>적재 시각</th><th>비고</th></tr></thead>
        <tbody>
          <tr v-for="r in ontology.relations" :key="r.relation + r.from + r.to">
            <td><span class="fds-rel-chip">{{ r.relation }}</span></td>
            <td class="fds-mono fds-dim">{{ r.from }} → {{ r.to }}</td>
            <td class="fds-right fds-mono">{{ has(r) ? num(r.loaded.rows) : '–' }}</td>
            <td class="fdl-when">{{ has(r) ? when(r.loaded.at) : '–' }}</td>
            <td class="fdl-notes"><div v-for="n in notes(r)" :key="n.text" :class="{ 'fdl-warn': n.warn }">{{ n.text }}</div></td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- loaded for a class or an ontology that is not published any more -->
    <section v-if="left.length" class="fds-card">
      <div class="fds-card-head">
        <span class="fds-card-title">연결 정보가 없는 적재본</span>
        <span class="fds-hint">발행본에서 삭제되었거나 이름이 변경된 클래스의 적재본입니다.</span>
        <span class="fds-grow" />
        <button class="fds-btn fds-btn-sm fds-btn-ghost-danger" :disabled="!!busy || running" @click="drop({ loads: left.map((l) => l.load) })">모두 삭제</button>
      </div>
      <table class="fds-grid">
        <tbody>
          <tr v-for="l in left" :key="l.load">
            <td><span :class="l.kind === 'class' ? 'fds-node-chip' : 'fds-rel-chip'">{{ l.name }}</span></td>
            <td class="fds-dim">{{ l.ontology }}</td>
            <td class="fds-right fds-mono">{{ num(l.rows) }}</td>
            <td class="fdl-when">{{ l.at ? when(l.at) : '–' }}</td>
          </tr>
        </tbody>
      </table>
    </section>
  </div>
</template>

<script setup>
/**
 * Loading the tables of an ontology's classes into the project's Neo4j (src/main/neo4j-load.js). Shown in the
 * datasource tab of a project whose graph is in a Neo4j. A load runs in the server, not in this page: closing the
 * tab does not stop it, and the page asks how far it is once a second.
 */
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import LiteIcon from './LiteIcon.vue'
import { api } from './fabric-api'

const props = defineProps({ state: { type: Object, required: true }, mapping: { type: String, required: true } })
const emit = defineEmits(['reload'])

const busy = ref(''), error = ref(''), plan = ref(null), accepted = ref(false), dropping = ref(false)
const picks = reactive({}), latest = ref(null)
const ontology = computed(() => props.state.ontologies.find((o) => o.mapping === props.mapping) || { name: '연결 정보가 없는 적재본', classes: [], relations: [] })
const available = computed(() => props.state.available)
const left = computed(() => props.state.left)
const job = computed(() => { const j = latest.value || props.state.job; return j && j.mapping === props.mapping ? j : null })
const running = computed(() => { const j = latest.value || props.state.job; return !!j && ['counting', 'running'].includes(j.state) })

const has = (x) => !!(x.loaded && x.loaded.at)
const loadedCount = computed(() => ontology.value.classes.filter(has).length)
const selectable = computed(() => ontology.value.classes.filter((c) => !c.reason))
const picked = computed(() => selectable.value.filter((c) => picks[c.class]).map((c) => c.class))
// what was left half-way (the server went down in a first load) can be deleted too
const pickedLoaded = computed(() => ontology.value.classes.filter((c) => c.loaded && picks[c.class]).map((c) => c.class))
const allPicked = computed(() => selectable.value.length > 0 && picked.value.length === selectable.value.length)
const pickAll = (on) => { for (const c of selectable.value) picks[c.class] = on }

watch(() => props.mapping, () => {
  for (const k of Object.keys(picks)) delete picks[k]
  pickAll(true)
  plan.value = null; error.value = ''; dropping.value = false
}, { immediate: true })

const num = (n) => Number(n || 0).toLocaleString()
const when = (at) => new Date(at).toLocaleString('sv-SE', { dateStyle: 'short', timeStyle: 'short' }) // 2026-12-31 14:05, in both languages
function duration(s) {
  if (s < 60) return `${Math.max(1, Math.round(s))}초`
  if (s < 3600) return `${Math.round(s / 60)}분`
  return `${Math.floor(s / 3600)}시간 ${Math.round((s % 3600) / 60)}분`
}

const JOB = { counting: '행 수 확인 중', running: '적재 중', done: '적재 완료', cancelled: '적재 취소됨', failed: '적재 중단됨' }
const share = (s) => (s.state === 'done' ? 100 : s.expected && s.done ? Math.min(99, (s.done / s.expected) * 100) : 0)
const LEFT = { previous: '이전 적재본을 유지합니다.', nothing: '저장된 행을 삭제했습니다.', part: '일부 행이 남아 있습니다. 다시 적재하거나 적재본을 삭제하세요.' }
function stepText(s) {
  if (s.state === 'done') return duration(s.seconds)
  if (s.state === 'waiting') return running.value ? '대기' : '실행하지 않음'
  return s.left ? LEFT[s.left] : ''
}

const REASON = {
  name: (d) => `이름에 사용할 수 없는 문자가 있어 제외: ${d}`,
  table_missing: (d) => `데이터소스에 테이블이 없어 제외: ${d}`,
  no_key: () => '키 열이 지정되지 않아 제외',
  key_pii: (d) => `키가 개인정보로 지정되어 제외: ${d}`,
  no_property: () => '적재할 속성이 없어 제외',
  column_missing: (d) => `테이블에 열이 없어 제외: ${d}`,
  condition: (d) => `조건을 SQL로 변환할 수 없어 제외: ${d}`,
  class_not_loadable: (d) => `적재할 수 없는 클래스와 연결되어 제외: ${d}`,
  no_join: () => '연결 열이 지정되지 않아 제외',
  join_unclear: (d) => `연결 방법이 설명으로만 되어 있어 제외: ${d}`,
  join_condition: (d) => `조건을 SQL로 변환할 수 없어 제외: ${d}`,
}
function notes(x) {
  const out = [], l = x.loaded, add = (text, warn = false) => out.push({ text, warn })
  if (x.reason) add(REASON[x.reason](x.detail))
  if (!l) return out
  if (x.changed) add('연결 정보가 변경되었습니다. 다시 적재하세요.', true)
  if (l.state === 'stopped') add(`마지막 적재가 중단되어 이전 적재본을 유지합니다: ${l.problem}`, true)
  if (l.state === 'loading' && !running.value) add('적재가 끝나지 않았습니다. 다시 적재하세요.', true)
  if (l.null_key) add(`키가 비어 있어 제외한 행 ${num(l.null_key)}`)
  if (l.duplicate) add(`키가 중복되어 제외한 행 ${num(l.duplicate)}`, true)
  if (l.conflict) add(`같은 ID의 기존 노드가 있어 제외한 행 ${num(l.conflict)}`, true)
  if (l.bad_date) add(`저장할 수 없는 날짜 ${num(l.bad_date)}`)
  if (l.kept) add(`원천에 없지만 다른 관계가 연결되어 남긴 노드 ${num(l.kept)}`)
  if (l.no_end) add(`연결할 노드가 없는 행 ${num(l.no_end)}`)
  if (l.examples.length) add(`예: ${l.examples.map((e) => e.slice(e.indexOf(':') + 1)).join(', ')}`)
  return out
}

/** One request at a time; its error in the banner. */
async function ask(what, work) {
  busy.value = what; error.value = ''
  try { return await work() } catch (e) { error.value = e.message } finally { busy.value = '' }
}
const estimate = () => ask('estimate', async () => {
  plan.value = null; accepted.value = false; dropping.value = false
  plan.value = await api('POST', '/loads/estimate', { mapping: props.mapping, classes: picked.value })
})
const start = () => ask('start', async () => {
  const p = plan.value
  latest.value = (await api('POST', '/loads', { mapping: p.mapping, classes: p.classes.map((c) => c.class), accept: true, expected: Object.fromEntries(p.classes.map((c) => [c.class, c.rows])) })).job
  plan.value = null
})
const cancel = () => ask('cancel', async () => { latest.value = (await api('POST', '/loads/cancel', {})).job })
const drop = (what) => ask('drop', async () => { await api('DELETE', '/loads', { mapping: props.mapping, ...what }); dropping.value = false; emit('reload') })
const setRead = (c, read) => ask('read', () => api('PUT', '/loads/read', { mapping: props.mapping, class: c.class, read })).then(() => emit('reload'))

let timer = null
watch(running, (on) => {
  clearInterval(timer)
  if (on) timer = setInterval(async () => {
    try { latest.value = (await api('GET', '/loads/job')).job } catch { return /* the server is away: asked again */ }
    if (!running.value) emit('reload')
  }, 1000)
}, { immediate: true })
onBeforeUnmount(() => clearInterval(timer))
</script>

<style>
.fdl-intro { margin: 0; color: var(--text-muted); font-size: 12.5px; line-height: 1.65; max-width: 860px; }
.fdl-facts { display: flex; flex-wrap: wrap; gap: 10px 36px; margin: 0; padding: 14px; }
.fdl-facts dt { font-size: 11.5px; color: var(--text-muted); }
.fdl-facts dd { margin: 3px 0 0; font-size: 16px; font-weight: 600; font-variant-numeric: tabular-nums; }
.fdl-accept { display: flex; align-items: center; gap: 8px; padding: 0 14px 12px; font-size: 12.5px; cursor: pointer; }
.fds-grid th.fds-right { text-align: right; }
.fds-grid .fdl-check { width: 34px; padding-right: 0; }
.fdl-when { white-space: nowrap; font-variant-numeric: tabular-nums; }
.fdl-read { height: 26px; padding: 0 6px; border-radius: 6px; border: 1px solid var(--border); background: var(--bg); color: var(--text); font: inherit; font-size: 12.5px; }
.fdl-notes { font-size: 12px; color: var(--text-muted); line-height: 1.55; overflow-wrap: anywhere; }
.fdl-warn { color: var(--yellow); }
.fdl-bar-cell { width: 34%; }
.fdl-bar { height: 5px; border-radius: 3px; background: var(--surface2); overflow: hidden; }
.fdl-bar i { display: block; height: 100%; background: var(--accent); transition: width .3s; }
.fdl-bar.failed i, .fdl-bar.cancelled i { background: var(--text-muted); }
</style>
