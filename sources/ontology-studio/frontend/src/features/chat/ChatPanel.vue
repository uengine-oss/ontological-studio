<template>
  <main class="chat-main">
    <div class="chat-messages">
      <div v-if="messages.length === 0" class="welcome">
        <h1>ONTOLOGIC Studio</h1>
        <div class="welcome-mode">{{ modeLabel }}</div>
        <p>{{ modeDescription }}</p>
        <div class="examples">
          <button
            v-for="example in examples"
            :key="example"
            class="example-btn"
            @click="$emit('send-example', example)"
          >
            {{ example }}
          </button>
        </div>
      </div>

      <template v-for="(msg, index) in messages" :key="index">
        <div v-if="msg.role === 'user'" class="msg msg-user">
          <div class="msg-bubble" :class="{ 'msg-steering': msg.steering }">
            <div v-if="msg.steering" class="steering-note">작업 중 지시</div>
            <div class="msg-text">{{ msg.text }}</div>
            <div v-if="msg.buildBrief" class="msg-brief">
              <div class="msg-brief-intent">
                <strong>의도</strong>
                <span>{{ msg.buildBrief.intent }}</span>
              </div>
              <div class="msg-brief-questions">
                <strong>Golden Question</strong>
                <ul>
                  <li v-for="question in msg.buildBrief.goldenQuestions" :key="question">
                    {{ question }}
                  </li>
                </ul>
              </div>
              <div v-if="msg.buildBrief.goldenCommands?.length" class="msg-brief-questions">
                <strong>Golden Command</strong>
                <ul>
                  <li v-for="command in msg.buildBrief.goldenCommands" :key="command">{{ command }}</li>
                </ul>
              </div>
            </div>
            <div v-if="msg.buildFeedback?.length" class="msg-brief">
              <div class="msg-brief-questions">
                <strong>개선 피드백</strong>
                <ul>
                  <li v-for="item in msg.buildFeedback" :key="item.question">
                    {{ item.question }}: {{ item.feedback || (item.verdict === 'correct' ? '정답 처리' : '수정 필요') }}
                  </li>
                </ul>
              </div>
            </div>
            <div v-if="msg.files && msg.files.length" class="msg-files">
              <span v-for="file in msg.files" :key="file" class="msg-file-chip">{{ file }}</span>
            </div>
          </div>
        </div>

        <div v-else-if="msg.role === 'assistant'" class="msg msg-assistant">
          <div class="msg-avatar">AI</div>
          <div class="msg-body">
            <div v-if="getToolGroups(msg).length" class="tool-activity">
              <div
                class="tool-activity-summary"
                @click="toggleToolPanel(index)"
              >
                <span
                  class="tool-activity-dot"
                  :class="hasRunningTools(msg) ? 'running' : 'done'"
                ></span>
                <span class="tool-activity-label">{{ getToolSummaryLabel(msg) }}</span>
                <span
                  class="tool-activity-chevron"
                  :class="{ open: isToolPanelOpen(index) }"
                >&#9656;</span>
              </div>
              <div v-show="isToolPanelOpen(index)" class="tool-activity-list">
                <div
                  v-for="(tool, ti) in getToolGroups(msg)"
                  :key="ti"
                  class="tool-activity-item"
                >
                  <div
                    class="tool-activity-header"
                    :class="{
                      'tool-neo4j': isNeo4jTool(tool.name),
                      'tool-datasource': isDatasourceTool(tool.name),
                    }"
                  >
                    <span
                      class="tool-badge"
                      :class="{
                        'badge-neo4j': isNeo4jTool(tool.name),
                        'badge-datasource': isDatasourceTool(tool.name),
                      }"
                    >
                      {{ toolBadgeLabel(tool.name) }}
                    </span>
                    <code>{{ tool.name }}</code>
                    <span v-if="tool.datasource" class="tool-datasource-meta">
                      {{ tool.datasource }}{{ tool.table ? '.' + tool.table : '' }}
                      <template v-if="tool.rowCount !== null"> · {{ tool.rowCount }}건</template>
                    </span>
                    <span v-if="!tool.done" class="tool-running">실행 중...</span>
                    <span v-else class="tool-done-icon">&#10003;</span>
                  </div>
                  <div v-if="tool.description" class="tool-description">
                    {{ tool.description }}
                  </div>
                  <details v-if="hasToolArgs(tool)" class="tool-args-detail">
                    <summary>입력 보기</summary>
                    <pre v-if="tool.name === 'execute' && tool.args?.command" class="tool-code">{{ tool.args.command }}</pre>
                    <pre v-else>{{ JSON.stringify(tool.args, null, 2) }}</pre>
                  </details>
                  <details v-if="tool.result" class="tool-result-detail">
                    <summary>결과 보기</summary>
                    <pre>{{ tool.result }}</pre>
                  </details>
                </div>
              </div>
            </div>

            <div v-if="showPreprocessCard(msg)" class="preprocess-card">
              <div class="preprocess-title">문서 전처리</div>
              <div v-if="msg.preprocessState?.message || msg.statusMessage" class="preprocess-message">
                {{ msg.preprocessState?.message || msg.statusMessage }}
              </div>
              <div v-if="getPreprocessMeta(msg)" class="preprocess-meta">
                {{ getPreprocessMeta(msg) }}
              </div>
              <div
                v-if="msg.preprocessSummary?.documents?.length"
                class="preprocess-summary"
              >
                <div
                  v-for="doc in msg.preprocessSummary.documents"
                  :key="doc.documentId"
                  class="preprocess-summary-item"
                >
                  {{ doc.documentName }} · {{ doc.chunkCount }}개 청크 · OCR 캐시 {{ doc.ocrCachedPages?.length || 0 }}페이지
                </div>
              </div>
            </div>

            <MarkdownContent
              v-if="getTextContent(msg)"
              :content="getTextContent(msg)"
            />

            <!-- 키네틱 plan · run 카드 (spec 014). 승인·실행 버튼은 여기에만 있다 —
                 에이전트에게는 승인 도구가 없다. -->
            <KineticPlanCard
              v-for="card in getKineticCards(msg)"
              :key="card.key"
              :plan-id="card.planId"
              :run-id="card.runId"
              :run-status="card.runStatus"
              :api-base="apiBase"
            />

            <div v-if="msg.files && msg.files.length" class="msg-output-files">
              <button
                v-for="file in msg.files"
                :key="file"
                class="btn-file-dl"
                @click="$emit('download', file)"
              >
                {{ file }}
              </button>
            </div>

            <!-- The agent stopped to ask. Answering feeds the same running
                 turn, so it continues rather than starting over. -->
            <div v-if="msg.askUser" class="ask-user">
              <div
                v-for="(q, qi) in msg.askUser.questions"
                :key="qi"
                class="ask-user-block"
              >
                <div class="ask-user-question">{{ q.question || q.header }}</div>
                <div class="ask-user-options">
                  <button
                    v-for="(opt, oi) in (q.options || [])"
                    :key="oi"
                    class="ask-user-option"
                    @click="$emit('answer-ask-user', q, opt)"
                  >
                    {{ opt.label || opt }}
                  </button>
                </div>
              </div>
            </div>

            <GoldenQuestionReviewPanel
              v-if="msg.buildReport"
              :can-submit="canSubmitBuildFeedback(msg)"
              :is-streaming="isStreaming"
              :report="msg.buildReport"
              @set-verdict="(reviewIndex, verdict) => setBuildVerdict(msg, reviewIndex, verdict)"
              @submit-feedback="$emit('submit-build-feedback', msg)"
              @update-feedback="(reviewIndex, value) => updateBuildFeedback(msg, reviewIndex, value)"
            />
            <!-- 골든 커맨드 → 액션 → 단계 → 검증 (spec 014). 검증은 저장소의 dry-run 기록이다. -->
            <div v-if="msg.buildReport?.goldenCommands?.length" class="build-commands" data-testid="build-report-commands">
              <div class="build-commands-title">Golden Command</div>
              <table class="ds-table">
                <thead><tr><th>커맨드</th><th>액션</th><th>단계</th><th>검증</th></tr></thead>
                <tbody>
                  <tr v-for="c in msg.buildReport.goldenCommands" :key="c.command">
                    <td>{{ c.command }}<div v-if="c.note" class="build-commands-note">{{ c.note }}</div></td>
                    <td><code v-if="c.action">{{ c.class ? `${c.class}.` : '' }}{{ c.action }}</code><span v-else>—</span></td>
                    <td>{{ (c.steps || []).join(' → ') || '—' }}</td>
                    <td :class="c.verified ? 'build-commands-ok' : 'build-commands-no'">{{ c.verified ? '✓ dry-run' : '미검증' }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <div v-if="msg.buildReport?.quality && (msg.buildReport.quality.to_review || msg.buildReport.quality.held)"
                 class="build-quality" data-testid="build-report-quality">
              <span>🙋 확인이 필요한 내용 <b>{{ msg.buildReport.quality.to_review }}</b>건 ·
                🗂️ 보류 <b>{{ msg.buildReport.quality.held }}</b>건 — 사람이 판단해야 지식 지도에 들어갑니다.</span>
              <button type="button" class="build-quality-btn" data-testid="build-report-open-review"
                      @click="$emit('open-review', msg.buildReport.quality.schema_id)">검수 탭에서 보기</button>
            </div>
          </div>
        </div>
      </template>

      <div v-if="isStreaming" class="msg msg-assistant">
        <div class="msg-avatar">AI</div>
        <div class="msg-body"><span class="typing"><span /><span /><span /></span></div>
      </div>
    </div>

    <div
      class="chat-input-bar"
      :class="{ 'drag-active': inputDragOver }"
      @dragover.prevent="inputDragOver = true"
      @dragleave="inputDragOver = false"
      @drop.prevent="onInputDrop"
    >
      <div v-if="pendingFiles.length" class="input-pending-files">
        <span v-for="(f, i) in pendingFiles" :key="i" class="input-file-chip">
          {{ f.name }}
          <button class="input-file-remove" @click="pendingFiles.splice(i, 1)">&times;</button>
        </span>
      </div>
      <div class="input-wrapper">
        <button
          class="btn-attach"
          title="파일 첨부"
          :disabled="isStreaming"
          @click="$refs.chatFileInput.click()"
        >
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <path d="M21.44 11.05l-9.19 9.19a6 6 0 01-8.49-8.49l9.19-9.19a4 4 0 015.66 5.66l-9.2 9.19a2 2 0 01-2.83-2.83l8.49-8.48"/>
          </svg>
        </button>
        <input
          ref="chatFileInput"
          type="file"
          multiple
          hidden
          @change="onFileSelect"
        />
        <textarea
          v-model="inputText"
          rows="1"
          :placeholder="isStreaming ? '작업 중에도 지시를 보낼 수 있습니다 — 방향을 바꾸거나 범위를 좁혀보세요' : inputPlaceholder"
          @keydown.enter.exact="onEnter"
          @paste="onPaste"
        />
        <button
          v-if="isStreaming"
          class="btn-steer"
          title="작업 중인 에이전트에게 전달"
          :disabled="!inputText.trim()"
          @click="onSendWithFiles"
        >
          &#10148;
        </button>
        <button
          v-if="isStreaming"
          class="btn-stop"
          title="중단"
          @click="$emit('stop')"
        >
          &#9724;
        </button>
        <button
          v-else
          class="btn-send"
          :disabled="!canSend && !pendingFiles.length"
          @click="onSendWithFiles"
        >
          &#10148;
        </button>
      </div>
    </div>
  </main>
</template>

<script setup>
import { reactive, ref } from 'vue'
import GoldenQuestionReviewPanel from '../ontology/GoldenQuestionReviewPanel.vue'
import KineticPlanCard from '../kinetic/KineticPlanCard.vue'
import MarkdownContent from '../../shared/ui/MarkdownContent.vue'

const inputText = defineModel('inputText', {
  type: String,
  default: '',
})

const toolPanelOverrides = reactive(new Map())
const pendingFiles = ref([])
const inputDragOver = ref(false)
const chatFileInput = ref(null)

const props = defineProps({
  examples: {
    type: Array,
    required: true,
  },
  canSend: {
    type: Boolean,
    required: true,
  },
  canSubmitBuildFeedback: {
    type: Function,
    required: true,
  },
  inputPlaceholder: {
    type: String,
    required: true,
  },
  isDatasourceTool: {
    type: Function,
    default: () => false,
  },
  isNeo4jTool: {
    type: Function,
    required: true,
  },
  isStreaming: {
    type: Boolean,
    required: true,
  },
  messages: {
    type: Array,
    required: true,
  },
  modeDescription: {
    type: String,
    required: true,
  },
  modeLabel: {
    type: String,
    required: true,
  },
  apiBase: {
    type: String,
    default: undefined,
  },
})

const emit = defineEmits([
  'download', 'send', 'send-example', 'stop', 'submit-build-feedback', 'upload',
  'answer-ask-user', 'open-review',
])

function setBuildVerdict(message, index, verdict) {
  const item = message?.buildReport?.goldenQuestions?.[index]
  if (!item) {
    return
  }
  item.verdict = item.verdict === verdict ? null : verdict
  if (item.verdict !== 'incorrect') {
    item.feedback = ''
  }
}

function updateBuildFeedback(message, index, value) {
  const item = message?.buildReport?.goldenQuestions?.[index]
  if (!item) {
    return
  }
  item.feedback = value
}

function toolBadgeLabel(name) {
  if (props.isDatasourceTool(name)) return 'DATA'
  if (props.isNeo4jTool(name)) return 'NEO4J'
  return 'TOOL'
}

function getToolGroups(msg) {
  const groups = []
  for (const step of msg.steps) {
    if (step.type === 'tool_start') {
      groups.push({
        name: step.name,
        args: step.args || null,
        description: step.description || '',
        done: step.done,
        result: null,
        datasource: '',
        table: '',
        rowCount: null,
      })
    } else if (step.type === 'tool_result') {
      for (let i = groups.length - 1; i >= 0; i--) {
        if (groups[i].name === step.name && !groups[i].result) {
          groups[i].result = step.content
          break
        }
      }
    } else if (step.type === 'datasource_update') {
      // Attach the provenance chip to the matching tool call.
      for (let i = groups.length - 1; i >= 0; i--) {
        if (groups[i].name === step.tool) {
          groups[i].datasource = step.datasource || ''
          groups[i].table = step.table || ''
          groups[i].rowCount = step.row_count ?? null
          break
        }
      }
    }
  }
  return groups
}

/**
 * 메시지 안의 plan·run 신호를 카드 목록으로 접는다. 같은 plan 은 카드 하나 — 그 plan 의
 * 실행(run)이 뒤따르면 같은 카드에 붙인다. plan 없이 온 run 은 따로 카드를 만든다.
 */
function getKineticCards(msg) {
  const cards = []
  const byPlan = new Map()
  for (const step of msg.steps || []) {
    if (step.type === 'kinetic_plan' && step.plan_id) {
      if (!byPlan.has(step.plan_id)) {
        const card = { key: `plan-${step.plan_id}`, planId: step.plan_id, runId: '' }
        byPlan.set(step.plan_id, card)
        cards.push(card)
      }
    } else if (step.type === 'kinetic_run' && step.run_id) {
      // 같은 run 의 뒤 소식(get_run 재확인 · compensate_run 취소)은 같은 카드에 붙이고 상태만
      // 바꾼다 — 카드가 run 을 다시 읽는다.
      const card = (step.plan_id && byPlan.get(step.plan_id)) || cards.find((c) => c.runId === step.run_id)
      if (card) {
        card.runId = step.run_id
        card.runStatus = `${step.tool || ''}:${step.status || ''}`
      } else {
        cards.push({
          key: `run-${step.run_id}`, planId: step.plan_id || '', runId: step.run_id,
          runStatus: `${step.tool || ''}:${step.status || ''}`,
        })
      }
    }
  }
  return cards
}

function hasToolArgs(tool) {
  return tool.args && Object.keys(tool.args).length > 0
}

function formatToolArgsSummary(tool) {
  if (!tool.args || Object.keys(tool.args).length === 0) return ''
  if (tool.name === 'execute') {
    const cmd = tool.args.command || ''
    const firstLine = cmd.split('\n')[0].substring(0, 60)
    return firstLine + (cmd.length > 60 ? '...' : '')
  }
  if (tool.name === 'sandbox_ls') return tool.args.path || ''
  if (tool.name === 'sandbox_read') return tool.args.file_path || ''
  if (tool.name === 'batch_ingest') return tool.args.nodes_json?.substring(0, 50) || ''
  if (tool.name === 'schema_create_class') return tool.args.name || ''
  if (tool.name === 'schema_create_relationship_type') return tool.args.name || ''
  if (tool.name === 'entity_search') return `${tool.args.class_name || ''}`
  if (tool.name === 'neo4j_cypher' || tool.name === 'neo4j_cypher_readonly') {
    return (tool.args.query || '').substring(0, 60)
  }
  // 표준 MCP 경유 답변 (spec 012). 미리보기가 없으면 칩에 도구 이름만 남아,
  // 어떤 클래스·어떤 질의를 짚었는지 화면에서 사라진다.
  if (tool.name === 'ontology_graph_cypher') return (tool.args.query || '').substring(0, 60)
  if (tool.name === 'ontology_query_datasource_sql') return (tool.args.sql || '').substring(0, 60)
  if (tool.name === 'ontology_get_datasource_schema') return tool.args.class_name || ''
  if (tool.name === 'ontology_resolve_entity') return tool.args.text || ''
  if (tool.name === 'ontology_list_entities') {
    return tool.args.semantic_query || tool.args.class_name || tool.args.schema_name || ''
  }
  if (tool.name === 'ontology_get_schema') return tool.args.schema_name || ''
  return ''
}

function getTextContent(msg) {
  return msg.steps
    .filter((s) => s.type === 'token')
    .map((s) => s.text)
    .join('')
}

function getPreprocessMeta(msg) {
  const state = msg.preprocessState
  if (!state) {
    return ''
  }

  const parts = []
  if (state.documentName) {
    parts.push(state.documentName)
  }
  if (state.pageCurrent && state.pageTotal) {
    parts.push(`${state.pageCurrent}/${state.pageTotal}페이지`)
  }
  if (typeof state.progress === 'number') {
    parts.push(`${state.progress}%`)
  }
  if (state.cacheHit) {
    parts.push('OCR 캐시 사용')
  }
  return parts.join(' · ')
}

function showPreprocessCard(msg) {
  return Boolean(
    msg.preprocessState ||
    msg.preprocessSummary ||
    (msg.mode === 'build' && msg.statusMessage && !getTextContent(msg))
  )
}

function hasRunningTools(msg) {
  return msg.steps.some((s) => s.type === 'tool_start' && !s.done)
}

function isLastAssistantMessage(msgIndex) {
  for (let i = props.messages.length - 1; i >= 0; i--) {
    if (props.messages[i].role === 'assistant') {
      return i === msgIndex
    }
  }
  return false
}

function isToolPanelOpen(msgIndex) {
  if (toolPanelOverrides.has(msgIndex)) {
    return toolPanelOverrides.get(msgIndex)
  }
  return props.isStreaming && isLastAssistantMessage(msgIndex)
}

function toggleToolPanel(msgIndex) {
  toolPanelOverrides.set(msgIndex, !isToolPanelOpen(msgIndex))
}

function getToolSummaryLabel(msg) {
  const groups = getToolGroups(msg)
  const running = groups.filter((g) => !g.done)
  if (running.length) {
    return `${running[running.length - 1].name} 실행 중...`
  }
  return `${groups.length}개 도구 사용됨`
}

function onEnter(event) {
  if (!event.shiftKey) {
    event.preventDefault()
    onSendWithFiles()
  }
}

function onFileSelect(event) {
  const files = event.target.files
  if (files?.length) {
    for (const f of files) pendingFiles.value.push(f)
  }
  event.target.value = ''
}

function onInputDrop(event) {
  inputDragOver.value = false
  const files = event.dataTransfer?.files
  if (files?.length) {
    for (const f of files) pendingFiles.value.push(f)
  }
}

function onPaste(event) {
  const items = event.clipboardData?.items
  if (!items) return
  for (const item of items) {
    if (item.kind === 'file') {
      const file = item.getAsFile()
      if (file) pendingFiles.value.push(file)
    }
  }
}

async function onSendWithFiles() {
  // Upload pending files first
  if (pendingFiles.value.length) {
    emit('upload', Array.from(pendingFiles.value))
    pendingFiles.value = []
  }
  if (props.canSend || inputText.value.trim()) {
    emit('send')
  }
}
</script>

<style scoped>
.preprocess-card {
  margin-bottom: 12px;
  padding: 12px 14px;
  border: 1px solid rgba(120, 120, 120, 0.18);
  border-radius: 12px;
  background: rgba(120, 120, 120, 0.06);
}

.preprocess-title {
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.02em;
  text-transform: uppercase;
  opacity: 0.72;
}

.preprocess-message {
  margin-top: 6px;
  font-weight: 600;
}

.preprocess-meta {
  margin-top: 4px;
  font-size: 13px;
  opacity: 0.8;
}

.preprocess-summary {
  margin-top: 8px;
  display: grid;
  gap: 4px;
}

.preprocess-summary-item {
  font-size: 13px;
  opacity: 0.88;
}

/* --- Chat input file attachment --- */
.chat-input-bar.drag-active {
  outline: 2px dashed #018bff;
  outline-offset: -2px;
  background: rgba(1, 139, 255, 0.05);
}
.input-pending-files {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  padding: 6px 12px 0;
}
.input-file-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  background: rgba(1, 139, 255, 0.15);
  color: var(--accent);
  font-size: 11px;
  padding: 2px 8px;
  border-radius: 4px;
}
.input-file-remove {
  background: none;
  border: none;
  color: var(--accent);
  cursor: pointer;
  font-size: 13px;
  padding: 0 2px;
  line-height: 1;
}
.input-file-remove:hover {
  color: #f85149;
}
.btn-attach {
  background: none;
  border: none;
  color: var(--text-muted);
  cursor: pointer;
  padding: 4px;
  border-radius: 4px;
  display: flex;
  align-items: center;
  flex-shrink: 0;
}
.btn-attach:hover:not(:disabled) {
  color: var(--text);
  background: rgba(255, 255, 255, 0.06);
}
.btn-attach:disabled {
  opacity: 0.3;
  cursor: default;
}
.build-quality { display: flex; flex-wrap: wrap; gap: 8px 12px; align-items: center; justify-content: space-between; margin-top: 10px; padding: 10px 12px; border: 1px solid var(--yellow); border-radius: 10px; font-size: 13.5px; }
.build-quality-btn { background: var(--accent); color: var(--bg); border: none; border-radius: 8px; padding: 6px 12px; cursor: pointer; font: inherit; font-size: 13px; font-weight: 600; }
.build-commands {
  margin: 8px 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.build-commands-title { font-size: 12px; font-weight: 700; opacity: 0.8; }
.build-commands-note { font-size: 0.7rem; color: var(--text-muted); }
.build-commands-ok { color: var(--green); white-space: nowrap; }
.build-commands-no { color: var(--yellow); white-space: nowrap; }
</style>
