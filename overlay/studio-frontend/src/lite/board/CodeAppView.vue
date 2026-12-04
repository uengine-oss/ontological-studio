<script setup>
/**
 * 코드 앱 — 에이전트(cliagents: Claude Code · Codex)가 앱 코드를 쓰고, 미리보기로 바로 띄운다.
 * ainaru-portal 퀵 앱의 프로젝트 화면과 같은 구성: 왼쪽 대화(에이전트 작업 로그 + 멘션 입력),
 * 오른쪽 미리보기 · 파일. 고칠 점을 말하면 같은 에이전트 세션이 이어서 고친다.
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import PromptComposer from './PromptComposer.vue'
import { describeResult, describeTool, followEvents, getApp, launchApp, readFile, saveKeys, startTurn, stopTurn } from './codeapps.js'

const props = defineProps({
  appId: { type: String, required: true },
  candidates: { type: Array, default: () => [] },
})
const emit = defineEmits(['back'])

const app = ref(null)
const live = ref([])          // 진행 중(또는 마지막) 턴의 이벤트
const running = ref(false)
const tab = ref('preview')
const rev = ref(Date.now())
const files = ref([])
const openFile = ref('')
const fileText = ref('')
const error = ref('')
const composer = ref(null)
const draft = ref({ text: '', resources: [] })
const threadEl = ref(null)
const startedAt = ref(0)
const now = ref(Date.now())
// 보낸 뒤의 단계 — 'sending'(서버 응답 전) · 'preparing'(접수됨, 에이전트 준비 중) · 'working'(에이전트가 움직임) · 'stopping'(멈추는 중)
const phase = ref('')
const pending = ref('')        // 서버가 받기 전까지 화면에 먼저 보여 주는 요청
const sendError = ref('')
// 앱 키 — 앱이 og-needs.json 에 적은 키마다 입력 칸. 값은 앱 폴더의 og-keys.json 으로 앱과 함께 발행된다
// (Platform 은 따로 설정하지 않는다). 선언하지 않았어도 이미 넣어 둔 값은 칸을 보여 준다(지울 수 있게).
const keysOpen = ref(false)
const keyDraft = ref({})
const keySaving = ref(false)
const keyMsg = ref('')
const keyFields = computed(() => {
  const needs = (app.value && app.value.key_needs) || []
  const saved = (app.value && app.value.app_keys) || {}
  const extra = Object.keys(saved).filter((n) => !needs.some((k) => k.name === n)).map((n) => ({ name: n, label: n, help: '이 앱이 더 이상 선언하지 않는 키입니다.', link: '', optional: true }))
  return [...needs, ...extra]
})
const missingKeys = computed(() => {
  const saved = (app.value && app.value.app_keys) || {}
  return keyFields.value.filter((k) => !k.optional && !saved[k.name])
})
const savedKeyCount = computed(() => Object.keys((app.value && app.value.app_keys) || {}).length)
function openKeys() {
  const saved = (app.value && app.value.app_keys) || {}
  keyDraft.value = Object.fromEntries(keyFields.value.map((k) => [k.name, saved[k.name] || '']))
  keyMsg.value = ''
  keysOpen.value = !keysOpen.value
}
async function saveKeysNow() {
  keySaving.value = true; keyMsg.value = ''
  try {
    const keys = Object.fromEntries(Object.entries(keyDraft.value).map(([k, v]) => [k, String(v || '').trim()]))
    const r = await saveKeys(props.appId, keys)
    if (app.value) app.value = { ...app.value, app_keys: r.app_keys, key_needs: r.key_needs }
    keyMsg.value = '저장했습니다. 미리보기를 새로고침합니다.'
    rev.value = Date.now()
  } catch (e) {
    keyMsg.value = e.message || String(e)
  } finally {
    keySaving.value = false
  }
}
let stop = null
let tick = null
const frame = ref(null)
const appUrl = ref('')         // launchApp — 데스크톱 /apps/<id>/, 서버 모드 /apps/c/<열쇠>/
const theme = ref(document.documentElement.dataset.theme === 'light' ? 'light' : 'dark')
let themeWatch = null
// 주소의 ?theme= 는 iframe 을 새로 만들 때만 바뀐다 — 바뀐 테마는 og/theme 로 알린다(주소가 바뀌면 다시 불러온다)
const srcTheme = ref(theme.value)
watch(rev, () => { srcTheme.value = theme.value })

// ── 미리보기 앱과의 약속 (og.js) ──
// 앱은 샌드박스라 Studio 화면에 손대지 못한다. 액션 승인 창은 여기(Studio 화면)가 그린다: 앱이 og/act.request 로
// 부탁하면 og-approve.js 창을 띄우고, 승인·실행·취소는 Studio 의 출처로 서버에 간다 — 앱 코드는 누를 수 없다.
const toApp = (msg) => { try { frame.value && frame.value.contentWindow.postMessage(msg, '*') } catch { /* 앱이 다시 그려지는 중 */ } }
let approving = false
const APPROVE_JS = '/apps/_runtime/og-approve.js' // 서버가 내보내는 파일 — 빌드에 묶지 않는다(변수라 Vite 가 건드리지 않는다)
async function onAppMessage(e) {
  if (!frame.value || e.source !== frame.value.contentWindow) return
  const d = e.data
  if (!d || typeof d !== 'object') return
  if (d.type === 'og/hello') { toApp({ type: 'og/host', version: 1 }); toApp({ type: 'og/theme', theme: theme.value }); return }
  if (d.type !== 'og/act.request' || !d.id || !d.request || typeof d.request !== 'object') return
  const answer = (result) => toApp({ type: 'og/act.result', id: d.id, result })
  if (approving) return answer({ executed: false, cancelled: false, plan: null, run: null, error: '다른 승인 창이 열려 있습니다.' })
  approving = true
  try {
    const { openApproval } = await import(/* @vite-ignore */ APPROVE_JS)
    answer(await openApproval(d.request, { api: '/codeapps/api', theme: theme.value }))
  } catch (err) {
    answer({ executed: false, cancelled: false, plan: null, run: null, error: String(err && err.message || err) })
  } finally { approving = false }
}

/** 에이전트 말의 **굵게** 와 `코드` 만 살린다. 나머지는 글자 그대로(HTML 은 이스케이프). */
const md = (t) => String(t || '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]))
  .replace(/\*\*([^*\n]+)\*\*/g, '<b>$1</b>').replace(/`([^`\n]+)`/g, '<code>$1</code>')
let bump = null

// 흐르는 이벤트는 진행 중인 턴(아직 저장 전) 또는 마지막 턴의 재생이다 — 겹치지 않게 뺀다
const pastTurns = computed(() => (!app.value ? [] : running.value || phase.value === 'sending' ? app.value.turns : app.value.turns.slice(0, -1)))
const busy = computed(() => running.value || phase.value === 'sending')
const elapsed = computed(() => {
  if (!busy.value || !startedAt.value) return ''
  const s = Math.max(0, Math.round((now.value - startedAt.value) / 1000))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
})
const stateText = computed(() => {
  if (phase.value === 'sending') return '보내는 중…'
  if (phase.value === 'preparing') return `요청 접수됨 · 에이전트 준비 중 · ${elapsed.value}`
  if (phase.value === 'stopping') return '멈추는 중…'
  return `에이전트가 코드를 쓰는 중 · ${elapsed.value}`
})

/** 이벤트 → 화면 줄. 토큰은 이어 붙이고, 도구 결과는 그 도구 줄에 붙인다. */
const steps = computed(() => {
  const out = []
  const byCall = {}
  for (const e of live.value) {
    if (e.kind === 'user') out.push({ type: 'user', text: e.text })
    else if (e.kind === 'token') {
      const last = out[out.length - 1]
      if (last && last.type === 'text') last.text += '\n' + e.text
      else out.push({ type: 'text', text: e.text })
    } else if (e.kind === 'tool_start') {
      const s = { type: 'tool', ...describeTool(e.name, e.args), result: null }
      byCall[e.tool_call_id] = s
      out.push(s)
    } else if (e.kind === 'tool_result') {
      const s = byCall[e.tool_call_id]
      if (s) s.result = describeResult(e.content, e.is_error) || (e.is_error ? { bad: true, text: String(e.content).slice(0, 160) } : null)
    } else if (e.kind === 'error') out.push({ type: 'error', text: e.message })
    else if (e.kind === 'stopped') out.push({ type: 'stopped', text: '멈췄습니다. 그때까지 고친 파일은 그대로 남아 있습니다 — 이어서 고칠 점을 보내면 거기서 계속합니다.' })
    else if (e.kind === 'usage' && e.duration_ms) out.push({ type: 'usage', text: `${Math.round(e.duration_ms / 1000)}초 · ${e.turns || '?'}단계` })
  }
  return out
})

async function load() {
  try {
    app.value = await getApp(props.appId)
    files.value = app.value.files || []
    running.value = !!app.value.running
    if (!running.value && phase.value !== 'sending') phase.value = ''
    error.value = ''
  } catch (e) { error.value = e.message }
}

function follow() {
  if (stop) stop()
  live.value = []
  let finished = false
  stop = followEvents(props.appId, (ev) => {
    if (ev.kind === 'done') {
      finished = true
      running.value = false
      phase.value = ''
      load().then(() => { rev.value = Date.now(); if (openFile.value) show(openFile.value) })
      return
    }
    if (ev.kind === 'status') {
      if (ev.phase === 'stopping' || phase.value === 'stopping') { if (running.value) phase.value = 'stopping'; return }
      if (running.value) phase.value = ev.phase === 'started' || phase.value === 'working' ? 'working' : 'preparing'
      return
    }
    if (ev.kind !== 'user' && running.value && phase.value !== 'stopping') phase.value = 'working'
    live.value.push(ev)
    // 파일이 바뀔 때마다 미리보기를 다시 띄운다 — 만들어지는 과정이 보인다
    if (ev.kind === 'tool_result' && /^(Write|Edit|MultiEdit)$/.test(ev.name || '')) {
      clearTimeout(bump); bump = setTimeout(() => { rev.value = Date.now() }, 600)
    }
  }, 0, () => {
    // 연결이 `done` 없이 끊겼다 — 서버의 상태를 다시 읽고, 아직 일하는 중이면 이어 받는다
    if (finished) return
    setTimeout(async () => { await load(); if (running.value) follow() }, 2000)
  })
}

async function send({ text, resources } = draft.value) {
  const t = (text || '').trim()
  if (!t || busy.value) return
  // 누른 즉시 요청을 대화에 띄운다 — 서버 답을 기다리는 동안에도 보내는 중임이 보이게
  sendError.value = ''
  pending.value = t
  phase.value = 'sending'
  startedAt.value = Date.now()
  if (stop) { stop(); stop = null }
  live.value = []
  try {
    await startTurn(props.appId, t, resources)
  } catch (e) {
    // 답이 없었을 뿐 서버는 받았을 수 있다 — 앱 상태로 확인한다
    if (e.network) {
      await load()
      if (running.value) return accepted()
    }
    phase.value = ''
    pending.value = ''
    sendError.value = `보내지 못했습니다 — ${e.message} 입력한 내용은 그대로 있으니 다시 보내 주세요.`
    await load()
    follow()
    return
  }
  accepted()
}

// 생성 중간에 멈춘다 — 서버가 에이전트(CLI)와 그것이 띄운 것을 끝내고, 턴은 「멈춤」으로 남는다
async function halt() {
  if (!running.value || phase.value === 'stopping') return
  phase.value = 'stopping'
  try { await stopTurn(props.appId) } catch (e) { sendError.value = `멈추지 못했습니다 — ${e.message}`; await load(); if (running.value) phase.value = 'working' }
}

function accepted() {
  composer.value && composer.value.clear()
  running.value = true
  phase.value = 'preparing'
  pending.value = ''
  follow()
  load()
}

async function show(path) {
  openFile.value = path
  try { fileText.value = (await readFile(props.appId, path)).text } catch (e) { fileText.value = e.message }
}

async function openAsTab() {
  const title = (app.value && app.value.name) || '앱'
  if (window.liteShell && window.liteShell.openTab) return window.liteShell.openTab({ kind: 'app', app: props.appId, title, theme: theme.value })
  // 따로 연 탭에는 둘러싼 화면이 없다 — act() 는 승인 팝업(/apps/_approve/)을 연다
  try { window.open(`${await launchApp(props.appId)}?theme=${theme.value}`, '_blank') } catch (e) { error.value = e.message }
}

watch(() => live.value.length, async () => {
  await nextTick()
  if (threadEl.value) threadEl.value.scrollTop = threadEl.value.scrollHeight
})

onMounted(async () => {
  window.addEventListener('message', onAppMessage)
  themeWatch = new MutationObserver(() => {
    theme.value = document.documentElement.dataset.theme === 'light' ? 'light' : 'dark'
    toApp({ type: 'og/theme', theme: theme.value })
  })
  themeWatch.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
  launchApp(props.appId).then((u) => { appUrl.value = u }).catch((e) => { error.value = e.message })
  await load()
  if (running.value) {
    startedAt.value = Date.parse(app.value.running_since) || Date.now()
    phase.value = 'working'
  }
  follow()
  tick = setInterval(() => { now.value = Date.now() }, 1000)
})
onBeforeUnmount(() => {
  if (stop) stop(); clearInterval(tick); clearTimeout(bump)
  window.removeEventListener('message', onAppMessage)
  if (themeWatch) themeWatch.disconnect()
})
watch(() => props.appId, async () => {
  appUrl.value = ''
  launchApp(props.appId).then((u) => { appUrl.value = u }).catch((e) => { error.value = e.message })
  await load(); follow()
})
</script>

<template>
  <div class="ca" data-testid="codeapp-view">
    <header class="ca-bar">
      <button class="ca-btn" data-testid="codeapp-back" @click="emit('back')">‹ 갤러리</button>
      <strong class="ca-name">{{ app ? app.name : '…' }}</strong>
      <span class="ca-kind">코드 앱</span>
      <span v-if="busy" class="ca-state run" data-testid="codeapp-running"><i class="ca-spin"></i>{{ stateText }}</span>
      <span v-else-if="app && app.turns.length" class="ca-state" :class="app.turns[app.turns.length - 1].ok ? 'ok' : app.turns[app.turns.length - 1].stopped ? '' : 'bad'"
            data-testid="codeapp-state">{{ app.turns[app.turns.length - 1].ok ? '완료' : app.turns[app.turns.length - 1].stopped ? '멈춤' : '실패' }} · 수정 {{ app.turns.length }}회</span>
      <span v-if="error" class="ca-err">{{ error }}</span>
      <span class="ca-spacer"></span>
      <button v-if="keyFields.length" class="ca-btn" :class="{ on: keysOpen, warn: missingKeys.length }" data-testid="codeapp-keys" @click="openKeys"
              :title="missingKeys.length ? '입력할 키: ' + missingKeys.map((k) => k.label).join(', ') : ''">
        {{ missingKeys.length ? `키 입력 필요 ${missingKeys.length}` : `키 ${savedKeyCount}` }}</button>
      <button class="ca-btn" @click="rev = Date.now()">미리보기 새로고침</button>
      <button class="ca-btn primary" data-testid="codeapp-open-tab" @click="openAsTab">앱 탭으로 열기 ↗</button>
    </header>

    <div v-if="keysOpen && keyFields.length" class="ca-keys" data-testid="codeapp-keys-panel">
      <div v-for="k in keyFields" :key="k.name" class="ca-key-row">
        <span class="ca-key-name">{{ k.label }}<i v-if="!k.optional" class="ca-key-req">*</i></span>
        <input v-model="keyDraft[k.name]" class="ca-key-input" :data-testid="'codeapp-key-' + k.name" spellcheck="false" autocomplete="off"
               :placeholder="k.optional ? '선택 — 비워 두어도 됩니다' : '값을 입력하세요'" @keydown.enter="saveKeysNow" />
        <span class="ca-key-help">{{ k.help }}<a v-if="k.link" :href="k.link" target="_blank" rel="noopener"> 발급 안내 ↗</a></span>
      </div>
      <div class="ca-key-foot">
        <button class="ca-btn primary" data-testid="codeapp-keys-save" :disabled="keySaving" @click="saveKeysNow">저장</button>
        <span class="ca-key-msg">{{ keyMsg || '이 앱에만 적용되고, 발행하면 앱과 함께 Platform 으로 갑니다. 앱을 여는 브라우저가 읽을 수 있는 값이므로 브라우저용 키(발급 도메인에 묶는 키)만 넣으세요 — 서버 비밀번호·관리자 키는 넣지 마세요.' }}</span>
      </div>
    </div>
    <div class="ca-body">
      <section class="ca-left">
        <div ref="threadEl" class="ca-thread" data-testid="codeapp-thread">
          <div v-for="(t, i) in pastTurns" :key="'p' + i" class="ca-turn past">
            <div class="ca-user">{{ t.text }}</div>
            <div v-if="t.report" class="ca-report" v-html="md(t.report)"></div>
            <div v-if="t.stopped" class="ca-stopped">멈춤</div>
          </div>
          <template v-for="(s, i) in steps" :key="i">
            <div v-if="s.type === 'user'" class="ca-user">{{ s.text }}</div>
            <div v-else-if="s.type === 'text'" class="ca-text" v-html="md(s.text.trim())"></div>
            <div v-else-if="s.type === 'tool'" class="ca-tool" :class="{ q: s.query }">
              <span class="ca-ti">{{ s.icon }}</span><span class="ca-tl">{{ s.label }}</span>
              <span v-if="s.result" class="ca-tr" :class="{ bad: s.result.bad }">{{ s.result.text }}</span>
            </div>
            <div v-else-if="s.type === 'error'" class="ca-error">{{ s.text }}</div>
            <div v-else-if="s.type === 'stopped'" class="ca-stopped" data-testid="codeapp-stopped">{{ s.text }}</div>
            <div v-else-if="s.type === 'usage'" class="ca-usage">{{ s.text }}</div>
          </template>
          <div v-if="pending" class="ca-user sending" data-testid="codeapp-pending">{{ pending }}</div>
          <div v-if="busy" class="ca-busy" data-testid="codeapp-progress"><i class="ca-spin"></i>{{
            phase === 'sending' ? '보내는 중…' : phase === 'preparing' ? '요청을 받았습니다. 에이전트를 준비하고 있습니다…' : phase === 'stopping' ? '멈추는 중입니다…' : '에이전트가 작업하는 중입니다…' }}</div>
        </div>
        <div class="ca-compose">
          <PromptComposer ref="composer" class="ca-box" testid="codeapp-input" compact submit-on-enter
                          :candidates="candidates" :disabled="busy"
                          :placeholder="busy ? '에이전트가 일하는 중입니다…' : '고칠 점을 말하세요 — 예: @Shipment 지연이 3일 넘으면 빨간색으로'"
                          @change="draft = $event" @submit="send" />
          <button v-if="running" class="ca-btn danger" data-testid="codeapp-stop" :disabled="phase === 'stopping'" @click="halt()"
                  title="에이전트를 멈춥니다. 그때까지 고친 파일은 남습니다.">{{ phase === 'stopping' ? '멈추는 중…' : '멈춤' }}</button>
          <button v-else class="ca-btn primary" data-testid="codeapp-send" :disabled="busy || !draft.text.trim()" @click="send()">
            {{ phase === 'sending' ? '보내는 중…' : '보내기' }}</button>
        </div>
        <div v-if="sendError" class="ca-send-err" data-testid="codeapp-send-error">{{ sendError }}</div>
      </section>

      <section class="ca-right">
        <div class="ca-tabs">
          <button :class="{ on: tab === 'preview' }" data-testid="codeapp-tab-preview" @click="tab = 'preview'">미리보기</button>
          <button :class="{ on: tab === 'files' }" data-testid="codeapp-tab-files" @click="tab = 'files'; if (!openFile && files[0]) show(files.find((f) => f.path === 'app.js') ? 'app.js' : files[0].path)">
            파일 {{ files.length }}</button>
          <span class="ca-url">/apps/{{ appId }}/</span>
        </div>
        <!-- :key — 다시 그릴 때 주소를 바꾸지 않고 iframe 을 새로 만든다. 주소를 바꾸면 그 이동이
             페이지의 뒤로가기 기록에 쌓여, 뒤로가기가 미리보기 안에서 소모된다. -->
        <!-- sandbox — 앱은 불투명 origin: Studio 의 화면·쿠키·저장소에 닿지 못한다(서버도 APP_CSP 로 같은 것을 건다) -->
        <iframe v-if="appUrl" v-show="tab === 'preview'" :key="rev" ref="frame" class="ca-frame" data-testid="codeapp-preview"
                sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox allow-modals allow-downloads allow-forms"
                referrerpolicy="no-referrer" :src="`${appUrl}?v=${rev}&theme=${srcTheme}`" title="미리보기"></iframe>
        <div v-show="tab === 'files'" class="ca-files">
          <ul class="ca-flist">
            <li v-for="f in files" :key="f.path" :class="{ on: f.path === openFile }" @click="show(f.path)">
              {{ f.path }} <span>{{ (f.size / 1024).toFixed(1) }} KB</span></li>
          </ul>
          <pre class="ca-code" data-testid="codeapp-code">{{ fileText }}</pre>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.ca { display: flex; flex-direction: column; height: 100%; background: var(--bd-bg); color: var(--bd-fg); }
.ca-bar { display: flex; align-items: center; gap: 10px; padding: 8px 14px; border-bottom: 1px solid var(--bd-line); flex: none; }
.ca-name { font-size: 14px; }
.ca-kind { font-size: 10px; padding: 1px 7px; border-radius: 999px; background: var(--accent-soft); color: var(--og-accent); }
.ca-state { font-size: 11px; color: var(--bd-fg-mute); }
.ca-state.run { color: var(--og-accent); }
.ca-state.ok { color: var(--bd-ok); }
.ca-state.bad, .ca-err { color: var(--bd-danger); font-size: 11px; }
.ca-spacer { flex: 1; }
.ca-btn { font-size: 11.5px; padding: 5px 11px; border-radius: 6px; cursor: pointer; white-space: nowrap;
  border: 1px solid var(--bd-line-2); background: var(--bd-raised); color: var(--bd-fg-2); }
.ca-btn.primary { background: var(--og-accent); border-color: var(--og-accent); color: var(--on-accent); font-weight: 600; }
.ca-btn.danger { border-color: var(--bd-danger); color: var(--bd-danger); font-weight: 600; }
.ca-btn:disabled { opacity: 0.45; cursor: not-allowed; }
.ca-btn.on { border-color: var(--accent-line); color: var(--og-accent); }
.ca-btn.warn { border-color: var(--bd-warn, #d29922); color: var(--bd-warn, #d29922); font-weight: 600; }
.ca-keys { display: flex; flex-direction: column; gap: 6px; padding: 8px 14px; border-bottom: 1px solid var(--bd-line); background: var(--bd-surface); flex: none; }
.ca-key-row { display: grid; grid-template-columns: 160px 320px 1fr; align-items: center; gap: 8px; }
.ca-key-name { font-size: 12px; color: var(--bd-fg-2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ca-key-req { color: var(--bd-danger); font-style: normal; margin-left: 2px; }
.ca-key-input { font: 11.5px var(--mono); padding: 5px 8px; border-radius: 6px; border: 1px solid var(--bd-line-2); background: var(--bd-bg); color: var(--bd-fg); min-width: 0; }
.ca-key-input:focus { outline: none; border-color: var(--accent-line); }
.ca-key-help { font-size: 11px; color: var(--bd-fg-mute); }
.ca-key-help a { color: var(--og-accent); }
.ca-key-foot { display: flex; align-items: center; gap: 10px; }
.ca-key-msg { flex: 1; min-width: 240px; font-size: 11px; color: var(--bd-fg-mute); }
.ca-body { flex: 1; min-height: 0; display: flex; }
.ca-left { width: 400px; min-width: 340px; flex: none; display: flex; flex-direction: column; border-right: 1px solid var(--bd-line); }
.ca-thread { flex: 1; min-height: 0; overflow: auto; padding: 12px 14px; font-size: 12px; line-height: 1.55; }
.ca-turn.past { padding-bottom: 10px; margin-bottom: 10px; border-bottom: 1px dashed var(--bd-line); }
.ca-user { margin: 4px 0 8px; padding: 8px 10px; border-radius: 8px; background: var(--accent-soft);
  border: 1px solid var(--accent-line); white-space: pre-wrap; word-break: break-word; }
.ca-report, .ca-text { margin: 6px 0; color: var(--bd-fg-2); white-space: pre-wrap; word-break: break-word; }
.ca-report :deep(code), .ca-text :deep(code) { font-family: var(--mono); font-size: 10.5px; padding: 0 3px; border-radius: 3px; background: var(--bd-surface-2); }
.ca-report :deep(b), .ca-text :deep(b) { color: var(--bd-fg); }
.ca-tool { display: flex; align-items: baseline; gap: 6px; margin: 2px 0; color: var(--bd-fg-dim); font-size: 11.5px; }
.ca-tool.q .ca-tl { color: var(--og-purple); font-family: var(--mono); font-size: 10.5px; }
.ca-ti { width: 14px; text-align: center; color: var(--og-accent); flex: none; }
.ca-tl { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
.ca-tr { flex: none; font-size: 10.5px; color: var(--bd-ok); }
.ca-tr.bad { color: var(--bd-danger); max-width: 160px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ca-error { margin: 6px 0; color: var(--bd-danger); white-space: pre-wrap; }
.ca-stopped { margin: 6px 0; color: var(--bd-fg-mute); font-size: 12px; }
.ca-usage { margin: 4px 0 2px; font-size: 10.5px; color: var(--bd-fg-mute); }
.ca-busy { display: flex; align-items: center; gap: 7px; margin: 6px 0; color: var(--og-accent); font-size: 11.5px; }
.ca-user.sending { opacity: 0.65; }
.ca-spin { width: 10px; height: 10px; flex: none; display: inline-block; margin-right: 5px; vertical-align: -1px; border-radius: 50%;
  border: 2px solid var(--accent-line); border-top-color: var(--og-accent); animation: ca-rot 0.8s linear infinite; }
.ca-busy .ca-spin { margin-right: 0; }
@keyframes ca-rot { to { transform: rotate(360deg); } }
.ca-send-err { padding: 0 12px 10px; color: var(--bd-danger); font-size: 11.5px; }
.ca-compose { display: flex; gap: 6px; align-items: flex-end; padding: 10px 12px; border-top: 1px solid var(--bd-line); flex: none; }
.ca-box { flex: 1; min-width: 0; background: var(--bd-surface); border: 1px solid var(--bd-line-2); border-radius: 6px; }
.ca-box:focus-within { border-color: var(--accent-line); }
.ca-right { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.ca-tabs { display: flex; align-items: center; gap: 4px; padding: 6px 10px; border-bottom: 1px solid var(--bd-line); flex: none; }
.ca-tabs button { font-size: 12px; padding: 4px 11px; border-radius: 6px; border: 0; cursor: pointer; background: transparent; color: var(--bd-fg-dim); }
.ca-tabs button.on { background: var(--bd-surface-2); color: var(--og-accent); font-weight: 600; }
.ca-url { margin-left: auto; font-size: 10.5px; color: var(--bd-fg-mute); font-family: var(--mono); }
.ca-frame { flex: 1; min-height: 0; width: 100%; border: 0; background: var(--bd-bg); }
.ca-files { flex: 1; min-height: 0; display: flex; }
.ca-flist { width: 200px; flex: none; margin: 0; padding: 8px; list-style: none; border-right: 1px solid var(--bd-line); overflow: auto; }
.ca-flist li { display: flex; justify-content: space-between; gap: 6px; padding: 5px 8px; border-radius: 5px; cursor: pointer; font-size: 12px; font-family: var(--mono); }
.ca-flist li span { color: var(--bd-fg-mute); font-size: 10px; }
.ca-flist li.on { background: var(--accent-soft); color: var(--og-accent); }
.ca-code { flex: 1; min-width: 0; margin: 0; padding: 12px 16px; overflow: auto; font: 11.5px/1.6 var(--mono); color: var(--bd-fg-2); background: var(--bd-surface); white-space: pre; }
</style>
