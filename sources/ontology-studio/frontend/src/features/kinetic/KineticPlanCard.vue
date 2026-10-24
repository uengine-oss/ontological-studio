<template>
  <div class="kplan" :class="`kplan-${plan?.status || 'loading'}`" data-testid="kinetic-plan-card">
    <div class="kplan-head">
      <span class="kplan-title">{{ plan ? '실행 계획' : (runId && !planId ? '실행 결과' : '실행 계획') }}</span>
      <code v-if="plan" class="kplan-id">{{ plan.class }}.{{ plan.action }}</code>
      <span v-if="plan" class="kplan-badge" :class="`st-${plan.status}`">
        {{ PLAN_STATUS_LABEL[plan.status] || plan.status }}
      </span>
      <span class="kplan-spacer"></span>
      <button type="button" class="ds-btn-inline" :disabled="busy" @click="reload">새로고침</button>
    </div>

    <p v-if="error" class="ds-message error">{{ error }}</p>
    <p v-if="!plan && !run && !error" class="kplan-meta">불러오는 중…</p>

    <template v-if="plan">
      <div class="kplan-meta">
        허용 <b>{{ plan.allowed?.length || 0 }}</b>건 · 거부 <b>{{ plan.denied?.length || 0 }}</b>건
        <template v-if="plan.requires_approval"> · <b class="kplan-warn">사람 승인 필요</b></template>
        <template v-if="plan.expires_at"> · 만료 {{ formatTime(plan.expires_at) }}</template>
        <template v-if="plan.actor_sub"> · 작성 {{ plan.actor_sub }}</template>
      </div>

      <div v-if="rows.length" class="ds-table-scroll kplan-table-wrap">
        <table class="ds-table">
          <thead>
            <tr><th>구분</th><th>대상 키</th><th v-for="c in propColumns" :key="c">{{ c }}</th><th>사유</th></tr>
          </thead>
          <tbody>
            <tr v-for="row in rows" :key="row.kind + row.key" :class="row.kind === 'denied' ? 'kplan-denied' : ''">
              <td>{{ row.kind === 'allowed' ? '허용' : '거부' }}</td>
              <td><code>{{ row.key }}</code></td>
              <td v-for="c in propColumns" :key="c">{{ formatCell(row.props?.[c]) }}</td>
              <td>{{ row.reason || '' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-if="truncatedRows" class="ds-hint">상위 {{ MAX_ROWS }}건만 표시합니다.</p>

      <details v-if="plan.preview?.length" class="kplan-preview">
        <summary>호출 미리보기 ({{ plan.preview.length }}건)</summary>
        <pre>{{ JSON.stringify(plan.preview[0], null, 2) }}</pre>
      </details>

      <div class="kplan-actions">
        <template v-if="plan.status === 'awaiting_approval'">
          <input v-model="note" type="text" class="kplan-note" placeholder="승인 메모 (선택)" />
          <button type="button" class="ds-btn primary" :disabled="busy" data-testid="kinetic-approve"
                  @click="approve">승인</button>
        </template>
        <button
          v-if="canExecute"
          type="button"
          class="ds-btn primary"
          :disabled="busy"
          data-testid="kinetic-execute"
          @click="execute"
        >실행 ({{ plan.allowed?.length || 0 }}건)</button>
        <span v-else-if="executableStatus && !ownPlan" class="ds-hint">
          에이전트가 만든 계획입니다. {{ plan.status === 'approved' ? '승인되었습니다 — ' : '' }}대화에서
          “실행해”라고 요청하면 에이전트가 실행합니다.
        </span>
      </div>
      <p v-if="plan.status === 'awaiting_approval' && identity && !isApprover" class="ds-hint">
        현재 스튜디오 신원({{ identity.sub || '미설정' }})에 kinetic_approver 역할이 없어 승인이 거부될 수 있습니다.
      </p>
    </template>

    <div v-if="run" class="kplan-run" data-testid="kinetic-run">
      <div class="kplan-meta">
        실행 <code>{{ run.id }}</code> ·
        <span class="kplan-badge" :class="`run-${run.status}`" data-testid="kinetic-run-status">{{ RUN_STATUS_LABEL[run.status] || run.status }}</span>
        <template v-if="run.status === 'running'"> · 상태 확인 중…</template>
        <template v-if="autoCompensatedCount"> · <b class="kplan-warn">자동 보상 {{ autoCompensatedCount }}건</b></template>
      </div>
      <div v-if="run.targets?.length" class="ds-table-scroll kplan-table-wrap">
        <table class="ds-table">
          <thead><tr><th>대상 키</th><th>결과</th><th v-if="hasSteps">단계</th><th>HTTP</th><th>시도</th><th>오류</th></tr></thead>
          <tbody>
            <tr v-for="t in run.targets" :key="t.key" :class="t.status !== 'succeeded' ? 'kplan-denied' : ''">
              <td><code>{{ t.key }}</code></td>
              <td>
                <span class="kplan-tstatus" :class="`t-${t.status}`">{{ TARGET_STATUS_LABEL[t.status] || t.status }}</span>
                <span v-if="t.status === 'compensated' && isAutoCompensated(t)" class="kplan-auto" title="뒤 단계가 실패해 앞 단계들을 역순으로 되돌렸습니다">자동 보상</span>
                <span v-else-if="t.status === 'compensated'" class="kplan-auto" title="사용자 취소로 되돌렸습니다">취소</span>
              </td>
              <td v-if="hasSteps">
                <span class="kplan-steps" data-testid="kinetic-step-chips">
                  <span
                    v-for="st in t.steps || []"
                    :key="st.name"
                    class="kplan-step"
                    :class="[`s-${st.status}`, st.compensation && st.compensation.status !== 'none' ? `c-${st.compensation.status}` : '']"
                    :title="stepTitle(st)"
                  >{{ stepLabel(st) }} {{ STEP_MARK[st.status] || '·' }}<template v-if="st.compensation?.status === 'succeeded'"> ↺</template><template v-else-if="st.compensation?.status === 'failed'"> ⚠</template></span>
                </span>
              </td>
              <td>{{ t.http_status ?? '' }}</td>
              <td>{{ t.attempts ?? '' }}</td>
              <td>{{ t.error || '' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-if="hasSteps" class="ds-hint">✓ 성공 · ✗ 실패 · – 건너뜀 · ↺ 보상(되돌림) 완료 · ⚠ 보상 실패</p>

      <div v-if="run.cancel" class="kplan-meta">
        취소 요청 — {{ run.cancel.actor_sub || '?' }}<template v-if="run.cancel.reason"> · 사유 “{{ run.cancel.reason }}”</template><template v-if="run.cancel.at"> · {{ formatTime(run.cancel.at) }}</template>
      </div>

      <div v-if="compensations.length" class="kplan-comp" data-testid="kinetic-compensations">
        <div class="kplan-subtitle">보상 이력 (호출 순서)</div>
        <div class="ds-table-scroll kplan-table-wrap">
          <table class="ds-table">
            <thead><tr><th>#</th><th>시각</th><th>대상</th><th>단계</th><th>시스템</th><th>결과</th><th>계기</th></tr></thead>
            <tbody>
              <tr v-for="c in compensations" :key="c.seq" :class="c.status !== 'succeeded' ? 'kplan-denied' : ''">
                <td>{{ c.seq }}</td>
                <td>{{ formatTime(c.at) }}</td>
                <td><code>{{ c.target_key }}</code></td>
                <td>{{ c.step }}</td>
                <td>{{ c.system }}<template v-if="c.operation_id"> · <code>{{ c.operation_id }}</code></template></td>
                <td>{{ COMPENSATION_STATUS_LABEL[c.status] || c.status }}<template v-if="c.http_status"> ({{ c.http_status }})</template></td>
                <td>{{ COMPENSATION_TRIGGER_LABEL[c.trigger] || c.trigger }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div v-if="canCompensate" class="kplan-actions">
        <input v-model="cancelReason" type="text" class="kplan-note" placeholder="취소 사유 (선택)" />
        <button type="button" class="ds-btn danger" :disabled="busy" data-testid="kinetic-compensate"
                @click="compensate">취소(보상)</button>
        <span class="ds-hint">성공한 대상을 역순으로 되돌립니다. 승인은 필요 없습니다.</span>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  COMPENSATION_STATUS_LABEL,
  COMPENSATION_TRIGGER_LABEL,
  PLAN_STATUS_LABEL,
  RUN_STATUS_LABEL,
  TARGET_STATUS_LABEL,
  roleErrorMessage,
  useKineticApi,
} from './useKineticApi.js'

const STEP_MARK = { succeeded: '✓', failed: '✗', skipped: '–', pending: '…' }

const MAX_ROWS = 50
const POLL_MS = 1500

const props = defineProps({
  planId: { type: String, default: '' },
  // 이미 손에 든 plan (dry-run 직후). 있으면 다시 받지 않는다.
  initialPlan: { type: Object, default: null },
  runId: { type: String, default: '' },
  // 같은 run 의 새 소식(실행 → 취소 등). 바뀌면 run 을 다시 읽는다.
  runStatus: { type: String, default: '' },
  apiBase: { type: String, default: undefined },
})

const api = useKineticApi(props.apiBase)
const plan = ref(props.initialPlan)
const run = ref(null)
const error = ref('')
const busy = ref(false)
const note = ref('')
const cancelReason = ref('')
const identity = ref(null)
let pollTimer = null

const effectivePlanId = computed(() => plan.value?.id || props.planId)
const ownPlan = computed(() =>
  Boolean(plan.value && identity.value?.sub && plan.value.actor_sub === identity.value.sub)
)
const isApprover = computed(() => (identity.value?.roles || []).includes('kinetic_approver'))
const executableStatus = computed(() =>
  Boolean(plan.value) && (
    plan.value.status === 'approved' ||
    (plan.value.status === 'planned' && !plan.value.requires_approval)
  ) && (plan.value.allowed?.length || 0) > 0
)
// 실행은 plan 작성자만 할 수 있다 (계약 §3). 화면의 신원이 작성자일 때만 버튼을 준다 —
// 에이전트가 만든 plan 은 에이전트가 실행한다.
const canExecute = computed(() => executableStatus.value && ownPlan.value && !run.value)

const hasSteps = computed(() => (run.value?.targets || []).some((t) => (t.steps || []).length > 1))
const compensations = computed(() =>
  [...(run.value?.compensations || [])].sort((a, b) => (a.seq ?? 0) - (b.seq ?? 0))
)
function isAutoCompensated(target) {
  if (target.compensated_by) return target.compensated_by === 'auto'
  return compensations.value.some((c) => c.target_key === target.key && c.trigger === 'auto')
}
const autoCompensatedCount = computed(() =>
  (run.value?.targets || []).filter((t) => t.status === 'compensated' && isAutoCompensated(t)).length
)
// 취소(보상)는 plan 작성자 또는 approver (계약 §1.3). 화면의 신원이 그 중 하나일 때만 버튼을 준다 —
// 에이전트가 실행한 run 은 approver 신원으로 화면에서 취소하거나, 대화로 "취소해" 하면 에이전트가 한다.
const canCompensate = computed(() => {
  const r = run.value
  if (!r || !['succeeded', 'partial'].includes(r.status)) return false
  if (!(r.targets || []).some((t) => t.status === 'succeeded')) return false
  const sub = identity.value?.sub
  const owner = plan.value?.actor_sub || r.actor_sub
  return Boolean((sub && owner && owner === sub) || isApprover.value)
})

function stepLabel(step) {
  return step.system ? step.system.replace(/^mock-/, '').toUpperCase() : (step.title || step.name)
}
function stepTitle(step) {
  const parts = [`${step.title || step.name} (${step.system || ''})`, `결과: ${step.status}`]
  if (step.http_status) parts.push(`HTTP ${step.http_status}`)
  if (step.error) parts.push(step.error)
  if (step.compensation) parts.push(`보상: ${COMPENSATION_STATUS_LABEL[step.compensation.status] || step.compensation.status}`)
  return parts.join(' · ')
}

const allRows = computed(() => {
  if (!plan.value) return []
  return [
    ...(plan.value.allowed || []).map((t) => ({ kind: 'allowed', ...t })),
    ...(plan.value.denied || []).map((t) => ({ kind: 'denied', ...t })),
  ]
})
const rows = computed(() => allRows.value.slice(0, MAX_ROWS))
const truncatedRows = computed(() => allRows.value.length > MAX_ROWS)
const propColumns = computed(() => {
  const seen = []
  for (const row of rows.value) {
    for (const key of Object.keys(row.props || {})) {
      if (!seen.includes(key) && key !== '$key') seen.push(key)
      if (seen.length >= 3) return seen
    }
  }
  return seen
})

function formatCell(value) {
  if (value === null || value === undefined) return ''
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

function formatTime(value) {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleTimeString()
}

async function loadPlan() {
  if (!effectivePlanId.value) return
  plan.value = await api.getPlan(effectivePlanId.value)
}

async function loadRun(id) {
  run.value = await api.getRun(id)
  schedulePoll()
}

function schedulePoll() {
  clearTimeout(pollTimer)
  if (run.value?.status === 'running') {
    pollTimer = setTimeout(async () => {
      try {
        await loadRun(run.value.id)
      } catch (e) {
        error.value = e.message
      }
    }, POLL_MS)
  } else if (run.value && plan.value && plan.value.status !== 'executed') {
    // 실행이 끝나면 plan 상태(executed)도 다시 읽는다.
    loadPlan().catch(() => {})
  }
}

async function reload() {
  busy.value = true
  error.value = ''
  try {
    await loadPlan()
    const id = run.value?.id || props.runId
    if (id) await loadRun(id)
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}

async function approve() {
  busy.value = true
  error.value = ''
  try {
    plan.value = await api.approvePlan(effectivePlanId.value, note.value.trim())
  } catch (e) {
    error.value = e.code === 'forbidden'
      ? `승인 권한이 없습니다 (kinetic_approver 역할 필요): ${e.message}`
      : e.message
  } finally {
    busy.value = false
  }
}

async function execute() {
  busy.value = true
  error.value = ''
  try {
    run.value = await api.executePlan(effectivePlanId.value)
    schedulePoll()
  } catch (e) {
    error.value = e.message
    if (e.code === 'plan_expired') await loadPlan().catch(() => {})
  } finally {
    busy.value = false
  }
}

watch(() => props.runId, (id) => {
  if (id && id !== run.value?.id) loadRun(id).catch((e) => { error.value = e.message })
})
watch(() => props.runStatus, () => {
  const id = run.value?.id || props.runId
  if (id) loadRun(id).catch((e) => { error.value = e.message })
})

async function compensate() {
  const id = run.value?.id
  if (!id) return
  if (!window.confirm('이 실행을 취소할까요? 성공한 대상의 단계를 역순으로 되돌립니다.')) return
  busy.value = true
  error.value = ''
  try {
    run.value = await api.compensateRun(id, cancelReason.value.trim())
    schedulePoll()
  } catch (e) {
    error.value = roleErrorMessage(e, 'kinetic_approver(또는 plan 작성자)')
  } finally {
    busy.value = false
  }
}

onMounted(async () => {
  api.health().then((h) => { identity.value = h.identity || null }).catch(() => {})
  try {
    if (!plan.value && props.planId) await loadPlan()
    if (props.runId) await loadRun(props.runId)
  } catch (e) {
    error.value = e.message
  }
})

onUnmounted(() => clearTimeout(pollTimer))
</script>

<style scoped>
.kplan {
  margin: 10px 0;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-left: 3px solid var(--accent);
  border-radius: 10px;
  background: var(--surface);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.kplan-awaiting_approval { border-left-color: var(--yellow); }
.kplan-executed { border-left-color: var(--green); }
.kplan-expired,
.kplan-rejected { border-left-color: #d1242f; }
.kplan-head {
  display: flex;
  align-items: center;
  gap: 8px;
}
.kplan-title {
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.02em;
  opacity: 0.8;
}
.kplan-id { font-size: 0.76rem; }
.kplan-spacer { flex: 1; }
.kplan-badge {
  font-size: 0.7rem;
  padding: 1px 8px;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--surface2);
}
.kplan-badge.st-awaiting_approval { color: var(--yellow); border-color: var(--yellow); }
.kplan-badge.st-approved,
.kplan-badge.st-executed,
.kplan-badge.run-succeeded { color: var(--green); border-color: var(--green); }
.kplan-badge.st-expired,
.kplan-badge.st-rejected,
.kplan-badge.run-failed,
.kplan-badge.run-partial { color: #d1242f; border-color: #d1242f; }
.kplan-badge.run-compensated,
.kplan-badge.run-partially_compensated { color: var(--yellow); border-color: var(--yellow); }
.kplan-tstatus.t-dead { color: #d1242f; font-weight: 600; }
.kplan-auto {
  margin-left: 4px;
  font-size: 0.66rem;
  padding: 0 5px;
  border-radius: 8px;
  border: 1px solid var(--yellow);
  color: var(--yellow);
}
.kplan-steps { display: inline-flex; gap: 3px; flex-wrap: wrap; }
.kplan-step {
  font-size: 0.68rem;
  padding: 0 6px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--surface2);
  white-space: nowrap;
}
.kplan-step.s-succeeded { color: var(--green); border-color: var(--green); }
.kplan-step.s-failed { color: #d1242f; border-color: #d1242f; }
.kplan-step.s-skipped,
.kplan-step.s-pending { color: var(--text-muted); }
.kplan-step.c-succeeded { color: var(--yellow); border-color: var(--yellow); }
.kplan-step.c-failed { color: #d1242f; border-style: dashed; }
.kplan-subtitle { font-size: 0.74rem; font-weight: 700; opacity: 0.8; }
.kplan-comp { display: flex; flex-direction: column; gap: 4px; }
.kplan-meta {
  font-size: 0.78rem;
  color: var(--text-muted);
}
.kplan-warn { color: var(--yellow); }
.kplan-table-wrap { max-height: 260px; overflow: auto; }
.kplan-denied td { color: var(--text-muted); }
.kplan-preview summary {
  font-size: 0.74rem;
  cursor: pointer;
  color: var(--text-muted);
}
.kplan-preview pre {
  font-size: 0.72rem;
  max-height: 200px;
  overflow: auto;
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 6px 8px;
}
.kplan-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.kplan-note {
  flex: 1;
  min-width: 140px;
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 5px;
  color: var(--text);
  font-size: 0.78rem;
  padding: 4px 7px;
}
.kplan-run {
  border-top: 1px dashed var(--border);
  padding-top: 8px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
</style>
