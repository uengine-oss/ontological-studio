<template>
  <div class="app">
    <!--
      아이콘 레일. 메뉴가 넷이 되면서 260px 사이드바에 이름표로 늘어놓는 방식이 무너졌다.
      구축·응답은 **대화 모드**(세션 목록과 파일이 딸린다)이고, 데이터소스·Neo4j 는
      **전체 화면 도구**(2단부터 전부 쓴다)라 성격이 다르다. 레일은 그 넷을 같은 높이에
      두고, 딸린 것은 각 뷰가 알아서 펼친다.
    -->
    <nav class="nav-rail">
      <!-- 사이드바 헤더가 모드 이름으로 바뀌면서 제품명이 화면에서 사라졌다. 레일 맨 위가
           그 자리다 — 어느 뷰에 있든 항상 보인다. -->
      <div class="nav-rail-brand" title="ONTOLOGIC Studio">
        <!-- 제품 마크는 L 블록 + 중첩 동그라미다. 좌표·굵기·색은 원본 로고를 그대로 옮긴
             것이라 임의로 바꾸지 않는다. 바깥 원이 L 의 바깥 모서리(x=260·y=380)에 정확히
             접하는 것이 이 마크의 성질이라, 반지름이나 중심을 건드리면 접점이 깨진다.
             O 안쪽에서는 L 이 보이지 않는다 — 배경색으로 덮는 대신 마스크로 도려낸다.
             레일 배경이 `--surface`(라이트 #f6f8fa / 다크 #161b22)로 바뀌므로 특정 색을
             박아 넣으면 어느 한쪽 테마에서 얼룩으로 보인다.
             같은 SVG 가 부팅 화면(desktop/src/renderer/boot.html)과 파비콘
             (public/favicon.svg), 앱 아이콘(desktop/scripts/make-icon.py)에도 있다. -->
        <span class="nav-rail-brand-mark">
          <svg viewBox="246 121 278 278" aria-hidden="true">
            <defs>
              <!-- 반지름 125 는 바깥 원 획의 바깥 모서리(120 + 굵기 12 의 절반 = 126)
                   바로 안쪽이다. 126 에 정확히 맞추면 잘린 끝과 획 끝이 맞닿아 안티에일리어싱
                   이음매가 보이므로, 1 만큼 덜 잘라 획 밑으로 밀어 넣는다. -->
              <mask id="ontologic-mark-cut">
                <rect x="246" y="121" width="278" height="278" fill="#fff" />
                <circle cx="380" cy="260" r="125" fill="#000" />
              </mask>
            </defs>
            <g
              fill="none"
              stroke="#a5b4fc"
              stroke-width="12"
              stroke-linejoin="round"
              stroke-linecap="round"
            >
              <path
                d="M 260 140 L 320 140 L 320 320 L 510 320 L 510 380 L 260 380 Z"
                mask="url(#ontologic-mark-cut)"
              />
              <circle cx="380" cy="260" r="120" />
              <circle cx="380" cy="260" r="55" />
            </g>
          </svg>
        </span>
        <!-- 이름표는 두지 않는다. 76px 레일에서는 「ONTOLOGIC / Studio」 가 두 줄로 접히면서
             마크와 뭉쳐 보였고, 제품명은 창 제목과 부팅 화면이 이미 말한다. 마크만 두고
             이름은 `title` 로 남긴다 — 확인하고 싶은 사람은 올려 보면 된다. -->
      </div>

      <button
        v-for="item in navItems"
        :key="item.id"
        class="nav-rail-btn"
        :class="{ active: view === item.id }"
        :disabled="item.conversational && isStreaming"
        :title="item.label"
        @click="setView(item.id)"
      >
        <span class="nav-rail-icon" aria-hidden="true">{{ item.icon }}</span>
        <span class="nav-rail-label">{{ item.label }}</span>
      </button>

      <div class="nav-rail-spacer"></div>

      <div class="nav-rail-status">
        <Neo4jStatusBadge :connected="neo4jConnected" />
        <button
          class="nav-rail-btn nav-rail-btn-mini"
          :title="theme === 'dark' ? '라이트 모드로 전환' : '다크 모드로 전환'"
          @click="toggleTheme"
        ><span class="nav-rail-icon">{{ theme === 'dark' ? '☀️' : '🌙' }}</span></button>
        <!--
          에이전트 설정. 첫 실행에만 묻고 그 뒤로 바꿀 길이 없었다 — `deepagents` 로 잡힌
          설치본은 계속 LLM 키를 요구하는데, 사용자에게는 이유도 해법도 화면에 없었다.
          데스크톱 셸에서만 뜬다(브라우저 배포에는 이 브리지가 없다).
        -->
        <button
          v-if="canConfigureAgent"
          class="nav-rail-btn nav-rail-btn-mini"
          :title="agentButtonTitle"
          @click="reconfigureAgent"
        ><span class="nav-rail-icon">&#x2699;</span></button>
        <button
          class="nav-rail-btn nav-rail-btn-mini"
          title="새로고침"
          @click="refreshAll"
        ><span class="nav-rail-icon">&#x21bb;</span></button>
      </div>

      <!-- 만든 곳 표기. 제품명에서 「uEngine」 을 뗐으니(제품 마크와 회사 마크가 한 줄에
           겹쳐 읽히던 것을 푼 것이다) 회사는 레일 맨 아래에 로고로 남는다.
           원본이 검정 단색 벡터라 다크 테마에서 사라진다 — `<img>` 대신 마스크로 깔고
           색은 `currentColor` 가 정하게 한다. -->
      <a
        class="nav-rail-credit"
        href="https://uengine.io"
        target="_blank"
        rel="noreferrer"
        title="uEngine"
      >
        <span class="nav-rail-credit-mark" aria-label="uEngine" role="img"></span>
      </a>
    </nav>

    <!--
      전체 화면 도구. 레일 오른쪽(2단부터)을 통째로 쓴다 — 대화용 사이드바도, 우측
      그래프 패널도 띄우지 않는다. 임베드된 화면 자신이 이미 자기 레이아웃을 갖고 있어서,
      우리 껍데기를 겹치면 폭만 잡아먹는다.
    -->
    <BoardPanel v-if="view === 'board'" :api-base="apiBase" :compose-for="boardComposeFor"
                class="fullscreen-view" @composed="boardComposeFor = ''" />
    <AnalyzerDataSourcePanel v-else-if="view === 'datasources'" class="fullscreen-view" />
    <SystemRegistryPanel v-else-if="view === 'systems'" class="fullscreen-view" :api-base="apiBase" />
    <QualityPanel v-else-if="view === 'quality'" class="fullscreen-view" :api-base="apiBase"
                  :schemas="schemas" :initial-schema-id="selectedSchemaId || ''"
                  :session-id="sessionId || ''" @open-build="openBuildFromQuality" />
    <component :is="graphConsolePanel" v-else-if="view === 'browser'" class="fullscreen-view" />

    <template v-else>
    <!--
      이 열은 온톨로지(세션) 목록·초기화·워크스페이스 파일 상태를 위한 것이다. 늘 보고
      있어야 하는 것이 아니라 **가끔 확인하는 것**이라, 260px 을 상시 차지하면 정작 넓어야
      하는 대화·브리프 영역을 좁힌다. 그래서 기본은 접힘이고, 레일 옆 얇은 띠로 남는다.
      한 번 펼치면 그 선택을 기억한다 — 자주 쓰는 사람에게 매번 누르게 하지 않는다.
    -->
    <aside v-if="!sidebarCollapsed" class="sidebar">
      <div class="sidebar-header">
        <h2>{{ currentModeMeta.label }}</h2>
        <!--
          새로 시작하는 입구. 없으면 목록에서 옛 세션을 고르거나 「초기화」로 전부 지우는
          길밖에 없어서, "하나 더 해 보자" 가 "지금 것을 버리자" 가 된다.
          `createNewSession` 은 이미 있었고 화면에만 노출되지 않았다.
        -->
        <button
          class="btn-icon sidebar-new"
          :title="`새 ${currentModeMeta.label}`"
          :disabled="isStreaming"
          @click="createNewSession()"
        >+</button>
        <button
          class="btn-icon sidebar-toggle"
          title="워크스페이스 접기"
          @click="setSidebarCollapsed(true)"
        >&#x2039;</button>
      </div>

      <div class="sidebar-scroll">
        <section v-if="mode === 'build'" class="mode-section">
          <p class="mode-section-desc">문서를 분석하고 스키마, 엔티티, 관계를 생성하는 작업 모드입니다.</p>
          <ul v-if="buildSessions.length" class="session-list-inline">
            <li
              v-for="s in buildSessions"
              :key="s.id"
              class="session-item"
              :class="{ active: s.id === sessionId }"
              @click="openSession(s.id)"
            >
              <span v-if="s.schema_name" class="session-schema-badge">{{ s.schema_name }}</span>
              <span class="session-title">{{ s.title || '새 대화' }}</span>
              <span class="session-date">{{ formatSessionDate(s.updated_at) }}</span>
              <button class="session-delete" title="삭제" @click.stop="deleteSession(s.id)">&times;</button>
            </li>
          </ul>
        </section>

        <section v-if="mode === 'act'" class="mode-section">
          <p class="mode-section-desc">구축된 온톨로지에 질문하고, 지시하면 액션을 계획·승인·실행·취소하는 대화입니다.</p>
          <ul v-if="actSessions.length" class="session-list-inline">
            <li
              v-for="s in actSessions"
              :key="s.id"
              class="session-item"
              :class="{ active: s.id === sessionId }"
              @click="openSession(s.id)"
            >
              <span class="session-title">{{ s.title || '새 대화' }}</span>
              <span class="session-date">{{ formatSessionDate(s.updated_at) }}</span>
              <button class="session-delete" title="삭제" @click.stop="deleteSession(s.id)">&times;</button>
            </li>
          </ul>
        </section>

        <section v-if="mode === 'answer'" class="mode-section">
          <p class="mode-section-desc">이미 구축된 온톨로지를 조회해 구체적인 질문에 답변하는 모드입니다.</p>
          <ul v-if="answerSessions.length" class="session-list-inline">
            <li
              v-for="s in answerSessions"
              :key="s.id"
              class="session-item"
              :class="{ active: s.id === sessionId }"
              @click="openSession(s.id)"
            >
              <span class="session-title">{{ s.title || '새 대화' }}</span>
              <span class="session-date">{{ formatSessionDate(s.updated_at) }}</span>
              <button class="session-delete" title="삭제" @click.stop="deleteSession(s.id)">&times;</button>
            </li>
          </ul>
        </section>
      </div>

      <FilePanel
        :uploaded-files="uploadedFiles"
        :output-files="outputFiles"
        @delete-file="handleDeleteFile"
        @download="downloadFile"
        @open-file="openFile"
      />
      <FileViewer :file="viewingFile" @close="viewingFile = null" />

      <div class="sidebar-footer">
        <button class="btn-reset btn-danger" @click="showResetMenu = !showResetMenu">초기화</button>
        <div v-if="showResetMenu" class="reset-menu">
          <label class="reset-option">
            <input type="checkbox" v-model="resetSandbox" /> 샌드박스 파일시스템
          </label>
          <label class="reset-option">
            <input type="checkbox" v-model="resetNeo4j" /> Neo4j 데이터
          </label>
          <div class="reset-menu-actions">
            <button class="btn-reset-confirm btn-danger" :disabled="!resetSandbox && !resetNeo4j" @click="executeReset">선택 항목 초기화</button>
            <button class="btn-reset-cancel" @click="showResetMenu = false">취소</button>
          </div>
        </div>
      </div>
    </aside>

    <!-- 접힌 상태의 손잡이. 완전히 사라지면 다시 여는 방법을 사용자가 찾지 못한다. -->
    <button
      v-else
      class="sidebar-rehandle"
      :title="`${currentModeMeta.label} 워크스페이스 펼치기`"
      @click="setSidebarCollapsed(false)"
    >
      <span class="sidebar-rehandle-icon">&#x203a;</span>
      <span class="sidebar-rehandle-text">워크스페이스</span>
    </button>

    <main class="workspace-main">
      <OntologyBuildBriefPanel
        v-if="mode === 'build' && messages.length === 0"
        :can-start="isBuildBriefReady"
        :golden-questions="buildGoldenQuestions"
        :intent="buildIntent"
        :is-streaming="isStreaming"
        :uploaded-files="uploadedFiles"
        :schemas="schemas"
        :target-schema="targetSchema"
        :new-schema-name="newSchemaName"
        :datasource-available="datasourceAvailable"
        :datasources="datasources"
        :selected-datasources="buildDatasources"
        :load-schemas="loadDatasourceSchemas"
        :generate-from-catalog="generateFromCatalog"
        :recommend-build-strategy="recommendBuildStrategy"
        :brief-draft="briefDraft"
        @regenerate-draft="requestBriefDraft({ force: true })"
        @toggle-datasource="toggleBuildDatasource"
        @toggle-datasource-schema="toggleBuildDatasourceSchema"
        @add-question="addBuildGoldenQuestion"
        :golden-commands="buildGoldenCommands"
        :selected-systems="buildSystems"
        @add-command="addBuildGoldenCommand"
        @remove-command="removeBuildGoldenCommand"
        @update:command="setBuildGoldenCommand"
        @toggle-system="toggleBuildSystem"
        @import-questions="importBuildGoldenQuestions"
        @remove-question="removeBuildGoldenQuestion"
        @start-build="send"
        @update:intent="buildIntent = $event"
        @update:question="setBuildGoldenQuestion"
        @update:targetSchema="selectTargetSchema($event)"
        @update:newSchemaName="newSchemaName = $event"
        @upload="doUploadAndNotify"
      />

      <ChatPanel
        v-else
        :can-send="canSend"
        :can-submit-build-feedback="canSubmitBuildFeedback"
        v-model:input-text="inputText"
        :examples="examples"
        :input-placeholder="effectiveInputPlaceholder"
        :is-neo4j-tool="isNeo4jTool"
        :is-datasource-tool="isDatasourceTool"
        :is-streaming="isStreaming"
        :messages="messages"
        :mode-description="currentModeMeta.description"
        :mode-label="currentModeMeta.label"
        :api-base="apiBase"
        @download="downloadFile"
        @send="send"
        @send-example="send"
        @stop="stopStreaming"
        @upload="doUploadAndNotify"
        @submit-build-feedback="submitBuildFeedback"
        @answer-ask-user="answerAskUser"
        @open-review="openReview"
      />
    </main>

    <div
      class="right-panel-resize-handle"
      @mousedown="startResize"
      @dblclick="toggleExpand"
    ></div>
    <aside class="right-panel" :style="{ width: rightPanelWidth + 'px' }">
      <div class="right-panel-header">
        <h3>온톨로지 그래프</h3>
        <div class="right-panel-tabs">
          <button
            class="right-tab-btn"
            :class="{ active: rightTab === 'graph' }"
            @click="selectRightTab('graph')"
          >그래프</button>
          <button
            class="right-tab-btn"
            :class="{ active: rightTab === 'info' }"
            @click="selectRightTab('info')"
          >정보</button>
          <button
            class="right-tab-btn"
            :class="{ active: rightTab === 'release' }"
            @click="selectRightTab('release')"
          >배포</button>
          <button
            class="right-tab-btn"
            :class="{ active: rightTab === 'review' }"
            data-testid="build-tab-review"
            title="빌드가 남긴 것 중 사람이 판단할 것"
            @click="selectRightTab('review')"
          >검수<span v-if="reviewBadge" class="right-tab-badge">{{ reviewBadge }}</span></button>
        </div>
      </div>
      <div v-if="rightTab === 'graph'" class="right-panel-graph">
        <OntologyGraphPanel
          :api-base="apiBase"
          :entity-counts="entityCounts"
          :graph-data="graphData"
          :schema="schema"
          :schemas="schemas"
          :selected-schema="selectedSchema"
          :traversed-node-ids="traversedNodeIds"
          @filter="handleGraphFilter"
          @schema-filter="handleSchemaFilter"
          @refresh="fetchGraphData"
          @save-class="saveClass"
          @delete-class="deleteClass"
          @save-relationship="saveRelationship"
          @delete-schema-entities="handleDeleteSchemaEntities"
          @delete-schema="handleDeleteSchemaFull"
        />
      </div>
      <div v-else-if="rightTab === 'release'" class="right-panel-scroll">
        <ReleasePanel :api-base="apiBase" />
      </div>
      <div v-else-if="rightTab === 'review'" class="right-panel-review">
        <BuildReviewPanel :api-base="apiBase" :schemas="schemas" :schema-id="reviewSchemaId"
                          :refresh-key="reviewRefresh" @counts="reviewCounts = $event" />
      </div>
      <div v-else class="right-panel-scroll">
        <TodoPanel
          :open="panelOpen.todos"
          :todos="todos"
          @toggle="panelOpen.todos = !panelOpen.todos"
        />
        <OntologySchemaPanel
          @compose-board="composeBoard"
          :entity-counts="entityCounts"
          :open="panelOpen.schema"
          :schema="schema"
          :schemas="schemas"
          :selected-schema="selectedSchema"
          :class-bindings="classBindings"
          @open-binding="openBindingEditor"
          @toggle="panelOpen.schema = !panelOpen.schema"
          @select-schema="handleSchemaFilter"
          @delete-schema-entities="handleDeleteSchemaEntities"
          @rebuild-schema="handleRebuildSchema"
          @save-class="saveClass"
          @delete-class="deleteClass"
          @save-relationship="saveRelationship"
          @delete-relationship="({ name, from_class, to_class }) => deleteRelationship(name, from_class, to_class)"
        />
        <DataSourceBindingPanel
          v-if="bindingEditorOpen"
          :key="bindingEditorClass"
          :class-name="bindingEditorClass"
          :datasources="datasources"
          :api="bindingApi"
          :api-base="apiBase"
          @close="closeBindingEditor"
        />
        <!--
          The two review surfaces only apply to a saved schema with a datasource
          selected: strategy 1 scores that schema's classes against the catalog,
          strategy 2 needs its bindings to know which columns are measurable.
        -->
        <BindingCandidatePanel
          v-if="selectedSchemaId && strategyTargets.length"
          :schema-id="selectedSchemaId"
          :targets="strategyTargets"
          :reverse-bind-preview="reverseBindPreview"
          :reverse-bind-apply="reverseBindApply"
        />
        <CausalEdgeReviewPanel
          v-if="selectedSchemaId && strategyTargets.length"
          :schema-id="selectedSchemaId"
          :targets="strategyTargets"
          :intent="buildIntent"
          :causal-discover="causalDiscover"
          :causal-hypotheses="causalHypotheses"
          :causal-decide="causalDecide"
          :causal-apply="causalApply"
        />
        <ContextPanel
          :open="panelOpen.context"
          :ref-files="refFiles"
          :skills="skills"
          @toggle="panelOpen.context = !panelOpen.context"
        />
      </div>
    </aside>
    </template>
  </div>
</template>

<script setup>
import AnalyzerDataSourcePanel from '../features/datasources/AnalyzerDataSourcePanel.vue'
import SystemRegistryPanel from '../features/kinetic/SystemRegistryPanel.vue'
import Neo4jBrowserPanel from '../features/datasources/Neo4jBrowserPanel.vue'
import OntologicalPortalPanel from '../features/datasources/OntologicalPortalPanel.vue'
import ChatPanel from '../features/chat/ChatPanel.vue'
import BindingCandidatePanel from '../features/ontology/BindingCandidatePanel.vue'
import CausalEdgeReviewPanel from '../features/ontology/CausalEdgeReviewPanel.vue'
import DataSourceBindingPanel from '../features/ontology/DataSourceBindingPanel.vue'
import FilePanel from '../features/files/FilePanel.vue'
import FileViewer from '../features/files/FileViewer.vue'
import ReleasePanel from '../features/release/ReleasePanel.vue'
import OntologyBuildBriefPanel from '../features/ontology/OntologyBuildBriefPanel.vue'
import OntologyGraphPanel from '../features/ontology/OntologyGraphPanel.vue'
import BoardPanel from '../features/board/BoardPanel.vue'
import BuildReviewPanel from '../features/quality/BuildReviewPanel.vue'
import QualityPanel from '../features/quality/QualityPanel.vue'
import OntologySchemaPanel from '../features/ontology/OntologySchemaPanel.vue'
import ContextPanel from '../features/session/ContextPanel.vue'
import TodoPanel from '../features/session/TodoPanel.vue'
import { computed, ref, onMounted, onUnmounted, watch } from 'vue'
import { useOntologyStudio } from '../shared/hooks/useOntologyStudio.js'
import { useTheme } from '../shared/hooks/useTheme.js'
import Neo4jStatusBadge from '../shared/ui/Neo4jStatusBadge.vue'

const { theme, toggle: toggleTheme } = useTheme()

const {
  apiBase,
  addBuildGoldenQuestion,
  answerSessions,
  actSessions,
  buildGoldenCommands,
  buildSystems,
  setBuildGoldenCommand,
  addBuildGoldenCommand,
  removeBuildGoldenCommand,
  toggleBuildSystem,
  buildSessions,
  importBuildGoldenQuestions,
  buildGoldenQuestions,
  buildIntent,
  buildDatasources,
  isDatasourceTool,
  datasourceAvailable,
  datasources,
  loadDatasourceSchemas,
  generateFromCatalog,
  recommendBuildStrategy,
  briefDraft,
  requestBriefDraft,
  reverseBindPreview,
  reverseBindApply,
  causalDiscover,
  causalHypotheses,
  causalDecide,
  causalApply,
  loadDatasourceTables,
  loadDatasourceColumns,
  loadDatasourceSample,
  toggleBuildDatasource,
  toggleBuildDatasourceSchema,
  classBindings,
  bindingEditorOpen,
  bindingEditorClass,
  openBindingEditor,
  closeBindingEditor,
  loadClassBinding,
  saveClassBinding,
  deleteClassBinding,
  validateClassBinding,
  saveBehavior,
  deleteBehavior,
  previewBehavior,
  canSend,
  canSubmitBuildFeedback,
  clearNeo4jAll,
  clearSandbox,
  createNewSession,
  currentModeMeta,
  deleteClass,
  deleteRelationship,
  deleteSession,
  deleteUploadFile,
  doUploadAndNotify,
  downloadFile,
  fileUrl,
  effectiveInputPlaceholder,
  entityCounts,
  examples,
  fetchGraphData,
  graphData,
  inputText,
  isBuildBriefReady,
  isNeo4jTool,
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
  schema,
  schemas,
  selectedSchema,
  selectSchema,
  deleteSchemaEntities,
  rebuildSchema,
  saveClass,
  saveRelationship,
  selectTargetSchema,
  send,
  sessionId,
  sessions,
  setBuildGoldenQuestion,
  setMode,
  showFilePanel,
  skills,
  stopStreaming,
  submitBuildFeedback,
  answerAskUser,
  switchSession,
  targetSchema,
  newSchemaName,
  todos,
  traversedNodeIds,
  uploadedFiles,
} = useOntologyStudio()

// 파일 패널 — 텍스트 계열은 보기 창, 나머지는 내려받기
const viewingFile = ref(null)
function openFile({ kind, name }) {
  if (/\.(md|markdown|txt|csv|json|sql|ya?ml)$/i.test(name || '')) {
    viewingFile.value = { name, url: fileUrl(kind, name), downloadUrl: fileUrl(kind, name, kind === 'upload') }
  } else if (kind === 'upload') {
    window.open(fileUrl(kind, name, true), '_blank')
  } else {
    downloadFile(name)
  }
}

// Bundled so the binding editor takes one prop instead of fifteen.
const bindingApi = {
  loadDatasourceSchemas,
  loadDatasourceTables,
  loadDatasourceColumns,
  loadDatasourceSample,
  loadClassBinding,
  saveClassBinding,
  deleteClassBinding,
  validateClassBinding,
  saveBehavior,
  deleteBehavior,
  previewBehavior,
}

const showResetMenu = ref(false)

// ── 에이전트 설정 ────────────────────────────────────────────────────────────
//
// 첫 실행에만 묻던 선택을 화면에서 다시 열 수 있게 한다. 브리지가 없으면(브라우저 배포)
// 버튼 자체를 그리지 않는다 — 눌러도 안 되는 버튼을 두지 않는다.
const desktopShell = window.ontologyStudioDesktop || null
const canConfigureAgent = Boolean(desktopShell?.reconfigureAgent)
const agentInfo = ref({ backend: '', agentId: '' })

const agentButtonTitle = computed(() => {
  const b = agentInfo.value.backend
  if (!b) return '에이전트 설정'
  const label = b === 'cliagents' ? `외부 CLI (${agentInfo.value.agentId || '?'})` : '내장 에이전트'
  return `에이전트 설정 — 현재: ${label}`
})

async function loadAgentStatus() {
  if (!desktopShell?.agentStatus) return
  try {
    agentInfo.value = (await desktopShell.agentStatus()) || agentInfo.value
  } catch {
    // 상태를 못 읽어도 버튼은 눌러서 다시 고를 수 있다.
  }
}

onMounted(loadAgentStatus)

async function reconfigureAgent() {
  if (!desktopShell?.reconfigureAgent) return
  try {
    const res = await desktopShell.reconfigureAgent()
    if (res) agentInfo.value = res
  } finally {
    // 선택 화면이 백엔드를 다시 띄우므로 상태를 새로 읽는다.
    await loadAgentStatus()
  }
}
const resetSandbox = ref(false)
const resetNeo4j = ref(false)

// Datasource/schema pairs the review panels can act on. Flattened here because
// both strategy panels need the same shape, and the brief panel builds it too.
const strategyTargets = computed(() =>
  buildDatasources.value.flatMap((item) =>
    (item.schemas || []).map((schema) => ({
      key: `${item.name}::${schema}`,
      datasource: item.name,
      schema,
    }))
  )
)

// `selectedSchema` holds the schema NAME, not the record — the schema panel
// emits a name and the graph filter passes it through as a query parameter. The
// review panels need the id, so resolve it here rather than reaching for a
// `.id` that does not exist on a string.
const selectedSchemaId = computed(() => {
  const name = selectedSchema.value
  if (!name) return ''
  return (schemas.value || []).find((entry) => entry.name === name)?.id || ''
})

/**
 * 레일이 고르는 것은 **뷰**다. 그중 둘(build·answer)은 기존 `mode` 와 같은 값이고,
 * 나머지 둘은 대화가 없는 전체 화면 도구다. 하나의 상태로 합친 이유는, 둘을 따로 두면
 * "모드는 build 인데 화면은 데이터소스"인 어중간한 조합이 생기기 때문이다.
 *
 * `conversational: true` 인 항목만 스트리밍 중 잠근다 — 데이터소스나 Neo4j 를 보는 것은
 * 진행 중인 대화를 건드리지 않는다.
 */
/**
 * 어느 그래프 콘솔을 끼울지는 **빌드 시점**에 정해진다.
 *
 * 저장소가 Neo4j 면 Neo4j Browser 를, ontological-db 면 그 포털을 끼운다. 둘은 붙는
 * 방식이 다르다 — Browser 는 프레임 가드를 벗기는 프록시와 자동 로그인이 필요하고,
 * 포털은 그냥 iframe 이면 된다.
 *
 * 런타임 설정이 아니라 빌드 시점인 이유는 단순하다: 프런트엔드는 nginx 뒤의 정적
 * 번들로 나가서 런타임에 설정을 주입할 자리가 없다. 두 패널 모두 번들에는 들어간다 —
 * 플래그는 어느 쪽을 **끼울지**만 정한다.
 *
 * `VITE_GRAPH_CONSOLE=ontological` 로 빌드하면 포털 버전이 나온다. 기본값은 Neo4j 다.
 */
const GRAPH_CONSOLE = import.meta.env.VITE_GRAPH_CONSOLE === 'ontological' ? 'ontological' : 'neo4j'
const graphConsolePanel = GRAPH_CONSOLE === 'ontological' ? OntologicalPortalPanel : Neo4jBrowserPanel

const navItems = [
  { id: 'build', label: '온톨로지 구축', icon: '🏗', conversational: true },
  // 질문과 액션은 한 대화다 (질의·액션). 메뉴는 백엔드 `act` 모드를 쓴다 — 답변 지시문과
  // 액션 지시문을 합친 에이전트가 질문에는 답하고, 지시에는 계획·승인·실행·취소를 한다.
  // 백엔드 `answer` 모드는 MCP·agent-bridge·외부 클라이언트용으로 그대로 남는다.
  { id: 'act', label: '질의·액션', icon: '💬', conversational: true },
  { id: 'board', label: '대시보드', icon: '📊' },
  { id: 'quality', label: '품질 검수', icon: '✅' },
  { id: 'datasources', label: '데이터소스', icon: '🗄' },
  { id: 'systems', label: '시스템 등록', icon: '🔌' },
  {
    id: 'browser',
    label: GRAPH_CONSOLE === 'ontological' ? 'Ontological Portal' : 'Neo4j Browser',
    icon: '🌐',
  },
]

const view = ref(mode.value)
//: 대화 모드인 뷰 — 레일에서 고르면 세션 모드도 함께 바뀐다.
const CONVERSATIONAL_VIEWS = ['build', 'answer', 'act']

// 기본 접힘. 펼친 선택만 기억한다 — 기본값을 바꾸는 것이 아니라 "이 사용자는 펼쳐 쓴다"
// 는 사실만 남기는 것이라, 값이 없으면 언제나 접힘으로 시작한다.
const SIDEBAR_KEY = 'os-sidebar-open'
const sidebarCollapsed = ref(readSidebarCollapsed())

function readSidebarCollapsed() {
  try {
    return localStorage.getItem(SIDEBAR_KEY) !== '1'
  } catch {
    return true
  }
}

function setSidebarCollapsed(next) {
  sidebarCollapsed.value = next
  try {
    localStorage.setItem(SIDEBAR_KEY, next ? '0' : '1')
  } catch {
    // 저장 실패해도 이번 세션에는 반영된다.
  }
}

/**
 * 목록에서 고른 대화를 연다 — **화면도 함께 옮긴다.**
 *
 * 세션을 고르면 모드는 그 세션의 것으로 바뀌는데(`switchSession`), 레일 선택(`view`)은
 * 그대로라 「데이터소스」 같은 전체 화면 도구에 있으면 **고른 대화가 보이지 않는다.**
 * 사용자에게는 클릭이 무시된 것처럼 보인다.
 */
async function openSession(id) {
  await switchSession(id)
  // 옛 `answer` 세션도 대화 화면(질의·액션 메뉴 자리)에서 연다 — 레일 항목이 하나로 합쳐졌다.
  const target = ['answer', 'act'].includes(mode.value) ? 'act' : 'build'
  if (view.value !== target) view.value = target
}

function setView(next) {
  if (next === view.value) return
  view.value = next
  // 대화 모드로 돌아올 때만, 그리고 **모드가 실제로 바뀔 때만** 세션 모드를 건드린다.
  //
  // `setMode(m)` 은 같은 모드로 다시 부르면 "새 빈 대화 시작" 으로 해석해 세션을 통째로
  // 비운다. 그래서 「데이터소스」에 갔다가 「온톨로지 구축」으로 **돌아오기만 해도** 진행 중인
  // 대화가 사라졌다 — 화면 이동이 곧 대화 삭제였다.
  //
  // 전체 화면 도구는 세션과 무관하므로 애초에 건드리지 않는다.
  if (CONVERSATIONAL_VIEWS.includes(next) && next !== mode.value) setMode(next)
}

const rightTab = ref('graph')

// ── 구축 화면의 검수 탭 ──────────────────────────────────────────────────
// 빌드 스킬(검수 단계)이 적재하며 남긴 '사람이 판단할 것'을 이 대화 안에서 처리한다.
// 어느 온톨로지를 볼지: 보고서가 가리킨 것 → 그래프에서 고른 것 → 브리프의 대상 → 가장 최근 것.
const reviewPinned = ref('')
const reviewRefresh = ref(0)
const reviewCounts = ref(null)
const reviewSchemaId = computed(() => {
  if (reviewPinned.value) return reviewPinned.value
  if (selectedSchemaId.value) return selectedSchemaId.value
  const byTarget = (schemas.value || []).find((s) => s.name === targetSchema.value)
  if (byTarget) return byTarget.id
  const latest = [...(schemas.value || [])].sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0))[0]
  return latest?.id || ''
})
const reviewBadge = computed(() => {
  const c = reviewCounts.value
  return c ? (c.to_review || 0) + (c.held || 0) : 0
})
function openBuildFromQuality(schemaId) {
  if (schemaId) reviewPinned.value = schemaId
  setView('build')
}
function openReview(schemaId) {
  if (schemaId) reviewPinned.value = schemaId
  reviewRefresh.value += 1
  selectRightTab('review')
}
// 에이전트 턴이 끝나면(적재·점검이 끝났을 수 있다) 검수 현황을 다시 읽는다.
watch(isStreaming, (now, before) => { if (before && !now) reviewRefresh.value += 1 })
//: 구축 화면에서 「대시보드도 같이 생성」을 누르면 보드로 넘어가며 이 값이 전달된다.
const boardComposeFor = ref('')

function composeBoard(schemaName) {
  boardComposeFor.value = schemaName
  view.value = 'board'
}
const rightPanelWidth = ref(680)
const DEFAULT_PANEL_WIDTH = 680
const MIN_PANEL_WIDTH = 280
const MAX_PANEL_WIDTH = 900
const EXPANDED_RATIO = 0.55
let isResizing = false
let widthBeforeExpand = null

function startResize(e) {
  isResizing = true
  const startX = e.clientX
  const startWidth = rightPanelWidth.value
  document.body.style.cursor = 'col-resize'
  document.body.style.userSelect = 'none'

  function onMouseMove(e) {
    if (!isResizing) return
    const delta = startX - e.clientX
    const newWidth = Math.min(MAX_PANEL_WIDTH, Math.max(MIN_PANEL_WIDTH, startWidth + delta))
    rightPanelWidth.value = newWidth
  }

  function onMouseUp() {
    isResizing = false
    document.body.style.cursor = ''
    document.body.style.userSelect = ''
    document.removeEventListener('mousemove', onMouseMove)
    document.removeEventListener('mouseup', onMouseUp)
  }

  document.addEventListener('mousemove', onMouseMove)
  document.addEventListener('mouseup', onMouseUp)
}

/**
 * 데이터소스 탭은 iframe 안에 사이드바 + 테이블 그리드가 들어가므로 기본 680px 로는
 * 좁다. 처음 열 때만 최대 폭까지 넓히고, 사용자가 줄인 뒤에는 그대로 둔다.
 */
function selectRightTab(tab) {
  if (tab === 'datasources' && rightTab.value !== 'datasources') {
    rightPanelWidth.value = Math.max(rightPanelWidth.value, MAX_PANEL_WIDTH)
  }
  rightTab.value = tab
}

function toggleExpand() {
  const expandedWidth = Math.round(window.innerWidth * EXPANDED_RATIO)
  if (widthBeforeExpand !== null) {
    // restore
    rightPanelWidth.value = widthBeforeExpand
    widthBeforeExpand = null
  } else {
    widthBeforeExpand = rightPanelWidth.value
    rightPanelWidth.value = Math.min(MAX_PANEL_WIDTH, expandedWidth)
  }
}

onUnmounted(() => {
  document.body.style.cursor = ''
  document.body.style.userSelect = ''
})

function handleGraphFilter(className) {
  fetchGraphData(className)
}

function handleSchemaFilter(schemaName) {
  selectSchema(schemaName)
}

function handleDeleteSchemaEntities(schemaId) {
  if (confirm('이 스키마의 모든 엔티티를 삭제하시겠습니까? (스키마 정의는 보존됩니다)')) {
    deleteSchemaEntities(schemaId)
  }
}

function handleRebuildSchema(schemaId) {
  rebuildSchema(schemaId)
}

async function handleDeleteSchemaFull(schemaId) {
  await deleteSchemaEntities(schemaId)
  await fetch(`${apiBase}/api/schemas/${encodeURIComponent(schemaId)}`, { method: 'DELETE' })
  await refreshAll()
}

function formatSessionDate(timestamp) {
  if (!timestamp) return ''
  const d = new Date(timestamp * 1000)
  const now = new Date()
  const isToday = d.toDateString() === now.toDateString()
  if (isToday) {
    return d.toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit' })
  }
  return d.toLocaleDateString('ko-KR', { month: 'short', day: 'numeric' })
}

async function handleNewSession() {
  await createNewSession()
}

async function handleDeleteFile(filename) {
  await deleteUploadFile(filename)
}

async function executeReset() {
  const targets = []
  if (resetSandbox.value) targets.push('샌드박스 파일시스템')
  if (resetNeo4j.value) targets.push('Neo4j 데이터')
  if (!targets.length) return

  if (!confirm(`다음 항목이 초기화됩니다:\n- ${targets.join('\n- ')}\n\n정말 초기화하시겠습니까?`)) {
    return
  }

  if (resetSandbox.value) {
    await clearSandbox()
  }
  if (resetNeo4j.value) {
    await clearNeo4jAll()
  }
  await resetSession()
  showResetMenu.value = false
  resetSandbox.value = false
  resetNeo4j.value = false
}
</script>
