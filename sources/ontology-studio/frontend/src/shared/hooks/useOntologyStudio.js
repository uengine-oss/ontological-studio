import { computed, nextTick, onMounted, onUnmounted, reactive, ref } from 'vue'

// `??` 이지 `||` 가 아니다: 데스크톱 셸(Electron)은 앱 origin 포트를 런타임에 정하므로
// 빌드 시점에 절대 URL 을 구울 수 없다. `VITE_API_BASE=` (빈 문자열)로 빌드하면 여기가
// 빈 값으로 남아 모든 호출이 same-origin 상대 경로가 되고, 셸의 로컬 웹서버가 그것을
// 백엔드로 프록시한다. 값을 준 컨테이너 배포는 동작이 그대로다.
const API = import.meta.env.VITE_API_BASE ?? 'http://localhost:8000'
// `new URL()` 의 base. API 가 빈 문자열이면 첫 인자가 상대 경로가 되어 base 없이는
// TypeError 가 난다.
const API_URL_BASE = typeof window !== 'undefined' ? window.location.origin : undefined
const DEFAULT_BUILD_PROMPT = '업로드된 문서를 바탕으로 Golden Question에 답할 수 있는 온톨로지를 구축해줘.'
const DEFAULT_REVIEW_PROMPT = '방금 검토 피드백을 반영해서 Golden Question에 더 잘 답할 수 있도록 온톨로지를 개선해줘.'

const NEO4J_TOOLS = [
  'neo4j_cypher',
  'neo4j_cypher_readonly',
  'schema_create_class',
  'schema_create_relationship_type',
  'schema_get',
  'entity_create',
  'entity_search',
  'relationship_create',
  // 표준 MCP 경유 답변 (spec 012). 이름이 바뀌었을 뿐 같은 성격의 조회다 —
  // 빠뜨리면 도구 칩이 전부 'TOOL' 로 떨어져 어떤 층을 건드렸는지 안 보인다.
  'ontology_graph_schema',
  'ontology_graph_cypher',
  'ontology_list_entities',
  'ontology_resolve_entity',
  'ontology_list_schemas',
  'ontology_get_schema',
]

const DATASOURCE_TOOLS = [
  'datasource_list',
  'datasource_describe',
  'datasource_query_preview',
  'class_bind_datasource',
  'class_unbind_datasource',
  'class_binding_get',
  'behavior_create',
  'behavior_delete',
  'behavior_list',
  'behavior_invoke',
  'entity_fetch',
  'datasource_nl_query',
  // 표준 MCP 경유 (spec 012)
  'ontology_get_datasource_schema',
  'ontology_query_datasource_sql',
]

const MODES = {
  build: {
    key: 'build',
    label: '온톨로지 구축',
    description: '문서를 분석하고 스키마, 엔티티, 관계를 생성하는 작업 모드입니다.',
    inputPlaceholder: '추가 지시사항이 있으면 입력하세요. 비워두면 설정한 의도와 Golden Question 기준으로 바로 구축합니다.',
    allowsFiles: true,
    examples: [
      '업로드한 문서에서 엔티티를 추출해줘',
      '현재 스키마를 보여줘',
      '문서 내용을 바탕으로 관계 유형을 제안해줘',
    ],
  },
  answer: {
    key: 'answer',
    label: '질문 응답',
    description: '이미 구축된 온톨로지를 조회해 구체적인 질문에 답변하는 모드입니다.',
    inputPlaceholder: '구축된 온톨로지에 대한 질문을 입력하세요...',
    allowsFiles: false,
    examples: [
      '현재 그래프에 어떤 클래스와 관계가 정의되어 있어?',
      'Company 클래스 엔티티를 찾아줘',
      'Person과 Company 사이에 어떤 관계가 있는지 설명해줘',
    ],
  },
  // 질의·액션 (spec 014). 레일 메뉴 하나로 질문도 하고 액션도 지시한다 — 백엔드 `act` 모드
  // (답변 지시문 + 액션 지시문). 에이전트는 계획(plan)까지 만들고, 승인은 사람이 plan 카드에서 한다.
  // `answer` 는 레일에 없지만 옛 세션을 열 때와 외부 클라이언트를 위해 남겨 둔다.
  act: {
    key: 'act',
    label: '질의·액션',
    description: '구축된 온톨로지에 질문하고, 지시하면 정의된 액션을 계획해 승인·확인을 거쳐 외부 시스템에 실행합니다. 실행한 것은 "취소해"로 되돌릴 수 있습니다.',
    inputPlaceholder: '질문하거나 지시하세요. 예: 온도가 80도를 넘는 설비는? / 그 설비들 점검 모드로 바꿔 줘 (사유: 과열 점검)',
    allowsFiles: false,
    examples: [
      '온도가 80도를 넘는 설비는 어떤 것들이야?',
      '온도가 80도를 넘는 설비를 점검 모드로 바꿔 줘. 사유는 과열 점검.',
      '방금 점검 전환을 취소해 줘.',
      '어떤 액션을 쓸 수 있어?',
    ],
  },
}

const MODE_KEYS = Object.keys(MODES)

function createBuildBrief() {
  return {
    intent: '',
    goldenQuestions: [''],
    // 골든 커맨드 (spec 014) — 이 온톨로지가 실행할 수 있어야 하는 지시. 선택 입력이다.
    goldenCommands: [''],
    // [{ name, schemas: [] }] — tables in these datasources become virtual classes.
    datasources: [],
    // 서비스 레지스트리에 등록된 시스템 이름 — 골든 커맨드의 액션이 부를 곳.
    systems: [],
  }
}

function createModeState(targetMode) {
  return {
    draft: '',
    messages: [],
    todos: [],
    skills: [],
    refFiles: [],
    buildBrief: targetMode === 'build' ? createBuildBrief() : null,
  }
}

function normalizeGoldenQuestions(items = []) {
  return items.map((item) => item.trim()).filter(Boolean)
}

function createReviewItem(item) {
  return {
    question: item.question || '',
    answer: item.answer || '',
    status: item.status || 'answerable',
    confidence: item.confidence || 'medium',
    verdict: null,
    feedback: '',
  }
}

function createBuildReport(report) {
  return {
    intent: report.intent || '',
    summary: report.summary || '',
    nextAction: report.next_action || report.nextAction || '',
    goldenQuestions: Array.isArray(report.golden_questions)
      ? report.golden_questions.map(createReviewItem)
      : [],
    // 골든 커맨드 → 액션 → 단계 → 검증 (spec 014). verified 는 백엔드가 저장소 기록으로 덮어쓴 값.
    goldenCommands: Array.isArray(report.golden_commands) ? report.golden_commands : [],
    // 백엔드가 붙인 검수 현황(저장소의 실제 숫자) — 에이전트가 적은 값이 아니다.
    quality: report.quality || null,
  }
}

export function useOntologyStudio() {
  const mode = ref('build')
  const modeOptions = Object.values(MODES)
  const modeState = reactive({
    build: createModeState('build'),
    answer: createModeState('answer'),
    act: createModeState('act'),
  })
  const isStreaming = ref(false)
  const uploadedFiles = ref([])
  const outputFiles = ref([])
  const sessionId = ref('default')
  const sessions = ref([])
  const panelOpen = reactive({
    todos: true,
    context: true,
    files: true,
    schema: true,
  })
  const neo4jConnected = ref(false)
  const schema = ref({ classes: [], relationships: [] })
  const entityCounts = ref([])
  const graphData = ref({ nodes: [], edges: [] })
  const traversedNodeIds = ref([])
  const schemas = ref([])
  const selectedSchema = ref(null)
  const datasourceAvailable = ref(false)
  const datasources = ref([])
  const bindingEditorClass = ref('')
  // className -> { datasource, schema, table } for badges and tooltips.
  const classBindings = computed(() =>
    Object.fromEntries(
      (schema.value.classes || [])
        .filter((cls) => cls.binding)
        .map((cls) => [cls.name, cls.binding])
    )
  )
  const bindingEditorOpen = computed(() => Boolean(bindingEditorClass.value))
  const currentModeMeta = computed(() => MODES[mode.value])
  const inputText = computed({
    get: () => modeState[mode.value].draft,
    set: (value) => {
      modeState[mode.value].draft = value
    },
  })
  const messages = computed(() => modeState[mode.value].messages)
  const todos = computed(() => modeState[mode.value].todos)
  const skills = computed(() => modeState[mode.value].skills)
  const refFiles = computed(() => modeState[mode.value].refFiles)
  const examples = computed(() => currentModeMeta.value.examples)
  const showFilePanel = computed(() => currentModeMeta.value.allowsFiles)
  const buildSessions = computed(() => sessions.value.filter(s => s.mode !== 'answer' && s.mode !== 'act'))
  const answerSessions = computed(() => sessions.value.filter(s => s.mode === 'answer'))
  const actSessions = computed(() => sessions.value.filter(s => s.mode === 'act'))
  const targetSchema = ref('')
  const newSchemaName = ref('')
  const buildBrief = computed(() => modeState.build.buildBrief)
  const buildIntent = computed({
    get: () => buildBrief.value.intent,
    set: (value) => {
      buildBrief.value.intent = value
      // 초안이 들어 있던 칸을 사용자가 고치면 그 순간부터 사용자의 것이다.
      // (초안을 넣는 쪽도 이 setter 를 쓰므로, 판정은 값 비교로만 한다.)
      markBriefDraftEdited()
    },
  })
  const buildGoldenQuestions = computed(() => buildBrief.value.goldenQuestions)
  const normalizedBuildGoldenQuestions = computed(() =>
    normalizeGoldenQuestions(buildBrief.value.goldenQuestions)
  )
  const buildDatasources = computed(() => buildBrief.value.datasources)
  const buildGoldenCommands = computed(() => buildBrief.value.goldenCommands)
  const normalizedBuildGoldenCommands = computed(() =>
    normalizeGoldenQuestions(buildBrief.value.goldenCommands || [])
  )
  const buildSystems = computed(() => buildBrief.value.systems)
  // A datasource-only ontology needs no documents: the tables are the source.
  const isBuildBriefReady = computed(
    () =>
      Boolean(buildIntent.value.trim()) &&
      normalizedBuildGoldenQuestions.value.length > 0 &&
      (uploadedFiles.value.length > 0 || buildDatasources.value.length > 0 || buildSystems.value.length > 0)
  )
  const canSend = computed(() => {
    if (isStreaming.value) {
      return false
    }
    if (mode.value === 'build') {
      return isBuildBriefReady.value
    }
    return Boolean(inputText.value.trim())
  })
  const effectiveInputPlaceholder = computed(() => {
    if (mode.value === 'build' && !isBuildBriefReady.value) {
      return '파일 또는 데이터소스를 1개 이상 선택하고, 의도 1개, Golden Question 최소 1개를 입력하세요...'
    }
    return currentModeMeta.value.inputPlaceholder
  })

  let neo4jInterval = null
  let activeEventSource = null

  /**
   * 지금 **실제로** 흐르는 스트림이 있는가.
   *
   * `isStreaming` 만 보면 안 된다 — 종료 이벤트 없이 끊긴 스트림이 그 깃발을 켠 채로
   * 남긴다. 그러면 보내기 버튼도 초안 버튼도 영영 잠긴다.
   */
  function hasActiveStream() {
    return Boolean(activeEventSource) && activeEventSource.readyState !== 2 // 2 = CLOSED
  }

  /** 끝난(또는 끊긴) 스트림의 흔적을 치운다. 흐르는 중이면 건드리지 않는다. */
  function closeStaleStream() {
    if (hasActiveStream()) return
    activeEventSource = null
    isStreaming.value = false
  }

  function getModeState(targetMode = mode.value) {
    return modeState[targetMode]
  }

  function replaceItems(target, items) {
    target.splice(0, target.length, ...items)
  }

  function resetModeState(targetMode) {
    const state = getModeState(targetMode)
    state.draft = ''
    replaceItems(state.messages, [])
    replaceItems(state.todos, [])
    replaceItems(state.skills, [])
    replaceItems(state.refFiles, [])
    if (state.buildBrief) {
      state.buildBrief.intent = ''
      replaceItems(state.buildBrief.goldenQuestions, [''])
      replaceItems(state.buildBrief.goldenCommands, [''])
      replaceItems(state.buildBrief.datasources, [])
      replaceItems(state.buildBrief.systems, [])
      resetBriefDraft()
    }
  }

  // -------------------------------------------------------------------------
  // Data sources: catalog, bindings, behaviors
  //
  // Everything goes through the studio backend, which proxies data-fabric —
  // one base URL and no separate CORS setup. When the fabric is unreachable
  // the picker simply stays hidden and the document flow is unaffected.
  // -------------------------------------------------------------------------

  async function loadDatasources(refresh = false) {
    try {
      const res = await fetch(`${API}/api/datasources${refresh ? '?refresh=true' : ''}`)
      const data = await res.json()
      datasources.value = data.datasources || []
      datasourceAvailable.value = !data.degraded && datasources.value.length > 0
    } catch {
      datasources.value = []
      datasourceAvailable.value = false
    }
  }

  async function loadDatasourceSchemas(name) {
    try {
      const res = await fetch(`${API}/api/datasources/${encodeURIComponent(name)}/schemas`)
      return (await res.json()).schemas || []
    } catch {
      return []
    }
  }

  async function loadDatasourceTables(name, schemaName = '') {
    try {
      const url = new URL(`${API}/api/datasources/${encodeURIComponent(name)}/tables`, API_URL_BASE)
      if (schemaName) url.searchParams.set('schema', schemaName)
      const res = await fetch(url)
      return (await res.json()).tables || []
    } catch {
      return []
    }
  }

  async function loadDatasourceColumns(name, table, schemaName = '') {
    try {
      const url = new URL(
        `${API}/api/datasources/${encodeURIComponent(name)}/tables/${encodeURIComponent(table)}/columns`,
        API_URL_BASE
      )
      if (schemaName) url.searchParams.set('schema', schemaName)
      const res = await fetch(url)
      return (await res.json()).columns || []
    } catch {
      return []
    }
  }

  async function loadDatasourceSample(name, table, limit = 5) {
    try {
      const url = new URL(
        `${API}/api/datasources/${encodeURIComponent(name)}/tables/${encodeURIComponent(table)}/sample`,
        API_URL_BASE
      )
      url.searchParams.set('limit', String(limit))
      const res = await fetch(url)
      return await res.json()
    } catch {
      return { columns: [], rows: [] }
    }
  }

  function toggleBuildDatasource(name) {
    const list = buildDatasources.value
    const index = list.findIndex((item) => item.name === name)
    if (index >= 0) {
      list.splice(index, 1)
    } else {
      list.push({ name, schemas: [] })
    }
    scheduleBriefDraft()
  }

  function toggleBuildDatasourceSchema(name, schemaName) {
    const entry = buildDatasources.value.find((item) => item.name === name)
    if (!entry) return
    const index = entry.schemas.indexOf(schemaName)
    if (index >= 0) {
      entry.schemas.splice(index, 1)
    } else {
      entry.schemas.push(schemaName)
    }
    scheduleBriefDraft()
  }

  function isBuildDatasourceSelected(name) {
    return buildDatasources.value.some((item) => item.name === name)
  }

  function openBindingEditor(className) {
    bindingEditorClass.value = className || ''
  }

  function closeBindingEditor() {
    bindingEditorClass.value = ''
  }

  async function loadClassBinding(className) {
    try {
      const res = await fetch(
        `${API}/api/schema/classes/${encodeURIComponent(className)}/binding`
      )
      return await res.json()
    } catch (error) {
      return { error: String(error) }
    }
  }

  async function saveClassBinding(className, payload) {
    const res = await fetch(
      `${API}/api/schema/classes/${encodeURIComponent(className)}/binding`,
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      }
    )
    const data = await res.json()
    await refreshSchema()
    return data
  }

  async function deleteClassBinding(className) {
    const res = await fetch(
      `${API}/api/schema/classes/${encodeURIComponent(className)}/binding`,
      { method: 'DELETE' }
    )
    const data = await res.json()
    await refreshSchema()
    return data
  }

  async function validateClassBinding(className) {
    try {
      const res = await fetch(
        `${API}/api/schema/classes/${encodeURIComponent(className)}/binding/validate`
      )
      return await res.json()
    } catch (error) {
      return { error: String(error) }
    }
  }

  async function saveBehavior(className, behaviorName, payload) {
    const res = await fetch(
      `${API}/api/schema/classes/${encodeURIComponent(className)}/behaviors/${encodeURIComponent(behaviorName)}`,
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      }
    )
    const data = await res.json()
    await refreshSchema()
    return data
  }

  async function deleteBehavior(className, behaviorName) {
    const res = await fetch(
      `${API}/api/schema/classes/${encodeURIComponent(className)}/behaviors/${encodeURIComponent(behaviorName)}`,
      { method: 'DELETE' }
    )
    const data = await res.json()
    await refreshSchema()
    return data
  }

  async function previewBehavior(className, payload) {
    const res = await fetch(
      `${API}/api/schema/classes/${encodeURIComponent(className)}/behaviors/preview`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      }
    )
    return await res.json()
  }

  async function invokeBehavior(className, behaviorName, args = {}, limit = 0) {
    const res = await fetch(
      `${API}/api/schema/classes/${encodeURIComponent(className)}/behaviors/${encodeURIComponent(behaviorName)}/invoke`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ arguments: args, limit }),
      }
    )
    return await res.json()
  }

  /**
   * Build an ontology straight from registered table structure — no LLM.
   * `dryRun` returns the plan so the user sees what would be created first.
   */
  // Which build strategy fits the inputs the user has actually supplied. The
  // backend decides so the answer stays identical between the UI and the agent;
  // duplicating the decision table here would let the two drift.
  async function recommendBuildStrategy({
    hasDocuments = false, datasource = '', schema = '', intent = '', maxLag = 2,
  } = {}) {
    const params = new URLSearchParams({
      has_documents: String(Boolean(hasDocuments)),
      datasource,
      schema,
      intent,
      max_lag: String(maxLag),
    })
    try {
      const res = await fetch(`${API}/api/build-strategy/recommend?${params}`)
      return await res.json()
    } catch (err) {
      // Never block the brief on this: it is guidance, not a gate.
      return { error: String(err), recommended: '', available: [], unavailable: [] }
    }
  }

  // ── Strategy 1: document entities bound back to catalog tables ────────────

  async function reverseBindPreview(schemaId, datasource, sourceSchema) {
    const res = await fetch(
      `${API}/api/schema/${encodeURIComponent(schemaId)}/reverse-bind/preview`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ datasource, source_schema: sourceSchema }),
      },
    )
    return await res.json()
  }

  async function reverseBindApply(
    schemaId, datasource, sourceSchema, bindings = [], includeAuto = true,
  ) {
    const res = await fetch(
      `${API}/api/schema/${encodeURIComponent(schemaId)}/reverse-bind/apply`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          datasource,
          source_schema: sourceSchema,
          bindings,
          include_auto: includeAuto,
        }),
      },
    )
    const data = await res.json()
    if (!data.error) await refreshAll()
    return data
  }

  // ── Strategy 2: causal discovery ──────────────────────────────────────────

  async function causalDiscover(schemaId, payload) {
    const res = await fetch(
      `${API}/api/schema/${encodeURIComponent(schemaId)}/causal/discover`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    )
    return await res.json()
  }

  async function causalHypotheses(schemaId, decision = '') {
    const query = decision ? `?decision=${encodeURIComponent(decision)}` : ''
    const res = await fetch(
      `${API}/api/schema/${encodeURIComponent(schemaId)}/causal/hypotheses${query}`,
    )
    const data = await res.json()
    return data.hypotheses || []
  }

  async function causalDecide(schemaId, decisions) {
    const res = await fetch(
      `${API}/api/schema/${encodeURIComponent(schemaId)}/causal/decide`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ decisions }),
      },
    )
    return await res.json()
  }

  // Only approved edges become relationships, so this is what the graph changes
  // on -- hence the refresh.
  async function causalApply(schemaId) {
    const res = await fetch(
      `${API}/api/schema/${encodeURIComponent(schemaId)}/causal/apply`,
      { method: 'POST' },
    )
    const data = await res.json()
    if (!data.error) await refreshAll()
    return data
  }

  async function generateFromCatalog(payload, dryRun = false) {
    const res = await fetch(`${API}/api/schema/generate-from-catalog`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...payload, dry_run: dryRun }),
    })
    const data = await res.json()
    if (!dryRun && !data.error) await refreshAll()
    return data
  }

  async function fetchVirtualEntities(className, filters = {}, limit = 50) {
    const res = await fetch(
      `${API}/api/schema/classes/${encodeURIComponent(className)}/fetch`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ filters, limit }),
      }
    )
    return await res.json()
  }

  function isNeo4jTool(name) {
    return NEO4J_TOOLS.includes(name)
  }

  function isDatasourceTool(name) {
    return DATASOURCE_TOOLS.includes(name)
  }

  function scrollBottom() {
    nextTick(() => {
      const chat = document.querySelector('.chat-messages')
      if (chat) {
        chat.scrollTop = chat.scrollHeight
      }
    })
  }

  function setMode(nextMode) {
    if (!MODES[nextMode] || isStreaming.value) {
      return
    }
    if (nextMode === mode.value) {
      // Same mode clicked again → start a fresh blank session locally
      // Persist current messages before clearing
      const currentState = getModeState(nextMode)
      if (currentState.messages.length > 0) {
        persistMessages(nextMode)
      }
      // Generate a local pending ID (will be created on first send)
      const pendingId = `pending_${Date.now()}`
      sessionId.value = pendingId
      for (const key of MODE_KEYS) {
        resetModeState(key)
      }
      uploadedFiles.value = []
      outputFiles.value = []
      traversedNodeIds.value = []
      return
    }
    mode.value = nextMode
    scrollBottom()
  }

  function setBuildGoldenQuestion(index, value) {
    if (buildBrief.value.goldenQuestions[index] === undefined) {
      return
    }
    buildBrief.value.goldenQuestions[index] = value
    markBriefDraftEdited()
  }

  function addBuildGoldenQuestion() {
    buildBrief.value.goldenQuestions.push('')
    markBriefDraftEdited()
  }

  function importBuildGoldenQuestions(questions) {
    const existing = buildBrief.value.goldenQuestions
    const hasOnlyEmptySlot = existing.length === 1 && !existing[0].trim()
    if (hasOnlyEmptySlot) {
      buildBrief.value.goldenQuestions = [...questions]
    } else {
      buildBrief.value.goldenQuestions.push(...questions)
    }
    markBriefDraftEdited()
  }

  function removeBuildGoldenQuestion(index) {
    if (buildBrief.value.goldenQuestions.length === 1) {
      buildBrief.value.goldenQuestions[0] = ''
      markBriefDraftEdited()
      return
    }
    buildBrief.value.goldenQuestions.splice(index, 1)
    markBriefDraftEdited()
  }

  // ── 골든 커맨드 · 연결 시스템 (spec 014) ────────────────────────────────────
  function setBuildGoldenCommand(index, value) {
    if (buildBrief.value.goldenCommands[index] === undefined) return
    buildBrief.value.goldenCommands[index] = value
  }

  function addBuildGoldenCommand() {
    buildBrief.value.goldenCommands.push('')
  }

  function removeBuildGoldenCommand(index) {
    if (buildBrief.value.goldenCommands.length === 1) {
      buildBrief.value.goldenCommands[0] = ''
      return
    }
    buildBrief.value.goldenCommands.splice(index, 1)
  }

  function toggleBuildSystem(name) {
    const list = buildBrief.value.systems
    const at = list.indexOf(name)
    if (at >= 0) list.splice(at, 1)
    else list.push(name)
  }

  // ── 브리프 초안 (에이전트가 소스를 보고 채워 주는 의도·골든 퀘스천) ─────────
  //
  // 세 가지가 이 설계를 정한다.
  //
  //  1. **사용자를 막지 않는다.** 생성은 백그라운드에서 돌고 입력 칸은 계속 열려 있다.
  //     실패해도 상태만 남기고 브리프 작성은 그대로 진행된다.
  //  2. **사용자가 쓴 것을 덮지 않는다.** 비어 있거나 "직전에 우리가 넣은 초안 그대로"인
  //     칸만 채운다. 초안을 사용자가 한 글자라도 고쳤으면 그 순간부터 사용자의 것이다.
  //  3. **초안임이 보여야 한다.** 어느 칸이 초안인지 화면이 표시할 수 있도록 플래그를 둔다.
  const briefDraft = reactive({
    status: 'idle', // idle | loading | ready | error
    note: '',
    error: '',
    intentIsDraft: false,
    questionsAreDraft: false,
    // 질문별 근거. 초안이 지어낸 것이 아님을 사용자가 확인할 수 있게 한다.
    evidence: [],
  })

  // 우리가 마지막으로 넣은 초안. "사용자가 고쳤는가" 는 이 값과의 비교로만 판정한다 —
  // 입력 이벤트를 추적하는 방식은 파일 불러오기·세션 복원 같은 경로를 빠뜨린다.
  let draftIntentText = ''
  let draftQuestionsText = ''
  let draftTimer = null
  let draftAbort = null

  const questionsKey = (items) => JSON.stringify(normalizeGoldenQuestions(items))

  function resetBriefDraft() {
    clearTimeout(draftTimer)
    draftAbort?.abort()
    draftAbort = null
    draftIntentText = ''
    draftQuestionsText = ''
    briefDraft.status = 'idle'
    briefDraft.note = ''
    briefDraft.error = ''
    briefDraft.intentIsDraft = false
    briefDraft.questionsAreDraft = false
    briefDraft.evidence = []
  }

  function markBriefDraftEdited() {
    if (briefDraft.intentIsDraft && buildIntent.value !== draftIntentText) {
      briefDraft.intentIsDraft = false
    }
    if (briefDraft.questionsAreDraft && questionsKey(buildGoldenQuestions.value) !== draftQuestionsText) {
      briefDraft.questionsAreDraft = false
    }
  }

  /**
   * 소스 선택이 바뀔 때마다 부르되 마지막 것만 실행한다. 스키마 칩을 연달아 누르면
   * 사람에게는 한 번의 선택이지만 이벤트는 여러 번 온다 — 그때마다 에이전트를 띄우면
   * 앞선 실행들은 전부 버려지는 CLI 프로세스가 된다.
   */
  function scheduleBriefDraft() {
    if (mode.value !== 'build') return
    clearTimeout(draftTimer)
    draftTimer = setTimeout(() => requestBriefDraft(), 900)
  }

  /**
   * `force` 는 **사용자가 직접 눌렀다**는 뜻이다 — 그때는 조용히 끝내지 않는다.
   *
   * 자동 호출(입력이 바뀔 때마다)은 조건이 안 맞으면 그냥 넘어가는 것이 맞다. 하지만 사람이
   * 「초안 다시 생성」을 눌렀는데 아무 일도 안 일어나면 **버튼이 고장 난 것으로 보인다**
   * (실제로 그렇게 신고됐다). 이유를 화면에 남긴다.
   */
  async function requestBriefDraft({ force = false } = {}) {
    clearTimeout(draftTimer)
    // **끊긴 스트림의 흔적을 먼저 치운다.**
    //
    // `isStreaming` 은 EventSource 를 만들기 직전에 켜지고 종료 이벤트에서 꺼진다. 그런데
    // 세션을 바꾸거나 스트림이 종료 이벤트 없이 끊기면 **켜진 채로 남는다.** 그 상태에서는
    // 이 버튼이 `:disabled` 라 클릭 자체가 발생하지 않아, 아래 안내조차 닿지 못하고
    // **아무 반응이 없는 화면**이 된다. 실제로 그 증상으로 신고됐다.
    //
    // 실제로 흐르는 스트림이 있는지는 `activeEventSource` 가 말해 준다. 없는데 켜져
    // 있으면 그것은 상태가 아니라 찌꺼기다.
    if (isStreaming.value && !hasActiveStream()) {
      isStreaming.value = false
    }

    if (isStreaming.value) {
      // `status` 를 함께 바꿔야 화면에 보인다 — 오류 문구는 `status === 'error'` 일 때만
      // 그려진다(`OntologyBuildBriefPanel.vue`). `error` 만 채우면 여전히 무반응이다.
      if (force) {
        briefDraft.status = 'error'
        briefDraft.error = '에이전트가 응답하는 중입니다. 끝난 뒤 다시 눌러 주세요.'
      }
      return
    }

    const documents = uploadedFiles.value.map((f) => f.name || String(f)).filter(Boolean)
    const datasources = buildDatasources.value.map((item) => ({
      name: item.name,
      schemas: [...(item.schemas || [])],
    }))
    if (!documents.length && !datasources.length) {
      briefDraft.note = ''
      if (force) {
        briefDraft.status = 'error'
        briefDraft.error = '초안을 만들 근거가 없습니다 — 문서를 올리거나 데이터소스를 선택하세요.'
      } else {
        briefDraft.status = 'idle'
        briefDraft.error = ''
      }
      return
    }

    // 사용자가 이미 둘 다 직접 채웠으면 부를 이유가 없다. 초안은 빈 칸을 위한 것이다.
    const intentOwned = Boolean(buildIntent.value.trim()) && buildIntent.value !== draftIntentText
    const questionsOwned =
      normalizedBuildGoldenQuestions.value.length > 0 &&
      questionsKey(buildGoldenQuestions.value) !== draftQuestionsText
    if (!force && intentOwned && questionsOwned) return

    draftAbort?.abort()
    draftAbort = new AbortController()
    briefDraft.status = 'loading'
    briefDraft.error = ''
    briefDraft.note = ''

    try {
      const res = await fetch(`${API}/api/build-brief/draft`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        signal: draftAbort.signal,
        body: JSON.stringify({
          datasources,
          documents,
          target_schema: targetSchema.value || newSchemaName.value || '',
          intent: buildIntent.value,
          golden_questions: normalizedBuildGoldenQuestions.value,
        }),
      })
      // **HTTP 상태를 먼저 본다.**
      //
      // 이걸 빠뜨려서 오래 헤맸다. 404 의 본문은 `{"detail":"Not Found"}` 이고 `error`
      // 필드가 없다. 그래서 아래로 흘러가 `intent` 도 `questions` 도 없는 채
      // **`status = 'ready'`** 가 됐다 — 화면은 "아래는 에이전트 초안입니다" 라고 말하는데
      // 칸은 비어 있고, 다시 눌러도 같은 일이 조용히 반복된다.
      //
      // 실측(2026-08-07): `status=ready · 의도=0자 · 응답 404`. 사용자에게는 그냥
      // "버튼이 반응하지 않는다" 로 보였다.
      if (!res.ok) {
        const detail = await res.text().catch(() => '')
        briefDraft.status = 'error'
        briefDraft.error =
          res.status === 404
            ? '초안 생성 경로를 찾지 못했습니다 (404). 백엔드가 아직 준비 중일 수 있습니다 — 잠시 뒤 다시 시도하세요.'
            : `초안 생성 실패 (HTTP ${res.status}). ${detail.slice(0, 200)}`
        return
      }

      const data = await res.json()
      if (data.error) {
        briefDraft.status = 'error'
        briefDraft.error = data.error
        return
      }

      // 응답이 도착하는 사이에 사용자가 입력했을 수 있다. 판정은 **지금 다시** 한다.
      const intentFree = !buildIntent.value.trim() || buildIntent.value === draftIntentText
      const questionsFree =
        normalizedBuildGoldenQuestions.value.length === 0 ||
        questionsKey(buildGoldenQuestions.value) === draftQuestionsText

      const kept = []
      if (data.intent && intentFree) {
        buildIntent.value = data.intent
        draftIntentText = data.intent
        briefDraft.intentIsDraft = true
      } else if (data.intent) {
        kept.push('구축 의도')
      }

      const questions = (data.questions || []).map((q) => q.question).filter(Boolean)
      if (questions.length && questionsFree) {
        replaceItems(buildBrief.value.goldenQuestions, questions)
        draftQuestionsText = questionsKey(questions)
        briefDraft.questionsAreDraft = true
        briefDraft.evidence = data.questions
      } else if (questions.length) {
        kept.push('Golden Question')
      }

      // 성공했는데 **아무것도 오지 않은** 경우를 성공으로 치지 않는다.
      //
      // `ready` 는 "초안이 있다" 는 뜻이고, 화면은 그 말을 그대로 한다("아래는 에이전트
      // 초안입니다"). 그런데 칸이 비어 있으면 사용자는 그 문장과 빈 칸 사이에서 무엇이
      // 잘못됐는지 알 수 없다. 서버가 이유를 줬으면 그것을, 안 줬으면 비었다는 사실을 말한다.
      if (!data.intent && !questions.length) {
        briefDraft.status = 'error'
        briefDraft.error =
          data.note || '초안이 비어 있습니다 — 에이전트가 소스에서 근거를 찾지 못했습니다.'
        return
      }

      briefDraft.status = 'ready'
      briefDraft.note = [
        data.note || '',
        kept.length ? `직접 입력한 항목은 그대로 두었습니다 — ${kept.join(' · ')}.` : '',
      ]
        .filter(Boolean)
        .join(' ')
    } catch (err) {
      // 중단은 **다음 호출이 곧바로 이어질 때만** 정상이다. 그 경우 뒤따르는 호출이
      // `status` 를 `loading` 으로 다시 세우므로 여기서 손대지 않는다.
      //
      // 문제는 이어지지 않는 중단이다 — 그러면 `status` 가 `loading` 에 영영 묶이고,
      // 버튼이 `:disabled` 로 굳어 **눌러도 아무 일이 없는 상태**가 된다. 그래서 이 호출이
      // 여전히 최신인 경우에만 되돌린다.
      if (err.name === 'AbortError') {
        if (draftAbort?.signal === undefined || draftAbort.signal.aborted) {
          briefDraft.status = 'idle'
        }
        return
      }
      briefDraft.status = 'error'
      briefDraft.error = String(err)
    }
  }

  function createBuildContext(reviewFeedback = []) {
    const ctx = {
      intent: buildIntent.value.trim(),
      golden_questions: [...normalizedBuildGoldenQuestions.value],
      review_feedback: reviewFeedback,
    }
    if (normalizedBuildGoldenCommands.value.length) {
      ctx.golden_commands = [...normalizedBuildGoldenCommands.value]
    }
    if (buildSystems.value.length) {
      ctx.systems = [...buildSystems.value]
    }
    // 올린 문서 이름 — 구축 지시문에 적어 두지 않으면 에이전트가 업로드 폴더를 보지 않고 「소스가 없다」고 묻는다(실측)
    const documents = uploadedFiles.value.map((f) => f.name || String(f)).filter(Boolean)
    if (documents.length) {
      ctx.documents = documents
    }
    if (buildDatasources.value.length) {
      ctx.datasources = buildDatasources.value.map((item) => ({
        name: item.name,
        schemas: [...(item.schemas || [])],
      }))
    }
    // 기존 스키마에 추가 인제스천이면 target_schema, 새로 만들 스키마면 new_schema_name —
    // 둘을 한 키로 보내면 스킬은 「대상 스키마가 지정됐으니 기존 클래스만 써라」로 읽고 멈춘다.
    if (targetSchema.value) {
      ctx.target_schema = targetSchema.value
    } else if (newSchemaName.value.trim()) {
      ctx.new_schema_name = newSchemaName.value.trim()
    }
    return ctx
  }

  function replaceAssistantText(message, text) {
    const nextSteps = []
    let inserted = false
    for (const step of message.steps) {
      if (step.type === 'token') {
        if (!inserted && text.trim()) {
          nextSteps.push({ type: 'token', text })
          inserted = true
        }
        continue
      }
      nextSteps.push(step)
    }
    if (!inserted && text.trim()) {
      nextSteps.push({ type: 'token', text })
    }
    replaceItems(message.steps, nextSteps)
  }

  function updateAssistantPreprocessState(message, data = {}) {
    message.preprocessState = {
      ...(message.preprocessState || {}),
      ...data,
    }
  }

  function normalizeReportFeedback(message) {
    const report = message?.buildReport
    if (!report) {
      return []
    }

    return report.goldenQuestions
      .filter((item) => item.verdict)
      .map((item) => ({
        question: item.question,
        answer: item.answer,
        status: item.status,
        verdict: item.verdict,
        feedback: item.feedback.trim(),
      }))
  }

  function canSubmitBuildFeedback(message) {
    const reviewFeedback = normalizeReportFeedback(message)
    const incorrectItems = reviewFeedback.filter((item) => item.verdict === 'incorrect')
    return incorrectItems.length > 0 && incorrectItems.every((item) => item.feedback)
  }

  function persistMessages(targetMode = mode.value) {
    if (sessionId.value.startsWith('pending_')) return
    const state = getModeState(targetMode)
    // Deep clone to ensure nested objects (steps, args, buildReport) are serialized
    const serializable = JSON.parse(JSON.stringify(state.messages))
    fetch(
      `${API}/api/sessions/${encodeURIComponent(sessionId.value)}/messages?mode=${targetMode}`,
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(serializable),
      }
    ).catch(() => {})
  }

  async function loadSessionMessages(targetSessionId) {
    for (const m of MODE_KEYS) {
      try {
        const res = await fetch(
          `${API}/api/sessions/${encodeURIComponent(targetSessionId)}/messages?mode=${m}`
        )
        const data = await res.json()
        const state = getModeState(m)
        if (data.messages?.length) {
          replaceItems(state.messages, data.messages)
          // Restore buildBrief from the first user message that has one
          if (m === 'build' && state.buildBrief) {
            const briefMsg = data.messages.find((msg) => msg.buildBrief)
            if (briefMsg) {
              state.buildBrief.intent = briefMsg.buildBrief.intent || ''
              replaceItems(
                state.buildBrief.goldenQuestions,
                briefMsg.buildBrief.goldenQuestions?.length
                  ? briefMsg.buildBrief.goldenQuestions
                  : ['']
              )
              replaceItems(
                state.buildBrief.goldenCommands,
                briefMsg.buildBrief.goldenCommands?.length ? briefMsg.buildBrief.goldenCommands : ['']
              )
            }
          }
          // Restore traversed node IDs from answer mode tool results
          if (m === 'answer' || m === 'act') {
            traversedNodeIds.value = extractTraversedNodeIds(data.messages)
          }
        }
      } catch {
        // ignore
      }
    }
    scrollBottom()
  }

  function extractTraversedNodeIds(messages) {
    const ids = []
    for (const msg of messages) {
      if (msg.role !== 'assistant') continue
      for (const step of msg.steps || []) {
        if (step.type !== 'tool_result') continue
        try {
          const items = JSON.parse(step.content)
          const list = Array.isArray(items) ? items : [items]
          for (const item of list) {
            if (!item || typeof item !== 'object') continue
            // vector_search: node_id field
            if (item.node_id) ids.push(item.node_id)
            // entity_search / cypher: id field (element_id format "4:uuid:num")
            else if (item.id && typeof item.id === 'string' && item.id.includes(':')) ids.push(item.id)
            // nested node dicts in cypher results
            for (const val of Object.values(item)) {
              if (val && typeof val === 'object' && val.id && typeof val.id === 'string' && val.id.includes(':')) {
                ids.push(val.id)
              }
            }
          }
        } catch {
          // not JSON, skip
        }
      }
    }
    // dedupe preserving order
    return [...new Set(ids)]
  }

  function buildStreamUrl(prompt, currentMode, buildContext = null) {
    const url = new URL(`${API}/api/stream`, API_URL_BASE)
    url.searchParams.set('prompt', prompt)
    url.searchParams.set('session_id', sessionId.value)
    url.searchParams.set('mode', currentMode)
    if (buildContext) {
      url.searchParams.set('build_context', JSON.stringify(buildContext))
    }
    return url.toString()
  }

  async function checkNeo4jStatus() {
    try {
      const res = await fetch(`${API}/api/neo4j/status`)
      const data = await res.json()
      neo4jConnected.value = data.status === 'connected'
    } catch {
      neo4jConnected.value = false
    }
  }

  async function refreshEntityCounts() {
    if (!schema.value.classes.length) {
      entityCounts.value = []
      return
    }

    try {
      const res = await fetch(`${API}/api/graph?limit=0`)
      const data = await res.json()
      const counts = {}
      for (const node of data.nodes || []) {
        for (const label of node.labels || []) {
          if (label !== '_Entity') {
            counts[label] = (counts[label] || 0) + 1
          }
        }
      }
      entityCounts.value = Object.entries(counts).map(([name, count]) => ({ name, count }))
    } catch {
      entityCounts.value = []
    }
  }

  async function fetchGraphData(className = '', limit = 200) {
    try {
      const params = new URLSearchParams()
      if (className) params.set('class_name', className)
      if (selectedSchema.value) params.set('schema_name', selectedSchema.value)
      params.set('limit', String(limit))
      const res = await fetch(`${API}/api/graph?${params}`)
      graphData.value = await res.json()
    } catch {
      graphData.value = { nodes: [], edges: [] }
    }
  }

  async function fetchSchemas() {
    try {
      const res = await fetch(`${API}/api/schemas`)
      const data = await res.json()
      schemas.value = data.schemas || []
    } catch {
      schemas.value = []
    }
  }

  async function selectSchema(schemaName) {
    selectedSchema.value = schemaName || null
    await fetchGraphData()
  }

  async function deleteSchemaEntities(schemaId) {
    try {
      await fetch(`${API}/api/schemas/${schemaId}/entities`, { method: 'DELETE' })
      await refreshSchema()
    } catch {
      // ignore
    }
  }

  async function rebuildSchema(schemaId) {
    try {
      await fetch(`${API}/api/schemas/${schemaId}/rebuild`, { method: 'POST' })
      await refreshSchema()
    } catch {
      // ignore
    }
  }

  async function refreshSchema() {
    try {
      const res = await fetch(`${API}/api/schema`)
      const data = await res.json()
      schema.value = {
        classes: data.classes || [],
        relationships: data.relationships || [],
      }
      await refreshEntityCounts()
      await fetchSchemas()
      await fetchGraphData()
    } catch {
      // ignore
    }
  }

  async function refreshFiles() {
    try {
      // 대화마다 작업 폴더가 갈린다 — 세션을 안 보내면 공용 영역이 보인다.
      const res = await fetch(`${API}/api/files?session_id=${encodeURIComponent(sessionId.value)}`)
      const data = await res.json()
      uploadedFiles.value = data.uploads || []
      outputFiles.value = data.output || []
    } catch {
      // ignore
    }
  }

  async function refreshAll() {
    await Promise.all([
      refreshFiles(),
      checkNeo4jStatus(),
      refreshSchema(),
      // An explicit refresh should also pick up newly registered datasources.
      loadDatasources(true),
    ])
  }

  async function uploadFiles(fileList) {
    if (!fileList?.length) {
      return []
    }

    const fd = new FormData()
    const names = []
    for (const file of fileList) {
      fd.append('files', file)
      names.push(file.name)
    }
    fd.append('session_id', sessionId.value)
    await fetch(`${API}/api/upload`, { method: 'POST', body: fd })
    await refreshFiles()
    return names
  }

  async function doUploadAndNotify(fileList) {
    if (!currentModeMeta.value.allowsFiles) {
      return
    }

    await ensureSessionOnServer()
    const names = await uploadFiles(fileList)
    // 문서도 소스다. 고른 즉시 초안을 뽑아 3단계 빈 칸을 채운다.
    if (names.length) scheduleBriefDraft()
    const shouldNotifyInChat = mode.value !== 'build' || getModeState().messages.length > 0
    if (names.length && shouldNotifyInChat) {
      getModeState().messages.push({
        role: 'user',
        text: `파일 업로드: ${names.join(', ')}`,
        files: names,
      })
      scrollBottom()
    }
  }

  /** 파일 패널의 파일 주소 — 업로드는 /api/uploads, 산출물은 /api/download */
  function fileUrl(kind, name, download = false) {
    const sid = encodeURIComponent(sessionId.value)
    if (kind === 'upload') {
      return `${API}/api/uploads/${encodeURIComponent(name)}?session_id=${sid}${download ? '&download=true' : ''}`
    }
    return `${API}/api/download/${encodeURIComponent(name)}?session_id=${sid}`
  }

  function downloadFile(name) {
    window.open(
      `${API}/api/download/${encodeURIComponent(name)}?session_id=${encodeURIComponent(sessionId.value)}`,
      '_blank',
    )
  }

  async function deleteUploadFile(name) {
    await fetch(
      `${API}/api/files/${encodeURIComponent(name)}?session_id=${encodeURIComponent(sessionId.value)}`,
      { method: 'DELETE' },
    )
    await refreshFiles()
  }

  async function saveClass({ name, original_name, description, properties, schema_name }) {
    await fetch(`${API}/api/schema/classes`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, original_name: original_name || '', description, properties, schema_name }),
    })
    await refreshSchema()
  }

  async function deleteClass(className) {
    await fetch(`${API}/api/schema/classes/${encodeURIComponent(className)}`, { method: 'DELETE' })
    await refreshSchema()
  }

  async function saveRelationship({ name, from_class, to_class, description, properties, schema_name }) {
    await fetch(`${API}/api/schema/relationships`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, from_class, to_class, description, properties, schema_name }),
    })
    await refreshSchema()
  }

  function selectTargetSchema(schemaName) {
    targetSchema.value = schemaName
    if (!schemaName) return
    // Load intent + golden questions from the selected schema
    const s = schemas.value.find(sc => sc.name === schemaName)
    if (s) {
      const brief = modeState.build.buildBrief
      if (s.intent) brief.intent = s.intent
      if (s.golden_questions?.length) {
        brief.goldenQuestions.splice(0, brief.goldenQuestions.length, ...s.golden_questions)
      }
      if (s.golden_commands?.length) {
        brief.goldenCommands.splice(0, brief.goldenCommands.length, ...s.golden_commands)
      }
    }
  }

  async function saveSchemaBrief(schemaName) {
    const s = schemas.value.find(sc => sc.name === schemaName)
    if (!s) return
    await fetch(`${API}/api/schemas/${encodeURIComponent(s.id)}/brief`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        intent: buildIntent.value.trim(),
        golden_questions: normalizedBuildGoldenQuestions.value,
        golden_commands: normalizedBuildGoldenCommands.value,
      }),
    })
  }

  async function deleteRelationship(name, fromClass, toClass) {
    const params = new URLSearchParams({ from_class: fromClass, to_class: toClass })
    await fetch(`${API}/api/schema/relationships/${encodeURIComponent(name)}?${params}`, { method: 'DELETE' })
    await refreshSchema()
  }

  function autoUpdateSessionTitle(currentMode, prompt) {
    // Count total user messages across all modes
    const totalUserMsgs = MODE_KEYS.reduce(
      (sum, m) => sum + getModeState(m).messages.filter(msg => msg.role === 'user').length,
      0
    )
    // Only set title on the very first user message of the session
    if (totalUserMsgs === 1 && prompt) {
      const rawTitle = prompt.length > 30 ? prompt.slice(0, 30) + '...' : prompt
      const title = rawTitle
      const params = new URLSearchParams({ title })
      // Also update schema_name if build mode
      if (currentMode === 'build') {
        const schemaName = targetSchema.value || newSchemaName.value || ''
        if (schemaName) params.set('schema_name', schemaName)
      }
      fetch(
        `${API}/api/sessions/${encodeURIComponent(sessionId.value)}?${params}`,
        { method: 'PATCH' }
      ).then(() => fetchSessions()).catch(() => {})
    }
  }

  async function ensureSessionOnServer() {
    if (sessionId.value.startsWith('pending_')) {
      const currentMode = mode.value
      const schemaName = currentMode === 'build'
        ? (targetSchema.value || newSchemaName.value || '')
        : ''
      const params = new URLSearchParams({ title: '새 대화', mode: currentMode })
      if (schemaName) params.set('schema_name', schemaName)
      const res = await fetch(`${API}/api/sessions?${params}`, { method: 'POST' })
      const session = await res.json()
      sessionId.value = session.id
      await fetchSessions()
    }
  }

  function startStreamingRequest({ currentMode, prompt, userMessage, buildContext = null }) {
    const state = getModeState(currentMode)

    state.messages.push(userMessage)
    state.draft = ''
    traversedNodeIds.value = []
    scrollBottom()

    state.messages.push({ role: 'assistant', steps: [], files: [], mode: currentMode })
    isStreaming.value = true

    const getAiMsg = () => {
      const currentMessages = getModeState(currentMode).messages
      return currentMessages[currentMessages.length - 1]
    }

    let currentTokenIdx = -1
    const es = new EventSource(buildStreamUrl(prompt, currentMode, buildContext))
    activeEventSource = es

    es.addEventListener('token', (event) => {
      const data = JSON.parse(event.data)
      const aiMsg = getAiMsg()
      if (currentTokenIdx >= 0 && aiMsg.steps[currentTokenIdx]?.type === 'token') {
        aiMsg.steps[currentTokenIdx].text += data.text
      } else {
        currentTokenIdx = aiMsg.steps.length
        aiMsg.steps.push({ type: 'token', text: data.text })
      }
      scrollBottom()
    })

    es.addEventListener('tool_start', (event) => {
      const data = JSON.parse(event.data)
      currentTokenIdx = -1
      getAiMsg().steps.push({
        type: 'tool_start',
        name: data.name,
        args: data.args || {},
        description: data.description || '',
        done: false,
      })
      scrollBottom()
    })

    es.addEventListener('tool_result', (event) => {
      const data = JSON.parse(event.data)
      const aiMsg = getAiMsg()
      for (let index = aiMsg.steps.length - 1; index >= 0; index -= 1) {
        if (aiMsg.steps[index].type === 'tool_start' && !aiMsg.steps[index].done) {
          aiMsg.steps[index].done = true
          break
        }
      }
      aiMsg.steps.push({ type: 'tool_result', name: data.name, content: data.content })
      currentTokenIdx = -1
      scrollBottom()
    })

    // 키네틱 plan · run (spec 014). id 만 온다 — 카드가 REST 로 전체를 다시 받는다.
    es.addEventListener('kinetic_plan', (event) => {
      const data = JSON.parse(event.data)
      getAiMsg().steps.push({ type: 'kinetic_plan', ...data })
      scrollBottom()
    })

    es.addEventListener('kinetic_run', (event) => {
      const data = JSON.parse(event.data)
      getAiMsg().steps.push({ type: 'kinetic_run', ...data })
      scrollBottom()
    })

    es.addEventListener('neo4j_update', () => {
      refreshSchema()
    })

    es.addEventListener('datasource_update', (event) => {
      const data = JSON.parse(event.data)
      getAiMsg().steps.push({ type: 'datasource_update', ...data })
      scrollBottom()
    })

    es.addEventListener('schema_created', (event) => {
      const data = JSON.parse(event.data)
      const schemaName = data.schema_name
      if (schemaName) {
        selectedSchema.value = schemaName
        // Update session's schema_name on server
        if (!sessionId.value.startsWith('pending_')) {
          fetch(
            `${API}/api/sessions/${encodeURIComponent(sessionId.value)}?schema_name=${encodeURIComponent(schemaName)}`,
            { method: 'PATCH' }
          ).then(() => fetchSessions()).catch(() => {})
        }
      }
    })

    es.addEventListener('traversed_nodes', (event) => {
      const data = JSON.parse(event.data)
      const ids = data.node_ids || []
      if (ids.length) {
        traversedNodeIds.value = [...traversedNodeIds.value, ...ids]
      }
    })

    es.addEventListener('preprocess_progress', (event) => {
      const data = JSON.parse(event.data)
      const aiMsg = getAiMsg()
      updateAssistantPreprocessState(aiMsg, data)
      scrollBottom()
    })

    es.addEventListener('preprocess_complete', (event) => {
      const data = JSON.parse(event.data)
      const aiMsg = getAiMsg()
      aiMsg.preprocessSummary = data.summary || null
      updateAssistantPreprocessState(aiMsg, {
        completed: true,
        progress: 100,
      })
      scrollBottom()
    })

    es.addEventListener('todos', (event) => {
      const data = JSON.parse(event.data)
      replaceItems(getModeState(currentMode).todos, data.items || [])
    })

    es.addEventListener('skill_loaded', (event) => {
      const data = JSON.parse(event.data)
      const currentSkills = getModeState(currentMode).skills
      if (!currentSkills.includes(data.name)) {
        currentSkills.push(data.name)
      }
    })

    es.addEventListener('ref_file', (event) => {
      const data = JSON.parse(event.data)
      const currentRefFiles = getModeState(currentMode).refFiles
      if (!currentRefFiles.includes(data.name)) {
        currentRefFiles.push(data.name)
      }
    })

    es.addEventListener('status', (event) => {
      const data = JSON.parse(event.data)
      const aiMsg = getAiMsg()
      aiMsg.statusMessage = data.message || ''
      scrollBottom()
    })
    es.addEventListener('node_update', scrollBottom)

    // The agent accepted a message sent while it was working. Marking it on the
    // current reply keeps the transcript honest about why the answer changed.
    es.addEventListener('steered', (event) => {
      const data = JSON.parse(event.data)
      const aiMsg = getAiMsg()
      aiMsg.steeredBy = [...(aiMsg.steeredBy || []), data.text || '']
      aiMsg.statusMessage = '사용자 지시를 반영해 방향을 바꿉니다...'
      scrollBottom()
    })

    // The agent is asking the user to decide before it goes further.
    es.addEventListener('ask_user', (event) => {
      const data = JSON.parse(event.data)
      const aiMsg = getAiMsg()
      aiMsg.askUser = {
        toolCallId: data.tool_call_id || '',
        questions: data.questions || [],
      }
      scrollBottom()
    })

    es.addEventListener('done', (event) => {
      const data = JSON.parse(event.data)
      const aiMsg = getAiMsg()

      if (typeof data.text === 'string') {
        replaceAssistantText(aiMsg, data.text)
      }
      if (data.build_report) {
        aiMsg.buildReport = createBuildReport(data.build_report)
      }
      if (data.files?.length) {
        aiMsg.files = data.files
      }

      isStreaming.value = false
      activeEventSource = null
      es.close()
      persistMessages(currentMode)
      autoUpdateSessionTitle(currentMode, prompt)
      refreshAll()
      scrollBottom()
    })

    es.addEventListener('error_event', (event) => {
      const data = JSON.parse(event.data)
      getAiMsg().steps.push({ type: 'token', text: `\n오류: ${data.message}` })
      isStreaming.value = false
      activeEventSource = null
      es.close()
      scrollBottom()
    })

    es.onerror = () => {
      isStreaming.value = false
      activeEventSource = null
      es.close()
      scrollBottom()
    }
  }

  /**
   * Hand a message to the agent while it is still working.
   *
   * Only the external-CLI backend can take one mid-run; the reply tells us
   * whether it landed, so a backend that cannot is simply left alone rather
   * than silently swallowing what the user typed.
   */
  async function steer(text) {
    const body = JSON.stringify({ text })
    const url = `${API}/api/agent/steer?session_id=${encodeURIComponent(sessionId.value)}`
      + `&mode=${mode.value}`
    try {
      const res = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body,
      })
      const data = await res.json()
      return Boolean(data.delivered)
    } catch {
      return false
    }
  }

  /**
   * Put a steering message in the transcript without displacing the reply.
   *
   * The streaming assistant message has to stay last: the SSE handlers find it
   * as `messages[messages.length - 1]`, so appending after it would send every
   * later token into the user bubble and the answer would vanish.
   */
  function insertSteeringMessage(state, text) {
    const bubble = { role: 'user', text, steering: true }
    const last = state.messages[state.messages.length - 1]
    if (last && last.role !== 'user') {
      state.messages.splice(state.messages.length - 1, 0, bubble)
    } else {
      state.messages.push(bubble)
    }
  }

  /** Answer an AskUserQuestion by steering the turn that raised it. */
  async function answerAskUser(question, option) {
    const label = option?.label || option
    const text = `${question?.question || '선택'}: ${label}`
    const state = getModeState(mode.value)
    const delivered = await steer(text)
    if (!delivered) return
    insertSteeringMessage(state, text)
    // The question has been answered; stop offering the buttons.
    for (const msg of state.messages) {
      if (msg.askUser) msg.askUser = null
    }
  }

  async function send(textOverride = null) {
    const currentMode = mode.value
    const state = getModeState(currentMode)
    const rawText = (textOverride ?? state.draft).trim()

    if (isStreaming.value) {
      // A turn is in flight. Try to steer it instead of refusing the input.
      if (!rawText) return
      const delivered = await steer(rawText)
      if (delivered) {
        state.draft = ''
        insertSteeringMessage(state, rawText)
      }
      return
    }

    // Lazily create session on server if pending
    await ensureSessionOnServer()

    // If there are already messages, this is a follow-up (e.g. "계속해")
    const hasExistingMessages = state.messages.length > 0
    const isFollowUp = currentMode === 'build' && hasExistingMessages

    if (currentMode === 'build' && !isFollowUp && !isBuildBriefReady.value) {
      return
    }

    const prompt = isFollowUp
      ? rawText
      : currentMode === 'build'
        ? rawText || DEFAULT_BUILD_PROMPT
        : rawText
    if (!prompt) {
      return
    }

    const userMessage = isFollowUp
      ? { role: 'user', text: prompt, mode: currentMode }
      : currentMode === 'build'
        ? {
            role: 'user',
            text: rawText || '구축 의도와 Golden Question을 기준으로 온톨로지 구축 시작',
            mode: currentMode,
            buildBrief: {
              intent: buildIntent.value.trim(),
              goldenQuestions: [...normalizedBuildGoldenQuestions.value],
              goldenCommands: [...normalizedBuildGoldenCommands.value],
            },
          }
        : {
            role: 'user',
            text: prompt,
            mode: currentMode,
          }

    // Save brief to schema when building (first message)
    if (currentMode === 'build' && !isFollowUp) {
      const schemaName = targetSchema.value || newSchemaName.value || ''
      if (schemaName) {
        saveSchemaBrief(schemaName).catch(() => {})
      }
    }

    startStreamingRequest({
      currentMode,
      prompt,
      userMessage,
      // Don't send build context for follow-up messages
      buildContext: currentMode === 'build' && !isFollowUp ? createBuildContext() : null,
    })
  }

  function stopStreaming() {
    if (!isStreaming.value || !activeEventSource) {
      return
    }
    activeEventSource.close()
    activeEventSource = null
    isStreaming.value = false

    // Mark any running tool as stopped
    const currentMessages = getModeState(mode.value).messages
    if (currentMessages.length > 0) {
      const lastMsg = currentMessages[currentMessages.length - 1]
      if (lastMsg.role === 'assistant') {
        lastMsg.steps.push({ type: 'token', text: '\n[중단됨] "계속해"를 입력하면 이어서 진행합니다.' })
      }
    }

    persistMessages(mode.value)
    scrollBottom()
  }

  async function submitBuildFeedback(message) {
    if (isStreaming.value || !canSubmitBuildFeedback(message)) {
      return
    }

    const reviewFeedback = normalizeReportFeedback(message)
    startStreamingRequest({
      currentMode: 'build',
      prompt: DEFAULT_REVIEW_PROMPT,
      userMessage: {
        role: 'user',
        text: 'Golden Question 검토 피드백 반영 요청',
        mode: 'build',
        buildFeedback: reviewFeedback,
      },
      buildContext: createBuildContext(reviewFeedback),
    })
  }

  async function resetSession() {
    await fetch(`${API}/api/session/reset?session_id=${encodeURIComponent(sessionId.value)}`, {
      method: 'POST',
    })
    uploadedFiles.value = []
    outputFiles.value = []
    traversedNodeIds.value = []
    for (const key of MODE_KEYS) {
      resetModeState(key)
    }
    await refreshSchema()
  }

  async function fetchSessions() {
    try {
      const res = await fetch(`${API}/api/sessions`)
      const data = await res.json()
      sessions.value = data.sessions || []
    } catch {
      sessions.value = []
    }
  }

  async function createNewSession(title = '') {
    try {
      // 앞 대화의 스트림 흔적을 남기지 않는다. 남으면 `isStreaming` 이 켜진 채로 굳어
      // 보내기·초안 버튼이 영영 잠긴다(`hasActiveStream` 주석 참고).
      closeStaleStream()
      const currentMode = mode.value
      const params = new URLSearchParams({ title: title || '새 대화', mode: currentMode })
      const res = await fetch(`${API}/api/sessions?${params}`, {
        method: 'POST',
      })
      const session = await res.json()
      sessionId.value = session.id
      for (const key of MODE_KEYS) {
        resetModeState(key)
      }
      uploadedFiles.value = []
      traversedNodeIds.value = []
      outputFiles.value = []
      await fetchSessions()
      await refreshAll()
      return session
    } catch {
      return null
    }
  }

  async function switchSession(targetSessionId) {
    closeStaleStream()
    if (targetSessionId === sessionId.value || isStreaming.value) {
      return
    }
    // Save current session messages before switching (skip pending sessions)
    if (!sessionId.value.startsWith('pending_')) {
      for (const m of MODE_KEYS) {
        if (getModeState(m).messages.length > 0) {
          persistMessages(m)
        }
      }
    }
    sessionId.value = targetSessionId
    for (const key of MODE_KEYS) {
      resetModeState(key)
    }
    uploadedFiles.value = []
    outputFiles.value = []
    traversedNodeIds.value = []
    // Switch mode to match the session's mode
    const session = sessions.value.find(s => s.id === targetSessionId)
    if (session?.mode && MODES[session.mode]) {
      mode.value = session.mode
    }
    // Auto-select associated schema for build sessions
    if (session?.schema_name) {
      selectedSchema.value = session.schema_name
    } else {
      selectedSchema.value = null
    }
    await loadSessionMessages(targetSessionId)
    await refreshAll()
  }

  async function deleteSession(targetSessionId) {
    try {
      await fetch(`${API}/api/sessions/${encodeURIComponent(targetSessionId)}`, {
        method: 'DELETE',
      })
      if (targetSessionId === sessionId.value) {
        sessionId.value = 'default'
        for (const key of MODE_KEYS) {
          resetModeState(key)
        }
        uploadedFiles.value = []
        outputFiles.value = []
        await refreshAll()
      }
      await fetchSessions()
    } catch {
      // ignore
    }
  }

  async function clearNeo4jAll() {
    const res = await fetch(`${API}/api/neo4j/clear-all`, { method: 'POST' })
    const data = await res.json()
    if (data.status === 'ok') {
      await refreshSchema()
    }
    return data
  }

  async function clearSandbox() {
    const res = await fetch(
      `${API}/api/sandbox/clear?session_id=${encodeURIComponent(sessionId.value)}`,
      { method: 'POST' },
    )
    const data = await res.json()
    if (data.status === 'ok') {
      await refreshFiles()
    }
    return data
  }

  onMounted(async () => {
    await fetchSessions()
    await loadSessionMessages(sessionId.value)
    await refreshAll()
    neo4jInterval = setInterval(checkNeo4jStatus, 30000)
  })

  onUnmounted(() => {
    if (neo4jInterval) {
      clearInterval(neo4jInterval)
    }
  })

  return {
    apiBase: API,
    addBuildGoldenQuestion,
    importBuildGoldenQuestions,
    buildGoldenQuestions,
    buildIntent,
    briefDraft,
    requestBriefDraft,
    buildSessions,
    answerSessions,
    actSessions,
    buildGoldenCommands,
    buildSystems,
    setBuildGoldenCommand,
    addBuildGoldenCommand,
    removeBuildGoldenCommand,
    toggleBuildSystem,
    canSend,
    canSubmitBuildFeedback,
    clearNeo4jAll,
    clearSandbox,
    createNewSession,
    currentModeMeta,
    deleteSession,
    deleteClass,
    deleteRelationship,
    deleteUploadFile,
    doUploadAndNotify,
    downloadFile,
    fileUrl,
    effectiveInputPlaceholder,
    entityCounts,
    examples,
    fetchGraphData,
    fetchSessions,
    graphData,
    inputText,
    isBuildBriefReady,
    isDatasourceTool,
    isNeo4jTool,
    datasourceAvailable,
    datasources,
    buildDatasources,
    loadDatasources,
    loadDatasourceSchemas,
    loadDatasourceTables,
    loadDatasourceColumns,
    loadDatasourceSample,
    toggleBuildDatasource,
    toggleBuildDatasourceSchema,
    isBuildDatasourceSelected,
    bindingEditorOpen,
    bindingEditorClass,
    classBindings,
    openBindingEditor,
    closeBindingEditor,
    loadClassBinding,
    saveClassBinding,
    deleteClassBinding,
    validateClassBinding,
    saveBehavior,
    deleteBehavior,
    previewBehavior,
    invokeBehavior,
    fetchVirtualEntities,
    generateFromCatalog,
    recommendBuildStrategy,
    reverseBindPreview,
    reverseBindApply,
    causalDiscover,
    causalHypotheses,
    causalDecide,
    causalApply,
    isStreaming,
    messages,
    mode,
    modeOptions,
    neo4jConnected,
    outputFiles,
    panelOpen,
    refFiles,
    refreshAll,
    removeBuildGoldenQuestion,
    resetSession,
    saveClass,
    saveRelationship,
    saveSchemaBrief,
    selectTargetSchema,
    schema,
    schemas,
    selectedSchema,
    selectSchema,
    deleteSchemaEntities,
    rebuildSchema,
    send,
    steer,
    answerAskUser,
    sessionId,
    sessions,
    setBuildGoldenQuestion,
    setMode,
    showFilePanel,
    skills,
    stopStreaming,
    submitBuildFeedback,
    switchSession,
    targetSchema,
    newSchemaName,
    todos,
    traversedNodeIds,
    uploadedFiles,
  }
}
