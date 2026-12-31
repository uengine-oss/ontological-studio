<template>
  <!-- The running project under the rail's logo; a click lists the others to switch to. -->
  <div v-if="current" ref="root" class="lite-proj">
    <button class="lite-proj-btn" :class="{ open }" :title="`프로젝트: ${current.name}`" @click="toggle">
      <LiteIcon class="lite-proj-icon" name="project" />
      <span class="lite-proj-name">{{ current.name }}</span>
    </button>
    <!-- virtual nodes and relationships being made from the ontologies, in the background (src/main/fabric-virtual.js) -->
    <div v-if="work.working" class="lite-work" role="status" :title="`${work.working.name}: ${WORK_NOTE}`">
      관계 생성 중<span class="lite-work-bar"><i :style="{ width: `${(100 * work.working.done) / work.working.total}%` }" /></span>{{ work.working.done }} / {{ work.working.total }}
    </div>
    <div v-else-if="work.failed.length" class="lite-work stopped" role="status" :title="`${work.failed.join(', ')}: ${WORK_STOPPED}`">관계 생성 중단</div>
    <div v-if="open" class="lite-proj-pop" :style="popStyle">
      <div class="lite-proj-label">프로젝트</div>
      <button
        v-for="p in state.projects"
        :key="p.id"
        class="lite-proj-row"
        :class="{ current: p.id === state.running }"
        :disabled="busy"
        @click="pick(p)"
      >
        <span class="lite-proj-check"><LiteIcon v-if="p.id === state.running" name="check" /></span>
        <span class="lite-proj-text">
          <b>{{ p.name }}</b>
          <small>{{ p.description || (p.sample ? '예제 데이터 포함' : '빈 프로젝트') }}</small>
        </span>
      </button>
      <div v-if="error" class="lite-proj-err">{{ error }}</div>
      <div v-if="!isDesktop" class="lite-proj-note">프로젝트는 접속한 사람마다 따로 고릅니다.</div>
      <!-- the running project → Ontologic Platform (PlatformPublishDialog, src/main/platform-publish.js) -->
      <button v-if="!IS_NEO4J" class="lite-proj-publish" data-testid="platform-publish-open" @click="openPublish">
        <LiteIcon name="upload" /><span>Platform 으로 발행…</span>
      </button>
      <a class="lite-proj-home" href="/lite-shell/" @click="home">
        <LiteIcon name="home" /><span>홈 — 새 프로젝트 · 관리</span>
      </a>
    </div>
    <PlatformPublishDialog v-if="publishing" @close="publishing = false" />
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import LiteIcon from './LiteIcon.vue'
import PlatformPublishDialog from './PlatformPublishDialog.vue'
import { IS_NEO4J } from './graph-store'
import { goHome, listProjects, switchProject } from './project-nav.js'

const state = ref({ projects: [], running: null })
const open = ref(false)
const busy = ref(false)
const error = ref('')
const root = ref(null)
const popStyle = ref({})
const publishing = ref(false)
const current = computed(() => state.value.projects.find((p) => p.id === state.value.running))
const isDesktop = !!window.liteShell

const WORK_NOTE = '온톨로지의 클래스와 관계를 Cypher로 조회할 수 있도록 생성하고 있습니다. 다른 작업은 계속할 수 있습니다. 아직 생성되지 않은 관계는 조회 결과가 0건으로 표시될 수 있습니다.'
const WORK_STOPPED = '생성되지 않은 관계는 조회 결과가 0건으로 표시될 수 있습니다. 다음에 프로젝트를 시작하거나 온톨로지를 발행하면 이어서 생성합니다.'
const work = ref({ working: null, failed: [] })
let workTimer = null
async function watchWork() {
  clearTimeout(workTimer)
  if (!document.hidden) {
    try {
      const r = await fetch('/app/mapped-nodes', { cache: 'no-store' })
      if (r.ok) { const j = await r.json(); work.value = { working: j.working || null, failed: j.failed || [] } }
    } catch { /* asked again */ }
  }
  workTimer = setTimeout(watchWork, work.value.working ? 3000 : 20000)
}
const seen = () => { if (!document.hidden) watchWork() }

async function load() {
  try { state.value = (await listProjects()) || state.value } catch {}
}

function toggle() {
  open.value = !open.value
  error.value = ''
  if (!open.value) return
  load()
  // beside the rail, from the button's height (the rail itself clips overflow)
  const r = root.value.getBoundingClientRect()
  popStyle.value = { left: `${r.right + 8}px`, top: `${r.top}px` }
}

async function pick(p) {
  if (p.id === state.value.running) { open.value = false; return }
  // desktop: one project runs at a time and every tab closes; server mode: only this person's choice
  if (isDesktop && !confirm(`「${p.name}」 프로젝트를 엽니다.\n열려 있는 탭은 모두 닫힙니다.`)) return
  busy.value = true
  try {
    await switchProject(p.id)
  } catch (e) {
    error.value = String(e.message || e).replace(/^.*?Error: /, '')
    busy.value = false
  }
}

function home(e) { open.value = false; goHome(e) }
function openPublish() { open.value = false; publishing.value = true }

const outside = (e) => { if (open.value && root.value && !root.value.contains(e.target)) open.value = false }
const esc = (e) => { if (e.key === 'Escape') open.value = false }
onMounted(() => { load(); if (!IS_NEO4J) { watchWork(); document.addEventListener('visibilitychange', seen) } document.addEventListener('mousedown', outside); document.addEventListener('keydown', esc) })
onUnmounted(() => { clearTimeout(workTimer); document.removeEventListener('visibilitychange', seen); document.removeEventListener('mousedown', outside); document.removeEventListener('keydown', esc) })
</script>

<style scoped>
.lite-proj { width: 100%; padding: 0 6px; margin: -4px 0 10px; }
.lite-proj-btn {
  width: 100%; display: flex; flex-direction: column; align-items: center; gap: 3px; padding: 6px 2px 5px;
  border: 1px solid var(--border); border-radius: 8px; background: var(--bg); color: var(--text); cursor: pointer;
}
.lite-proj-btn:hover, .lite-proj-btn.open { border-color: var(--accent-line); }
.lite-proj-icon { width: 16px; height: 16px; color: var(--accent); }
.lite-proj-name { max-width: 100%; font-size: 10.5px; line-height: 1.25; overflow: hidden; word-break: break-all; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
.lite-work { margin-top: 5px; font-size: 10px; line-height: 1.35; text-align: center; color: var(--text-muted); }
.lite-work-bar { display: block; height: 4px; margin: 3px 0 2px; border-radius: 2px; background: var(--border); overflow: hidden; }
.lite-work-bar i { display: block; height: 100%; background: var(--accent); }
.lite-work.stopped { color: var(--danger, #e0554c); }
.lite-proj-pop {
  position: fixed; z-index: 1000; width: 280px; padding: 6px; border: 1px solid var(--border); border-radius: 10px;
  background: var(--surface); box-shadow: 0 10px 28px rgba(0, 0, 0, .3);
}
.lite-proj-label { font-size: 11px; font-weight: 600; letter-spacing: .1em; text-transform: uppercase; color: var(--text-muted); padding: 6px 8px; }
.lite-proj-row {
  width: 100%; display: flex; align-items: center; gap: 8px; padding: 7px 8px; border: 0; border-radius: 7px;
  background: transparent; color: var(--text); text-align: left; cursor: pointer;
}
.lite-proj-row:hover:not(:disabled) { background: var(--surface2); }
.lite-proj-row:disabled { cursor: default; opacity: .6; }
.lite-proj-row.current { opacity: 1; }
.lite-proj-check { width: 16px; flex: none; color: var(--accent); }
.lite-proj-check :deep(svg) { width: 16px; height: 16px; }
.lite-proj-text { flex: 1; min-width: 0; }
.lite-proj-text b { display: block; font-size: 13px; font-weight: 550; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.lite-proj-text small { display: block; font-size: 11.5px; color: var(--text-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.lite-proj-err { padding: 6px 8px; font-size: 12px; color: var(--danger, #e0554c); }
.lite-proj-note { padding: 4px 8px; font-size: 11.5px; color: var(--text-muted); }
.lite-proj-publish {
  width: 100%; display: flex; align-items: center; gap: 8px; margin-top: 4px; padding: 8px; border: 0; border-top: 1px solid var(--border);
  background: transparent; color: var(--text); font-size: 13px; text-align: left; cursor: pointer;
}
.lite-proj-publish:hover { background: var(--surface2); }
.lite-proj-publish :deep(svg) { width: 16px; height: 16px; color: var(--accent); }
.lite-proj-publish + .lite-proj-home { margin-top: 0; }
.lite-proj-home {
  display: flex; align-items: center; gap: 8px; margin-top: 4px; padding: 8px; border-top: 1px solid var(--border);
  color: var(--accent); font-size: 13px; text-decoration: none;
}
.lite-proj-home:hover { background: var(--surface2); border-radius: 0 0 6px 6px; }
.lite-proj-home :deep(svg) { width: 16px; height: 16px; }
</style>
