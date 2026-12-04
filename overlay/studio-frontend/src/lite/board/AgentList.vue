<script setup>
/**
 * 프로젝트의 코드 앱 Agent (src/main/codeapp-agents.js) — 만들기·고치기·지우기.
 * 어느 코드 앱에서든 og.agent(id, 입력) 로 부른다. Studio 에서는 이 프로젝트의 에이전트로, Platform 에서는
 * 보는 사람의 이름·권한으로 — 같은 코드(codeapp-agent-run.js)로 돈다. 저장한 Agent 는 여기서 바로 시험한다.
 * 「사용 이력」: 누가 언제 어느 앱에서 어떤 Agent 를 불렀고 무엇을 받았는지 — 내 것, 관리자는 모두.
 */
import { computed, onMounted, ref } from 'vue'
import { agentRuns, deleteAgent, listAgentDefs, runAgent, saveAgent } from './codeapps.js'
// 답은 「질의·액션」 채팅과 같은 모양으로(마크다운 — 표·목록·굵게, 원문 HTML 은 글자로)
import { renderMarkdown } from './markdown.js'

const agents = ref([])
const edit = ref(null) // { isNew, id, name, description, mode, instructions, input_hint }
const pending = ref(null)
const error = ref('')
const busy = ref(false)
const trial = ref({ input: '', running: false, out: null, error: '', live: '', status: '' }) // 시험 실행
const hist = ref({ items: [], total: 0, me: null, all: false, agent: '', open: null, loading: false, error: '' }) // 사용 이력

const MODE = { answer: '질의', act: '액션 계획' }
const LIMIT = { name: 80, description: 500, instructions: 6000, input_hint: 200 }
const idOk = computed(() => /^[a-z0-9][a-z0-9-]{0,62}$/.test(edit.value?.id || ''))
const canSave = computed(() => edit.value && idOk.value && edit.value.name.trim() && edit.value.instructions.trim()
  && (!edit.value.isNew || !agents.value.some((a) => a.id === edit.value.id)))

async function load() {
  try { agents.value = await listAgentDefs() } catch { agents.value = [] }
}
async function loadRuns(more = false) {
  const h = hist.value
  h.loading = true; h.error = ''
  try {
    const r = await agentRuns({ all: h.all, agent: h.agent, offset: more ? h.items.length : 0 })
    h.items = more ? [...h.items, ...r.items] : r.items; h.total = r.total; h.me = r.me
  } catch (e) { h.error = e.message } finally { h.loading = false }
}
const fmtAt = (s) => { const d = new Date(s); return isNaN(d) ? s : d.toLocaleString() }
const fmtMs = (ms) => (ms >= 60000 ? `${Math.floor(ms / 60000)}분 ${Math.round((ms % 60000) / 1000)}초` : `${Math.round(ms / 1000)}초`)
const whoOf = (u) => (u?.sub === 'builder' ? '코드 앱 에이전트' : u?.name || u?.email || (u?.sub === 'local' ? '나' : u?.sub) || '')
function create() {
  error.value = ''
  edit.value = { isNew: true, id: '', name: '', description: '', mode: 'answer', instructions: '', input_hint: '' }
}
function open(a) {
  error.value = ''
  trialRun.stop?.() // 다른 Agent 를 열면 하던 시험은 멈춘다
  trial.value = { input: '', running: false, out: null, error: '', live: '', status: '' }
  edit.value = { isNew: false, id: a.id, name: a.name || '', description: a.description || '', mode: a.mode || 'answer', instructions: a.instructions || '', input_hint: a.input_hint || '' }
}
// 이름에서 id 를 제안한다 (영문만 남김 — 한글 이름이면 직접 적는다)
function suggestId() {
  const e = edit.value
  if (!e.isNew || e.id) return
  e.id = e.name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 63)
}
async function save() {
  busy.value = true; error.value = ''
  try {
    const { isNew, id, ...body } = edit.value
    await saveAgent(id, body)
    edit.value = null
    await load()
  } catch (e) { error.value = e.message } finally { busy.value = false }
}
// 저장된 정의로 한 번 불러 본다 — 앱의 og.agent() 와 같은 길(/codeapps/api/agent). act 모드의 계획은 세우기만 한다.
// 답은 생성되는 대로(마크다운으로), 진행(조회 중·차례 대기)은 한 줄로 — 앱이 onText·onEvent 로 받는 것과 같다.
const trialRun = { stop: null }
async function tryRun() {
  const t = trial.value
  t.running = true; t.out = null; t.error = ''; t.live = ''; t.status = ''
  const ctrl = new AbortController()
  trialRun.stop = () => ctrl.abort()
  try {
    t.out = await runAgent(edit.value.id, t.input, { signal: ctrl.signal, onEvent: (e) => {
      if (e.type === 'TEXT_MESSAGE_START') t.live = '' // 도구 앞의 말은 다음 메시지로 바뀐다 — 답은 마지막 메시지
      else if (e.type === 'TEXT_MESSAGE_CONTENT') { t.live += e.delta; t.status = '' }
      else if (e.type === 'TOOL_CALL_START') t.status = e.description || `${e.toolCallName} 실행 중…`
      else if (e.type === 'CUSTOM' && e.name === 'queued') t.status = `다른 Agent 가 끝나길 기다리는 중 (${e.value.position}번째)`
      else if (e.type === 'RUN_STARTED') t.status = '시작했습니다…'
    } })
  } catch (e) { t.error = e.message } finally { t.running = false; t.status = ''; trialRun.stop = null; loadRuns() }
}
async function remove() {
  const id = pending.value.id
  pending.value = null
  await deleteAgent(id).catch(() => {})
  await load()
}

onMounted(() => { load(); loadRuns() })
</script>

<template>
  <section class="ag" data-testid="agent-list">
    <h4 class="ag-head">Agent <span>{{ agents.length }}</span>
      <button class="ag-new" data-testid="agent-new" @click="create">＋ 새 Agent</button></h4>
    <p class="ag-note">코드 앱이 <code>og.agent(id, 입력)</code> 으로 부르는 Agent 입니다. 프로젝트의 모든 코드 앱이 함께 씁니다.
      Studio 에서는 이 프로젝트의 에이전트로 돌고, Platform 에 발행하면 보는 사람의 이름·권한으로 같은 정의가 돕니다.</p>
    <ul v-if="agents.length" class="ag-list">
      <li v-for="a in agents" :key="a.id" class="ag-card" :data-testid="'agent-' + a.id" @click="open(a)">
        <div class="ag-main">
          <span class="ag-name">{{ a.name }}</span>
          <span class="ag-meta"><b class="ag-badge" :class="a.mode">{{ MODE[a.mode] || a.mode }}</b><code>{{ a.id }}</code> {{ a.description }}</span>
        </div>
        <button class="ag-del" title="삭제" @click.stop="pending = a">×</button>
      </li>
    </ul>

    <div class="ag-hist" data-testid="agent-runs">
      <h4 class="ag-head">사용 이력 <span>{{ hist.total }}</span>
        <select v-model="hist.agent" class="ag-sel" @change="loadRuns()">
          <option value="">모든 Agent</option>
          <option v-for="a in agents" :key="a.id" :value="a.id">{{ a.name }}</option>
        </select>
        <label v-if="hist.me?.admin" class="ag-all"><input type="checkbox" v-model="hist.all" @change="loadRuns()">모든 사람</label>
        <button class="ag-new" :disabled="hist.loading" @click="loadRuns()">새로고침</button></h4>
      <p v-if="hist.error" class="ag-err">{{ hist.error }}</p>
      <p v-else-if="!hist.items.length" class="ag-note">{{ hist.all ? '아직 부른 기록이 없습니다.' : '내가 부른 기록이 없습니다. 코드 앱에서 og.agent 를 부르거나 Agent 를 열어 시험하면 남습니다.' }}</p>
      <table v-else class="ag-runs">
        <thead><tr><th>시각</th><th v-if="hist.all">사람</th><th>Agent</th><th>앱</th><th>결과</th><th>걸린 시간</th><th>요청</th></tr></thead>
        <tbody>
          <template v-for="(r, i) in hist.items" :key="i">
            <tr @click="hist.open = hist.open === i ? null : i">
              <td>{{ fmtAt(r.at) }}</td>
              <td v-if="hist.all">{{ whoOf(r.user) }}</td>
              <td>{{ agents.find((a) => a.id === r.agent)?.name || r.agent }}</td>
              <td><code>{{ r.app || '—' }}</code></td>
              <td><b class="ag-badge" :class="r.ok ? '' : 'fail'">{{ r.ok ? '답함' : '실패' }}</b><span v-if="r.plans?.length" class="ag-dim"> 계획 {{ r.plans.length }}</span></td>
              <td>{{ fmtMs(r.ms || 0) }}</td>
              <td class="ag-cut">{{ r.input }}</td>
            </tr>
            <tr v-if="hist.open === i" class="ag-run-detail">
              <td :colspan="hist.all ? 7 : 6">
                <div><span class="ag-dim">요청</span><div class="markdown-body ag-md" v-html="renderMarkdown(r.input)"></div></div>
                <div v-if="r.ok"><span class="ag-dim">답 (앞부분)</span>
                  <div v-if="r.answer" class="markdown-body ag-md" v-html="renderMarkdown(r.answer)"></div><pre v-else>(답 없음)</pre></div>
                <div v-else><span class="ag-dim">오류</span><pre>{{ r.error || r.code }}</pre></div>
                <span class="ag-dim">도구 {{ r.tools || 0 }}회<template v-if="r.plans?.length"> · 계획 {{ r.plans.join(', ') }}</template><template v-if="r.session"> · 대화 {{ r.session }}</template></span>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
      <button v-if="hist.total > hist.items.length" class="ag-new ag-more" :disabled="hist.loading" @click="loadRuns(true)">더 보기 ({{ hist.items.length }} / {{ hist.total }})</button>
    </div>

    <div v-if="edit" class="ag-modal" @click.self="edit = null">
      <form class="ag-form" data-testid="agent-form" @submit.prevent="save">
        <h3>{{ edit.isNew ? '새 Agent' : edit.name }}</h3>
        <label>이름 <input v-model="edit.name" :maxlength="LIMIT.name" placeholder="예: 공급 위험 분석가" @blur="suggestId" data-testid="agent-name"></label>
        <label>id <span class="ag-dim">코드 앱이 부르는 이름 — 영문 소문자·숫자·-</span>
          <input v-model="edit.id" :disabled="!edit.isNew" maxlength="63" placeholder="supply-risk" data-testid="agent-id">
          <span v-if="edit.id && !idOk" class="ag-err">영문 소문자·숫자·- 로 적어 주세요</span>
          <span v-else-if="edit.isNew && agents.some((a) => a.id === edit.id)" class="ag-err">이미 있는 id 입니다</span></label>
        <label>설명 <input v-model="edit.description" :maxlength="LIMIT.description" placeholder="무엇을 하는 Agent 인지 한 줄로"></label>
        <div class="ag-modes">
          <label v-for="(label, m) in MODE" :key="m" class="ag-mode"><input type="radio" v-model="edit.mode" :value="m">{{ label }}
            <span class="ag-dim">{{ m === 'answer' ? '— 온톨로지를 조회해 답합니다' : '— 액션 계획까지 세웁니다. 승인·실행은 사람이' }}</span></label>
        </div>
        <label>지시문 <span class="ag-dim">{{ edit.instructions.length }} / {{ LIMIT.instructions }}</span>
          <textarea v-model="edit.instructions" rows="9" :maxlength="LIMIT.instructions" data-testid="agent-instructions"
            placeholder="이 Agent 가 무엇을, 어떤 순서·형식으로 답할지 적습니다. 예: 앱이 넘긴 고객의 열린 티켓 중 위험한 것 3개를 근거와 함께 표로 답한다."></textarea></label>
        <label>입력 안내 <input v-model="edit.input_hint" :maxlength="LIMIT.input_hint" placeholder="예: 고객 이름"></label>
        <div v-if="!edit.isNew" class="ag-trial" data-testid="agent-trial">
          <span class="ag-dim">시험 실행 — 저장된 정의로 부릅니다 (수십 초 걸릴 수 있습니다{{ edit.mode === 'act' ? ' · 계획은 세우기만 하고 실행하지 않습니다' : '' }})</span>
          <div class="ag-trial-row">
            <input v-model="trial.input" :placeholder="edit.input_hint || '입력'" data-testid="agent-trial-input">
            <button v-if="trial.running" type="button" data-testid="agent-trial-stop" @click="trialRun.stop?.()">멈춤</button>
            <button v-else type="button" :disabled="!trial.input.trim()" data-testid="agent-trial-run" @click="tryRun">시험</button>
          </div>
          <p v-if="trial.error" class="ag-err">{{ trial.error }}</p>
          <div v-if="trial.running" class="ag-trial-out" data-testid="agent-trial-live">
            <span v-if="trial.status" class="ag-dim">{{ trial.status }}</span>
            <div v-if="trial.live" class="markdown-body ag-md" v-html="renderMarkdown(trial.live)"></div>
          </div>
          <div v-if="trial.out" class="ag-trial-out" data-testid="agent-trial-out">
            <div v-if="trial.out.text" class="markdown-body ag-md" v-html="renderMarkdown(trial.out.text)"></div><pre v-else>(답 없음)</pre>
            <span class="ag-dim">도구 {{ trial.out.tools }}회{{ trial.out.plans.length ? ` · 계획 ${trial.out.plans.length}건 (${trial.out.plans.map((p) => p.plan_id).join(', ')})` : '' }}</span>
          </div>
        </div>
        <p v-if="error" class="ag-err">{{ error }}</p>
        <div class="ag-actions">
          <button type="button" @click="edit = null">취소</button>
          <button type="submit" class="primary" :disabled="!canSave || busy" data-testid="agent-save">저장</button>
        </div>
      </form>
    </div>

    <div v-if="pending" class="ag-modal" @click.self="pending = null">
      <div class="ag-form">
        <p>«{{ pending.name }}» Agent 를 지웁니다. 이 Agent 를 부르는 코드 앱은 다음 발행부터 «없는 Agent» 오류를 받습니다.</p>
        <div class="ag-actions">
          <button @click="pending = null">취소</button>
          <button class="danger" @click="remove">삭제</button>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.ag { margin-top: 22px; }
.ag-head { display: flex; align-items: center; gap: 4px; margin: 0 0 6px; font-size: 11px; font-weight: 600; letter-spacing: 0.08em; color: var(--bd-fg-mute); }
.ag-head span { font-weight: 400; }
.ag-new { margin-left: auto; font-size: 11px; padding: 3px 10px; border-radius: 5px; cursor: pointer; border: 1px solid var(--accent-line); background: transparent; color: var(--og-accent); }
.ag-note { margin: 0 0 10px; font-size: 11px; color: var(--bd-fg-mute); }
.ag-note code, .ag-meta code { font-family: var(--font-mono, monospace); font-size: 10px; }
.ag-list { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 12px; }
.ag-card { display: flex; align-items: center; gap: 8px; padding: 14px 16px; border-radius: 8px; cursor: pointer; background: var(--bd-panel); border: 1px solid var(--bd-line); }
.ag-card:hover { border-color: var(--accent-line); background: var(--bd-surface); }
.ag-main { display: flex; flex-direction: column; gap: 4px; flex: 1; min-width: 0; }
.ag-name { font-size: 13px; color: var(--bd-fg); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ag-meta { font-size: 10px; color: var(--bd-fg-mute); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ag-badge { font-weight: 600; font-size: 9px; padding: 0 5px; margin-right: 4px; border-radius: 4px; background: var(--accent-soft); color: var(--og-accent); }
.ag-badge.act { background: color-mix(in srgb, var(--bd-warn, #d9a441) 18%, transparent); color: var(--bd-warn, #d9a441); }
.ag-del { width: 22px; height: 22px; background: transparent; border: 0; color: var(--bd-fg-faint); cursor: pointer; font-size: 16px; }
.ag-del:hover { color: var(--bd-danger); }
.ag-modal { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.5); display: flex; align-items: center; justify-content: center; z-index: 60; }
.ag-form { width: min(640px, 92vw); max-height: 88vh; overflow: auto; padding: 20px; border-radius: 8px; background: var(--bd-panel); border: 1px solid var(--bd-line-2);
  display: flex; flex-direction: column; gap: 10px; font-size: 12px; color: var(--bd-fg-2); }
.ag-form h3 { margin: 0 0 4px; font-size: 14px; color: var(--bd-fg); }
.ag-form label { display: flex; flex-direction: column; gap: 4px; }
.ag-form input:not([type=radio]), .ag-form textarea { font: inherit; padding: 7px 9px; border-radius: 5px; border: 1px solid var(--bd-line-2); background: var(--bd-raised); color: var(--bd-fg); }
.ag-form textarea { resize: vertical; line-height: 1.5; }
.ag-modes { display: flex; flex-direction: column; gap: 4px; }
.ag-mode { flex-direction: row !important; align-items: center; gap: 6px !important; }
.ag-dim { color: var(--bd-fg-faint); font-size: 11px; }
.ag-err { color: var(--bd-danger); font-size: 11px; margin: 0; }
.ag-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 4px; }
.ag-actions button { font-size: 12px; padding: 6px 12px; border-radius: 5px; cursor: pointer; border: 1px solid var(--bd-line-2); background: var(--bd-raised); color: var(--bd-fg-2); }
.ag-actions button.primary { border-color: var(--accent-line); color: var(--og-accent); }
.ag-actions button:disabled { opacity: 0.5; cursor: default; }
.ag-actions button.danger { color: var(--bd-danger); }
.ag-trial { display: flex; flex-direction: column; gap: 6px; padding: 10px; border-radius: 6px; border: 1px dashed var(--bd-line-2); }
.ag-trial-row { display: flex; gap: 6px; }
.ag-trial-row input { flex: 1; }
.ag-trial-row button { font-size: 12px; padding: 6px 12px; border-radius: 5px; cursor: pointer; border: 1px solid var(--accent-line); background: var(--bd-raised); color: var(--og-accent); }
.ag-trial-row button:disabled { opacity: 0.5; cursor: default; }
.ag-hist { margin-top: 18px; }
.ag-sel { margin-left: 8px; font-size: 11px; padding: 2px 4px; border-radius: 4px; border: 1px solid var(--bd-line-2); background: var(--bd-raised); color: var(--bd-fg-2); }
.ag-all { display: inline-flex; align-items: center; gap: 4px; margin-left: 8px; font-size: 11px; font-weight: 400; letter-spacing: 0; }
.ag-runs { width: 100%; border-collapse: collapse; font-size: 11px; color: var(--bd-fg-2); }
.ag-runs th { text-align: left; font-weight: 500; color: var(--bd-fg-mute); padding: 4px 8px; border-bottom: 1px solid var(--bd-line); }
.ag-runs td { padding: 5px 8px; border-bottom: 1px solid var(--bd-line); white-space: nowrap; }
.ag-runs tbody tr:not(.ag-run-detail) { cursor: pointer; }
.ag-runs tbody tr:not(.ag-run-detail):hover { background: var(--bd-surface); }
.ag-runs .ag-cut { max-width: 320px; overflow: hidden; text-overflow: ellipsis; }
.ag-run-detail td { white-space: normal; background: var(--bd-panel); }
.ag-run-detail pre { margin: 2px 0 8px; white-space: pre-wrap; font: inherit; color: var(--bd-fg); max-height: 200px; overflow: auto; }
.ag-badge.fail { background: color-mix(in srgb, var(--bd-danger) 18%, transparent); color: var(--bd-danger); }
.ag-more { margin: 8px 0 0 auto; display: block; }
.ag-trial-out pre { margin: 0 0 4px; max-height: 220px; overflow: auto; white-space: pre-wrap; font: inherit; color: var(--bd-fg); }
.ag-md { margin: 2px 0 6px; max-height: 320px; overflow: auto; color: var(--bd-fg); font-size: 12.5px; }
.ag-md :deep(table) { font-size: 12px; }
.ag-md :deep(th), .ag-md :deep(td) { word-break: keep-all; overflow-wrap: normal; } /* OPEN 이 OPE·N 으로 끊기지 않게 — 넘치면 옆으로 스크롤 */
</style>
