<script setup>
/**
 * 말로 만드는 온톨로지 앱 — ainaru-portal 의 퀵 앱 작성 화면과 같은 방식이다.
 *
 *   왼쪽 서랍: 발행된 온톨로지 자원 (모델 › 클래스 › 속성). 끌어다 문장 안에 놓는다.
 *   입력창: 문장과 `@자원` 칩. `@` 를 치면 후보가 뜬다.
 *   아래: 골든 퀘스천 — 누르면 입력창에 보탠다.
 *
 * 만드는 것은 둘 중 하나다. 기본은 코드 앱이다(열 때마다 코드 앱부터).
 *   코드 앱  — 에이전트(cliagents: Claude Code · Codex)가 앱 코드를 쓴다(퀵 앱처럼). 미리보기·파일·
 *              이어서 고치기는 CodeAppView. 위에 추천 앱(AppIdeas)이 뜬다: 에이전트가 모델 · 골든 퀘스천 ·
 *              골든 커맨드를 읽고 낸 아이디어다. 아직 아무것도 안 썼으면 첫 추천이 이름과 요청에 채워져
 *              「코드로 앱 만들기」만 누르면 그대로 만들어진다. 고른 아이디어는 make 의 `idea` 로 함께 간다.
 *   대시보드 — 멘션한 클래스마다 엔진이 위젯을 정해 놓고(결정적), 남은 말이 있으면 에이전트가
 *              구성안을 낸다. 구성안은 사람이 "적용" 해야 반영된다.
 */
import { computed, ref } from 'vue'
import AppIdeas from './AppIdeas.vue'
import MentionTree from './MentionTree.vue'
import PromptComposer from './PromptComposer.vue'
import { candidatesFor, classesToAdd } from './mentions.js'

const props = defineProps({
  classes: { type: Array, default: () => [] },
  models: { type: Array, default: () => [] },
  busy: { type: Boolean, default: false },
})
const emit = defineEmits(['make'])

const composer = ref(null)
const drawerOpen = ref(true)
const name = ref('')
const text = ref('')
const resources = ref([])
const mode = ref('code') // 'code' | 'board'
// 고른 추천 아이디어와, 그것으로 채운 이름 · 문장 — 사람이 고쳤는지 알려고(고쳤으면 새 추천이 덮어쓰지 않는다)
const idea = ref(null)
let filledText = ''
let filledName = ''

const candidates = computed(() => candidatesFor(props.classes))
const examples = computed(() => {
  const out = []
  for (const m of props.models) {
    for (const q of m.golden_questions || []) {
      const s = typeof q === 'string' ? q : (q && (q.question || q.text)) || ''
      if (s && !out.includes(s)) out.push(s)
    }
  }
  return out.slice(0, 6)
})
const widgetsToBe = computed(() => classesToAdd(resources.value, props.classes).length)
const empty = computed(() => !text.value.trim() && !resources.value.length)

function onChange (e) { text.value = e.text; resources.value = e.resources }
function pick ({ node, parent }) { composer.value && composer.value.insert(node, parent) }

/** 사람이 아직 손대지 않았는지 — 비었거나, 추천으로 채운 그대로. */
const untouched = () => empty.value || (filledText && text.value.trim() === filledText.trim())

/** 추천 하나를 고른다: 이름과 요청 문장(@클래스는 칩으로)을 채운다. null 은 「직접 쓰기」 — 채운 것만 비운다. */
function pickIdea (it) {
  if (!it) {
    if (idea.value && untouched() && composer.value) composer.value.clear()
    if (idea.value && name.value === filledName) name.value = ''
    idea.value = null; filledText = ''; filledName = ''
    return
  }
  idea.value = it
  // 그 모델의 클래스를 먼저 — 다른 모델에 같은 이름이 있어도 이 모델의 것이 칩이 된다
  const nodes = candidates.value.filter((n) => n.kind === 'class')
  nodes.sort((a, b) => (b.sub === it.schema) - (a.sub === it.schema))
  if (composer.value) composer.value.setContent(it.prompt, nodes)
  filledText = composer.value ? composer.value.text() : it.prompt
  if (!name.value.trim() || name.value === filledName) name.value = it.name
  filledName = it.name
}

/** 추천이 도착했다 — 아직 아무것도 안 썼으면 첫 추천이 기본이다. */
function onIdeas ({ ideas }) {
  if (mode.value !== 'code' || !ideas.length) return
  if (idea.value && ideas.some((x) => x.id === idea.value.id && x.name === idea.value.name)) return
  if (untouched()) pickIdea(ideas[0])
}

function make () {
  if (props.busy || empty.value) return
  const picked = mode.value === 'code' && idea.value
    ? { name: idea.value.name, summary: idea.value.summary, features: idea.value.features, questions: idea.value.questions,
        commands: idea.value.commands, classes: idea.value.classes, schema: idea.value.schema }
    : null
  emit('make', { mode: mode.value, name: name.value.trim(), text: text.value.trim(), resources: resources.value, idea: picked })
}

defineExpose({ clear: () => { composer.value && composer.value.clear(); name.value = ''; idea.value = null; filledText = ''; filledName = '' } })
</script>

<template>
  <section class="am" data-testid="app-maker">
    <div class="am-head">
      <strong>말로 만드는 온톨로지 앱</strong>
      <span><b>코드 앱</b>은 에이전트가 앱의 코드를 직접 씁니다. 추천 앱 하나를 고르면 그대로 만들고, 문장을 고쳐도 됩니다.
        <b>대시보드</b>는 멘션한 클래스가 바로 위젯이 되고 나머지 말은 에이전트가 구성안으로 냅니다.
        <br>왼쪽 자원을 문장 안으로 끌어다 놓거나 <kbd>@</kbd> 로 부르세요.</span>
    </div>
    <div class="am-row">
      <aside class="am-drawer" :class="{ open: drawerOpen }">
        <div class="am-drawer-inner">
          <MentionTree :classes="classes" @pick="pick" />
        </div>
      </aside>

      <form class="am-form" @submit.prevent="make">
        <AppIdeas v-if="mode === 'code'" :models="models" :selected="idea ? idea.id : ''"
                  @pick="pickIdea" @loaded="onIdeas" />
        <div class="am-name">
          <label for="am-name">앱 이름</label>
          <input id="am-name" v-model="name" maxlength="60" data-testid="app-name"
                 placeholder="비우면 문장에서 짓습니다 — 예: 공급망 현황판" />
        </div>
        <PromptComposer ref="composer" testid="app-prompt" :candidates="candidates"
                        placeholder="예: @PurchaseOrder 를 공급사별 금액으로 보고, 늦어지는 @Shipment 상태도 같이 보여 줘"
                        @change="onChange" @submit="make" />
        <div v-if="examples.length" class="am-examples" data-testid="app-examples">
          <span class="am-ex-label">골든 퀘스천</span>
          <button v-for="q in examples" :key="q" type="button" class="am-ex"
                  @click="composer && composer.insertText(q + ' ')">{{ q }}</button>
        </div>
        <div class="am-bottom">
          <div class="am-mode" role="tablist" data-testid="app-mode">
            <button type="button" :class="{ on: mode === 'code' }" data-testid="app-mode-code" @click="mode = 'code'">코드 앱</button>
            <button type="button" :class="{ on: mode === 'board' }" data-testid="app-mode-board" @click="mode = 'board'">대시보드</button>
          </div>
          <button type="button" class="am-toggle" :class="{ on: drawerOpen }" data-testid="app-drawer"
                  @click="drawerOpen = !drawerOpen">
            ▤ {{ drawerOpen ? '자원 닫기' : '온톨로지 자원' }}
            <span v-if="resources.length" class="am-n">{{ resources.length }}</span>
          </button>
          <span class="am-hint">
            <template v-if="mode === 'code' && idea">추천 「{{ idea.name }}」 그대로 만듭니다 — 몇 분 걸립니다.</template>
            <template v-else-if="mode === 'code'">에이전트가 Vue 앱 코드를 쓰고 미리보기로 띄웁니다 — 몇 분 걸립니다.</template>
            <template v-else-if="widgetsToBe">위젯 {{ widgetsToBe }}개를 바로 놓고{{ text.replace(/@\S+/g, '').trim() ? ', 나머지는 에이전트에게 묻습니다' : '' }}.</template>
            <template v-else-if="!empty">에이전트가 클래스를 골라 구성안을 냅니다.</template>
            <template v-else>⌘/Ctrl + Enter 로도 만듭니다.</template>
          </span>
          <button class="am-go" type="submit" data-testid="app-make" :disabled="busy || empty">
            {{ busy ? '만드는 중…' : mode === 'code' ? '코드로 앱 만들기 →' : '앱 만들기 →' }}
          </button>
        </div>
      </form>
    </div>
  </section>
</template>

<style scoped>
.am { margin: 18px 0 0; }
.am-head { display: flex; flex-direction: column; gap: 3px; margin-bottom: 10px; }
.am-head strong { font-size: 13px; color: var(--bd-fg); }
.am-head span { font-size: 11.5px; color: var(--bd-fg-mute); line-height: 1.55; }
.am-head kbd { font-family: var(--mono); font-size: 10.5px; padding: 0 4px; border-radius: 4px;
  border: 1px solid var(--bd-line-2); background: var(--bd-surface-2); color: var(--bd-fg-2); }
.am-row { display: flex; align-items: stretch; gap: 0; }
.am-drawer { width: 0; flex: none; overflow: hidden; transition: width 0.22s ease, margin 0.22s ease; }
.am-drawer.open { width: 280px; margin-right: 12px; }
.am-drawer-inner { width: 280px; height: 100%; max-height: 380px; box-sizing: border-box; padding: 10px;
  border: 1px solid var(--bd-line); border-radius: 10px; background: var(--bd-panel); }
.am-form { flex: 1; min-width: 0; display: flex; flex-direction: column;
  border: 1px solid var(--accent-line); border-radius: 10px; background: var(--bd-panel); }
.am-form:focus-within { box-shadow: 0 0 0 3px var(--accent-soft); }
.am-name { display: flex; align-items: center; gap: 10px; padding: 12px 16px 0; }
.am-name label { font-size: 10.5px; font-weight: 600; letter-spacing: 0.08em; color: var(--bd-fg-mute); flex: none; }
.am-name input { flex: 1; min-width: 0; font-size: 12.5px; padding: 5px 8px; border-radius: 6px;
  border: 1px solid var(--bd-line-2); background: var(--bd-surface); color: var(--bd-fg); }
.am-examples { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; padding: 0 16px 10px; }
.am-ex-label { font-size: 10px; font-weight: 600; letter-spacing: 0.08em; color: var(--bd-fg-mute); margin-right: 2px; }
.am-ex { font-size: 11px; padding: 3px 9px; border-radius: 999px; cursor: pointer; max-width: 360px;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  border: 1px solid var(--bd-line-2); background: var(--bd-surface-2); color: var(--bd-fg-2); }
.am-ex:hover { border-color: var(--accent-line); color: var(--og-accent); }
.am-bottom { display: flex; align-items: center; gap: 10px; padding: 9px 12px; border-top: 1px solid var(--bd-line-faint); }
.am-mode { display: inline-flex; padding: 2px; border-radius: 7px; border: 1px solid var(--bd-line-2); background: var(--bd-surface-2); }
.am-mode button { font-size: 11.5px; padding: 4px 10px; border: 0; border-radius: 5px; cursor: pointer; background: transparent; color: var(--bd-fg-dim); }
.am-mode button.on { background: var(--bd-panel); color: var(--og-accent); font-weight: 600; box-shadow: 0 1px 2px rgba(0, 0, 0, 0.12); }
.am-head b { color: var(--bd-fg-2); font-weight: 600; }
.am-toggle { display: inline-flex; align-items: center; gap: 6px; font-size: 11.5px; padding: 5px 10px; border-radius: 6px;
  cursor: pointer; border: 1px solid var(--bd-line-2); background: var(--bd-surface); color: var(--bd-fg-2); }
.am-toggle.on { border-color: var(--accent-line); color: var(--og-accent); background: var(--accent-soft); }
.am-n { font-size: 10px; min-width: 16px; padding: 0 4px; border-radius: 999px; background: var(--og-accent); color: var(--on-accent); text-align: center; }
.am-hint { flex: 1; min-width: 0; font-size: 11px; color: var(--bd-fg-mute); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.am-go { font-size: 12px; font-weight: 600; padding: 6px 14px; border-radius: 6px; cursor: pointer;
  border: 1px solid var(--og-accent); background: var(--og-accent); color: var(--on-accent); }
.am-go:disabled { opacity: 0.45; cursor: not-allowed; }
@media (max-width: 1000px) { .am-drawer.open { width: 220px; } .am-drawer-inner { width: 220px; } }
</style>
