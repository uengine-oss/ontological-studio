<template>
  <div class="ds-body" data-testid="class-actions-panel">
    <p v-if="health && !health.reachable" class="ds-message error">
      kinetic-action 에 닿지 못했습니다 ({{ health.url }}). 정의는 저장되지만 시스템·operation 목록과
      dry-run 은 쓸 수 없습니다. {{ health.error }}
    </p>
    <p v-else-if="health && !health.identity?.configured" class="ds-hint">
      KINETIC_STUDIO_TOKEN 이 설정되지 않았습니다 — 실행기 호출이 인증에서 거부됩니다.
    </p>

    <div class="ds-behavior-list">
      <button
        v-for="a in actions"
        :key="a.name"
        type="button"
        class="ds-behavior-chip"
        :class="{ active: editing === a.name }"
        @click="selectAction(a)"
      >{{ a.name }} <span class="kact-ver">v{{ a.version }}</span></button>
      <button type="button" class="ds-behavior-chip new" @click="resetForm">+ 새 액션</button>
    </div>

    <div class="ds-field">
      <label>이름</label>
      <input v-model="form.action_name" type="text" placeholder="setMaintenanceMode" :disabled="Boolean(editing)" />
    </div>
    <div class="ds-field">
      <label>설명 (에이전트에게 보입니다)</label>
      <input v-model="form.description" type="text" placeholder="설비를 점검 모드로 전환" />
    </div>

    <!--
      단계(사가, 계약 §1.3). 대상 하나마다 위에서 아래로 차례로 부른다. i 번째 단계가 실패하면
      앞 단계들의 보상을 역순으로 자동 호출하고, 사용자가 취소하면 성공한 단계를 역순으로 되돌린다.
    -->
    <div class="ds-field">
      <div class="ds-field-header">
        <label>단계 ({{ form.steps.length }}) — 위에서 아래로 실행</label>
        <button type="button" class="ds-btn-inline" data-testid="action-step-add" @click="addStep">단계 추가</button>
      </div>
      <p class="ds-hint">
        인자 키는 <code>path.이름</code> · <code>query.이름</code> · <code>header.이름</code> · <code>body.점.경로</code>.
        값: <code>$this.속성</code> · <code>$this.$key</code> · <code>$params.이름</code> · <code>$actor.sub</code> ·
        <code>$run.id</code> · <code>$steps.앞단계.response.경로</code> · 리터럴 문자열. JSON 값(숫자·불리언 등)은 「JSON」을 켭니다.
      </p>
    </div>

    <div v-for="(step, si) in form.steps" :key="step.uid" class="kact-step" data-testid="action-step">
      <div class="kact-step-head">
        <span class="kact-step-no">{{ si + 1 }}</span>
        <input v-model="step.name" type="text" class="kact-step-name" placeholder="slug (예: mes)"
               :class="{ invalid: step.name && !STEP_NAME.test(step.name) }" title="영문 소문자로 시작, 소문자·숫자·밑줄" />
        <input v-model="step.title" type="text" class="kact-step-title" placeholder="제목 (예: MES 설비 상태 변경)" />
        <button type="button" class="ds-btn-inline" :disabled="si === 0" title="위로" @click="moveStep(si, -1)">▲</button>
        <button type="button" class="ds-btn-inline" :disabled="si === form.steps.length - 1" title="아래로" @click="moveStep(si, 1)">▼</button>
        <button type="button" class="ds-btn-inline danger" :disabled="form.steps.length === 1" @click="removeStep(si)">삭제</button>
      </div>

      <div class="kact-grid">
        <div class="ds-field">
          <label>시스템</label>
          <select v-model="step.system" @change="onStepSystemChange(step)">
            <option value="">선택하세요</option>
            <option v-if="step.system && !systems.some((s) => s.name === step.system)" :value="step.system">
              {{ step.system }} (레지스트리에 없음)
            </option>
            <option v-for="s in systems" :key="s.name" :value="s.name">
              {{ s.name }} · API {{ s.operations_count ?? '?' }}개
            </option>
          </select>
        </div>
        <div class="ds-field">
          <label>Operation</label>
          <select v-model="step.operation_id" :disabled="!step.system" @change="onStepOperationChange(step)">
            <option value="">선택하세요</option>
            <option v-if="step.operation_id && !opsOf(step.system).some((o) => o.operation_id === step.operation_id)"
                    :value="step.operation_id">{{ step.operation_id }} (목록에 없음)</option>
            <option v-for="o in opsOf(step.system)" :key="o.operation_id" :value="o.operation_id">
              {{ o.method }} {{ o.path }} — {{ o.operation_id }}
            </option>
          </select>
          <p v-if="opOf(step.system, step.operation_id)?.summary" class="ds-hint">{{ opOf(step.system, step.operation_id).summary }}</p>
        </div>
      </div>

      <div class="ds-field">
        <div class="ds-field-header">
          <label>인자 매핑</label>
          <button type="button" class="ds-btn-inline" @click="addArg(step.args)">인자 추가</button>
        </div>
        <div v-for="(arg, i) in step.args" :key="`arg-${i}`" class="ds-condition-row">
          <input v-model="arg.key" type="text" placeholder="body.status" />
          <input v-model="arg.value" type="text" :placeholder="arg.literal ? 'true · 3 · [&quot;a&quot;]' : '$this.code'" />
          <label class="ds-inline-check"><input v-model="arg.literal" type="checkbox" /> JSON</label>
          <span v-if="arg.required" class="ds-inline-check">필수</span>
          <button type="button" class="ds-btn-inline danger" @click="step.args.splice(i, 1)">삭제</button>
        </div>
      </div>

      <div class="kact-comp">
        <label class="ds-inline-check kact-comp-toggle">
          <input v-model="step.comp.enabled" type="checkbox" data-testid="action-step-comp" @change="onCompToggle(step)" />
          보상(compensation) — 뒤 단계 실패·취소 시 이 단계를 되돌리는 호출
        </label>
        <p v-if="!step.comp.enabled" class="ds-hint">보상이 없으면 이 단계는 되돌리지 않습니다 (계획 카드에 표시).</p>
        <template v-else>
          <div class="kact-grid">
            <div class="ds-field">
              <label>보상 시스템</label>
              <select v-model="step.comp.system" @change="onCompSystemChange(step)">
                <option v-if="step.comp.system && !systems.some((s) => s.name === step.comp.system)" :value="step.comp.system">
                  {{ step.comp.system }} (레지스트리에 없음)
                </option>
                <option v-for="s in systems" :key="s.name" :value="s.name">{{ s.name }}</option>
              </select>
            </div>
            <div class="ds-field">
              <label>보상 Operation</label>
              <select v-model="step.comp.operation_id" :disabled="!step.comp.system" @change="onCompOperationChange(step)">
                <option value="">선택하세요</option>
                <option v-if="step.comp.operation_id && !opsOf(step.comp.system).some((o) => o.operation_id === step.comp.operation_id)"
                        :value="step.comp.operation_id">{{ step.comp.operation_id }} (목록에 없음)</option>
                <option v-for="o in opsOf(step.comp.system)" :key="o.operation_id" :value="o.operation_id">
                  {{ o.method }} {{ o.path }} — {{ o.operation_id }}
                </option>
              </select>
            </div>
          </div>
          <p class="ds-hint">
            보상 값에는 <code>$before.속성</code>(실행 직전 값 — 상태 복원), <code>$steps.{{ step.name || '이단계' }}.response.id</code>(이 단계가 만든 리소스),
            <code>$cancel.reason</code>(취소 사유)을 쓸 수 있습니다.
          </p>
          <div class="ds-field">
            <div class="ds-field-header">
              <label>보상 인자 매핑</label>
              <button type="button" class="ds-btn-inline" @click="addArg(step.comp.args)">인자 추가</button>
            </div>
            <div v-for="(arg, i) in step.comp.args" :key="`carg-${i}`" class="ds-condition-row">
              <input v-model="arg.key" type="text" placeholder="path.id" />
              <input v-model="arg.value" type="text" :placeholder="arg.literal ? 'true · 3' : `$steps.${step.name || 'step'}.response.id`" />
              <label class="ds-inline-check"><input v-model="arg.literal" type="checkbox" /> JSON</label>
              <span v-if="arg.required" class="ds-inline-check">필수</span>
              <button type="button" class="ds-btn-inline danger" @click="step.comp.args.splice(i, 1)">삭제</button>
            </div>
          </div>
        </template>
      </div>
    </div>

    <div class="ds-field">
      <label>파라미터 (JSON Schema)</label>
      <textarea v-model="form.parametersText" rows="4" class="ds-sql" spellcheck="false" />
    </div>

    <div class="ds-field">
      <div class="ds-field-header">
        <label>정책 (규칙은 OR · 규칙이 없으면 아무도 실행 못함)</label>
        <button type="button" class="ds-btn-inline" @click="addRule">규칙 추가</button>
      </div>
      <p class="ds-hint">
        역할은 쉼표로 구분(비우면 모든 인증 사용자). 조건은 CEL — 변수 <code>actor</code> ·
        <code>target</code> · <code>params</code> · <code>now</code>. 예: <code>target.plant == actor.plant</code>
      </p>
      <div v-for="(rule, i) in form.policy" :key="`rule-${i}`" class="ds-condition-row">
        <input v-model="rule.roles" type="text" placeholder="plant_operator, supervisor" />
        <input v-model="rule.when" type="text" placeholder="target.plant == actor.plant" />
        <input v-model="rule.description" type="text" placeholder="설명" />
        <button type="button" class="ds-btn-inline danger" @click="form.policy.splice(i, 1)">삭제</button>
      </div>
      <p v-if="!form.policy.length" class="ds-message error">규칙이 없습니다 — 기본 거부입니다.</p>
    </div>

    <div class="ds-field kact-grid">
      <div class="ds-field">
        <label>효과</label>
        <select v-model="form.effect">
          <option value="write">write</option>
          <option value="read">read</option>
        </select>
      </div>
      <div class="ds-field">
        <label>승인 임계치</label>
        <input v-model.number="form.confirm_threshold" type="number" min="0" class="kact-num" />
      </div>
      <div class="ds-field">
        <label>대상 상한</label>
        <input v-model.number="form.max_targets" type="number" min="1" class="kact-num" />
      </div>
    </div>
    <p class="ds-hint">허용 대상 수가 승인 임계치를 <b>넘으면</b> 사람 승인이 필요합니다. 0 = 항상 승인.</p>

    <div class="ds-field kact-grid">
      <div class="ds-field">
        <label>키 속성 (비우면 클래스 키)</label>
        <input v-model="form.key_property" type="text" placeholder="code" />
      </div>
      <div class="ds-field">
        <label>성공 시 기록할 속성</label>
        <input v-model="form.writeback_property" type="text" placeholder="(없음)" />
      </div>
    </div>

    <p v-if="message" class="ds-message" :class="{ error: messageIsError }">{{ message }}</p>
    <ul v-if="warnings.length" class="kact-warnings">
      <li v-for="w in warnings" :key="w">{{ w }}</li>
    </ul>

    <footer class="ds-actions">
      <button type="button" class="ds-btn primary" :disabled="busy || !canSave" @click="onSave">저장</button>
      <button v-if="editing" type="button" class="ds-btn danger" :disabled="busy" @click="onDelete">삭제</button>
    </footer>
    <p class="ds-hint">저장한 정의는 스키마를 <b>발행</b>해야 실행기에 반영됩니다.</p>

    <!-- dry-run: 발행된 정의로 plan 만 만든다. 실행은 카드의 버튼으로만. -->
    <div v-if="editing" class="ds-field kact-dry">
      <div class="ds-field-header">
        <label>Dry-run (발행된 정의 기준)</label>
        <button type="button" class="ds-btn-inline" @click="addWhere">조건 추가</button>
      </div>
      <div v-for="(cond, i) in dry.where" :key="`where-${i}`" class="ds-condition-row">
        <input v-model="cond.prop" type="text" placeholder="속성 (예: plant)" />
        <select v-model="cond.op">
          <option v-for="op in FILTER_OPS" :key="op" :value="op">{{ op }}</option>
        </select>
        <input v-if="!NULLARY.includes(cond.op)" v-model="cond.value" type="text"
               :placeholder="cond.op === 'in' ? 'a, b, c' : '값'" />
        <button type="button" class="ds-btn-inline danger" @click="dry.where.splice(i, 1)">삭제</button>
      </div>
      <label class="ds-hint">파라미터 (JSON)</label>
      <textarea v-model="dry.paramsText" rows="2" class="ds-sql" spellcheck="false" />
      <div class="ds-actions">
        <button type="button" class="ds-btn" :disabled="busy" @click="onDryRun">계획 만들기 (dry-run)</button>
      </div>
      <p v-if="dryError" class="ds-message error">{{ dryError }}</p>
      <KineticPlanCard v-if="dryPlan" :key="dryPlan.id" :initial-plan="dryPlan" :api-base="apiBase" />
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import KineticPlanCard from './KineticPlanCard.vue'
import { useKineticApi } from './useKineticApi.js'

// 계약 §3 Filter.op
const FILTER_OPS = ['=', '!=', '>', '>=', '<', '<=', 'in', 'contains', 'starts_with', 'is_null', 'not_null']
const NULLARY = ['is_null', 'not_null']
const EMPTY_PARAMS = '{\n  "type": "object",\n  "properties": {}\n}'

const props = defineProps({
  className: { type: String, required: true },
  apiBase: { type: String, default: undefined },
})

const api = useKineticApi(props.apiBase)

const health = ref(null)
const actions = ref([])
const systems = ref([])
const editing = ref('')
const busy = ref(false)
const message = ref('')
const messageIsError = ref(false)
const warnings = ref([])
const dryPlan = ref(null)
const dryError = ref('')

const form = reactive(blankForm())
const dry = reactive({ where: [], paramsText: '{}' })

const STEP_NAME = /^[a-z][a-z0-9_]*$/

// 시스템별 operation 목록 캐시. 단계·보상 드롭다운이 함께 쓴다.
const opsBySystem = reactive({})

const canSave = computed(() =>
  Boolean(form.action_name.trim()) &&
  form.steps.length > 0 &&
  form.steps.every((st) => STEP_NAME.test(st.name) && st.system && st.operation_id &&
    (!st.comp.enabled || st.comp.operation_id)) &&
  new Set(form.steps.map((st) => st.name)).size === form.steps.length
)

function blankStep(name = '') {
  return {
    // `form` 이 이 선언보다 먼저 만들어지므로 모듈 카운터 대신 임의 키를 쓴다.
    uid: Math.random().toString(36).slice(2),
    name,
    title: '',
    system: '',
    operation_id: '',
    args: [],
    comp: { enabled: false, system: '', operation_id: '', args: [] },
  }
}

function blankForm() {
  return {
    action_name: '',
    description: '',
    steps: [blankStep('main')],
    parametersText: EMPTY_PARAMS,
    policy: [],
    effect: 'write',
    confirm_threshold: 0,
    max_targets: 50,
    key_property: '',
    writeback_property: '',
    compensate: '',
  }
}

function setMessage(text, isError = false) {
  message.value = text
  messageIsError.value = isError
}

function resetForm() {
  Object.assign(form, blankForm())
  editing.value = ''
  warnings.value = []
  dryPlan.value = null
  dryError.value = ''
  setMessage('')
}

function argsFromMapping(mapping = {}) {
  return Object.entries(mapping || {}).map(([key, value]) => {
    if (value && typeof value === 'object' && '$literal' in value) {
      return { key, value: JSON.stringify(value.$literal), literal: true, required: false }
    }
    return { key, value: String(value ?? ''), literal: false, required: false }
  })
}

function stepFromDefinition(def) {
  const step = blankStep(def.name || 'main')
  step.title = def.title || ''
  step.system = def.system || ''
  step.operation_id = def.operation_id || ''
  step.args = argsFromMapping(def.arg_mapping)
  if (def.compensation) {
    step.comp = {
      enabled: true,
      system: def.compensation.system || step.system,
      operation_id: def.compensation.operation_id || '',
      args: argsFromMapping(def.compensation.arg_mapping),
    }
  }
  return step
}

async function selectAction(action) {
  resetForm()
  editing.value = action.name
  // 구형(단일 단계) 정의는 단계 하나(main)로 바꿔 편집한다 — 저장하면 steps 로 저장된다.
  const steps = action.steps?.length
    ? action.steps.map(stepFromDefinition)
    : [stepFromDefinition({ name: 'main', system: action.system, operation_id: action.operation_id, arg_mapping: action.arg_mapping })]
  Object.assign(form, {
    action_name: action.name,
    description: action.description || '',
    steps,
    parametersText: JSON.stringify(action.parameters || {}, null, 2),
    policy: (action.policy || []).map((r) => ({
      roles: (r.roles || []).join(', '),
      when: r.when || '',
      description: r.description || '',
    })),
    effect: action.effect || 'write',
    confirm_threshold: action.confirm_threshold ?? 0,
    max_targets: action.max_targets ?? 50,
    key_property: action.key_property || '',
    writeback_property: action.writeback_property || '',
    compensate: action.compensate || '',
  })
  const names = new Set(steps.flatMap((st) => [st.system, st.comp.system]).filter(Boolean))
  await Promise.all([...names].map(loadOperations))
}

async function loadActions() {
  try {
    const data = await api.listActions(props.className)
    actions.value = data.actions || []
  } catch (e) {
    setMessage(e.message, true)
  }
}

async function loadOperations(system) {
  if (!system || opsBySystem[system]) return
  try {
    opsBySystem[system] = await api.listOperations(system)
  } catch {
    // 실행기가 내려가 있어도 정의 편집은 계속된다.
    opsBySystem[system] = []
  }
}

function opsOf(system) {
  return opsBySystem[system] || []
}

function opOf(system, operationId) {
  return opsOf(system).find((o) => o.operation_id === operationId) || null
}

async function onStepSystemChange(step) {
  step.operation_id = ''
  await loadOperations(step.system)
}

async function onCompSystemChange(step) {
  step.comp.operation_id = ''
  await loadOperations(step.comp.system)
}

async function onCompToggle(step) {
  if (step.comp.enabled && !step.comp.system) {
    step.comp.system = step.system
    await loadOperations(step.comp.system)
  }
}

/**
 * operation 을 고르면 인자 표를 그 operation 의 path/query/header 파라미터와 body 속성으로
 * 미리 채운다. 이미 값을 적은 키는 건드리지 않는다. `guess` 가 키별 기본 값을 정한다.
 */
function prefillArgs(args, op, guess) {
  if (!op) return
  const existing = new Map(args.map((a) => [a.key, a]))
  const keys = []
  for (const p of op.parameters || []) {
    if (['path', 'query', 'header'].includes(p.in)) keys.push({ key: `${p.in}.${p.name}`, name: p.name, required: Boolean(p.required) })
  }
  const body = op.request_body_schema || {}
  const required = new Set(body.required || [])
  for (const [name, spec] of Object.entries(body.properties || {})) {
    const items = spec && spec.type === 'array' ? spec.items || {} : null
    if (items && items.properties) {
      // 배열 품목은 숫자 인덱스 키로 (계약 §9.3) — 첫 행 body.<배열>.0.<필드>. 행을 더 두려면 .1. 로 추가.
      const itemRequired = new Set(items.required || [])
      for (const sub of Object.keys(items.properties)) {
        keys.push({ key: `body.${name}.0.${sub}`, name: sub, required: required.has(name) && itemRequired.has(sub) })
      }
      continue
    }
    keys.push({ key: `body.${name}`, name, required: required.has(name) })
  }
  for (const { key, name, required: req } of keys) {
    if (existing.has(key)) {
      existing.get(key).required = req
      continue
    }
    args.push({ key, value: guess(key, name), literal: false, required: req })
  }
}

function onStepOperationChange(step) {
  prefillArgs(step.args, opOf(step.system, step.operation_id), (key, name) => {
    if (key.startsWith('path.')) return '$this.$key'
    if (name === 'reason') return '$params.reason'
    if (name === 'requestedBy') return '$actor.sub'
    if (/^equipment(code|id)$/i.test(name)) return '$this.$key'
    return ''
  })
}

function onCompOperationChange(step) {
  const created = step.system === step.comp.system && step.operation_id !== step.comp.operation_id
  prefillArgs(step.comp.args, opOf(step.comp.system, step.comp.operation_id), (key, name) => {
    // 앞 단계가 만든 리소스를 취소하는 보상이면 id 는 그 단계 응답에서 온다.
    if (key.startsWith('path.') && created && /^(id|.*Id)$/.test(name)) return `$steps.${step.name}.response.${name}`
    if (key.startsWith('path.')) return '$this.$key'
    if (name === 'reason') return '$cancel.reason'
    if (name === 'requestedBy') return '$actor.sub'
    if (name === 'status') return '$before.status'
    return ''
  })
}

function addStep() {
  form.steps.push(blankStep(form.steps.length ? `step${form.steps.length + 1}` : 'main'))
}

function removeStep(index) {
  form.steps.splice(index, 1)
}

function moveStep(index, delta) {
  const target = index + delta
  if (target < 0 || target >= form.steps.length) return
  const [step] = form.steps.splice(index, 1)
  form.steps.splice(target, 0, step)
}

function addArg(list) { list.push({ key: '', value: '', literal: false, required: false }) }
function addRule() { form.policy.push({ roles: '', when: '', description: '' }) }
function addWhere() { dry.where.push({ prop: '', op: '=', value: '' }) }

function mappingOf(args, where) {
  const mapping = {}
  for (const arg of args) {
    const key = arg.key.trim()
    if (!key) continue
    if (arg.literal) {
      try {
        mapping[key] = { $literal: JSON.parse(arg.value) }
      } catch {
        throw new Error(`단계 '${where}' 인자 '${key}' 의 JSON 값이 올바르지 않습니다.`)
      }
    } else if (arg.value.trim()) {
      mapping[key] = arg.value.trim()
    }
  }
  return mapping
}

function buildPayload() {
  let parameters
  try {
    parameters = form.parametersText.trim() ? JSON.parse(form.parametersText) : {}
  } catch (e) {
    throw new Error(`파라미터 JSON 오류: ${e.message}`)
  }
  const steps = form.steps.map((st) => {
    const step = {
      name: st.name.trim(),
      title: st.title.trim(),
      system: st.system,
      operation_id: st.operation_id,
      arg_mapping: mappingOf(st.args, st.name),
    }
    if (st.comp.enabled && st.comp.operation_id) {
      step.compensation = {
        system: st.comp.system || st.system,
        operation_id: st.comp.operation_id,
        arg_mapping: mappingOf(st.comp.args, `${st.name} 보상`),
      }
    }
    return step
  })
  const policy = form.policy.map((r) => {
    const rule = {}
    const roles = r.roles.split(',').map((s) => s.trim()).filter(Boolean)
    if (roles.length) rule.roles = roles
    if (r.when.trim()) rule.when = r.when.trim()
    if (r.description.trim()) rule.description = r.description.trim()
    return rule
  })
  return {
    // 첫 단계 = 구형 필드 (계약 §1.3 하위 호환). 서버도 같은 값으로 채운다.
    system: steps[0]?.system || '',
    operation_id: steps[0]?.operation_id || '',
    steps,
    description: form.description.trim(),
    parameters,
    arg_mapping: steps[0]?.arg_mapping || {},
    effect: form.effect,
    key_property: form.key_property.trim(),
    confirm_threshold: Number(form.confirm_threshold) || 0,
    max_targets: Number(form.max_targets) || 1,
    policy,
    compensate: form.compensate.trim(),
    writeback_property: form.writeback_property.trim(),
  }
}

async function onSave() {
  busy.value = true
  warnings.value = []
  try {
    const payload = buildPayload()
    const name = form.action_name.trim()
    const result = await api.saveAction(props.className, name, payload)
    warnings.value = result.warnings || []
    setMessage(`저장했습니다 (v${result.action?.version}). 발행하면 실행기에 반영됩니다.`)
    await loadActions()
    const saved = actions.value.find((a) => a.name === name)
    if (saved) {
      editing.value = saved.name
      form.key_property = saved.key_property || ''
    }
  } catch (e) {
    setMessage(e.message, true)
  } finally {
    busy.value = false
  }
}

async function onDelete() {
  if (!editing.value) return
  if (!window.confirm(`액션 '${editing.value}' 를 지울까요? 다음 발행에서 그래프에서도 사라집니다.`)) return
  busy.value = true
  try {
    await api.deleteAction(props.className, editing.value)
    resetForm()
    setMessage('삭제했습니다.')
    await loadActions()
  } catch (e) {
    setMessage(e.message, true)
  } finally {
    busy.value = false
  }
}

function filterValue(cond) {
  if (NULLARY.includes(cond.op)) return undefined
  const raw = String(cond.value ?? '').trim()
  if (cond.op === 'in') return raw.split(',').map((s) => s.trim()).filter(Boolean).map(scalar)
  return scalar(raw)
}

function scalar(raw) {
  if (/^-?\d+(\.\d+)?$/.test(raw)) return Number(raw)
  if (raw === 'true' || raw === 'false') return raw === 'true'
  return raw
}

async function onDryRun() {
  dryError.value = ''
  dryPlan.value = null
  let params
  try {
    params = dry.paramsText.trim() ? JSON.parse(dry.paramsText) : {}
  } catch (e) {
    dryError.value = `파라미터 JSON 오류: ${e.message}`
    return
  }
  const where = dry.where
    .filter((c) => c.prop.trim())
    .map((c) => {
      const f = { prop: c.prop.trim(), op: c.op }
      const v = filterValue(c)
      if (v !== undefined) f.value = v
      return f
    })
  busy.value = true
  try {
    dryPlan.value = await api.createPlan(props.className, editing.value, where, params)
  } catch (e) {
    dryError.value = e.code === 'not_found'
      ? `실행기가 이 액션을 모릅니다 — 스키마를 발행했는지 확인하세요. (${e.message})`
      : e.message
  } finally {
    busy.value = false
  }
}

async function loadSystems() {
  try {
    systems.value = await api.listSystems()
  } catch {
    systems.value = []
  }
}

watch(() => props.className, () => { resetForm(); loadActions() })

onMounted(async () => {
  api.health().then((h) => { health.value = h }).catch(() => {})
  await Promise.all([loadActions(), loadSystems()])
})
</script>

<style scoped>
.kact-ver {
  font-size: 0.66rem;
  opacity: 0.6;
}
.kact-grid {
  flex-direction: row;
  gap: 8px;
}
.kact-grid > .ds-field {
  flex: 1;
  min-width: 0;
}
.kact-num {
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 5px;
  color: var(--text);
  font-size: 0.78rem;
  padding: 4px 7px;
  width: 100%;
}
.kact-warnings {
  margin: 0;
  padding-left: 18px;
  font-size: 0.74rem;
  color: var(--yellow);
}
.kact-step {
  border: 1px solid var(--border);
  border-left: 3px solid var(--accent);
  border-radius: 8px;
  padding: 8px 10px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  background: var(--surface);
}
.kact-step-head {
  display: flex;
  align-items: center;
  gap: 6px;
}
.kact-step-no {
  font-size: 0.72rem;
  font-weight: 700;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: var(--surface2);
  flex: 0 0 auto;
}
.kact-step-head input {
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 5px;
  color: var(--text);
  font-size: 0.78rem;
  padding: 4px 7px;
  min-width: 0;
}
.kact-step-name { flex: 0 0 110px; font-family: monospace; }
.kact-step-name.invalid { border-color: #d1242f; }
.kact-step-title { flex: 1; }
.kact-comp {
  border-top: 1px dashed var(--border);
  padding-top: 6px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.kact-comp-toggle { font-size: 0.76rem; }
.kact-dry {
  border-top: 1px solid var(--border);
  padding-top: 10px;
}
</style>
