<script setup>
/** 갤러리의 코드 앱 목록. 누르면 코드 앱 화면(대화 · 미리보기 · 파일)으로 간다. 아래에 앱들이 함께 쓰는 Agent 목록. */
import { onMounted, ref, watch } from 'vue'
import { deleteApp, listApps } from './codeapps.js'
import AgentList from './AgentList.vue'

const props = defineProps({ refresh: { type: Number, default: 0 } })
const emit = defineEmits(['open'])

const apps = ref([])
const pending = ref(null)

async function load() {
  try { apps.value = await listApps() } catch { apps.value = [] }
}
async function remove() {
  const id = pending.value.id
  pending.value = null
  await deleteApp(id).catch(() => {})
  await load()
}
function when(iso) {
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}

onMounted(load)
watch(() => props.refresh, load)
</script>

<template>
  <div>
  <section v-if="apps.length" class="cl" data-testid="codeapp-list">
    <h4 class="cl-head">코드 앱 <span>{{ apps.length }}</span></h4>
    <ul class="cl-list">
      <li v-for="a in apps" :key="a.id" class="cl-card" :data-testid="'codeapp-' + a.id" @click="emit('open', a.id)">
        <div class="cl-main">
          <span class="cl-name">{{ a.name }}</span>
          <span class="cl-meta">
            <b class="cl-badge">코드</b>
            {{ a.running ? '에이전트 작업 중' : (a.stopped ? '마지막 작업 멈춤' : a.ok === false ? '마지막 작업 실패' : `수정 ${a.turns}회`) }} · {{ when(a.updated_at) }}
          </span>
        </div>
        <button class="cl-del" title="삭제" @click.stop="pending = a">×</button>
      </li>
    </ul>
    <div v-if="pending" class="cl-confirm" @click.self="pending = null">
      <div class="cl-confirm-card">
        <p>«{{ pending.name }}» 의 코드를 지웁니다. 되돌릴 수 없습니다.</p>
        <div class="cl-actions">
          <button @click="pending = null">취소</button>
          <button class="danger" @click="remove">삭제</button>
        </div>
      </div>
    </div>
  </section>
  <AgentList />
  </div>
</template>

<style scoped>
.cl { margin-top: 22px; }
.cl-head { margin: 0 0 8px; font-size: 11px; font-weight: 600; letter-spacing: 0.08em; color: var(--bd-fg-mute); }
.cl-head span { font-weight: 400; margin-left: 4px; }
.cl-list { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 12px; }
.cl-card { display: flex; align-items: center; gap: 8px; padding: 14px 16px; border-radius: 8px; cursor: pointer;
  background: var(--bd-panel); border: 1px solid var(--bd-line); }
.cl-card:hover { border-color: var(--accent-line); background: var(--bd-surface); }
.cl-main { display: flex; flex-direction: column; gap: 4px; flex: 1; min-width: 0; }
.cl-name { font-size: 13px; color: var(--bd-fg); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.cl-meta { font-size: 10px; color: var(--bd-fg-mute); }
.cl-badge { font-weight: 600; font-size: 9px; padding: 0 5px; margin-right: 3px; border-radius: 4px; background: var(--accent-soft); color: var(--og-accent); }
.cl-del { width: 22px; height: 22px; background: transparent; border: 0; color: var(--bd-fg-faint); cursor: pointer; font-size: 16px; }
.cl-del:hover { color: var(--bd-danger); }
.cl-confirm { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.5); display: flex; align-items: center; justify-content: center; z-index: 60; }
.cl-confirm-card { padding: 20px; border-radius: 8px; background: var(--bd-panel); border: 1px solid var(--bd-line-2); }
.cl-confirm-card p { margin: 0 0 14px; font-size: 12px; color: var(--bd-fg-2); }
.cl-actions { display: flex; justify-content: flex-end; gap: 8px; }
.cl-actions button { font-size: 12px; padding: 6px 12px; border-radius: 5px; cursor: pointer; border: 1px solid var(--bd-line-2); background: var(--bd-raised); color: var(--bd-fg-2); }
.cl-actions button.danger { color: var(--bd-danger); }
</style>
