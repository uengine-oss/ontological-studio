<template>
  <!--
    초안 상태를 **항상 보이는 자리**에 남긴다. 초안 바 자체가 조건부라, 그것이 안 그려질 때
    상태를 확인할 방법이 없었다 — 화면에서도, 자동 테스트에서도. 그래서 "왜 무반응인가" 를
    좁히는 데 오래 걸렸다. 값은 DOM 속성이라 사용자에게 보이지 않는다.
  -->
  <section class="build-brief-main" :data-brief-status="briefDraft?.status || 'none'">
    <div class="build-brief-content">
      <div class="build-brief-center">
<!--
          제품명과 모드 이름은 여기 두지 않는다. 레일에 브랜드가, 사이드바 머리에 모드
          이름이 이미 있어서 같은 말을 세 번 하게 된다. 첫 화면에서 가장 값어치 있는 것은
          이름이 아니라 **다음에 무엇을 해야 하는가**이므로, 곧바로 단계로 들어간다.
        -->

        <!-- ── Stepper ──────────────────────────────────────────────────── -->
        <nav class="brief-steps">
          <button
            v-for="s in STEPS"
            :key="s.no"
            type="button"
            class="brief-step"
            :class="{
              current: step === s.no,
              done: step !== s.no && isStepValid(s.no),
            }"
            :disabled="isStreaming"
            @click="step = s.no"
          >
            <span class="brief-step-no">
              <template v-if="step !== s.no && isStepValid(s.no)">✓</template>
              <template v-else>{{ s.no }}</template>
            </span>
            <span class="brief-step-text">
              <span class="brief-step-label">{{ s.label }}</span>
              <span class="brief-step-sub">{{ stepSummary(s.no) }}</span>
            </span>
          </button>
        </nav>

        <div class="build-brief-form">
          <!-- ── 1. 소스 ────────────────────────────────────────────────── -->
          <div v-if="step === 1" class="brief-step-body">
            <p class="brief-step-question">무엇을 근거로 온톨로지를 만들까요?</p>
            <p class="build-brief-subhint">
              문서와 데이터소스를 함께 쓸 수도 있습니다. 문서는 내용을 파싱해 인스턴스로
              적재하고, 데이터소스는 복제하지 않고 조회 시점에 데이터를 가져옵니다.
            </p>

            <div class="build-brief-field">
              <span>문서</span>
              <div
                class="build-upload-zone"
                :class="{ 'drag-active': dragOver }"
                @dragover.prevent="dragOver = true"
                @dragleave="dragOver = false"
                @drop.prevent="handleDrop"
                @click="docFileInput?.click()"
              >
                <input ref="docFileInput" type="file" hidden multiple @change="handleDocSelect" />
                <div v-if="!uploadedFiles.length" class="build-upload-placeholder">
                  + 파일 업로드 (드래그 앤 드롭 가능)
                </div>
                <div v-else class="build-upload-file-list">
                  <span v-for="f in uploadedFiles" :key="f.name" class="build-upload-chip">
                    {{ f.name }} <span class="build-upload-size">{{ f.size }}</span>
                  </span>
                  <span class="build-upload-add">+ 추가</span>
                </div>
              </div>
            </div>

            <div v-if="datasourceAvailable && datasources.length" class="build-brief-field">
              <span>데이터소스</span>
              <div class="datasource-picker">
                <div v-for="ds in datasources" :key="ds.name" class="datasource-picker-item">
                  <button
                    type="button"
                    class="datasource-chip"
                    :class="{ selected: isSelected(ds.name) }"
                    :disabled="isStreaming"
                    @click="onToggleDatasource(ds.name)"
                  >
                    {{ ds.display_name || ds.name }}
                    <span v-if="ds.engine" class="datasource-chip-engine">{{ ds.engine }}</span>
                  </button>
                  <div v-if="isSelected(ds.name)" class="datasource-schema-row">
                    <span
                      v-if="!(schemaOptions[ds.name] || []).length"
                      class="datasource-schema-empty"
                    >스키마를 불러오는 중...</span>
                    <button
                      v-for="sch in schemaOptions[ds.name] || []"
                      :key="`${ds.name}-${sch.name}`"
                      type="button"
                      class="datasource-schema-chip"
                      :class="{ selected: isSchemaSelected(ds.name, sch.name) }"
                      :disabled="isStreaming"
                      @click="$emit('toggle-datasource-schema', ds.name, sch.name)"
                    >
                      {{ sch.name }}
                      <span v-if="sch.table_count" class="datasource-chip-engine">{{ sch.table_count }}</span>
                    </button>
                  </div>
                </div>
              </div>
            </div>
            <!--
              등록 시스템 (spec 014). 인스턴스의 원천이 아니라 골든 커맨드의 액션이 부를 곳이다 —
              고르면 빌드 에이전트가 그 시스템의 API 를 먼저 탐색한다.
            -->
            <div v-if="registeredSystems.length" class="build-brief-field" data-testid="brief-systems">
              <span>시스템 (서비스)</span>
              <div class="datasource-picker">
                <div v-for="sys in registeredSystems" :key="sys.name" class="datasource-picker-item">
                  <button
                    type="button"
                    class="datasource-chip"
                    :class="{ active: selectedSystems.includes(sys.name) }"
                    :disabled="isStreaming"
                    :title="sys.description || sys.base_url"
                    @click="$emit('toggle-system', sys.name)"
                  >
                    {{ sys.name }}
                    <span class="datasource-chip-engine">API {{ sys.operations_count ?? '?' }}</span>
                  </button>
                </div>
              </div>
              <p class="build-brief-subhint">골든 커맨드를 실행할 액션이 이 시스템들의 API 를 부릅니다. 인스턴스는 문서·데이터소스에서 옵니다.</p>
            </div>

            <p v-else-if="!datasourceAvailable" class="brief-step-note">
              데이터 패브릭에 연결되지 않아 데이터소스를 선택할 수 없습니다. 문서만으로 진행합니다.
            </p>

            <!--
              The shortcut stays on this step on purpose: it exists to let a
              user skip straight to a build without ever filling in intent or
              Golden Questions, so it has to be reachable before step 3 asks
              for those. The recommendation card that used to sit here moved to
              step 3 -- see the note there for why.
            -->
            <div v-if="selectedSchemaTargets.length" class="brief-shortcut">
              <div class="brief-shortcut-head">
                <span class="brief-shortcut-title">테이블 구조로 바로 생성</span>
                <span class="brief-shortcut-badge">LLM 불필요</span>
              </div>
              <p class="brief-shortcut-desc">
                테이블이 이미 그대로 모델이면, 의도와 Golden Question 없이 바로 만들 수 있습니다.
                테이블→클래스, 컬럼→속성, 외래키→관계를 규칙대로 변환하며 같은 카탈로그는 항상
                같은 결과를 냅니다. 생성된 클래스는 가상 클래스로 바인딩되어 인제스천 없이 즉시
                조회됩니다.
              </p>
              <div class="brief-shortcut-actions">
                <select v-model="shortcutTarget" class="build-brief-select">
                  <option v-for="t in selectedSchemaTargets" :key="t.key" :value="t.key">
                    {{ t.datasource }} / {{ t.schema }}
                  </option>
                </select>
                <button
                  type="button"
                  class="ds-btn"
                  :disabled="isStreaming || shortcutBusy"
                  @click="onPreviewCatalog"
                >미리보기</button>
                <button
                  type="button"
                  class="ds-btn primary"
                  :disabled="isStreaming || shortcutBusy || !shortcutPlan"
                  @click="onGenerateCatalog"
                >이대로 생성</button>
              </div>

              <p v-if="shortcutMessage" class="ds-message" :class="{ error: shortcutError }">
                {{ shortcutMessage }}
              </p>

              <div v-if="shortcutPlan" class="brief-shortcut-plan">
                <div class="brief-shortcut-counts">
                  클래스 {{ shortcutPlan.counts.classes }} ·
                  관계 {{ shortcutPlan.counts.relationships }} ·
                  속성 {{ shortcutPlan.counts.properties }}
                </div>
                <div class="ds-table-scroll">
                  <table class="ds-table">
                    <thead>
                      <tr><th>클래스</th><th>테이블</th><th>속성</th><th>키</th></tr>
                    </thead>
                    <tbody>
                      <tr v-for="c in shortcutPlan.classes" :key="c.class_name">
                        <td>{{ c.class_name }}</td>
                        <td class="ds-col-name">{{ c.table }}</td>
                        <td>{{ c.column_map.length }}</td>
                        <td class="ds-col-name">{{ (c.key_columns || []).join(', ') || '—' }}</td>
                      </tr>
                    </tbody>
                  </table>
                </div>
                <div v-if="shortcutPlan.relationships.length" class="ds-table-scroll">
                  <table class="ds-table">
                    <thead><tr><th>관계</th><th>출발</th><th>도착</th></tr></thead>
                    <tbody>
                      <tr v-for="r in shortcutPlan.relationships" :key="r.name + r.from_class + r.to_class">
                        <td class="ds-col-name">{{ r.name }}</td>
                        <td>{{ r.from_class }}</td>
                        <td>{{ r.to_class }}</td>
                      </tr>
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          </div>

          <!-- ── 2. 대상 ────────────────────────────────────────────────── -->
          <div v-else-if="step === 2" class="brief-step-body">
            <p class="brief-step-question">어느 스키마에 담을까요?</p>
            <p class="build-brief-subhint">
              기존 스키마를 고르면 그 스키마의 클래스만 사용해 추가 인제스천합니다.
              이름을 비워 두면 구축 의도에 맞춰 새로 만듭니다.
            </p>

            <div class="build-brief-field">
              <span>대상 스키마</span>
              <select
                :value="targetSchema"
                class="build-brief-select"
                :disabled="isStreaming"
                @change="$emit('update:targetSchema', $event.target.value)"
              >
                <option value="">새 스키마 생성</option>
                <option v-for="s in schemas" :key="s.id" :value="s.name">{{ s.name }} (추가 인제스천)</option>
              </select>
              <input
                v-if="!targetSchema"
                :value="newSchemaName"
                class="build-brief-input"
                :disabled="isStreaming"
                placeholder="새 스키마 이름 (선택, 예: 제조 운영 스키마)"
                @input="$emit('update:newSchemaName', $event.target.value)"
              />
            </div>
          </div>

          <!-- ── 3. 의도 ────────────────────────────────────────────────── -->
          <div v-else class="brief-step-body">
            <p class="brief-step-question">무엇에 답할 수 있어야 하나요?</p>

            <div class="brief-recap">
              <div class="brief-recap-row">
                <span class="brief-recap-key">소스</span>
                <span class="brief-recap-val">{{ stepSummary(1) || '없음' }}</span>
              </div>
              <div class="brief-recap-row">
                <span class="brief-recap-key">대상</span>
                <span class="brief-recap-val">{{ stepSummary(2) }}</span>
              </div>
            </div>

            <!--
              초안 상태 줄. 생성 중에도 아래 입력 칸은 열려 있다 — 자동 실행이
              사용자를 기다리게 만들면 안 되기 때문이다. 실패해도 여기 한 줄로만
              알리고 브리프 작성은 그대로 진행된다.
            -->
            <div v-if="briefDraft && briefDraftVisible" class="brief-draft-bar" :data-state="briefDraft.status">
              <span class="brief-draft-icon" aria-hidden="true"></span>
              <span class="brief-draft-text">
                <template v-if="briefDraft.status === 'loading'">
                  에이전트가 소스를 살펴보고 초안을 만드는 중입니다. 그동안 직접 입력해도 됩니다.
                </template>
                <template v-else-if="briefDraft.status === 'error'">
                  초안을 만들지 못했습니다 — 직접 입력해서 그대로 진행할 수 있습니다.
                  <span class="brief-draft-why">{{ briefDraft.error }}</span>
                </template>
                <template v-else>
                  아래는 <strong>에이전트 초안</strong>입니다. 그대로 쓰지 말고 고쳐 주세요.
                  <span v-if="briefDraft.note" class="brief-draft-why">{{ briefDraft.note }}</span>
                </template>
              </span>
              <!--
                `isStreaming` 으로 잠그지 않는다. 비활성 버튼은 클릭 이벤트를 내지 않으므로,
                그 깃발이 잘못 켜져 있으면 **눌러도 아무 반응이 없고 이유도 알 수 없는**
                화면이 된다(실제 신고된 증상). 열어 두면 핸들러가 왜 못 하는지 말해 준다.
                진짜로 스트림이 흐르는 중이면 그때도 이유를 문구로 받는다.
              -->
              <button
                type="button"
                class="btn-inline-add"
                :disabled="briefDraft.status === 'loading'"
                @click="$emit('regenerate-draft')"
              >{{ briefDraft.status === 'loading' ? '생성 중…' : '초안 다시 생성' }}</button>
            </div>

            <label class="build-brief-field">
              <span>
                구축 의도
                <span v-if="briefDraft?.intentIsDraft" class="brief-draft-badge">에이전트 초안</span>
              </span>
              <textarea
                :value="intent"
                :disabled="isStreaming"
                rows="3"
                placeholder="예: 내부 감사 담당자가 문서의 핵심 개체와 관계를 빠르게 추적할 수 있도록 온톨로지를 만들고 싶습니다."
                @input="$emit('update:intent', $event.target.value)"
              />
            </label>

            <!--
              Placed here rather than on the source step: intent is what flips
              the recommendation between the catalog path and causal discovery,
              and intent is not entered until this step. On the source step the
              card could only ever show "no intent yet", then go stale the
              moment the user typed one here without them realizing it changed
              -- they would have had to step back to step 1 to notice. Here it
              reacts to the intent they just typed, right below where they
              typed it.
            -->
            <div v-if="strategy" class="brief-strategy">
              <div class="brief-strategy-head">
                <span class="brief-strategy-title">권장 전략</span>
                <span class="brief-strategy-name">{{ strategyLabel(strategy.recommended) }}</span>
              </div>
              <p class="brief-strategy-reason">{{ strategy.reason }}</p>
              <ul v-if="strategy.unavailable?.length" class="brief-strategy-blocked">
                <li v-for="u in strategy.unavailable" :key="u.strategy">
                  <span class="brief-strategy-blocked-name">{{ strategyLabel(u.strategy) }}</span>
                  <span class="brief-strategy-blocked-why">{{ u.reason }}</span>
                </li>
              </ul>
              <p class="brief-step-note">
                권장은 강제가 아닙니다. 이대로 시작해도 다른 전략으로 바꿀 수 있습니다.
              </p>
            </div>

            <div class="build-brief-field">
              <div class="build-brief-field-header">
                <span>
                  Golden Question
                  <span v-if="briefDraft?.questionsAreDraft" class="brief-draft-badge">에이전트 초안</span>
                </span>
                <div class="build-brief-field-actions">
                  <button class="btn-inline-add" :disabled="isStreaming" @click="triggerFileUpload">
                    파일에서 불러오기
                  </button>
                  <button class="btn-inline-add" :disabled="isStreaming" @click="$emit('add-question')">
                    질문 추가
                  </button>
                </div>
                <input
                  ref="fileInputRef"
                  type="file"
                  accept=".txt,.csv,.tsv"
                  hidden
                  @change="onFileSelected"
                />
              </div>

              <div class="golden-question-list">
                <div
                  v-for="(question, index) in goldenQuestions"
                  :key="`golden-question-${index}`"
                  class="golden-question-item"
                >
                  <input
                    :value="question"
                    :disabled="isStreaming"
                    type="text"
                    :placeholder="`예: Golden Question ${index + 1}`"
                    @input="$emit('update:question', index, $event.target.value)"
                  />
                  <button
                    class="btn-inline-remove"
                    :disabled="isStreaming"
                    @click="$emit('remove-question', index)"
                  >
                    삭제
                  </button>
                  <!--
                    근거를 보여주는 이유: 초안이 소스를 보고 나온 것인지 지어낸 것인지
                    사용자가 구별할 수 있어야 한다. 근거 없이 그럴듯한 질문이 가장 나쁘다.
                  -->
                  <p
                    v-if="briefDraft?.questionsAreDraft && draftEvidence(index)"
                    class="golden-question-evidence"
                  >근거: {{ draftEvidence(index) }}</p>
                </div>
              </div>
            </div>

            <!-- 골든 커맨드 (spec 014) — 선택. 이 온톨로지가 **실행**할 수 있어야 하는 지시. -->
            <div class="build-brief-field" data-testid="brief-golden-commands">
              <div class="build-brief-field-header">
                <span>Golden Command <span class="brief-optional">선택</span></span>
                <div class="build-brief-field-actions">
                  <button class="btn-inline-add" :disabled="isStreaming" @click="$emit('add-command')">
                    커맨드 추가
                  </button>
                </div>
              </div>
              <p class="build-brief-subhint">
                예: “온도가 80도를 넘는 설비를 점검 모드로 바꿔 줘 (사유 포함)”, “방금 점검 전환을 취소해 줘”.
                에이전트가 등록 시스템의 API 를 탐색해 단계·보상을 갖춘 액션을 만들고 dry-run 으로 검증합니다.
              </p>
              <div class="golden-question-list">
                <div
                  v-for="(command, index) in goldenCommands"
                  :key="`golden-command-${index}`"
                  class="golden-question-item"
                >
                  <input
                    :value="command"
                    :disabled="isStreaming"
                    type="text"
                    :placeholder="`예: Golden Command ${index + 1}`"
                    @input="$emit('update:command', index, $event.target.value)"
                  />
                  <button class="btn-inline-remove" :disabled="isStreaming" @click="$emit('remove-command', index)">
                    삭제
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- ── Footer ───────────────────────────────────────────────────────── -->
    <div class="build-brief-action-bar">
      <div class="build-brief-action-inner">
        <button
          v-if="step > 1"
          class="btn-step-back"
          :disabled="isStreaming"
          @click="step -= 1"
        >← 이전</button>

        <p v-if="stepHint" class="build-brief-hint">{{ stepHint }}</p>

        <button
          v-if="step < 3"
          class="btn-step-next"
          :disabled="isStreaming"
          @click="step += 1"
        >다음 →</button>
        <button
          v-else
          class="btn-build-start"
          :disabled="!canStart || isStreaming"
          @click="$emit('start-build')"
        >이 브리프로 구축 시작</button>
      </div>
    </div>
  </section>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useKineticApi } from '../kinetic/useKineticApi.js'

const STEPS = [
  { no: 1, label: '소스' },
  { no: 2, label: '대상' },
  { no: 3, label: '의도' },
]

const props = defineProps({
  intent: {
    type: String,
    required: true,
  },
  goldenQuestions: {
    type: Array,
    required: true,
  },
  canStart: {
    type: Boolean,
    required: true,
  },
  isStreaming: {
    type: Boolean,
    required: true,
  },
  uploadedFiles: {
    type: Array,
    default: () => [],
  },
  schemas: {
    type: Array,
    default: () => [],
  },
  targetSchema: {
    type: String,
    default: '',
  },
  newSchemaName: {
    type: String,
    default: '',
  },
  datasourceAvailable: {
    type: Boolean,
    default: false,
  },
  datasources: {
    type: Array,
    default: () => [],
  },
  selectedDatasources: {
    type: Array,
    default: () => [],
  },
  loadSchemas: {
    type: Function,
    default: null,
  },
  generateFromCatalog: {
    type: Function,
    default: null,
  },
  recommendBuildStrategy: {
    type: Function,
    default: null,
  },
  goldenCommands: {
    type: Array,
    default: () => [''],
  },
  selectedSystems: {
    type: Array,
    default: () => [],
  },
  /** { status, note, error, intentIsDraft, questionsAreDraft, evidence } — 없으면 UI 를 숨긴다. */
  briefDraft: {
    type: Object,
    default: null,
  },
})

const emit = defineEmits([
  'add-question',
  'add-command',
  'remove-command',
  'update:command',
  'toggle-system',
  'toggle-datasource',
  'toggle-datasource-schema',
  'import-questions',
  'regenerate-draft',
  'remove-question',
  'start-build',
  'update:intent',
  'update:question',
  'update:targetSchema',
  'update:newSchemaName',
  'upload',
])

const step = ref(1)
// 서비스 레지스트리의 시스템. 실행기가 없으면 빈 목록 — 이 항목을 그리지 않는다.
const registeredSystems = ref([])
onMounted(async () => {
  try {
    registeredSystems.value = await useKineticApi().listSystems()
  } catch {
    registeredSystems.value = []
  }
})
const shortcutTarget = ref('')
const shortcutPlan = ref(null)
const shortcutBusy = ref(false)
const shortcutMessage = ref('')
const shortcutError = ref(false)
const fileInputRef = ref(null)
const docFileInput = ref(null)
const dragOver = ref(false)
// datasource name -> its DB schemas, fetched lazily on first selection.
const schemaOptions = reactive({})

const answeredQuestions = computed(
  () => props.goldenQuestions.filter((q) => q.trim()).length
)

// 소스를 아직 안 골랐으면 초안 이야기를 꺼낼 이유가 없다. `idle` 을 감추는 이유이기도 하다.
const briefDraftVisible = computed(
  () => props.briefDraft && props.briefDraft.status !== 'idle'
)

function draftEvidence(index) {
  return props.briefDraft?.evidence?.[index]?.evidence || ''
}

/**
 * Every (datasource, schema) pair the user picked. The deterministic path needs
 * one specific schema, so it can only be offered once a schema is chosen —
 * a datasource alone does not say which tables to read.
 */
const selectedSchemaTargets = computed(() =>
  props.selectedDatasources.flatMap((item) =>
    (item.schemas || []).map((schema) => ({
      key: `${item.name}::${schema}`,
      datasource: item.name,
      schema,
    }))
  )
)

watch(selectedSchemaTargets, (targets) => {
  if (!targets.some((t) => t.key === shortcutTarget.value)) {
    shortcutTarget.value = targets[0]?.key || ''
    shortcutPlan.value = null
    shortcutMessage.value = ''
  }
}, { immediate: true })

// ── Strategy recommendation ────────────────────────────────────────────────

const STRATEGY_LABELS = {
  doc_reverse_bind: '문서 엔티티 → 데이터소스 역바인딩',
  causal_discovery: '데이터에서 인과 발견',
  catalog_schema: '테이블 구조 그대로 매핑',
  document_only: '문서 기반 (인스턴스 적재)',
  none: '입력 부족',
}

function strategyLabel(key) {
  return STRATEGY_LABELS[key] || key || '—'
}

const strategy = ref(null)

async function refreshStrategy() {
  if (!props.recommendBuildStrategy) return
  const target = selectedSchemaTargets.value[0] || null
  // With no inputs at all there is nothing to advise on yet.
  if (!props.uploadedFiles.length && !target) {
    strategy.value = null
    return
  }
  const result = await props.recommendBuildStrategy({
    hasDocuments: props.uploadedFiles.length > 0,
    datasource: target?.datasource || '',
    schema: target?.schema || '',
    intent: props.intent || '',
  })
  strategy.value = result?.error ? null : result
}

watch(
  () => [props.uploadedFiles.length, selectedSchemaTargets.value, props.intent],
  refreshStrategy,
  { immediate: true, deep: true },
)

function currentShortcutTarget() {
  return selectedSchemaTargets.value.find((t) => t.key === shortcutTarget.value) || null
}

async function onPreviewCatalog() {
  const target = currentShortcutTarget()
  if (!target || !props.generateFromCatalog) return
  shortcutBusy.value = true
  shortcutMessage.value = ''
  shortcutError.value = false
  try {
    const result = await props.generateFromCatalog(
      { datasource: target.datasource, source_schema: target.schema },
      true
    )
    if (result.error) {
      shortcutPlan.value = null
      shortcutMessage.value = result.error
      shortcutError.value = true
      return
    }
    shortcutPlan.value = result
    shortcutMessage.value = '이 계획으로 생성하면 아래 클래스와 관계가 만들어집니다.'
  } finally {
    shortcutBusy.value = false
  }
}

async function onGenerateCatalog() {
  const target = currentShortcutTarget()
  if (!target || !props.generateFromCatalog) return
  shortcutBusy.value = true
  shortcutMessage.value = ''
  shortcutError.value = false
  try {
    const result = await props.generateFromCatalog({
      datasource: target.datasource,
      source_schema: target.schema,
      schema_name: props.newSchemaName.trim() || props.targetSchema || '',
    })
    if (result.error) {
      shortcutMessage.value = result.error
      shortcutError.value = true
      return
    }
    shortcutPlan.value = null
    shortcutMessage.value =
      `생성 완료 — 클래스 ${result.counts.classes}개, 관계 ${result.counts.relationships}개. ` +
      `가상 클래스로 바인딩되어 바로 조회할 수 있습니다.`
  } finally {
    shortcutBusy.value = false
  }
}

/**
 * Step 2 is always passable: an unnamed new schema is a legitimate choice —
 * the build agent names it from the intent — so there is nothing to block on.
 */
function isStepValid(no) {
  if (no === 1) {
    // 등록 시스템만으로도 구축할 수 있다 — 인스턴스를 시스템 조회 API 에서 적재한다 (spec 014 §9.2)
    return props.uploadedFiles.length > 0 || props.selectedDatasources.length > 0 || props.selectedSystems.length > 0
  }
  if (no === 2) return true
  return Boolean(props.intent.trim()) && answeredQuestions.value > 0
}

/** One-line recap under each step label, reused on the final review. */
function stepSummary(no) {
  if (no === 1) {
    const parts = []
    if (props.uploadedFiles.length) parts.push(`문서 ${props.uploadedFiles.length}개`)
    if (props.selectedDatasources.length) {
      parts.push(props.selectedDatasources.map((item) => item.name).join(', '))
    }
    if (props.selectedSystems.length) parts.push(`시스템 ${props.selectedSystems.length}개`)
    return parts.join(' · ')
  }
  if (no === 2) {
    if (props.targetSchema) return `${props.targetSchema} (추가)`
    return props.newSchemaName ? `새 스키마 「${props.newSchemaName}」` : '새 스키마 생성'
  }
  if (!props.intent.trim()) return ''
  const commands = props.goldenCommands.filter((c) => c.trim()).length
  const base = answeredQuestions.value ? `질문 ${answeredQuestions.value}개` : '질문 없음'
  return commands ? `${base} · 커맨드 ${commands}개` : base
}

const stepHint = computed(() => {
  if (step.value === 1 && !isStepValid(1)) {
    return '문서·데이터소스·시스템 중 1개 이상 선택하세요.'
  }
  if (step.value === 3 && !props.canStart) {
    return '구축 의도와 Golden Question을 최소 1개 입력하면 구축을 시작할 수 있습니다.'
  }
  return ''
})

// A fresh brief (new session, or after a reset) should start over at step 1.
watch(
  () => [
    props.uploadedFiles.length,
    props.selectedDatasources.length,
    props.intent,
    answeredQuestions.value,
  ],
  ([files, sources, intent, questions]) => {
    if (!files && !sources && !intent && !questions) step.value = 1
  }
)

function isSelected(name) {
  return props.selectedDatasources.some((item) => item.name === name)
}

function isSchemaSelected(name, schemaName) {
  const entry = props.selectedDatasources.find((item) => item.name === name)
  return Boolean(entry && entry.schemas.includes(schemaName))
}

async function onToggleDatasource(name) {
  emit('toggle-datasource', name)
  if (!schemaOptions[name] && props.loadSchemas) {
    schemaOptions[name] = await props.loadSchemas(name)
  }
}

function handleDocSelect(event) {
  const files = event.target.files
  if (files?.length) {
    // Copy files before clearing input — FileList is a live reference
    const copied = Array.from(files)
    event.target.value = ''
    emit('upload', copied)
  } else {
    event.target.value = ''
  }
}

function handleDrop(event) {
  dragOver.value = false
  const files = event.dataTransfer?.files
  if (files?.length) {
    emit('upload', Array.from(files))
  }
}

function triggerFileUpload() {
  fileInputRef.value?.click()
}

function onFileSelected(event) {
  const file = event.target.files?.[0]
  if (!file) {
    return
  }
  const reader = new FileReader()
  reader.onload = () => {
    const lines = String(reader.result || '')
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean)
    if (lines.length) {
      emit('import-questions', lines)
    }
  }
  reader.readAsText(file)
  event.target.value = ''
}
</script>
