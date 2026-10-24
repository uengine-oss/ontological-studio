<template>
  <!--
    구축 화면의 '검수' 탭. 빌드 스킬이 적재하며 남긴 것 중 사람이 판단할 것만 보여 준다.
    문서·표를 넣는 곳은 여기가 아니라 구축 대화다 — 여기서는 판단만 한다.
  -->
  <section class="br" data-testid="build-review">
    <header class="br-head">
      <select v-model="current" class="br-select" data-testid="build-review-schema" title="검수할 온톨로지">
        <option value="" disabled>온톨로지 선택</option>
        <option v-for="s in schemas" :key="s.id" :value="s.id">{{ s.name }}</option>
      </select>
      <p v-if="status" class="br-sum" data-testid="build-review-summary">
        지도에 <b>{{ status.in_graph }}</b>개 ·
        확인 필요 <b class="mid">{{ status.to_review }}</b> ·
        보류 <b class="bad">{{ status.held }}</b>
      </p>
    </header>
    <nav class="br-tabs">
      <button class="br-tab" :class="{ active: tab === 'review' }" data-testid="build-review-tab-review" @click="tab = 'review'">
        🙋 확인하기 <span v-if="status?.to_review" class="badge mid">{{ status.to_review }}</span></button>
      <button class="br-tab" :class="{ active: tab === 'hold' }" data-testid="build-review-tab-hold" @click="tab = 'hold'">
        🗂️ 보류함 <span v-if="status?.held" class="badge bad">{{ status.held }}</span></button>
    </nav>
    <transition name="fade">
      <div v-if="toast.text" class="br-toast" :class="{ error: toast.error }" data-testid="quality-toast">{{ toast.text }}</div>
    </transition>
    <div v-if="!current" class="br-empty">구축을 시작하면 이곳에 사람이 판단할 내용이 모입니다.</div>
    <div v-else class="br-body">
      <ReviewDeck v-if="tab === 'review'" :key="`r-${current}-${refreshKey}`" class="compact" :api-base="apiBase"
                  :schema-id="current" :schema="schema" :policy="policy" @notify="notify" @changed="refresh"
                  @go="(v) => (v === 'hold' ? (tab = 'hold') : null)" />
      <HoldView v-else :key="`h-${current}-${refreshKey}`" class="compact" :api-base="apiBase" :schema-id="current"
                :schema="schema" @notify="notify" @changed="refresh" @go="(v) => (v === 'review' ? (tab = 'review') : null)" />
    </div>
  </section>
</template>

<script setup>
import { onBeforeUnmount, ref, watch } from 'vue'
import HoldView from './HoldView.vue'
import ReviewDeck from './ReviewDeck.vue'
import { useQualityApi } from './useQualityApi'

const props = defineProps({
  apiBase: { type: String, default: '' },
  schemas: { type: Array, default: () => [] },
  schemaId: { type: String, default: '' },
  refreshKey: { type: Number, default: 0 },
})
const emit = defineEmits(['counts'])
const { api } = useQualityApi(props.apiBase)

const current = ref(props.schemaId || '')
const tab = ref('review')
const schema = ref(null)
const policy = ref({})
const status = ref(null)
const toast = ref({ text: '', error: false })
let timer = null

function notify({ text, error = false }) {
  toast.value = { text, error }
  clearTimeout(timer)
  timer = setTimeout(() => { toast.value = { text: '', error: false } }, error ? 9000 : 5000)
}

async function refresh() {
  if (!current.value) { status.value = null; emit('counts', null); return }
  try {
    const [s, st, pol] = await Promise.all([
      api(`/api/schemas/${encodeURIComponent(current.value)}`),
      api(`/api/quality/review-status?schema_id=${encodeURIComponent(current.value)}`),
      api(`/api/quality/policy/${encodeURIComponent(current.value)}`),
    ])
    schema.value = s
    status.value = st
    policy.value = pol.policy || {}
    emit('counts', st)
    if (!st.to_review && st.held && tab.value === 'review') tab.value = 'hold'
  } catch {
    status.value = null
  }
}

watch(() => props.schemaId, (id) => { if (id) current.value = id }, { immediate: true })
watch(current, refresh, { immediate: true })
watch(() => props.refreshKey, refresh)
onBeforeUnmount(() => clearTimeout(timer))
</script>

<style scoped>
.br { display: flex; flex-direction: column; height: 100%; min-height: 0; position: relative; background: var(--bg); color: var(--text); }
.br-head { display: flex; flex-wrap: wrap; gap: 8px 12px; align-items: center; padding: 10px 12px 6px; }
.br-select { background: var(--surface); color: var(--text); border: 1px solid var(--border); border-radius: 8px; padding: 5px 8px; font: inherit; font-size: 13px; max-width: 220px; }
.br-sum { margin: 0; font-size: 13px; color: var(--text-muted); }
.br-sum b { color: var(--text); }
.br-sum b.mid { color: var(--yellow); } .br-sum b.bad { color: var(--purple); }
.br-tabs { display: flex; gap: 6px; padding: 0 12px 8px; border-bottom: 1px solid var(--border); }
.br-tab { background: none; border: 1px solid transparent; border-radius: 999px; padding: 5px 12px; color: var(--text-muted); cursor: pointer; font: inherit; font-size: 13px; }
.br-tab.active { border-color: var(--border); background: var(--surface); color: var(--text); font-weight: 600; }
.badge { font-size: 11px; padding: 0 6px; border-radius: 9px; color: var(--bg); font-weight: 700; margin-left: 4px; }
.badge.mid { background: var(--yellow); } .badge.bad { background: var(--purple); }
.br-body { flex: 1; min-height: 0; overflow: auto; }
.br-body :deep(.deck), .br-body :deep(.hold) { padding: 12px 14px; max-width: none; }
.br-body :deep(.sentence) { font-size: 20px; }
.br-body :deep(.card) { padding: 16px 18px; }
.br-body :deep(.checkup) { flex-wrap: wrap; }
.br-empty { padding: 30px 16px; color: var(--text-muted); text-align: center; font-size: 14px; }
.br-toast { position: absolute; left: 12px; right: 12px; bottom: 14px; z-index: 5; background: var(--surface); border: 1px solid var(--green); border-radius: 10px; padding: 9px 14px; font-size: 13px; box-shadow: 0 6px 20px rgba(0, 0, 0, 0.25); }
.br-toast.error { border-color: var(--purple); }
.fade-enter-active, .fade-leave-active { transition: opacity 0.2s; }
.fade-enter-from, .fade-leave-to { opacity: 0; }
</style>
