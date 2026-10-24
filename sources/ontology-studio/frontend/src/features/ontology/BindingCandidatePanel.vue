<template>
  <!--
    Review surface for strategy 1. The evidence is the point: a reviewer handed a
    bare score cannot judge whether a table really holds an entity's rows, so
    every candidate shows which columns matched and which properties did not.

    `needs_review` and `conflict` rows have no default selection on purpose —
    picking one silently would make a class denote the wrong population.
  -->
  <section class="ds-panel">
    <header class="ds-panel-head">
      <h3 class="ds-panel-title">문서 엔티티 → 데이터소스 역바인딩</h3>
      <div class="ds-panel-actions">
        <select v-model="target" class="build-brief-select" :disabled="busy">
          <option v-for="t in targets" :key="t.key" :value="t.key">
            {{ t.datasource }} / {{ t.schema }}
          </option>
        </select>
        <button type="button" class="ds-btn" :disabled="busy || !target" @click="onPreview">
          미리보기
        </button>
        <button
          type="button"
          class="ds-btn primary"
          :disabled="busy || !report"
          @click="onApply"
        >확정 바인딩</button>
      </div>
    </header>

    <p v-if="message" class="ds-message" :class="{ error: isError }">{{ message }}</p>

    <div v-if="report" class="ds-panel-body">
      <div class="brief-shortcut-counts">
        자동 {{ report.counts.auto }} ·
        검토필요 {{ report.counts.needs_review }} ·
        충돌 {{ report.counts.conflict }} ·
        매칭없음 {{ report.counts.no_match }}
      </div>

      <div class="ds-table-scroll">
        <table class="ds-table">
          <thead>
            <tr>
              <th>엔티티</th><th>판정</th><th>테이블</th><th>점수</th><th>근거</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="m in report.matches" :key="m.entity">
              <td>{{ m.entity }}</td>
              <td>
                <span class="verdict-badge" :class="`verdict-${m.verdict}`">
                  {{ verdictLabel(m.verdict) }}
                </span>
              </td>
              <td>
                <!-- Ambiguous rows start unselected: confirming is a decision. -->
                <select
                  v-if="needsChoice(m)"
                  v-model="choices[m.entity]"
                  class="build-brief-select"
                >
                  <option value="">선택하세요</option>
                  <option v-for="c in m.candidates" :key="c.table" :value="c.table">
                    {{ c.table }} ({{ c.score }})
                  </option>
                </select>
                <span v-else class="ds-col-name">{{ m.candidates[0]?.table || '—' }}</span>
              </td>
              <td>{{ m.candidates[0]?.score ?? '—' }}</td>
              <td class="candidate-evidence">
                <template v-if="m.candidates[0]">
                  <span class="evidence-matched">
                    일치 {{ m.candidates[0].evidence.matched_columns.length }}:
                    {{ matchedColumns(m.candidates[0]) }}
                  </span>
                  <span
                    v-if="m.candidates[0].evidence.unmatched_properties.length"
                    class="evidence-unmatched"
                  >
                    미일치: {{ m.candidates[0].evidence.unmatched_properties.join(', ') }}
                  </span>
                </template>
                <span v-else>—</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- Entities with no table are kept, not deleted: the document defined
           them, and data availability does not get to prune the domain. -->
      <p v-if="report.unbound_entities.length" class="brief-step-note">
        데이터소스가 없는 엔티티 {{ report.unbound_entities.length }}개는 미바인딩으로
        온톨로지에 남습니다 — {{ report.unbound_entities.join(', ') }}
      </p>
      <p v-if="report.uncovered_tables.length" class="brief-step-note">
        문서가 덮지 못한 테이블 {{ report.uncovered_tables.length }}개:
        {{ report.uncovered_tables.map((t) => t.table).join(', ') }}
      </p>
      <p v-for="c in report.conflicts" :key="c.table" class="ds-message error">
        충돌 — 테이블 {{ c.table }} 을 {{ c.entities.join(', ') }} 가 함께 지목했습니다.
        어느 쪽인지 고르지 않으면 바인딩하지 않습니다.
      </p>
    </div>
  </section>
</template>

<script setup>
import { reactive, ref, watch } from 'vue'

const props = defineProps({
  schemaId: { type: String, required: true },
  targets: { type: Array, default: () => [] },
  reverseBindPreview: { type: Function, default: null },
  reverseBindApply: { type: Function, default: null },
})

const VERDICT_LABELS = {
  auto: '자동',
  needs_review: '검토필요',
  conflict: '충돌',
  no_match: '매칭없음',
}

const target = ref('')
const report = ref(null)
const busy = ref(false)
const message = ref('')
const isError = ref(false)
const choices = reactive({})

watch(
  () => props.targets,
  (targets) => {
    if (!targets.some((t) => t.key === target.value)) {
      target.value = targets[0]?.key || ''
      report.value = null
    }
  },
  { immediate: true, deep: true },
)

function verdictLabel(verdict) {
  return VERDICT_LABELS[verdict] || verdict
}

function needsChoice(match) {
  return (
    (match.verdict === 'needs_review' || match.verdict === 'conflict') &&
    match.candidates.length > 0
  )
}

function matchedColumns(candidate) {
  const columns = candidate.evidence.matched_columns.map((c) => c.column)
  return columns.slice(0, 4).join(', ') + (columns.length > 4 ? ' …' : '')
}

function currentTarget() {
  return props.targets.find((t) => t.key === target.value) || null
}

async function onPreview() {
  const selected = currentTarget()
  if (!selected || !props.reverseBindPreview) return
  busy.value = true
  message.value = ''
  isError.value = false
  try {
    const data = await props.reverseBindPreview(
      props.schemaId, selected.datasource, selected.schema,
    )
    if (data.status !== 'ok') {
      isError.value = true
      message.value = data.error || '미리보기에 실패했습니다.'
      report.value = null
      return
    }
    report.value = data
    Object.keys(choices).forEach((key) => delete choices[key])
    message.value = '미리보기입니다. 아직 저장되지 않았습니다.'
  } catch (err) {
    isError.value = true
    message.value = String(err)
  } finally {
    busy.value = false
  }
}

async function onApply() {
  const selected = currentTarget()
  if (!selected || !props.reverseBindApply) return
  busy.value = true
  message.value = ''
  isError.value = false
  try {
    // Only explicitly chosen tables are sent; everything else relies on the
    // `auto` verdict, so an ambiguous match can never slip through unconfirmed.
    const bindings = Object.entries(choices)
      .filter(([, table]) => Boolean(table))
      .map(([entity, table]) => ({ entity, table }))
    const data = await props.reverseBindApply(
      props.schemaId, selected.datasource, selected.schema, bindings, true,
    )
    if (data.status !== 'ok') {
      isError.value = true
      message.value = data.error || '바인딩에 실패했습니다.'
      return
    }
    const skipped = data.skipped?.length || 0
    message.value =
      `바인딩 ${data.counts.bound}개 완료.` +
      (skipped ? ` 확인이 필요해 건너뛴 항목 ${skipped}개.` : '') +
      (data.counts.unbound ? ` 미바인딩 ${data.counts.unbound}개는 그대로 남습니다.` : '')
    await onPreview()
  } catch (err) {
    isError.value = true
    message.value = String(err)
  } finally {
    busy.value = false
  }
}
</script>
