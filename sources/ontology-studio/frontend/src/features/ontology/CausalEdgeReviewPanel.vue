<template>
  <!--
    Review surface for strategy 2. Everything here is a HYPOTHESIS: Granger tests
    cannot separate reverse causation from a common cause, so nothing becomes a
    relationship until a person approves it. That is why "관계로 승격" only acts on
    approved rows, and why direction can be reversed rather than only accepted or
    rejected.
  -->
  <section class="ds-panel">
    <header class="ds-panel-head">
      <h3 class="ds-panel-title">
        인과 가설 검토
        <span class="brief-shortcut-badge hypothesis-badge">가설</span>
      </h3>
      <div class="ds-panel-actions">
        <select v-model="target" class="build-brief-select" :disabled="busy">
          <option v-for="t in targets" :key="t.key" :value="t.key">
            {{ t.datasource }} / {{ t.schema }}
          </option>
        </select>
        <button type="button" class="ds-btn" :disabled="busy || !target" @click="onDiscover">
          발견 실행
        </button>
        <button
          type="button"
          class="ds-btn primary"
          :disabled="busy || !approvedCount"
          @click="onPromote"
        >관계로 승격 ({{ approvedCount }})</button>
      </div>
    </header>

    <p class="brief-step-note">
      통계는 역인과와 공통원인을 가리지 못합니다. 승인한 것만 관계가 되고, 방향이
      반대라고 판단되면 반전할 수 있습니다. 거부한 가설은 재실행해도 되살아나지 않습니다.
    </p>

    <p v-if="message" class="ds-message" :class="{ error: isError }">{{ message }}</p>

    <!-- A precondition shortfall is a verdict, not an error: it says what is
         missing and by how much, and produces no edges at all. -->
    <div v-if="shortfall" class="ds-message">
      {{ shortfall.detail }}
    </div>

    <div v-if="summary" class="brief-shortcut-counts">
      분석 행 {{ summary.rows_analyzed }} ·
      검정 {{ summary.tests_performed }}회 ·
      보정 {{ summary.correction }}
      <span v-if="summary.truncated" class="evidence-unmatched">
        · 표본이 상한에 걸려 잘렸습니다 (통계가 편향될 수 있음)
      </span>
      <span v-if="summary.preserved_decisions">
        · 기존 판정 {{ summary.preserved_decisions }}건 보존
      </span>
    </div>

    <div v-if="rows.length" class="ds-table-scroll">
      <table class="ds-table">
        <thead>
          <tr>
            <th>원인</th><th>결과</th><th>방법</th><th>시차</th>
            <th>강도</th><th>p(보정)</th><th>판정</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in rows" :key="rowKey(row)">
            <td class="ds-col-name">{{ row.source_class }}.{{ row.source_field }}</td>
            <td class="ds-col-name">{{ row.target_class }}.{{ row.target_field }}</td>
            <td>{{ row.method }}</td>
            <td>{{ row.lag }}</td>
            <td>{{ row.strength }}</td>
            <td>
              {{ row.p_value_adjusted }}
              <!--
                `significant` is the stored verdict, not a comparison done here:
                the FDR threshold the edge was judged against is not on the row.
                Reading a missing field as "insignificant" labelled every edge
                그렇지 않음, including ones at p_adj 0.
              -->
              <span v-if="row.significant === false" class="evidence-unmatched">
                (유의하지 않음)
              </span>
            </td>
            <td class="decision-cell">
              <button
                v-for="option in DECISIONS"
                :key="option.key"
                type="button"
                class="ds-btn decision-btn"
                :class="{ active: row.decision === option.key }"
                :disabled="busy"
                @click="onDecide(row, option.key)"
              >{{ option.label }}</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<script setup>
import { computed, ref, watch } from 'vue'

const props = defineProps({
  schemaId: { type: String, required: true },
  targets: { type: Array, default: () => [] },
  intent: { type: String, default: '' },
  causalDiscover: { type: Function, default: null },
  causalHypotheses: { type: Function, default: null },
  causalDecide: { type: Function, default: null },
  causalApply: { type: Function, default: null },
})

const DECISIONS = [
  { key: 'approved', label: '승인' },
  { key: 'rejected', label: '거부' },
  { key: 'reversed', label: '방향반전' },
]

const target = ref('')
const rows = ref([])
const summary = ref(null)
const shortfall = ref(null)
const busy = ref(false)
const message = ref('')
const isError = ref(false)

const approvedCount = computed(
  () => rows.value.filter((r) => r.decision === 'approved' || r.decision === 'reversed').length,
)

watch(
  () => props.targets,
  (targets) => {
    if (!targets.some((t) => t.key === target.value)) {
      target.value = targets[0]?.key || ''
    }
  },
  { immediate: true, deep: true },
)

function rowKey(row) {
  return [
    row.source_class, row.source_field,
    row.target_class, row.target_field, row.lag,
  ].join('|')
}

function currentTarget() {
  return props.targets.find((t) => t.key === target.value) || null
}

async function reload() {
  if (!props.causalHypotheses) return
  rows.value = await props.causalHypotheses(props.schemaId)
}

async function onDiscover() {
  const selected = currentTarget()
  if (!selected || !props.causalDiscover) return
  busy.value = true
  message.value = ''
  isError.value = false
  shortfall.value = null
  try {
    const data = await props.causalDiscover(props.schemaId, {
      datasource: selected.datasource,
      source_schema: selected.schema,
      intent: props.intent,
      max_lag: 2,
    })
    if (!data.ok) {
      // Not an error path: preconditions failing is a legitimate outcome and the
      // reason is what the user acts on.
      shortfall.value = data
      summary.value = null
      rows.value = []
      return
    }
    summary.value = data
    await reload()
    message.value = `가설 ${rows.value.length}건. 승인 전에는 관계가 되지 않습니다.`
  } catch (err) {
    isError.value = true
    message.value = String(err)
  } finally {
    busy.value = false
  }
}

async function onDecide(row, decision) {
  if (!props.causalDecide) return
  busy.value = true
  try {
    await props.causalDecide(props.schemaId, [{
      source_class: row.source_class,
      source_field: row.source_field,
      target_class: row.target_class,
      target_field: row.target_field,
      lag: row.lag,
      decision,
    }])
    await reload()
  } catch (err) {
    isError.value = true
    message.value = String(err)
  } finally {
    busy.value = false
  }
}

async function onPromote() {
  if (!props.causalApply) return
  busy.value = true
  message.value = ''
  isError.value = false
  try {
    const data = await props.causalApply(props.schemaId)
    message.value =
      `관계 ${data.promoted_count}개 승격.` +
      (data.skipped_pending ? ` 미검토 ${data.skipped_pending}건은 그대로입니다.` : '')
    await reload()
  } catch (err) {
    isError.value = true
    message.value = String(err)
  } finally {
    busy.value = false
  }
}

watch(() => props.schemaId, reload, { immediate: true })
</script>
