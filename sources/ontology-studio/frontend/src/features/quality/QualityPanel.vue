<template>
  <!--
    지식 품질 화면 (spec 013) — 여러 온톨로지의 검수를 모아 보는 곳.
    데이터는 여기서 넣지 않는다. 넣는 것은 온톨로지 구축(빌드 스킬)이고, 그 검수 단계가 남긴
    '사람이 판단할 것'을 구축 화면의 검수 탭과 이 화면이 같은 저장소에서 읽는다.
    점수·원인 코드 같은 세부는 '자세히 보기' 와 ⚙ 고급(전문가 화면)에만 있다.
  -->
  <div class="q-root" data-testid="quality-panel">
    <header class="q-bar">
      <h2 class="q-title">지식 품질</h2>
      <select v-model="schemaId" class="q-select" data-testid="quality-schema">
        <option value="" disabled>온톨로지 선택</option>
        <option v-for="s in schemas" :key="s.id" :value="s.id">{{ s.name }}</option>
      </select>
      <nav class="q-nav" role="tablist">
        <button v-for="v in VIEWS" :key="v.key" class="q-pill" role="tab" :class="{ active: view === v.key }"
                :data-testid="`quality-nav-${v.key}`" @click="view = v.key">
          <span aria-hidden="true">{{ v.icon }}</span> {{ v.label }}
          <span v-if="count(v.key)" class="q-badge" :class="v.key">{{ count(v.key) }}</span>
        </button>
      </nav>
      <div class="spacer"></div>
      <button class="q-pill ghost" :class="{ active: view === 'advanced' }" data-testid="quality-nav-advanced"
              title="점수·규칙·임베딩 모델 등 세부 화면" @click="view = 'advanced'">⚙ 고급</button>
    </header>

    <transition name="fade">
      <div v-if="toast.text" class="q-toast" :class="{ error: toast.error }" data-testid="quality-toast">
        {{ toast.text }}
      </div>
    </transition>

    <div v-if="!schemaId" class="q-empty">위에서 온톨로지를 고르세요.</div>
    <template v-else>
      <HomeView v-if="view === 'home'" :summary="summary" :schema="schema" @go="go" />
      <ReviewDeck v-else-if="view === 'review'" :api-base="apiBase" :schema-id="schemaId" :schema="schema"
                  :policy="summary.policy || {}" @notify="notify" @changed="refresh" @go="go" />
      <HoldView v-else-if="view === 'hold'" :api-base="apiBase" :schema-id="schemaId" :schema="schema"
                @notify="notify" @changed="refresh" @go="go" />
      <QualityExpertPanel v-else class="q-advanced" :api-base="apiBase" :schemas="schemas"
                          :initial-schema-id="schemaId" :session-id="sessionId" />
    </template>
  </div>
</template>

<script setup>
import { onMounted, ref, watch } from 'vue'
import HoldView from './HoldView.vue'
import HomeView from './HomeView.vue'
import QualityExpertPanel from './QualityExpertPanel.vue'
import ReviewDeck from './ReviewDeck.vue'
import { useQualityApi } from './useQualityApi'

const props = defineProps({
  apiBase: { type: String, default: '' },
  schemas: { type: Array, default: () => [] },
  initialSchemaId: { type: String, default: '' },
  sessionId: { type: String, default: '' },
})

const VIEWS = [
  { key: 'home', label: '한눈에', icon: '🏠' },
  { key: 'review', label: '확인하기', icon: '🙋' },
  { key: 'hold', label: '보류함', icon: '🗂️' },
]

const emit = defineEmits(['open-build'])
const { api } = useQualityApi(props.apiBase)

/** 데이터를 넣는 일은 온톨로지 구축 화면의 몫이다 — 그쪽으로 보낸다. */
function go(next) {
  if (next === 'build' || next === 'import') emit('open-build', schemaId.value)
  else view.value = next
}
const schemaId = ref(props.initialSchemaId || '')
const view = ref('home')
const schema = ref(null)
const summary = ref({})
const toast = ref({ text: '', error: false })
let toastTimer = null

function notify({ text, error = false }) {
  toast.value = { text, error }
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => { toast.value = { text: '', error: false } }, error ? 9000 : 6000)
}

function count(key) {
  if (key === 'review') return summary.value.totals?.pending || 0
  if (key === 'hold') return summary.value.dlq_open_total || 0
  return 0
}

async function refresh() {
  if (!schemaId.value) return
  try {
    const [s, sum] = await Promise.all([
      api(`/api/schemas/${encodeURIComponent(schemaId.value)}`),
      api(`/api/quality/summary?schema_id=${encodeURIComponent(schemaId.value)}`),
    ])
    schema.value = s
    summary.value = sum
  } catch (err) {
    notify({ text: `불러오기 실패: ${err.message}`, error: true })
  }
}

watch(schemaId, refresh)
watch(view, refresh)
watch(() => props.schemas, (list) => {
  if (!schemaId.value && list?.length) schemaId.value = list[0].id
}, { immediate: true })
onMounted(refresh)
</script>

<style scoped>
.q-root { display: flex; flex-direction: column; height: 100%; min-width: 0; background: var(--bg); color: var(--text); overflow: hidden; position: relative; }
.q-bar { display: flex; align-items: center; gap: 12px; padding: 12px 20px; border-bottom: 1px solid var(--border); flex-wrap: wrap; }
.q-title { font-size: 17px; margin: 0; }
.q-select { background: var(--surface); color: var(--text); border: 1px solid var(--border); border-radius: 8px; padding: 6px 10px; font: inherit; }
.q-nav { display: flex; gap: 6px; flex-wrap: wrap; }
.q-pill { display: inline-flex; align-items: center; gap: 6px; background: none; border: 1px solid transparent; color: var(--text-muted); padding: 7px 14px; border-radius: 999px; cursor: pointer; font: inherit; font-size: 14px; }
.q-pill:hover { background: var(--bg-hover); }
.q-pill.active { border-color: var(--border); background: var(--surface); color: var(--text); font-weight: 600; }
.q-pill.ghost { font-size: 13px; }
.q-badge { font-size: 12px; min-width: 20px; padding: 0 7px; border-radius: 10px; background: var(--yellow); color: var(--bg); font-weight: 700; text-align: center; }
.q-badge.hold { background: var(--purple); }
.spacer { flex: 1; }
.q-empty { padding: 48px; text-align: center; color: var(--text-muted); }
.q-toast { position: absolute; bottom: 28px; left: 50%; transform: translateX(-50%); z-index: 20; background: var(--surface); border: 1px solid var(--green); color: var(--text); padding: 10px 18px; border-radius: 10px; box-shadow: 0 6px 24px rgba(0, 0, 0, 0.25); font-size: 14px; max-width: 80%; }
.q-toast.error { border-color: var(--purple); }
.q-advanced { flex: 1; min-height: 0; }
.fade-enter-active, .fade-leave-active { transition: opacity 0.2s; }
.fade-enter-from, .fade-leave-to { opacity: 0; }
</style>
