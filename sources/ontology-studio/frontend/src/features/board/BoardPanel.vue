<template>
  <div class="board-root" data-testid="board-panel">
    <BoardGallery
      v-if="view === 'gallery'"
      :items="gallery"
      :models="board.models.value"
      :loading="galleryLoading"
      :composing="composing"
      :log="composeLog"
      @open="openDashboard"
      @new="startNew"
      @compose="runCompose"
      @delete="removeDashboard"
    />

  <div v-else class="board">
    <aside class="board-left">
      <ObjectPalette
        :classes="board.classes.value"
        :health="board.health.value"
        :note="board.note.value"
        :loading="board.loading.value"
        @add="addClass"
        @refresh="reload"
      />
    </aside>

    <section class="board-main">
      <header class="board-bar">
        <button class="mini" data-testid="board-back" @click="backToGallery">‹ 갤러리</button>
        <input v-model="name" class="board-name" data-testid="board-name" placeholder="대시보드 이름" />
        <div class="spacer"></div>
        <span v-if="status" class="status" data-testid="board-status">{{ status }}</span>
        <button class="mini" data-testid="board-undo" :disabled="!undoStack.length" @click="undo">
          되돌리기
        </button>
        <button class="mini" data-testid="board-save" @click="save">저장</button>
        <button class="mini" data-testid="board-export" @click="exportSuperset">Superset 내보내기</button>
      </header>

      <FilterBar
        :filters="globalFilters"
        :candidates="filterCandidates"
        :scopes="filterScopes"
        :selection="selection"
        @add="addFilter"
        @change="changeFilter"
        @remove="removeFilter"
        @clear-selection="clearSelection"
      />

      <div
        ref="canvas"
        class="grid-stack canvas"
        data-testid="board-canvas"
        @dragover.prevent
        @drop.prevent="onDrop"
      >
        <div v-for="w in widgets" :key="w.id"
             class="grid-stack-item"
             :gs-id="w.id" :gs-x="w.layout.x" :gs-y="w.layout.y"
             :gs-w="w.layout.w" :gs-h="w.layout.h">
          <div class="grid-stack-item-content widget"
               :class="{ selected: selectedId === w.id }"
               :data-testid="'widget-' + w.class_name"
               @click="select(w.id)">
            <div class="widget-head">
              <span class="widget-title">{{ titleOf(w) }}</span>
              <span v-if="titleOf(w) !== w.class_name" class="widget-id">{{ w.class_name }}</span>
              <span class="widget-rule" :data-testid="'rule-' + w.class_name">{{ w.rule }}</span>
              <span class="widget-kind">{{ w.widget_kind }}</span>
              <!-- 잘렸으면 반드시 말한다 (FR-034). 숨기고 그리지 않는다. -->
              <span v-if="badgeOf(w.id)" class="widget-badge" :data-testid="'badge-' + w.class_name">
                {{ badgeOf(w.id) }}
              </span>
              <span v-if="ctxOf(w.id).length" class="widget-badge ctx"
                    :data-testid="'ctx-' + w.class_name" :title="ctxTitle(w.id)">
                필터 {{ ctxOf(w.id).length }}
              </span>
              <span v-if="promotedOf(w.id)" class="widget-badge promo"
                    :data-testid="'promo-' + w.class_name" :title="promoTitle(w.id)">
                집계 승격
              </span>
            </div>
            <WidgetChart :widget="w" :outcome="outcomes[w.id]" @element-click="onElementClick" />
          </div>
        </div>
        <div v-if="!widgets.length" class="canvas-empty" data-testid="canvas-empty">
          <p class="ce-title">두 가지 방법이 있습니다.</p>
          <p class="ce-way"><b>끌어다 놓기</b> — 왼쪽 목록에서 객체를 캔버스로 옮기면
            위젯이 자동으로 정해집니다.</p>
          <p class="ce-way"><b>대화</b> — 오른쪽 아래 대화창에 무엇을 보고 싶은지 쓰면
            에이전트가 구성안을 냅니다.</p>
        </div>
      </div>
    </section>

    <aside class="board-right">
      <div class="br-inspector">
        <WidgetInspector
          :widget="selected"
          :profile="profiles[selected && selected.class_name]"
          @change="onInspectorChange"
          @reset="resetWidget"
          @remove="removeWidget"
        />
      </div>
      <AskPanel
        :turns="askTurns"
        :selected-label="selected ? titleOf(selected) : ''"
        :busy="asking"
        @ask="onAsk"
        @apply="applyFromTurn"
        @discard="discardTurn"
      />
    </aside>

    <div v-if="exportResult" class="diff-modal" data-testid="export-modal">
      <div class="diff-card">
        <h4>Superset 내보내기</h4>
        <p class="muted">차트 {{ exportResult.charts.length }}개가 생성됩니다.</p>
        <!-- 제외는 조용히 하지 않는다 (FR-071). -->
        <template v-if="exportResult.excluded.length">
          <h5>제외된 위젯 {{ exportResult.excluded.length }}개</h5>
          <ul class="errors" data-testid="export-excluded">
            <li v-for="(e, i) in exportResult.excluded" :key="i">
              {{ e.class_name }} — {{ e.detail || e.reason }}
            </li>
          </ul>
        </template>
        <div class="diff-actions">
          <button class="mini" @click="exportResult = null">닫기</button>
        </div>
      </div>
    </div>
  </div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, nextTick, watch } from 'vue'
import { GridStack } from 'gridstack'
import 'gridstack/dist/gridstack.min.css'
import AskPanel from './AskPanel.vue'
import BoardGallery from './BoardGallery.vue'
import FilterBar from './FilterBar.vue'
import ObjectPalette from './ObjectPalette.vue'
import WidgetInspector from './WidgetInspector.vue'
import WidgetChart from './WidgetChart.vue'
import { displayName } from './label.js'
import { useBoard } from './useBoard.js'

const props = defineProps({
  apiBase: { type: String, default: '' },
  //: 구축 화면에서 넘어올 때 채워진다. 들어오자마자 자동 구성을 시작한다.
  composeFor: { type: String, default: '' },
})
const emit = defineEmits(['composed'])

const board = useBoard(props.apiBase)
const canvas = ref(null)
const widgets = ref([])
const outcomes = reactive({})
const profiles = reactive({})
const recommendations = reactive({})
const selectedId = ref('')
const name = ref('새 대시보드')
const status = ref('')
const exportResult = ref(null)
const undoStack = ref([])
//: 진입점은 갤러리다 (AD-14). 편집 화면은 대시보드를 고른 뒤에 온다.
const view = ref('gallery')
const gallery = ref([])
const galleryLoading = ref(false)
const composing = ref(false)
const composeLog = ref([])
const dashboardId = ref('')
const globalFilters = ref([])
const filterScopes = reactive({})
const selection = ref(null)
const asking = ref(false)
const askTurns = ref([])
let grid = null

/** 필터로 쓸 만한 속성 — 기간(temporal)과 범주. 고유값이 너무 많으면 뺀다. */
const filterCandidates = computed(() => {
  const out = []
  for (const [cls, prof] of Object.entries(profiles)) {
    const props = (prof.properties || []).filter(
      (p) => p.role === 'temporal'
        || (p.role === 'categorical' && (p.distinct_count || 0) >= 2
            && (p.distinct_count || 0) <= 50),
    )
    if (props.length) out.push({ class_name: cls, properties: props })
  }
  return out
})

//: 12칸 격자를 2열로 쓴다. 한 칸에 6열이면 차트 두 개가 나란히 선다.
const COL_SPAN = 6
const ROW_SPAN = 2

/**
 * 다음 위젯이 놓일 자리. **왼쪽 위부터 두 개씩 채운다.**
 *
 * gridstack 에 맡기면 될 것 같지만 그렇지 않다 — `x` 를 0 으로 주면 그 열에 그대로
 * 쌓이고 오른쪽 절반이 통째로 빈다. 실제로 그렇게 나왔다.
 */
//: 이보다 좁으면 두 개를 나란히 놓아도 축 라벨이 겹쳐 읽히지 않는다.
const MIN_TWO_UP = 860

const twoUp = () => !canvas.value || canvas.value.clientWidth >= MIN_TWO_UP

function nextSlot() {
  const index = widgets.value.length
  const span = twoUp() ? COL_SPAN : 12
  const perRow = twoUp() ? 2 : 1
  return {
    x: (index % perRow) * span,
    y: Math.floor(index / perRow) * ROW_SPAN,
    w: span,
    h: ROW_SPAN,
  }
}

/** 창 크기가 바뀌면 이미 놓인 위젯의 폭도 따라간다. */
function applyResponsiveWidth() {
  if (!grid) return
  const span = twoUp() ? COL_SPAN : 12
  const perRow = twoUp() ? 2 : 1
  // gridstack 13 은 `commit()` 을 없애고 `batchUpdate(false)` 로 닫는다. `commit()` 을
  // 부르면 TypeError 가 나고, 그 예외가 뒤따르는 조회까지 막아 **위젯이 전부 빈 채로**
  // 그려진다. 실제로 그렇게 났다 — 화면에는 "데이터가 없습니다" 만 보여서 조회 실패로
  // 오해하기 쉽다.
  grid.batchUpdate()
  try {
    widgets.value.forEach((w, i) => {
      const el = canvas.value.querySelector(`[gs-id="${w.id}"]`)
      if (!el) return
      const next = { x: (i % perRow) * span, y: Math.floor(i / perRow) * ROW_SPAN,
                     w: span, h: w.layout.h || ROW_SPAN }
      grid.update(el, next)
      w.layout = next
    })
  } finally {
    grid.batchUpdate(false)
  }
}

/**
 * 새로 놓인 위젯을 화면 안으로 끌어온다.
 *
 * 넷째 위젯부터는 접힌 아래에 생긴다. 아무 일도 안 일어난 것처럼 보이므로 스크롤해
 * 보여 준다 — 데모에서도 사람이 쓸 때도 같은 문제다.
 */
function scrollTo(widgetId) {
  const el = canvas.value && canvas.value.querySelector(`[gs-id="${widgetId}"]`)
  if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' })
}

/** 위젯 제목. 사용자가 고친 제목이 있으면 그것이 우선한다. */
function titleOf(widget) {
  const entry = board.classes.value.find((c) => c.class_name === widget.class_name)
  const label = displayName(entry || { class_name: widget.class_name })
  if (widget.title && widget.title !== widget.class_name) return widget.title
  return label
}

const ctxOf = (id) => ((outcomes[id] && outcomes[id].context) || []).filter((c) => c.applied)
const ctxTitle = (id) =>
  ((outcomes[id] && outcomes[id].context) || [])
    .map((c) => `${c.label}: ${c.applied ? (c.via ? `조인(${c.via})` : c.how) : c.reason}`)
    .join('\n')

const selected = computed(() => widgets.value.find((w) => w.id === selectedId.value) || null)
const badgeOf = (id) => (outcomes[id] && outcomes[id].badge) || ''
const promotedOf = (id) => (outcomes[id] && outcomes[id].aggregation_promoted) || null
const promoTitle = (id) => JSON.stringify(promotedOf(id))

function say(text) {
  status.value = text
  setTimeout(() => { if (status.value === text) status.value = '' }, 4000)
}

async function reload() {
  await board.loadHealth()
  await board.loadClasses()
}

onMounted(async () => {
  await reload()
  await refreshGallery()
  if (props.composeFor) {
    const target = props.composeFor
    emit('composed')
    await runCompose(target)
  }
})

watch(() => props.composeFor, async (schemaName) => {
  if (!schemaName) return
  emit('composed')
  if (view.value !== 'gallery') await backToGallery()
  await runCompose(schemaName)
})

/** 편집 화면으로 들어갈 때만 격자를 만든다. 갤러리에는 캔버스가 없다. */
async function mountGrid() {
  await nextTick()
  if (grid || !canvas.value) return
  grid = GridStack.init({ column: 12, cellHeight: 190, margin: 8, float: false },
                        canvas.value)
  grid.on('change', (_e, items) => {
    for (const item of items || []) {
      const w = widgets.value.find((x) => x.id === item.id)
      if (w) w.layout = { x: item.x, y: item.y, w: item.w, h: item.h }
    }
  })
  window.addEventListener('resize', applyResponsiveWidth)
}

function teardownGrid() {
  window.removeEventListener('resize', applyResponsiveWidth)
  if (grid) { grid.destroy(false); grid = null }
}

async function refreshGallery() {
  galleryLoading.value = true
  try {
    const out = await board.listDashboards()
    gallery.value = out.dashboards || []
  } catch (e) {
    say(e.message)
  } finally {
    galleryLoading.value = false
  }
}

async function enterEditor() {
  view.value = 'editor'
  await mountGrid()
  await nextTick()
  for (const w of widgets.value) {
    const el = canvas.value.querySelector(`[gs-id="${w.id}"]`)
    if (el && grid) grid.makeWidget(el)
  }
  applyResponsiveWidth()
  await runAll()
}

function resetEditor() {
  widgets.value = []
  Object.keys(outcomes).forEach((k) => delete outcomes[k])
  globalFilters.value = []
  selection.value = null
  selectedId.value = ''
  askTurns.value = []
  undoStack.value = []
}

async function startNew() {
  resetEditor()
  name.value = '새 대시보드'
  dashboardId.value = ''
  await enterEditor()
}

async function openDashboard(id) {
  try {
    const out = await board.openDashboard(id)
    resetEditor()
    dashboardId.value = id
    name.value = out.dashboard.name || id
    widgets.value = out.dashboard.widgets || []
    globalFilters.value = out.dashboard.global_filters || []
    // 프로파일이 있어야 인스펙터와 필터 후보가 산다.
    for (const w of widgets.value) {
      if (profiles[w.class_name]) continue
      try {
        profiles[w.class_name] = await board.profileOf(w.class_name, w.schema_name)
      } catch { /* 못 읽는 클래스는 위젯이 사유를 표시한다 */ }
    }
    await enterEditor()
    // 저장된 필터에는 선택지가 없다. 자동 구성이 만든 것도 마찬가지다 — 값 목록은
    // 데이터에서 오므로 저장물에 담지 않는다. 열 때 채운다.
    for (const f of globalFilters.value) {
      await refreshScope(f)
      if (f.kind === 'category' && !(f.options || []).length) {
        try {
          const out = await board.distinctValues(f.source_class, f.property)
          f.options = out.values || []
        } catch { /* 못 읽으면 (전체) 만 남는다 */ }
      }
    }
    const broken = (out.resolution || []).filter((r) => r.status !== 'ok')
    if (broken.length) say(`${broken.length}개 위젯을 열지 못했습니다: ${broken[0].reason}`)
  } catch (e) {
    say(e.message)
  }
}

async function backToGallery() {
  teardownGrid()
  view.value = 'gallery'
  await refreshGallery()
}

async function removeDashboard(id) {
  try {
    await board.deleteDashboard(id)
    await refreshGallery()
    say('삭제했습니다.')
  } catch (e) {
    say(e.message)
  }
}

/** 온톨로지에서 자동 구성. 위젯 종류는 엔진이 정한다 (AD-13). */
async function runCompose(schemaName) {
  composing.value = true
  composeLog.value = []
  try {
    const final = await board.composeDashboard(schemaName, (event) => {
      if (event.kind === 'result') return
      if (event.kind === 'tool_start') {
        composeLog.value.push({ kind: 'tool_start', name: event.name,
                                argsText: summarizeArgs(event.args) })
      } else if (event.kind === 'token') {
        const last = composeLog.value[composeLog.value.length - 1]
        if (last && last.kind === 'token') last.text += event.text
        else composeLog.value.push({ kind: 'token', text: event.text })
      } else {
        composeLog.value.push({ ...event })
      }
    })
    if (!final || !final.created) {
      composeLog.value.push({ kind: 'error',
        message: (final && final.reason) || '대시보드를 만들지 못했습니다.' })
      return
    }
    if ((final.skipped || []).length) {
      composeLog.value.push({ kind: 'token',
        text: `제외: ${final.skipped.map((s) => `${s.class_name}(${s.guard || '실패'})`).join(', ')}` })
    }
    await refreshGallery()
    await openDashboard(final.dashboard_id)
  } catch (e) {
    composeLog.value.push({ kind: 'error', message: e.message })
  } finally {
    composing.value = false
  }
}

onBeforeUnmount(teardownGrid)

function onDrop(event) {
  let payload = null
  try { payload = JSON.parse(event.dataTransfer.getData('application/json')) } catch { /* noop */ }
  if (!payload || payload.kind !== 'ontology-class') return
  addClass(payload)
}

async function addClass(cls) {
  say(`${cls.class_name} 분석 중…`)
  try {
    const out = await board.recommend(cls.class_name, cls.schema_name)
    if (out.guard) {
      // 가드에 걸리면 위젯을 만들지 않고 왜인지 말한다.
      say(`${cls.class_name}: ${out.reason}`)
      return
    }
    profiles[cls.class_name] = out.profile
    recommendations[cls.class_name] = out
    const widget = { ...out.primary }
    widget.layout = nextSlot()
    widgets.value.push(widget)
    selectedId.value = widget.id
    await nextTick()
    if (grid) grid.makeWidget(canvas.value.querySelector(`[gs-id="${widget.id}"]`))
    await runWidget(widget)
    scrollTo(widget.id)
    for (const f of globalFilters.value) await refreshScope(f)
    say(`${cls.class_name} → ${widget.widget_kind} (${widget.rule})`)
  } catch (e) {
    say(e.message)
  }
}

async function runWidget(widget) {
  try {
    outcomes[widget.id] = await board.runWidget(
      widget, {}, activeFilters(), selection.value)
  } catch (e) {
    outcomes[widget.id] = { error: e.message, rows: [], columns: [] }
  }
}

/** 값이 비어 있는 필터는 보내지 않는다 — 서버가 "전체" 로 알아듣게 한다. */
const activeFilters = () =>
  globalFilters.value.filter((f) => f.value !== null && f.value !== '' && f.value !== undefined)

async function runAll() {
  await Promise.all(widgets.value.map((w) => runWidget(w)))
}

const select = (id) => { selectedId.value = id }

async function onElementClick(payload) {
  // 그려진 요소를 클릭하면 그 위젯의 인스펙터가 열린다 (FR-041).
  selectedId.value = payload.widgetId

  // 그리고 그 값이 대시보드 전체의 선택이 된다 — 관계를 따라 다른 위젯에 걸린다.
  if (payload.target !== 'series' || !payload.name) {
    return
  }
  const widget = widgets.value.find((w) => w.id === payload.widgetId)
  if (!widget) return

  const picked = selectionFor(widget, payload)
  if (!picked) return
  selection.value = picked
  say(`${payload.name} 선택 — 관련 위젯에 필터를 겁니다`)
  await runAll()
}

/**
 * 클릭한 것에서 "이 값" 을 뽑는다.
 *
 * `dimensions[0]` 을 그냥 쓰면 안 된다 — 지도 위젯의 첫 차원은 **위도**다. 위도로
 * 다른 위젯을 필터하면 아무것도 안 걸리거나 엉뚱한 것이 걸린다. 클래스의 **키**가
 * 있으면 그것이 옳다. 키로 걸어야 관계를 따라 조인이 성립한다.
 */
function selectionFor(widget, payload) {
  const outcome = outcomes[widget.id]
  const rows = (outcome && outcome.rows) || []
  const row = typeof payload.dataIndex === 'number' ? rows[payload.dataIndex] : null
  const profile = profiles[widget.class_name]
  const keys = (profile && profile.native_key) || []

  // 1순위: 조회 결과에 키가 실려 있다 (지도·표·산점도 같은 원시 위젯)
  for (const key of keys) {
    if (row && row[key] !== undefined && row[key] !== null) {
      return { source_class: widget.class_name, property: key,
               value: row[key], label: String(row[key]) }
    }
  }
  // 2순위: 집계 위젯이면 클릭한 축 값이 곧 그 그룹이다
  const dim = widget.dimensions.find((d) => row && row[d] !== undefined) || widget.dimensions[0]
  const value = row && dim ? row[dim] : payload.name
  if (!dim || value === undefined || value === null) return null
  return { source_class: widget.class_name, property: dim,
           value, label: String(value) }
}

async function clearSelection() {
  selection.value = null
  await runAll()
  say('선택을 해제했습니다.')
}

async function onInspectorChange({ field, value }) {
  const widget = selected.value
  if (!widget) return
  undoStack.value.push(JSON.parse(JSON.stringify(widgets.value)))
  widget[field] = value
  widget.pinned = true      // 사람이 정했다. 자동 추천이 덮지 않는다.
  await runWidget(widget)
}

async function resetWidget(id) {
  const widget = widgets.value.find((w) => w.id === id)
  const rec = widget && recommendations[widget.class_name]
  if (!rec) return
  undoStack.value.push(JSON.parse(JSON.stringify(widgets.value)))
  const fresh = { ...rec.primary, id: widget.id, layout: widget.layout, pinned: false }
  Object.assign(widget, fresh)
  await runWidget(widget)
  say('자동 추천으로 되돌렸습니다.')
}

function removeWidget(id) {
  undoStack.value.push(JSON.parse(JSON.stringify(widgets.value)))
  widgets.value = widgets.value.filter((w) => w.id !== id)
  if (selectedId.value === id) selectedId.value = ''
}

async function undo() {
  const prev = undoStack.value.pop()
  if (!prev) return
  widgets.value = prev
  await nextTick()
  await runAll()
  say('되돌렸습니다.')
}

// ── 전역 필터 ────────────────────────────────────────────────────────
let filterSeq = 0

async function addFilter({ class_name, property }) {
  const prof = profiles[class_name]
  const prop = prof && (prof.properties || []).find((p) => p.name === property)
  const kind = prop && prop.role === 'temporal' ? 'time' : 'category'
  const filter = {
    id: `gf${++filterSeq}`,
    kind,
    label: property,
    source_class: class_name,
    property,
    op: kind === 'time' ? 'between' : 'eq',
    value: null,
    options: [],
  }
  globalFilters.value.push(filter)

  if (kind === 'category') {
    try {
      const out = await board.distinctValues(class_name, property)
      filter.options = out.values || []
    } catch (e) {
      say(e.message)
    }
  }
  await refreshScope(filter)
}

/** 이 필터가 몇 개 위젯에 걸리는지 미리 본다. 안 걸리는 것이 있으면 이름을 보여 준다. */
async function refreshScope(filter) {
  const names = [...new Set(widgets.value.map((w) => w.class_name))]
  if (!names.length) {
    filterScopes[filter.id] = { hit: 0, total: 0, missing: 0, names: [] }
    return
  }
  try {
    const out = await board.filterApplicability(filter.source_class, filter.property, names)
    const missing = out.not_applicable || []
    filterScopes[filter.id] = {
      hit: names.length - missing.length,
      total: names.length,
      missing: missing.length,
      names: missing,
    }
  } catch {
    filterScopes[filter.id] = { hit: 0, total: names.length, missing: names.length, names }
  }
}

async function changeFilter({ id, value }) {
  const filter = globalFilters.value.find((f) => f.id === id)
  if (!filter) return
  filter.value = value
  await runAll()
}

async function removeFilter(id) {
  globalFilters.value = globalFilters.value.filter((f) => f.id !== id)
  delete filterScopes[id]
  await runAll()
}

// ── 자연어 편집 ──────────────────────────────────────────────────
const ARG_KEYS = ['query', 'sql', 'class_name', 'dashboard_id', 'file_path', 'command']

function summarizeArgs(args) {
  if (!args || typeof args !== 'object') return ''
  for (const k of ARG_KEYS) {
    if (args[k]) return String(args[k]).slice(0, 90)
  }
  const first = Object.values(args)[0]
  return first === undefined ? '' : String(first).slice(0, 90)
}

async function onAsk(question) {
  asking.value = true
  askTurns.value.push({ role: 'user', text: question })
  const turn = reactive({ role: 'agent', events: [], result: null, note: '', busy: true })
  askTurns.value.push(turn)

  try {
    // 서버가 볼 수 있게 현재 상태를 먼저 저장한다.
    await board.saveDashboard(slug(), currentSpec())
    await board.askDashboardStream(slug(), question, selectedId.value || '', (event) => {
      if (event.kind === 'result') {
        turn.result = event
        turn.note = event.note || ''
        return
      }
      if (event.kind === 'token') {
        // 텍스트는 이어 붙인다. 토막마다 줄을 만들면 로그가 읽히지 않는다.
        const last = turn.events[turn.events.length - 1]
        if (last && last.kind === 'token') last.text += event.text
        else turn.events.push({ kind: 'token', text: event.text })
        return
      }
      if (event.kind === 'tool_start') {
        turn.events.push({ kind: 'tool_start', name: event.name,
                           argsText: summarizeArgs(event.args) })
        return
      }
      turn.events.push({ ...event })
    })
  } catch (e) {
    turn.events.push({ kind: 'error', message: e.message })
  } finally {
    turn.busy = false
    asking.value = false
  }
}

async function applyFromTurn(result) {
  try {
    await board.patchDashboard(slug(), result.patch, false)
    const opened = await board.openDashboard(slug())
    widgets.value = opened.dashboard.widgets
    result.applied = true
    await nextTick()
    await runAll()
    say('패치를 적용했습니다.')
  } catch (e) {
    say(e.message)
  }
}

function discardTurn(index) {
  const turn = askTurns.value[index]
  if (turn) turn.result = null
}

function currentSpec() {
  return {
    format_version: 1,
    name: name.value,
    description: '',
    model: {},
    widgets: widgets.value,
    global_filters: globalFilters.value,
    params: {},
  }
}

const slug = () => dashboardId.value || (name.value || 'board').replace(/\s+/g, '-')

async function save() {
  try {
    await board.saveDashboard(slug(), currentSpec())
    dashboardId.value = slug()
    await refreshGallery()
    say('저장했습니다.')
  } catch (e) {
    const errs = e.detail && e.detail.errors
    say(errs ? `저장 거부: ${errs[0].path} — ${errs[0].reason}` : e.message)
  }
}

async function exportSuperset() {
  try {
    await board.saveDashboard(slug(), currentSpec())
    exportResult.value = await board.exportSuperset(slug())
  } catch (e) {
    say(e.message)
  }
}

defineExpose({ addClass, widgets })
</script>

<style scoped>
.board-root { display: flex; flex-direction: column; height: 100%; position: relative;
  background: #12151a; overflow: hidden; }
.board { display: flex; flex: 1; min-height: 0; overflow: hidden; background: #12151a; }
.board-left { width: 240px; min-width: 240px; flex: none;
  border-right: 1px solid rgba(255,255,255,0.08); }
.board-right { width: 300px; min-width: 300px; flex: none; display: flex;
  flex-direction: column; overflow: hidden;
  border-left: 1px solid rgba(255,255,255,0.08); }
.br-inspector { flex: 0 1 auto; min-height: 0; overflow: auto; max-height: 55%; }
.board-main { flex: 1; display: flex; flex-direction: column; min-width: 0; }
.board-bar { display: flex; align-items: center; gap: 8px; padding: 8px 12px;
  border-bottom: 1px solid rgba(255,255,255,0.08); flex-wrap: wrap; }
.board-bar .mini { flex: none; white-space: nowrap; }
.board-name { flex: none; width: 200px; padding: 5px 8px; font-size: 12px; background: #1b2028;
  color: #e8eaed; border: 1px solid rgba(255,255,255,0.12); border-radius: 4px; }
.spacer { flex: 1; }
.status { font-size: 11px; color: #5AD8A6; margin-right: 6px; }
.mini { font-size: 11px; padding: 4px 9px; background: #232a34; color: #c8ccd1;
  border: 1px solid rgba(255,255,255,0.12); border-radius: 4px; cursor: pointer; }
.mini.primary { background: #2f6feb; color: #fff; border-color: #2f6feb; }
.mini:disabled { opacity: 0.4; cursor: not-allowed; }
.canvas { flex: 1; overflow: auto; padding: 8px; position: relative; }
.canvas-empty { position: absolute; inset: 0; display: flex; flex-direction: column;
  align-items: center; justify-content: center; gap: 8px; pointer-events: none;
  padding: 0 40px; text-align: center; }
.ce-title { margin: 0 0 4px; font-size: 14px; color: #6b7280; }
.ce-way { margin: 0; font-size: 12px; color: #4b5563; max-width: 460px; line-height: 1.6; }
.ce-way b { color: #6b7280; }
.widget { display: flex; flex-direction: column; background: #171b22; border-radius: 6px;
  border: 1px solid rgba(255,255,255,0.08); overflow: hidden; }
.widget.selected { border-color: #5B8FF9; }
.widget-head { display: flex; align-items: center; gap: 6px; padding: 6px 10px;
  border-bottom: 1px solid rgba(255,255,255,0.06); flex: none; }
.widget-title { font-size: 12px; color: #e8eaed; }
.widget-rule { font-size: 9px; padding: 1px 5px; border-radius: 3px;
  background: #2b3341; color: #5AD8A6; font-weight: 600; }
.widget-id { font-size: 9px; color: #5f6672; font-family: ui-monospace, monospace; }
.widget-kind { font-size: 9px; color: #6b7280; }
.widget-badge { margin-left: auto; font-size: 9px; padding: 1px 6px; border-radius: 3px;
  background: rgba(246,189,22,0.18); color: #f6bd16; }
.widget-badge.ctx { margin-left: 4px; background: rgba(90,216,166,0.16); color: #5AD8A6; }
.widget-badge.promo { margin-left: 4px; background: rgba(91,143,249,0.18); color: #5B8FF9; }
.diff-modal { position: absolute; inset: 0; background: rgba(0,0,0,0.55); display: flex;
  align-items: center; justify-content: center; z-index: 50; }
.diff-card { width: 460px; max-height: 70vh; overflow: auto; padding: 18px;
  background: #171b22; border: 1px solid rgba(255,255,255,0.12); border-radius: 8px; }
.diff-card h4 { margin: 0 0 12px; font-size: 14px; color: #e8eaed; }
.diff-card h5 { margin: 14px 0 6px; font-size: 12px; color: #f6bd16; }
.diff-card ul { margin: 0; padding-left: 18px; font-size: 11px; color: #c8ccd1; line-height: 1.7; }
.diff-card .errors { color: #ff8a80; }
.diff-card .muted { font-size: 11px; color: #6b7280; }
.diff-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 16px; }
</style>
