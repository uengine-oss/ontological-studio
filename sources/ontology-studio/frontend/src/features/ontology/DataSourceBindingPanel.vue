<template>
  <section class="ds-panel">
    <header class="ds-panel-header">
      <div>
        <h3 class="ds-panel-title">{{ className }}</h3>
        <p class="ds-panel-sub">
          <span v-if="binding.datasource">
            {{ binding.datasource }} / {{ binding.source_schema ? binding.source_schema + '.' : '' }}{{ binding.table_name }}
          </span>
          <span v-else>데이터소스에 연결되지 않은 클래스입니다.</span>
        </p>
      </div>
      <button class="ds-close" type="button" @click="$emit('close')">닫기</button>
    </header>

    <nav class="ds-tabs">
      <button
        type="button"
        class="ds-tab"
        :class="{ active: tab === 'binding' }"
        @click="tab = 'binding'"
      >바인딩</button>
      <button
        type="button"
        class="ds-tab"
        :class="{ active: tab === 'behavior' }"
        :disabled="!binding.datasource"
        @click="tab = 'behavior'"
      >동작(Behavior)</button>
      <!-- 액션은 바인딩과 무관하다 — materialized 클래스에도 붙으므로 잠그지 않는다 (spec 014). -->
      <button
        type="button"
        class="ds-tab"
        :class="{ active: tab === 'actions' }"
        data-testid="class-actions-tab"
        @click="tab = 'actions'"
      >액션</button>
    </nav>

    <!-- ------------------------------------------------------------------ -->
    <!-- Binding tab                                                         -->
    <!-- ------------------------------------------------------------------ -->
    <div v-if="tab === 'binding'" class="ds-body">
      <div class="ds-field">
        <label>데이터소스</label>
        <select v-model="form.datasource" @change="onDatasourceChange">
          <option value="">선택하세요</option>
          <option v-for="ds in datasources" :key="ds.name" :value="ds.name">
            {{ ds.display_name || ds.name }}
          </option>
        </select>
      </div>

      <div class="ds-field">
        <label>스키마</label>
        <select v-model="form.source_schema" :disabled="!form.datasource" @change="onSchemaChange">
          <option value="">(스키마 없음)</option>
          <option v-for="sch in schemaList" :key="sch.name" :value="sch.name">{{ sch.name }}</option>
        </select>
      </div>

      <div class="ds-field">
        <label>테이블</label>
        <select v-model="form.table" :disabled="!form.datasource" @change="onTableChange">
          <option value="">선택하세요</option>
          <option v-for="t in tableList" :key="t.name" :value="t.name">{{ t.name }}</option>
        </select>
      </div>

      <div v-if="sample.rows.length" class="ds-sample">
        <div class="ds-sample-title">샘플 행</div>
        <div class="ds-table-scroll">
          <table class="ds-table">
            <thead>
              <tr><th v-for="c in sample.columns" :key="c">{{ c }}</th></tr>
            </thead>
            <tbody>
              <tr v-for="(row, i) in sample.rows" :key="i">
                <td v-for="(cell, j) in row" :key="j">{{ formatCell(cell) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div v-if="columns.length" class="ds-field">
        <label>컬럼 → 속성 매핑</label>
        <p class="ds-hint">
          매핑하지 않은 컬럼은 조회할 수 없습니다. 개인정보 컬럼은 PII로 표시하면 결과에서 제외됩니다.
        </p>
        <div class="ds-table-scroll">
          <table class="ds-table ds-map-table">
            <thead>
              <tr>
                <th>포함</th><th>컬럼</th><th>속성명</th><th>타입</th><th>키</th><th>PII</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="col in columns" :key="col.name">
                <td><input v-model="mapping[col.name].include" type="checkbox" /></td>
                <td class="ds-col-name">
                  {{ col.name }}
                  <span class="ds-col-type">{{ col.type }}</span>
                </td>
                <td><input v-model="mapping[col.name].property" type="text" /></td>
                <td>
                  <select v-model="mapping[col.name].type">
                    <option v-for="t in PROP_TYPES" :key="t" :value="t">{{ t }}</option>
                  </select>
                </td>
                <td><input v-model="mapping[col.name].key" type="checkbox" /></td>
                <td><input v-model="mapping[col.name].pii" type="checkbox" /></td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div v-if="columns.length" class="ds-field">
        <div class="ds-field-header">
          <label>기본 조회조건</label>
          <button type="button" class="ds-btn-inline" @click="addCondition">조건 추가</button>
        </div>
        <p class="ds-hint">모든 동작에 항상 적용됩니다. 너무 좁으면 조회 결과가 0건이 됩니다.</p>
        <div v-for="(cond, i) in form.base_conditions" :key="`cond-${i}`" class="ds-condition-row">
          <select v-model="cond.column">
            <option v-for="col in columns" :key="col.name" :value="col.name">{{ col.name }}</option>
          </select>
          <select v-model="cond.op">
            <option v-for="op in CONDITION_OPS" :key="op" :value="op">{{ op }}</option>
          </select>
          <input
            v-if="!NULLARY_OPS.includes(cond.op)"
            v-model="cond.value"
            type="text"
            placeholder="값"
          />
          <select v-model="cond.value_type">
            <option v-for="t in VALUE_TYPES" :key="t" :value="t">{{ t }}</option>
          </select>
          <button type="button" class="ds-btn-inline danger" @click="form.base_conditions.splice(i, 1)">
            삭제
          </button>
        </div>
      </div>

      <div v-if="columns.length" class="ds-field">
        <label>라벨 속성</label>
        <select v-model="form.label_property">
          <option value="">(없음)</option>
          <option v-for="prop in includedProperties" :key="prop" :value="prop">{{ prop }}</option>
        </select>
      </div>

      <div v-if="drift" class="ds-drift">
        <strong>스키마 변경 감지</strong>
        <div v-if="drift.missing_columns?.length">사라진 컬럼: {{ drift.missing_columns.join(', ') }}</div>
        <div v-if="drift.new_columns?.length">새 컬럼: {{ drift.new_columns.join(', ') }}</div>
        <div v-if="drift.type_changes?.length">
          타입 변경: {{ drift.type_changes.map((c) => `${c.column} ${c.declared}→${c.current}`).join(', ') }}
        </div>
      </div>

      <p v-if="message" class="ds-message" :class="{ error: messageIsError }">{{ message }}</p>

      <footer class="ds-actions">
        <button type="button" class="ds-btn primary" :disabled="!canSaveBinding || busy" @click="onSaveBinding">
          저장
        </button>
        <button
          v-if="binding.datasource"
          type="button"
          class="ds-btn danger"
          :disabled="busy"
          @click="onDeleteBinding"
        >연결 해제</button>
        <button
          v-if="binding.datasource"
          type="button"
          class="ds-btn"
          :disabled="busy"
          @click="onValidate"
        >스키마 검증</button>
      </footer>
    </div>

    <!-- ------------------------------------------------------------------ -->
    <!-- Actions tab (spec 014)                                              -->
    <!-- ------------------------------------------------------------------ -->
    <ClassActionsPanel v-else-if="tab === 'actions'" :class-name="className" :api-base="apiBase" />

    <!-- ------------------------------------------------------------------ -->
    <!-- Behavior tab                                                        -->
    <!-- ------------------------------------------------------------------ -->
    <div v-else class="ds-body">
      <div class="ds-behavior-list">
        <button
          v-for="b in behaviors"
          :key="b.name"
          type="button"
          class="ds-behavior-chip"
          :class="{ active: behaviorForm.behavior_name === b.name }"
          @click="selectBehavior(b)"
        >{{ b.name }}</button>
        <button type="button" class="ds-behavior-chip new" @click="resetBehaviorForm">+ 새 동작</button>
      </div>

      <div class="ds-field">
        <label>이름</label>
        <input v-model="behaviorForm.behavior_name" type="text" placeholder="orders_by_customer" />
      </div>

      <div class="ds-field">
        <label>설명</label>
        <input v-model="behaviorForm.description" type="text" placeholder="고객별 주문 조회" />
      </div>

      <div class="ds-field">
        <label>대응 Golden Question</label>
        <input v-model="behaviorForm.golden_question" type="text" />
      </div>

      <div class="ds-field">
        <div class="ds-field-header">
          <label>파라미터</label>
          <button type="button" class="ds-btn-inline" @click="addParameter">파라미터 추가</button>
        </div>
        <div v-for="(param, i) in behaviorForm.parameters" :key="`param-${i}`" class="ds-condition-row">
          <input v-model="param.name" type="text" placeholder="이름" />
          <select v-model="param.type">
            <option v-for="t in PARAM_TYPES" :key="t" :value="t">{{ t }}</option>
          </select>
          <input v-model="param.default" type="text" placeholder="기본값" />
          <label class="ds-inline-check">
            <input v-model="param.required" type="checkbox" /> 필수
          </label>
          <button type="button" class="ds-btn-inline danger" @click="behaviorForm.parameters.splice(i, 1)">
            삭제
          </button>
        </div>
      </div>

      <div class="ds-field">
        <label>SQL 템플릿</label>
        <p class="ds-hint">
          <code>{{ PARAM_SYNTAX }}</code> 형태로 값을 넣습니다.
          LIMIT은 쓰지 마세요 — 시스템이 상한을 적용합니다.
          기본 조회조건이 있으면 WHERE 절에 <code>{{ BASE_FILTER_MARKER }}</code> 를 포함해야 합니다.
        </p>
        <textarea v-model="behaviorForm.sql_template" rows="6" class="ds-sql" spellcheck="false" />
      </div>

      <div v-if="behaviorForm.parameters.length" class="ds-field">
        <label>테스트 인자</label>
        <div v-for="param in behaviorForm.parameters" :key="`arg-${param.name}`" class="ds-condition-row">
          <span class="ds-arg-name">{{ param.name }}</span>
          <input v-model="testArgs[param.name]" type="text" />
        </div>
      </div>

      <p v-if="behaviorMessage" class="ds-message" :class="{ error: behaviorMessageIsError }">
        {{ behaviorMessage }}
      </p>

      <div v-if="preview.sql" class="ds-preview">
        <div class="ds-preview-title">실행 SQL</div>
        <pre class="ds-sql-out">{{ preview.sql }}</pre>
        <div v-if="preview.rows?.length" class="ds-table-scroll">
          <table class="ds-table">
            <thead>
              <tr><th v-for="c in preview.columns" :key="c">{{ c }}</th></tr>
            </thead>
            <tbody>
              <tr v-for="(row, i) in preview.rows.slice(0, 20)" :key="i">
                <td v-for="c in preview.columns" :key="c">{{ formatCell(row[c]) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="ds-preview-meta">
          {{ preview.row_count }}건 / {{ preview.elapsed_ms }}ms
        </div>
      </div>

      <footer class="ds-actions">
        <button type="button" class="ds-btn" :disabled="busy" @click="onPreviewBehavior">테스트 실행</button>
        <button type="button" class="ds-btn primary" :disabled="busy" @click="onSaveBehavior">저장</button>
        <button
          v-if="isExistingBehavior"
          type="button"
          class="ds-btn danger"
          :disabled="busy"
          @click="onDeleteBehavior"
        >삭제</button>
      </footer>
    </div>
  </section>
</template>

<script setup>
import { computed, reactive, ref, watch } from 'vue'
import ClassActionsPanel from '../kinetic/ClassActionsPanel.vue'

const PROP_TYPES = ['string', 'integer', 'float', 'boolean', 'date', 'list']
const PARAM_TYPES = [
  'string', 'integer', 'float', 'boolean', 'date', 'datetime',
  'enum', 'identifier', 'escaped_string', 'string_list', 'integer_list',
]
const VALUE_TYPES = ['string', 'integer', 'float', 'boolean', 'date']
const CONDITION_OPS = [
  '=', '!=', '>', '>=', '<', '<=', 'IN', 'NOT IN', 'LIKE', 'IS NULL', 'IS NOT NULL',
]
const NULLARY_OPS = ['IS NULL', 'IS NOT NULL']
// Built at runtime so the Vue template compiler never sees literal double braces.
const PARAM_SYNTAX = `${'{{'}파라미터${'}}'}`
const BASE_FILTER_MARKER = `${'{{'}__base_filter__${'}}'}`

const props = defineProps({
  className: { type: String, required: true },
  datasources: { type: Array, default: () => [] },
  api: { type: Object, required: true },
  apiBase: { type: String, default: undefined },
})

defineEmits(['close'])

const tab = ref('binding')
const busy = ref(false)
const message = ref('')
const messageIsError = ref(false)
const behaviorMessage = ref('')
const behaviorMessageIsError = ref(false)
const drift = ref(null)

const binding = ref({})
const behaviors = ref([])
const schemaList = ref([])
const tableList = ref([])
const columns = ref([])
const sample = ref({ columns: [], rows: [] })
const mapping = reactive({})
const testArgs = reactive({})
const preview = ref({})

const form = reactive({
  datasource: '',
  source_schema: '',
  table: '',
  base_conditions: [],
  label_property: '',
})

const behaviorForm = reactive({
  behavior_name: '',
  description: '',
  golden_question: '',
  sql_template: '',
  parameters: [],
})

const includedProperties = computed(() =>
  columns.value
    .filter((col) => mapping[col.name]?.include)
    .map((col) => mapping[col.name].property)
    .filter(Boolean)
)

const canSaveBinding = computed(
  () => Boolean(form.datasource && form.table && includedProperties.value.length)
)

const isExistingBehavior = computed(() =>
  behaviors.value.some((b) => b.name === behaviorForm.behavior_name)
)

function formatCell(value) {
  if (value === null || value === undefined) return ''
  const text = typeof value === 'object' ? JSON.stringify(value) : String(value)
  return text.length > 60 ? `${text.slice(0, 60)}…` : text
}

function setMessage(text, isError = false) {
  message.value = text
  messageIsError.value = isError
}

function setBehaviorMessage(text, isError = false) {
  behaviorMessage.value = text
  behaviorMessageIsError.value = isError
}

function resetMapping(existing = []) {
  const byColumn = Object.fromEntries(existing.map((item) => [item.column, item]))
  for (const key of Object.keys(mapping)) delete mapping[key]
  for (const col of columns.value) {
    const prior = byColumn[col.name]
    mapping[col.name] = {
      include: Boolean(prior),
      property: prior?.property || col.name,
      type: prior?.type || guessType(col.type),
      key: (binding.value.key_columns || []).includes(col.name) || col.primary_key,
      pii: Boolean(prior?.pii),
    }
  }
}

function guessType(sqlType) {
  const text = (sqlType || '').toLowerCase()
  if (text.includes('bool')) return 'boolean'
  if (text.includes('int') || text.includes('serial')) return 'integer'
  if (/numeric|decimal|float|double|real|money/.test(text)) return 'float'
  if (/timestamp|datetime|date|time/.test(text)) return 'date'
  return 'string'
}

async function loadBinding() {
  const data = await props.api.loadClassBinding(props.className)
  binding.value = data.binding || {}
  behaviors.value = data.behaviors || []
  form.datasource = binding.value.datasource || ''
  form.source_schema = binding.value.source_schema || ''
  form.table = binding.value.table_name || ''
  form.label_property = binding.value.label_property || ''
  form.base_conditions = (binding.value.base_conditions || []).map((c) => ({
    column: c.column || '',
    op: c.op || '=',
    value: c.value ?? '',
    value_type: c.value_type || 'string',
  }))
  if (form.datasource) {
    schemaList.value = await props.api.loadDatasourceSchemas(form.datasource)
    tableList.value = await props.api.loadDatasourceTables(form.datasource, form.source_schema)
    if (form.table) await refreshColumns()
  }
}

async function refreshColumns() {
  columns.value = await props.api.loadDatasourceColumns(
    form.datasource, form.table, form.source_schema
  )
  sample.value = await props.api.loadDatasourceSample(form.datasource, form.table, 5)
  resetMapping(binding.value.column_map || [])
}

async function onDatasourceChange() {
  form.source_schema = ''
  form.table = ''
  columns.value = []
  sample.value = { columns: [], rows: [] }
  schemaList.value = form.datasource ? await props.api.loadDatasourceSchemas(form.datasource) : []
  tableList.value = form.datasource ? await props.api.loadDatasourceTables(form.datasource) : []
}

async function onSchemaChange() {
  form.table = ''
  columns.value = []
  tableList.value = await props.api.loadDatasourceTables(form.datasource, form.source_schema)
}

async function onTableChange() {
  if (form.table) await refreshColumns()
}

function addCondition() {
  form.base_conditions.push({
    column: columns.value[0]?.name || '',
    op: '=',
    value: '',
    value_type: 'string',
  })
}

async function onSaveBinding() {
  busy.value = true
  setMessage('')
  try {
    const columnMap = columns.value
      .filter((col) => mapping[col.name].include)
      .map((col) => ({
        property: mapping[col.name].property || col.name,
        column: col.name,
        type: mapping[col.name].type,
        pii: mapping[col.name].pii,
      }))
    const keyColumns = columns.value
      .filter((col) => mapping[col.name].key)
      .map((col) => col.name)
    const result = await props.api.saveClassBinding(props.className, {
      datasource: form.datasource,
      table: form.table,
      source_schema: form.source_schema,
      column_map: columnMap,
      key_columns: keyColumns,
      base_conditions: form.base_conditions,
      label_property: form.label_property,
    })
    if (result.error) {
      setMessage(result.error, true)
    } else {
      setMessage(
        result.catalog_verified === false
          ? '저장했습니다. (데이터 패브릭에 연결할 수 없어 컬럼 검증은 건너뛰었습니다)'
          : '저장했습니다.'
      )
      await loadBinding()
    }
  } finally {
    busy.value = false
  }
}

async function onDeleteBinding() {
  busy.value = true
  try {
    await props.api.deleteClassBinding(props.className)
    setMessage('연결을 해제했습니다.')
    await loadBinding()
  } finally {
    busy.value = false
  }
}

async function onValidate() {
  busy.value = true
  try {
    const result = await props.api.validateClassBinding(props.className)
    drift.value = result.error ? null : result
    if (result.error) setMessage(result.error, true)
  } finally {
    busy.value = false
  }
}

function resetBehaviorForm() {
  behaviorForm.behavior_name = ''
  behaviorForm.description = ''
  behaviorForm.golden_question = ''
  behaviorForm.sql_template = ''
  behaviorForm.parameters = []
  preview.value = {}
  setBehaviorMessage('')
}

async function selectBehavior(item) {
  const data = await props.api.loadClassBinding(props.className)
  const full = (data.behaviors || []).find((b) => b.name === item.name)
  behaviorForm.behavior_name = item.name
  behaviorForm.description = full?.description || ''
  behaviorForm.golden_question = full?.golden_question || ''
  behaviorForm.sql_template = full?.sql_template || ''
  behaviorForm.parameters = (full?.parameters || []).map((p) => ({ ...p }))
  preview.value = {}
  setBehaviorMessage('')
}

function addParameter() {
  behaviorForm.parameters.push({ name: '', type: 'string', required: true, default: '' })
}

function behaviorPayload() {
  return {
    sql_template: behaviorForm.sql_template,
    description: behaviorForm.description,
    golden_question: behaviorForm.golden_question,
    parameters: behaviorForm.parameters.map((p) => ({
      name: p.name,
      type: p.type,
      required: p.required,
      ...(p.default === '' || p.default === undefined ? {} : { default: p.default }),
    })),
  }
}

async function onPreviewBehavior() {
  busy.value = true
  setBehaviorMessage('')
  try {
    const result = await props.api.previewBehavior(props.className, {
      ...behaviorPayload(),
      behavior_name: behaviorForm.behavior_name || 'preview',
      arguments: { ...testArgs },
    })
    if (result.error) {
      preview.value = { sql: result.sql || '' }
      setBehaviorMessage(result.error, true)
    } else {
      preview.value = result
      setBehaviorMessage(`${result.row_count}건을 조회했습니다.`)
    }
  } finally {
    busy.value = false
  }
}

async function onSaveBehavior() {
  busy.value = true
  setBehaviorMessage('')
  try {
    const result = await props.api.saveBehavior(
      props.className, behaviorForm.behavior_name, behaviorPayload()
    )
    if (result.error) {
      setBehaviorMessage(result.detail ? `${result.error}: ${result.detail}` : result.error, true)
    } else {
      setBehaviorMessage(
        result.smoke_test === 'passed'
          ? '저장했습니다. (실제 실행으로 검증됨)'
          : '저장했습니다. (기본값이 없어 실행 검증은 건너뛰었습니다)'
      )
      await loadBinding()
    }
  } finally {
    busy.value = false
  }
}

async function onDeleteBehavior() {
  busy.value = true
  try {
    await props.api.deleteBehavior(props.className, behaviorForm.behavior_name)
    resetBehaviorForm()
    await loadBinding()
  } finally {
    busy.value = false
  }
}

watch(() => props.className, loadBinding, { immediate: true })
</script>
