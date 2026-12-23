<script setup>
/**
 * 추천 앱 — 앱 만들기(AppMaker)의 코드 앱 위에 놓인다.
 *
 * 사람이 무엇을 만들지 쓰기 전에, 코드 앱을 쓰는 것과 같은 에이전트가 온톨로지 모델 하나(목적 · 골든 퀘스천 ·
 * 골든 커맨드와 그 액션 · 클래스 · 관계)를 읽고 만들 만한 앱 몇 개를 낸다(src/main/codeapps.js ideas).
 * 어떤 앱을 낼지는 에이전트의 판단이다. 답은 모델마다 저장되어, 모델이 그대로면 다시 열어도 바로 보인다.
 *
 *   카드를 누르면 `pick`(아이디어) — AppMaker 가 이름과 요청 문장(@클래스 칩)을 채운다.
 *   머리 줄의 「직접 쓰기」는 `pick`(null). 추천을 받으면 `loaded` — AppMaker 가 아직 아무것도 안 썼으면 첫 카드를 고른다.
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { getIdeas, refreshIdeas } from './codeapps.js'

const props = defineProps({
  models: { type: Array, default: () => [] },
  selected: { type: String, default: '' },
})
const emit = defineEmits(['pick', 'loaded'])

const schema = ref('')
const status = ref('')        // running · ready · error · empty
const ideas = ref([])
const error = ref('')
const basis = ref(null)        // { questions, commands, classes, actions }
const startedAt = ref(0)
const now = ref(Date.now())
let timer = null
let ticker = null
let seq = 0
let alive = true

const sentences = (list) => (list || []).map((q) => (typeof q === 'string' ? q : (q && (q.question || q.text)) || '')).filter(Boolean)
/** 처음 보일 모델 — 골든 퀘스천이 가장 많은 것(같으면 먼저 온 것). 사람이 고르면 그것. */
function defaultModel (models) {
  let best = null
  for (const m of models) if (!best || sentences(m.golden_questions).length > sentences(best.golden_questions).length) best = m
  return best ? best.name : ''
}

const current = computed(() => ideas.value.find((x) => x.id === props.selected) || null)
const elapsed = computed(() => (startedAt.value ? Math.max(0, Math.round((now.value - startedAt.value) / 1000)) : 0))

function stopTimers () {
  clearTimeout(timer); timer = null
  clearInterval(ticker); ticker = null
}

function apply (out) {
  status.value = out.status
  error.value = out.error || ''
  basis.value = out.questions >= 0 ? { questions: out.questions, commands: out.commands, classes: out.classes, actions: out.actions } : basis.value
  if (out.status === 'ready') {
    ideas.value = (out.ideas || []).map((x) => ({ ...x, schema: out.schema || schema.value }))
    emit('loaded', { schema: schema.value, ideas: ideas.value })
  } else if (out.status !== 'running') ideas.value = []
  if (out.status === 'running') {
    startedAt.value = Date.parse(out.started_at) || startedAt.value || Date.now()
    if (!ticker) ticker = setInterval(() => { now.value = Date.now() }, 1000)
  } else {
    startedAt.value = 0
    clearInterval(ticker); ticker = null
  }
}

async function load (refresh = false) {
  if (!schema.value) return
  const my = ++seq
  clearTimeout(timer)
  if (refresh) { status.value = 'running'; ideas.value = []; startedAt.value = Date.now() }
  try {
    const out = refresh ? await refreshIdeas(schema.value) : await getIdeas(schema.value)
    if (my !== seq || !alive) return
    apply(out)
    if (out.status === 'running') timer = setTimeout(() => load(false), 2000)
  } catch (e) {
    if (my !== seq || !alive) return
    apply({ status: 'error', error: e.message })
  }
}

function again () {
  emit('pick', null)
  load(true)
}

watch(() => props.models, (models) => {
  if (!models.length) { schema.value = ''; return }
  if (!models.some((m) => m.name === schema.value)) schema.value = defaultModel(models)
}, { immediate: true })
watch(schema, (s, old) => {
  if (old) emit('pick', null)
  ideas.value = []; status.value = ''; basis.value = null
  stopTimers()
  if (s) load(false)
}, { immediate: true })

onBeforeUnmount(() => { alive = false; stopTimers() })
</script>

<template>
  <section v-if="models.length" class="ai" data-testid="app-ideas" :data-status="status">
    <div class="ai-head">
      <span class="ai-title">✦ 추천 앱</span>
      <select v-if="models.length > 1" v-model="schema" class="ai-model" data-testid="ideas-model">
        <option v-for="m in models" :key="m.schema_id || m.name" :value="m.name">{{ m.name }}</option>
      </select>
      <span v-else class="ai-model one">{{ schema }}</span>
      <span v-if="basis" class="ai-basis">골든 퀘스천 {{ basis.questions }} · 골든 커맨드 {{ basis.commands }} · 클래스 {{ basis.classes }} 기준</span>
      <span class="ai-acts">
        <button type="button" class="ai-btn" :class="{ on: !selected }" data-testid="idea-own" @click="emit('pick', null)">✎ 직접 쓰기</button>
        <button type="button" class="ai-btn" data-testid="ideas-refresh" :disabled="status === 'running'" @click="again">↻ 다시 추천</button>
      </span>
    </div>

    <p v-if="status === 'running'" class="ai-note" data-testid="ideas-running">
      <span class="ai-spin" aria-hidden="true"></span>
      <span>에이전트가 모델 · 골든 퀘스천 · 골든 커맨드를 읽고 만들 만한 앱을 고르는 중입니다… {{ elapsed }}초</span>
    </p>
    <p v-else-if="status === 'error'" class="ai-note err" data-testid="ideas-error">
      <span>추천을 받지 못했습니다 — {{ error }}</span>
      <span class="ai-dim">아래에 직접 적어 만들 수도 있습니다.</span>
    </p>
    <p v-else-if="status === 'empty'" class="ai-note" data-testid="ideas-empty">이 모델에는 클래스가 없어 추천할 앱이 없습니다.</p>

    <div v-if="status === 'running'" class="ai-cards">
      <div v-for="i in 3" :key="i" class="ai-card ghost"><span></span><span></span><span></span></div>
    </div>
    <div v-else-if="ideas.length" class="ai-cards" role="listbox">
      <button v-for="(it, i) in ideas" :key="it.id" type="button" class="ai-card" role="option"
              :class="{ on: selected === it.id }" :aria-selected="selected === it.id" :data-testid="'idea-' + (i + 1)"
              @click="emit('pick', it)">
        <span class="ai-rank">{{ i === 0 ? '추천' : i + 1 }}</span>
        <strong class="ai-name">{{ it.name }}</strong>
        <span class="ai-sum">{{ it.summary }}</span>
        <span class="ai-tags">
          <span v-if="it.questions.length" class="ai-tag q">질문 {{ it.questions.length }}</span>
          <span v-if="it.commands.length" class="ai-tag c">명령 {{ it.commands.length }}</span>
        </span>
      </button>
    </div>

    <div v-if="current" class="ai-detail" data-testid="idea-detail">
      <div v-if="current.features.length" class="ai-row"><b>화면</b><span>{{ current.features.join(' · ') }}</span></div>
      <div v-if="current.questions.length" class="ai-row"><b>답하는 골든 퀘스천</b>
        <ul><li v-for="q in current.questions" :key="q">{{ q }}</li></ul></div>
      <div v-if="current.commands.length" class="ai-row"><b>실행하는 골든 커맨드</b>
        <ul><li v-for="c in current.commands" :key="c">{{ c }}</li></ul></div>
    </div>
  </section>
</template>

<style scoped>
.ai { padding: 12px 16px 4px; border-bottom: 1px solid var(--bd-line-faint); }
.ai-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
.ai-title { font-size: 10.5px; font-weight: 700; letter-spacing: 0.08em; color: var(--og-accent); }
.ai-model { font-size: 11.5px; padding: 2px 6px; border-radius: 6px; border: 1px solid var(--bd-line-2);
  background: var(--bd-surface); color: var(--bd-fg); max-width: 260px; }
.ai-model.one { border-color: transparent; background: transparent; padding-left: 0; font-weight: 600; }
.ai-basis { font-size: 11px; color: var(--bd-fg-mute); }
.ai-acts { margin-left: auto; display: inline-flex; gap: 6px; }
.ai-btn { font-size: 11px; padding: 3px 9px; border-radius: 6px; cursor: pointer;
  border: 1px solid var(--bd-line-2); background: var(--bd-surface-2); color: var(--bd-fg-2); }
.ai-btn:hover:not(:disabled) { border-color: var(--accent-line); color: var(--og-accent); }
.ai-btn.on { border-color: var(--og-accent); color: var(--og-accent); }
.ai-btn:disabled { opacity: 0.5; cursor: default; }
.ai-note { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin: 0 0 8px; font-size: 11.5px; color: var(--bd-fg-dim); }
.ai-note.err { color: var(--bd-danger, #d9534f); }
.ai-dim { color: var(--bd-fg-mute); }
.ai-spin { width: 11px; height: 11px; border-radius: 50%; border: 2px solid var(--accent-line); border-top-color: var(--og-accent);
  animation: ai-spin 0.9s linear infinite; flex: none; }
@keyframes ai-spin { to { transform: rotate(360deg); } }
.ai-cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 8px; margin-bottom: 10px; }
.ai-card { position: relative; display: flex; flex-direction: column; align-items: flex-start; gap: 4px; text-align: left;
  padding: 10px 12px; border-radius: 9px; cursor: pointer; min-height: 92px;
  border: 1px solid var(--bd-line-2); background: var(--bd-surface); color: var(--bd-fg); }
.ai-card:hover { border-color: var(--accent-line); }
.ai-card.on { border-color: var(--og-accent); box-shadow: 0 0 0 2px var(--accent-soft); background: var(--bd-panel); }
.ai-card.ghost { cursor: default; gap: 7px; }
.ai-card.ghost span { display: block; height: 9px; border-radius: 4px; background: var(--bd-surface-2); animation: ai-pulse 1.4s ease-in-out infinite; }
.ai-card.ghost span:nth-child(1) { width: 55%; height: 11px; }
.ai-card.ghost span:nth-child(2) { width: 90%; }
.ai-card.ghost span:nth-child(3) { width: 70%; }
@keyframes ai-pulse { 50% { opacity: 0.45; } }
.ai-rank { font-size: 9.5px; font-weight: 700; letter-spacing: 0.06em; color: var(--bd-fg-mute); }
.ai-card.on .ai-rank { color: var(--og-accent); }
.ai-name { font-size: 12.5px; line-height: 1.35; }
.ai-sum { font-size: 11px; line-height: 1.5; color: var(--bd-fg-dim); display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
.ai-tags { display: flex; gap: 4px; margin-top: auto; padding-top: 2px; }
.ai-tag { font-size: 10px; padding: 1px 6px; border-radius: 999px; border: 1px solid var(--bd-line-2); color: var(--bd-fg-2); }
.ai-tag.c { border-color: var(--accent-line); color: var(--og-accent); }
.ai-detail { display: flex; flex-direction: column; gap: 5px; margin: 0 0 10px; padding: 9px 12px; border-radius: 8px;
  background: var(--bd-surface-2); font-size: 11.5px; color: var(--bd-fg-2); }
.ai-row { display: flex; gap: 10px; align-items: baseline; }
.ai-row b { flex: none; width: 118px; font-size: 10.5px; font-weight: 600; color: var(--bd-fg-mute); }
.ai-row ul { margin: 0; padding-left: 16px; display: flex; flex-direction: column; gap: 2px; }
</style>
