<template>
  <!-- This project → Ontologic Platform: where it goes (a Supabase address and a key for it — no sign-in),
       what goes, what went last, publish. The work is done by the app's main process (src/main/platform-publish.js). -->
  <Teleport to="body">
    <div class="pp-back" data-testid="platform-publish" @mousedown.self="close">
      <div class="pp" role="dialog" aria-label="Platform 으로 발행">
        <header>
          <div>
            <div v-if="st" class="pp-eyebrow"><LiteIcon name="project" /><span>{{ st.project.name }}</span></div>
            <h2>Platform 으로 발행</h2>
          </div>
          <button class="pp-btn pp-btn-icon" title="닫기" :disabled="busy" @click="close"><LiteIcon name="close" /></button>
        </header>
        <p class="pp-desc">이 프로젝트를 Ontologic Platform 이 불러올 수 있게 올립니다. 올린 뒤에는 Platform 관리자가 목록에서 골라 불러옵니다.</p>

        <div v-if="loading" class="pp-note pp-pad">불러오는 중…</div>
        <div v-else-if="!st" class="pp-pad">
          <div class="pp-err">{{ loadError }}</div>
          <button class="pp-btn" @click="load()">다시 시도</button>
        </div>
        <div v-else class="pp-body">
          <section>
            <h3>
              <span>올리는 곳</span>
              <button v-if="!editing" class="pp-btn pp-btn-sm" :disabled="busy" data-testid="pp-edit" @click="editing = true">바꾸기</button>
            </h3>
            <div v-if="!editing" class="pp-dest">
              <div class="pp-kv"><span>Supabase</span><code>{{ st.supabase_url }}</code></div>
              <div class="pp-kv"><span>보관함</span><span class="pp-path">{{ st.bucket }} / {{ st.key }}</span></div>
              <div class="pp-kv"><span>토큰</span><span v-if="st.token_set" class="pp-tag" data-testid="pp-token-state">저장됨</span><span v-else class="pp-dim" data-testid="pp-token-state">없음</span></div>
              <div class="pp-kv"><span>발행자</span><span>{{ st.published_by }}</span></div>
            </div>
            <div v-else class="pp-grid">
              <label class="span2"><span>Supabase 주소</span>
                <input v-model.trim="form.supabase_url" :disabled="busy" placeholder="https://…" spellcheck="false" data-testid="pp-url" /></label>
              <div class="pp-field span2">
                <span>토큰</span>
                <div v-if="tokenKept" class="pp-token" data-testid="pp-token-saved">
                  <span class="pp-tag">저장됨</span>
                  <button class="pp-btn pp-btn-sm" :disabled="busy || saving" data-testid="pp-token-replace" @click="replacing = true">바꾸기</button>
                  <button class="pp-btn pp-btn-sm" :disabled="busy || saving" data-testid="pp-token-clear" @click="clearToken">지우기</button>
                </div>
                <input v-else v-model.trim="form.token" type="password" autocomplete="off" :disabled="busy" placeholder="Supabase 키 (service_role · secret)" spellcheck="false" data-testid="pp-token" />
                <p class="pp-hint">이 키는 그 Supabase 전체에 넓은 권한을 가집니다. 이 PC 에만 저장하고, 화면에 다시 보여 주지 않습니다.</p>
                <p v-if="st.token_set && urlChanged" class="pp-hint">저장된 토큰은 전의 주소에 넣은 것입니다 — 주소를 바꾸면 토큰을 다시 넣어야 합니다.</p>
              </div>
              <label><span>프로젝트 키</span>
                <input v-model.trim="form.key" :disabled="busy" spellcheck="false" data-testid="pp-key" /></label>
              <label><span>발행자</span>
                <input v-model.trim="form.published_by" :disabled="busy" maxlength="100" data-testid="pp-by" /></label>
              <p class="pp-hint span2">프로젝트 키는 보관함에서 이 프로젝트의 폴더 이름이고, Platform 이 이 프로젝트를 알아보는 이름입니다(영문·숫자·_-). 이 Supabase 에 올리는 모든 프로젝트 가운데 하나뿐이어야 합니다 — 다른 사람의 프로젝트와 같으면 한 프로젝트로 섞입니다. 한번 발행한 뒤에는 바꾸지 마세요. 발행자는 Platform 에 보이는 이름입니다.</p>
              <div class="pp-actions span2">
                <button class="pp-btn" :disabled="busy || saving || !!destMissing" data-testid="pp-save" @click="saveDest">저장</button>
                <button v-if="configured" class="pp-btn" :disabled="busy || saving" @click="cancelEdit">취소</button>
              </div>
            </div>
            <p v-if="plainHttp" class="pp-warn"><LiteIcon name="alert" /><span>암호화되지 않은 주소(http)입니다 — 토큰이 그대로 전송됩니다. 믿을 수 있는 내부망에서만 쓰세요.</span></p>
          </section>

          <section v-if="remote && remote.behind" data-testid="pp-remote">
            <h3><span>Platform 에서 바뀐 것</span></h3>
            <p v-if="remote.pull" class="pp-note">Platform 이 이 프로젝트의 데이터를 갱신해 발행했습니다. 이 프로젝트에 받아온 뒤에 이어서 작업하고 발행하세요 — 받지 않고 발행하면 이 PC 의 예전 값이 Platform 의 새 값을 덮기 때문에 발행이 막힙니다.</p>
            <p v-else class="pp-note">다른 곳에서 올린 발행이 있습니다. 받아오면 그 데이터가 이 프로젝트의 그래프에 합쳐집니다.</p>
            <ul class="pp-list pp-steps">
              <li v-for="s in remote.steps" :key="s.sequence">
                <span class="pp-step"><b>s{{ s.sequence }}</b><span class="pp-tag">{{ s.origin === 'platform' ? 'Platform' : 'Studio' }}</span><span class="pp-name">{{ s.job || s.by }}</span></span>
                <small>{{ s.classes.join(', ') }} · {{ when(s.at) }}</small>
              </li>
            </ul>
            <div v-if="conflict" class="pp-box pp-conflict" data-testid="pp-conflict">
              <b>Platform 과 이 PC 가 같은 것을 다르게 고쳤습니다 — {{ conflict.count }}건</b>
              <p v-if="conflict.no_base" class="pp-hint">이 PC 에는 지난 발행 기록이 없어, 양쪽에 다 있으면서 값이 다른 것은 모두 여기에 나옵니다.</p>
              <ul class="pp-conf">
                <li v-for="(c, i) in conflict.conflicts.slice(0, 8)" :key="i">
                  <code v-if="c.kind === 'node'">{{ c.class }} · {{ c.name || c.id }}</code>
                  <code v-else>{{ c.from.id }} -{{ c.type }}→ {{ c.to.id }}</code>
                  <small>Platform: {{ sideText(c.remote) }} · 이 PC: {{ sideText(c.local) }}</small>
                </li>
                <li v-if="conflict.count > 8" class="pp-dim">… 그 밖에 {{ conflict.count - 8 }}건</li>
              </ul>
              <div class="pp-actions">
                <button class="pp-btn" :disabled="busy" data-testid="pp-pull-remote" @click="runPull('remote')">Platform 것으로 받기</button>
                <button class="pp-btn" :disabled="busy" data-testid="pp-pull-local" @click="runPull('local')">내 것을 두고 받기</button>
              </div>
              <p class="pp-hint">「내 것을 두고 받기」는 충돌한 것만 이 PC 의 값을 두고 나머지는 받습니다 — 둔 값은 다음 발행 때 Platform 으로 올라갑니다.</p>
            </div>
            <div v-else class="pp-actions">
              <button class="pp-btn pp-btn-primary" :disabled="busy" data-testid="pp-pull" @click="runPull()"><LiteIcon name="download" /><span>받아오기</span></button>
            </div>
          </section>
          <div v-if="pulled" class="pp-result pp-box" data-testid="pp-pulled">
            <b v-if="pulled.unchanged">이미 최신입니다 — 받아올 것이 없습니다.</b>
            <template v-else>
              <b>Platform 의 s{{ pulled.head.sequence }} 까지 받아왔습니다.</b>
              <div class="pp-counts"><span v-for="c in pulledCounts" :key="c.label">{{ c.label }} <b>{{ c.n }}</b></span><span v-if="!pulledCounts.length">이 프로젝트의 그래프는 이미 같았습니다</span></div>
              <p v-if="pulled.conflicts" class="pp-hint">충돌 {{ pulled.conflicts }}건은 {{ pulled.prefer === 'remote' ? 'Platform 의 값으로 바꿨습니다' : '이 PC 의 값을 두었습니다 — 다음 발행 때 올라갑니다' }}.</p>
              <p v-if="pulled.skipped && pulled.skipped.length" class="pp-hint">이 프로젝트가 발행하지 않는 것은 받지 않았습니다: {{ pulled.skipped.join(', ') }}</p>
              <p class="pp-hint">새로 받은 노드는 의미 검색(임베딩)에는 다음 적재 때 들어갑니다.</p>
            </template>
          </div>
          <div v-if="pullFailed" class="pp-err pp-box" data-testid="pp-pull-failed">
            <b>{{ pullFailed.message }}</b>
            <ul class="pp-conf"><li v-for="(f, i) in pullFailed.failed.slice(0, 8)" :key="i"><code>{{ f.class || f.type }} · {{ f.id }}</code><small>{{ f.error }}</small></li></ul>
          </div>

          <section>
            <h3><span>올라가는 것</span></h3>
            <div v-if="st.error" class="pp-err">{{ st.error }}</div>
            <ul v-else-if="st.ontologies && (st.ontologies.length || st.unpublished.length)" class="pp-list">
              <li v-for="o in st.ontologies" :key="o.schema_id">
                <label><input v-model="include[o.schema_id]" type="checkbox" :disabled="busy" /><span class="pp-name">{{ o.name }}</span></label>
                <small>클래스 <b>{{ o.classes }}</b></small>
              </li>
              <li v-for="o in st.unpublished" :key="o.schema_id" class="off">
                <label><input type="checkbox" disabled /><span class="pp-name">{{ o.name }}</span></label>
                <small>Studio 에서 아직 발행하지 않음</small>
              </li>
            </ul>
            <div v-else class="pp-note">발행된 온톨로지가 없습니다 — 구축 화면에서 먼저 온톨로지를 발행하세요.</div>
            <p class="pp-hint">체크한 온톨로지와 거기에 딸린 대시보드 · 코드 앱 · 그래프 노드가 올라갑니다. 원천 데이터와 접속 비밀번호는 올라가지 않습니다.</p>
          </section>

          <section>
            <h3><span>지난 발행</span></h3>
            <div v-if="st.last" class="pp-last" data-testid="pp-last">
              <b>s{{ st.last.sequence }}</b>
              <span v-if="st.last.origin === 'platform'" class="pp-tag">Platform 에서 받아옴</span>
              <span v-else class="pp-tag">{{ kindText(st.last.kind) }}</span>
              <span>{{ when(st.last.at) }}</span>
              <span v-if="st.last.by" class="pp-dim">{{ st.last.by }}</span>
            </div>
            <div v-else class="pp-note">아직 발행한 적이 없습니다. 처음에는 전체를 올리고, 다음부터는 바뀐 것만 올립니다.</div>
            <p v-if="st.last && st.last.origin === 'platform'" class="pp-hint">이 프로젝트는 Platform 이 낸 s{{ st.last.sequence }} 까지 받아 온 상태입니다. 다음 발행은 그 뒤에 이 PC 에서 바꾼 것만 올립니다.</p>
            <label class="pp-check">
              <input v-model="form.full" type="checkbox" :disabled="busy" data-testid="pp-full" />
              <span>전체 다시 올리기</span>
              <small>바뀐 것만이 아니라 프로젝트 전체를 올립니다. 발행 순번은 이어집니다.</small>
            </label>
          </section>

          <div v-if="busy" class="pp-progress" data-testid="pp-progress"><span class="pp-spin"></span><span>{{ stageText }}</span></div>
          <div v-if="error" class="pp-err pp-box" data-testid="pp-error">{{ error }}</div>
          <div v-if="result" class="pp-result pp-box" data-testid="pp-result">
            <b v-if="result.unchanged">바뀐 것이 없어 올리지 않았습니다.</b>
            <template v-else>
              <b>Platform 으로 올렸습니다.</b>
              <div class="pp-kv"><span>발행 순번</span><b>s{{ result.sequence }}</b><span class="pp-tag">{{ kindText(result.kind) }}</span><span>{{ bytes(result.size) }}</span></div>
              <div class="pp-kv"><span>위치</span><code>{{ result.bucket }}/{{ result.object }}</code></div>
              <div class="pp-counts"><span v-for="c in counts" :key="c.label">{{ c.label }} <b>{{ c.n }}</b></span></div>
              <p v-for="(n, i) in result.notes || []" :key="i" class="pp-hint">{{ n }}</p>
              <p class="pp-hint">Platform 관리자 화면의 올라온 프로젝트 목록에 나타납니다.</p>
            </template>
          </div>
        </div>

        <footer v-if="st">
          <button class="pp-btn pp-btn-primary" :disabled="busy || !canPublish" data-testid="pp-publish" @click="run"><LiteIcon name="upload" /><span>발행</span></button>
          <button class="pp-btn" :disabled="busy" @click="close">닫기</button>
          <span v-if="!busy && !result && (missing || mustPull)" class="pp-dim">{{ missing || '먼저 Platform 에서 바뀐 것을 받아오세요.' }}</span>
        </footer>
      </div>
    </div>
  </Teleport>
</template>

<script setup>
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import LiteIcon from './LiteIcon.vue'
import { publish, publishJob, publishStatus, pullRemote, remoteStatus, saveSettings } from './platform-publish.js'

const emit = defineEmits(['close'])

const st = ref(null) // /status: settings + ontologies + last publish
const loading = ref(true)
const loadError = ref('')
const form = reactive({ supabase_url: '', token: '', key: '', published_by: '', full: false })
const include = reactive({}) // schema id → goes up
const editing = ref(false)
const replacing = ref(false) // typing a new token over the saved one
const saving = ref(false)
const busy = ref(false)
const stage = ref('')
const error = ref('')
const result = ref(null)
const remote = ref(null) // /remote: what Storage has that this PC has not taken (Platform's data updates)
const conflict = ref(null) // a pull that needs an answer: { conflicts, count, no_base }
const pulled = ref(null) // the last pull's outcome
const pullFailed = ref(null) // { message, failed } — some of it could not be written
let poll = null

const STAGES = {
  start: '준비하는 중…',
  chain: 'Platform 에 올라가 있는 지난 발행을 확인하는 중…',
  package: '발행본을 만드는 중…',
  upload: '올리는 중…',
  download: 'Platform 이 올린 발행본을 받는 중…',
  read: '이 프로젝트의 그래프를 읽는 중…',
  merge: '바뀐 것을 견주는 중…',
  write: '이 프로젝트의 그래프에 쓰는 중…',
}
const SIDE = { changed: '고침', deleted: '지움', exists: '있음(값이 다름)' }
const sideText = (x) => SIDE[x] || x
const stageText = computed(() => STAGES[stage.value] || STAGES.start)
const kindText = (kind) => (kind === 'full' ? '전체' : '바뀐 것만')
const keyOk = computed(() => /^[A-Za-z0-9_-]{1,64}$/.test(form.key))
const chosen = computed(() => (st.value && st.value.ontologies ? st.value.ontologies.filter((o) => include[o.schema_id]) : []))
// plain http to another machine: the token would travel in the clear
const plainHttp = computed(() => /^http:\/\//i.test(form.supabase_url) && !/^http:\/\/(localhost|127\.0\.0\.1|\[::1\])([:/]|$)/i.test(form.supabase_url))
// the saved token was typed for the saved address — it does not follow the form to another one
const urlChanged = computed(() => !!st.value && form.supabase_url.replace(/\/+$/, '') !== st.value.supabase_url)
const tokenKept = computed(() => !!st.value && st.value.token_set && !replacing.value && !urlChanged.value)
const configured = computed(() => !!st.value && !!st.value.supabase_url && st.value.token_set && !!st.value.key)
const destMissing = computed(() => {
  if (!form.supabase_url) return 'Supabase 주소를 넣으세요.'
  if (!/^https?:\/\/[^\s/]+/i.test(form.supabase_url)) return 'Supabase 주소는 http:// 또는 https:// 로 시작해야 합니다.'
  if (!tokenKept.value && !form.token) return '토큰을 넣으세요.'
  if (!form.key) return '프로젝트 키를 넣으세요.'
  if (!keyOk.value) return '프로젝트 키는 영문·숫자·_- 64자 이하입니다.'
  return ''
})
const missing = computed(() => destMissing.value || (chosen.value.length ? '' : '올릴 온톨로지가 없습니다.'))
// Platform added steps this PC has not taken — the app refuses to publish over them
const mustPull = computed(() => !!remote.value && remote.value.pull)
const canPublish = computed(() => !missing.value && !mustPull.value)
const pulledCounts = computed(() => {
  const a = (pulled.value && pulled.value.applied) || {}
  return [['노드 추가', a.create], ['노드 변경', a.update], ['노드 삭제', a.delete], ['관계 추가', a.link], ['관계 변경', a.relink], ['관계 삭제', a.unlink]]
    .filter(([, n]) => n).map(([label, n]) => ({ label, n }))
})
const counts = computed(() => {
  const c = (result.value && result.value.counts) || {}
  return [['온톨로지', c.ontologies], ['클래스', c.classes], ['그래프 노드', c.instances], ['그래프 관계', c.edges], ['대시보드', c.boards], ['코드 앱', c.codeapps]]
    .filter(([, n]) => n != null).map(([label, n]) => ({ label, n }))
})

function when(iso) {
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleString('ko-KR', { year: 'numeric', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}
function bytes(n) {
  if (!(n >= 0)) return ''
  return n < 1024 ? `${n} B` : n < 1 << 20 ? `${(n / 1024).toFixed(1)} KB` : `${(n / (1 << 20)).toFixed(1)} MB`
}

/**
 * The form as the app has it. A typed token leaves the page here — the app keeps it and never sends it back.
 * A project that has no key yet (the default project) starts from the suggestion, which may be empty: the person decides.
 */
function fill(s) {
  Object.assign(form, { supabase_url: s.supabase_url, token: '', key: s.key || s.key_suggestion || '', published_by: s.published_by })
  replacing.value = false
}

/** What the form changes — the token only when one was typed. */
const pending = () => ({ supabase_url: form.supabase_url, key: form.key, published_by: form.published_by, ...(form.token ? { token: form.token } : {}) })

async function store(change) {
  const s = await saveSettings(change)
  st.value = { ...st.value, ...s }
  fill(s)
}

async function saveDest() {
  if (busy.value || saving.value || destMissing.value) return
  saving.value = true
  error.value = ''
  try {
    await store(pending())
    editing.value = false
  } catch (e) {
    error.value = e.message
  } finally {
    saving.value = false
  }
}

async function clearToken() {
  if (busy.value || saving.value) return
  saving.value = true
  error.value = ''
  try {
    const s = await saveSettings({ token: null })
    st.value = { ...st.value, ...s }
  } catch (e) {
    error.value = e.message
  } finally {
    saving.value = false
  }
}

function cancelEdit() {
  fill(st.value)
  editing.value = false
  error.value = ''
}

/** `keep`: after a publish — the form stays as the person left it, only the lists and the last publish refresh. */
async function load(keep = false) {
  if (!keep) loading.value = true
  try {
    const s = await publishStatus()
    st.value = s
    if (!keep) {
      fill(s)
      editing.value = !configured.value
    }
    for (const o of s.ontologies || []) if (!keep || !(o.schema_id in include)) include[o.schema_id] = !o.excluded
    // a publish started before this dialog was (re)opened is still running in the app
    if (s.job && !busy.value) follow()
    else if (!busy.value || keep) checkRemote()
  } catch (e) {
    if (!keep) { st.value = null; loadError.value = e.message }
  } finally {
    loading.value = false
  }
}

/** Ask Storage what this PC has not taken. Quiet when it cannot be asked (no token yet, offline): publishing says so itself. */
async function checkRemote() {
  try {
    const r = await remoteStatus()
    remote.value = r.configured ? r : null
  } catch { remote.value = null }
}

/** Merge what Platform published into this project's graph. prefer answers a conflict: 'remote' | 'local'. */
async function runPull(prefer) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  result.value = null
  pulled.value = null
  pullFailed.value = null
  stage.value = 'chain'
  watchJob()
  try {
    pulled.value = await pullRemote(prefer ? { prefer } : {})
    conflict.value = null
    remote.value = null
    await load(true)
  } catch (e) {
    if (e.code === 'conflicts') conflict.value = e.body
    else if (e.code === 'write_failed') { pullFailed.value = { message: e.message, failed: e.body.failed || [] }; conflict.value = null }
    else error.value = e.message
  } finally {
    clearInterval(poll)
    busy.value = false
  }
}

function watchJob(onIdle) {
  clearInterval(poll)
  poll = setInterval(async () => {
    try {
      const { job } = await publishJob()
      if (job) stage.value = job.stage
      else if (onIdle) onIdle()
    } catch { /* 다음 번에 */ }
  }, 700)
}

/** Someone else's (or an earlier) publish in progress: show it, then read the outcome from the status. */
function follow() {
  busy.value = true
  stage.value = st.value.job.stage
  watchJob(async () => { clearInterval(poll); busy.value = false; await load(true) })
}

async function run() {
  if (busy.value || !canPublish.value) return
  busy.value = true
  error.value = ''
  result.value = null
  stage.value = 'start'
  const exclude = st.value.ontologies.filter((o) => !include[o.schema_id]).map((o) => o.schema_id)
  watchJob()
  try {
    await store({ ...pending(), exclude })
    result.value = await publish({ exclude, key: form.key, full: form.full })
    form.full = false
    editing.value = false
    await load(true)
  } catch (e) {
    error.value = e.message
    // Platform published in the meantime — show what, and offer to take it
    if (e.code === 'behind' && e.body && e.body.remote) remote.value = { configured: true, ...e.body.remote }
  } finally {
    clearInterval(poll)
    busy.value = false
  }
}

function close() { if (!busy.value) emit('close') }
const esc = (e) => { if (e.key === 'Escape') close() }
onMounted(() => { load(); document.addEventListener('keydown', esc) })
onUnmounted(() => { clearInterval(poll); document.removeEventListener('keydown', esc); form.token = '' })
</script>

<style scoped>
.pp-back { position: fixed; inset: 0; z-index: 1200; display: grid; place-items: center; background: rgba(5, 8, 12, 0.55); }
.pp {
  width: min(620px, calc(100vw - 48px)); max-height: calc(100vh - 48px); display: flex; flex-direction: column;
  background: var(--surface); border: 1px solid var(--border); border-radius: 10px; box-shadow: var(--shadow-pop); color: var(--text); font-size: 13px;
}
.pp > header { display: flex; align-items: flex-start; justify-content: space-between; padding: 16px 18px 6px; }
.pp h2 { margin: 4px 0 0; font-size: 17px; font-weight: 650; }
.pp-eyebrow { display: flex; align-items: center; gap: 6px; font-size: 11.5px; color: var(--text-muted); }
.pp-eyebrow :deep(svg) { width: 14px; height: 14px; color: var(--accent); }
.pp-desc { margin: 0; padding: 0 18px 12px; color: var(--text-muted); font-size: 12.5px; line-height: 1.6; }
.pp-pad { padding: 8px 18px 18px; }
.pp-body { overflow-y: auto; padding: 0 18px 4px; }
.pp section { padding: 12px 0; border-top: 1px solid var(--border); }
.pp h3 { display: flex; align-items: center; justify-content: space-between; margin: 0 0 8px; font-size: 11px; font-weight: 600; letter-spacing: .1em; text-transform: uppercase; color: var(--text-muted); }
.pp-kv { display: flex; align-items: center; gap: 10px; min-width: 0; padding: 2px 0; }
.pp-kv > span:first-child { flex: none; width: 76px; color: var(--text-muted); font-size: 12px; }
.pp code, .pp-path { font-family: var(--mono); font-size: 12px; overflow-wrap: anywhere; }
.pp-path i { font-style: normal; color: var(--text-muted); }
.pp-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px 14px; }
.pp-grid .span2 { grid-column: span 2; }
.pp-grid label, .pp-field { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.pp-grid label > span, .pp-field > span { font-size: 12px; color: var(--text-muted); }
.pp-field .pp-hint { margin: 2px 0 0; }
.pp-token { display: flex; align-items: center; gap: 8px; height: 32px; }
.pp-actions { display: flex; gap: 8px; }
.pp-grid input {
  height: 32px; padding: 0 10px; border-radius: 6px; border: 1px solid var(--border); background: var(--bg); color: var(--text); font-size: 12.5px; outline: none;
}
.pp-grid input:focus { border-color: var(--accent); }
.pp-grid input:disabled { opacity: .6; }
.pp-hint { margin: 8px 0 0; color: var(--text-muted); font-size: 12px; line-height: 1.55; }
.pp-warn { display: flex; gap: 6px; margin: 8px 0 0; color: var(--og-warn, #e0a33e); font-size: 12px; line-height: 1.5; }
.pp-warn :deep(svg) { width: 15px; height: 15px; margin-top: 1px; }
.pp-note { color: var(--text-muted); font-size: 12.5px; line-height: 1.6; }
.pp-list { list-style: none; margin: 0; padding: 0; max-height: 190px; overflow-y: auto; border: 1px solid var(--border); border-radius: 8px; }
.pp-list li { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 6px 10px; }
.pp-list li + li { border-top: 1px solid var(--border); }
.pp-list label { display: flex; align-items: center; gap: 8px; min-width: 0; cursor: pointer; }
.pp-list li.off label { cursor: default; opacity: .55; }
.pp-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.pp-list small { flex: none; color: var(--text-muted); font-size: 11.5px; }
.pp-list small b { font-weight: 600; color: var(--text); }
.pp-steps { margin-top: 8px; max-height: 150px; }
.pp-step { display: flex; align-items: center; gap: 8px; min-width: 0; }
.pp-steps small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 55%; }
.pp section > .pp-actions { margin-top: 10px; }
.pp-conflict { margin-top: 10px; border-color: color-mix(in srgb, var(--og-warn, #e0a33e) 50%, transparent); }
.pp-conflict > b { display: block; margin-bottom: 4px; font-weight: 600; }
.pp-conf { list-style: none; margin: 8px 0; padding: 0; }
.pp-conf li { display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 10px; padding: 3px 0; }
.pp-conf small { color: var(--text-muted); font-size: 11.5px; }
.pp-last { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
.pp-tag { padding: 1px 7px; border: 1px solid var(--accent-line); border-radius: 999px; color: var(--accent); font-size: 11.5px; }
.pp-dim { color: var(--text-muted); font-size: 12px; }
.pp-check { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; margin-top: 10px; cursor: pointer; }
.pp-check small { flex-basis: 100%; padding-left: 21px; color: var(--text-muted); font-size: 12px; }
.pp-progress { display: flex; align-items: center; gap: 10px; margin: 4px 0 12px; color: var(--text-muted); }
.pp-spin { width: 14px; height: 14px; border: 2px solid var(--border); border-top-color: var(--accent); border-radius: 50%; animation: pp-spin .8s linear infinite; }
@keyframes pp-spin { to { transform: rotate(360deg); } }
.pp-err { color: var(--og-err, #e0554c); font-size: 12.5px; line-height: 1.6; }
.pp-pad .pp-err { margin-bottom: 10px; }
.pp-box { margin: 4px 0 12px; padding: 10px 12px; border: 1px solid var(--border); border-radius: 8px; background: var(--bg); }
.pp-err.pp-box { border-color: color-mix(in srgb, var(--og-err, #e0554c) 45%, transparent); }
.pp-result { border-color: var(--accent-line); }
.pp-result > b { display: block; margin-bottom: 6px; font-weight: 600; }
.pp-counts { display: flex; flex-wrap: wrap; gap: 4px 14px; margin-top: 6px; color: var(--text-muted); font-size: 12px; }
.pp-counts b { font-weight: 600; color: var(--text); }
.pp > footer { display: flex; align-items: center; gap: 8px; padding: 12px 18px 16px; border-top: 1px solid var(--border); }
.pp-btn {
  display: inline-flex; align-items: center; gap: 6px; height: 30px; padding: 0 12px; border: 1px solid var(--border); border-radius: 6px;
  background: var(--surface2); color: var(--text); font-size: 12.5px; cursor: pointer;
}
.pp-btn:hover:not(:disabled) { border-color: var(--og-line-2, var(--border)); }
.pp-btn:disabled { opacity: .45; cursor: default; }
.pp-btn :deep(svg) { width: 16px; height: 16px; }
.pp-btn-sm { height: 22px; padding: 0 8px; font-size: 11.5px; letter-spacing: 0; text-transform: none; font-weight: 400; }
.pp-btn-icon { width: 28px; padding: 0; justify-content: center; }
.pp-btn-primary { background: var(--accent); border-color: var(--accent); color: var(--on-accent, #08201c); font-weight: 600; }
.pp-btn-primary:hover:not(:disabled) { background: color-mix(in srgb, var(--accent) 88%, white); border-color: var(--accent); }
</style>
