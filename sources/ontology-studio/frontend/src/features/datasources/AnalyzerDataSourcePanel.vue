<template>
  <div class="analyzer-panel">
    <div v-if="state === 'checking'" class="analyzer-notice">
      데이터소스 관리자를 준비하는 중입니다…
    </div>

    <div v-else-if="state === 'missing'" class="analyzer-notice analyzer-notice-error">
      <p><strong>데이터소스 관리자를 불러오지 못했습니다.</strong></p>
      <p class="analyzer-notice-detail">{{ detail }}</p>
      <p class="analyzer-notice-detail">
        개발 체크아웃에서는 아래로 빌드한 뒤 앱을 다시 시작하세요.
      </p>
      <pre class="analyzer-notice-code">ANALYZER_BASE=/analyzer/ npm --prefix robo-data-frontend run build:docker</pre>
      <button class="analyzer-retry" type="button" @click="probe">다시 시도</button>
    </div>

    <!--
      sandbox 속성을 주지 않는다: 같은 origin 에서 sandbox 를 걸면 opaque origin 이 되어
      analyzer 가 쓰는 localStorage(테마·LLM 키)가 막히고, 아래 focusDataSources() 의
      contentDocument 접근도 SecurityError 가 된다.

      **로컬 폴더 브리지도 같은 성질에 기대고 있다** — 부모가 `contentWindow` 에 직접
      `window.desktop.fs` 를 심는다. sandbox 를 걸면 그 주입이 불가능해진다.

      src 는 프로브가 확인한 경로와 **같아야 한다**. `/analyzer/` 로 두면 vite dev 가
      디렉터리 요청을 SPA 폴백으로 넘겨 스튜디오 자신의 index.html 을 돌려주고, iframe
      안에 스튜디오가 재귀로 그려진다(사이드바가 두 벌로 보인다). 프로브는 index.html 을
      보고 통과시키므로 그 어긋남이 조용히 숨는다.
    -->
    <iframe
      v-if="state === 'ready'"
      ref="frameEl"
      class="analyzer-frame"
      src="/analyzer/index.html"
      title="데이터소스 관리자"
      @load="onFrameLoad"
    ></iframe>
  </div>
</template>

<script>
/**
 * **모듈 스코프** — 컴포넌트 인스턴스보다 오래 산다.
 *
 * 상위(AppShell)가 이 패널을 `v-if` 로 붙였다 뗀다. 즉 사용자가 다른 메뉴에 갔다 오면
 * 컴포넌트도 iframe 문서도 새로 만들어지고, `<script setup>` 안의 `ref` 는 전부 초기값으로
 * 돌아간다. 그 상태로 자동 주입(번들 예제)을 다시 돌리면 **사용자가 방금 고른 폴더를
 * 예제로 되돌리게 된다.** 그래서 고른 값만 여기 남긴다.
 *
 * 앱을 껐다 켜면 사라지는 것이 맞다 — 폴더 허가(grantedRoots)도 세션 동안만 살아 있어서
 * (`desktop/src/main/localfs.js`), 다음 실행에 그 경로를 되살려도 열리지 않는다.
 */
let sessionPickedRoot = ''

export default {}
</script>

<script setup>
/**
 * robo-data-frontend 의 「데이터 소스」 화면을 같은 origin iframe 으로 끼운다.
 *
 * 새로 만들지 않는 이유와 Module Federation 을 쓰지 않는 이유는
 * `desktop/docs/frontend-integration.md` §1 / 사업 문서 §3 에 있다. 요약하면 툴체인
 * 버전이 갈라져 있고(studio=vite 8, analyzer=vite 5) iframe 은 의존성을 하나도
 * 추가하지 않는다.
 *
 * 상위(AppShell)가 v-if 로 이 컴포넌트를 붙였다 뗀다. v-show 가 아니어야 닫을 때
 * iframe 문서가 실제로 해제된다 — analyzer 진입 청크가 무겁다.
 */
import { onMounted, onBeforeUnmount, ref } from 'vue'
import { useTheme } from '../../shared/hooks/useTheme.js'

// analyzer 가 쓰는 키. 같은 origin 이라 localStorage 는 공유되지만 키 이름이 다르다.
const ANALYZER_THEME_KEY = 'robo-analyzer-theme'
// analyzer 의 제품명 저장 키 (`appSettings.ts` 의 STORAGE_KEYS.APP_TITLE).
const ANALYZER_TITLE_KEY = 'appTitle'
const PRODUCT_NAME = 'Ontologic'
// analyzer SideNav 가 각 메뉴 버튼에 붙이는 식별자 (`src/app/navigation/SideNav.vue`).
//
// **피지컬 레이어**에서 이 넷만 남긴다. 나머지(코드 그래프·보안관리자·도메인·다이나믹·
// 기준관리·OLAP)는 데스크톱 팩에 없는 서비스를 부르므로 열어 두면 503 화면만 만난다.
// 목록의 원천은 analyzer 의 `src/app/config/features.ts` 다 — 거기 라벨과 맞춰 둔다.
// 배열 순서가 곧 화면 순서다 (아래에서 CSS `order` 로 옮긴다).
const TARGET_FEATURES = ['datasources', 'upload', 'schema', 'text2sql']
// 이 제품에서 다르게 부르는 것. analyzer 의 원래 라벨은 코드 분석 맥락에서 붙은 이름이라
// 여기서는 맞지 않는다. 서브모듈을 고치면 세 저장소가 함께 바뀌므로 여기서 덮어쓴다.
const FEATURE_LABELS = { upload: '메타데이터 증강' }
// 처음 열었을 때 보여줄 화면.
const ENTRY_FEATURE = 'datasources'

const { theme } = useTheme()

const state = ref('checking')
const detail = ref('')
const frameEl = ref(null)
let pollTimer = null
let tooltipObserver = null

// ── 로컬 폴더 브리지 ──────────────────────────────────────────────────────────
//
// 데스크톱 셸의 preload 가 노출한다(`desktop/src/preload/index.js`). 브라우저에서는
// 그냥 없다 — 그래서 도구막대도 뜨지 않는다. 판정과 보안 경계는 전부 메인 프로세스
// (`desktop/src/main/localfs.js`)에 있고, 여기서는 통과시킬 뿐이다.
const desktopFs = window.ontologyStudioDesktop?.fs || null
/** 우리가 이 iframe 에 심어 둔 브리지임을 알아보는 표식(중복 주입 방지). */
const BRIDGE_MARK = '__ontologyStudioBridge'

// ── 메타데이터 증강(추출 + 색인) — spec 007 T4 ────────────────────────────────
//
// 순서가 규칙이다: **임베딩 설정을 먼저 확정한 뒤** 추출을 시작한다. 반대로 하면
// 사용자가 수십 초를 기다린 뒤에야 질문을 받는다 (spec §결정 3 의 근거 그대로).
// 이미 설정돼 있으면 `ensureEmbedding()` 이 즉시 돌아온다 — 두 번 묻지 않는다(FR-042).
const datasources = ref([])
const indexTarget = ref('')
const indexing = ref(false)
const indexNote = ref('')
const indexStatus = ref(null)

async function loadDatasources() {
  try {
    const res = await fetch('/api/gateway/data-fabric/api/datasources')
    if (!res.ok) return
    const body = await res.json()
    const list = Array.isArray(body) ? body : body.datasources || body.items || []
    datasources.value = list.map((d) => (typeof d === 'string' ? d : d.name)).filter(Boolean)
  } catch {
    // 목록을 못 가져와도 화면 나머지는 살아 있어야 한다. 조용히 비워 둔다.
  }
}

async function refreshIndexStatus(name) {
  try {
    const res = await fetch(
      `/api/gateway/text2sql/index/status?datasource=${encodeURIComponent(name)}`
    )
    if (res.ok) indexStatus.value = await res.json()
  } catch {
    indexStatus.value = null
  }
}

async function augmentMetadata() {
  const name = indexTarget.value
  if (!name || indexing.value) return
  indexing.value = true
  indexNote.value = ''
  try {
    // 데스크톱에서만 물을 수 있다. 브라우저 배포에서는 이 함수가 없고, 그때는
    // 설정 파일(또는 배포 환경변수)이 이미 정해 둔 값으로 진행한다.
    const ensure = window.ontologyStudioDesktop?.ensureEmbedding
    if (ensure) await ensure()

    indexNote.value = '추출·색인 중…'
    const res = await fetch(
      `/api/gateway/data-fabric/api/datasources/${encodeURIComponent(name)}/extract-metadata-sync`,
      { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }
    )
    const body = await res.json().catch(() => ({}))
    indexNote.value = res.ok
      ? body.message || '완료'
      : `실패: ${body.detail || res.status}`
  } catch (err) {
    indexNote.value = `실패: ${err?.message || err}`
  } finally {
    indexing.value = false
    await refreshIndexStatus(name)
  }
}

const projectRoot = ref('')
const picking = ref(false)
const pickNote = ref('')
/** 지금 열려 있는 폴더가 번들 예제인가. 안내 문구를 띄울지 판단하는 데만 쓴다. */
const rootIsTutorial = ref(false)


/**
 * 번들 예제 선택 (spec 008 Q2-C).
 *
 * 이름표를 여기 두는 이유: 폴더 이름은 **그래프의 데이터소스 이름**이 되므로 바꿀 수 없고
 * (`webserver.js translateAnalyzeBody`), 그 이름만으로는 사용자가 무엇을 고르는지 알 수 없다.
 */
const EXAMPLE_LABELS = {
  legacy: '레거시 예제 (이름이 코드 — 증강 필요)',
  manufacturing: '깨끗한 예제 (이름에 의미 있음)',
}
const exampleNames = ref([])
const exampleCurrent = ref('')
const exampleSwitching = ref(false)

async function loadExamples() {
  // feature-detect — 이 기능이 없는 옛 셸에서도 화면이 깨지지 않아야 한다.
  if (!desktopFs?.listExamples) return
  try {
    const res = await desktopFs.listExamples()
    if (res?.ok && res.data) {
      exampleNames.value = res.data.names || []
      exampleCurrent.value = res.data.current || ''
    }
  } catch {
    // 선택기가 없어도 기본 예제는 그대로 열린다.
  }
}

async function switchExample(name) {
  if (!desktopFs?.chooseExample || !name || name === exampleCurrent.value) return
  exampleSwitching.value = true
  try {
    const res = await desktopFs.chooseExample(name)
    if (res?.ok && res.data) {
      exampleCurrent.value = name
      projectRoot.value = res.data
      rootIsTutorial.value = true
      await applyProjectRoot(res.data)
    } else if (res?.error) {
      pickNote.value = res.error
    }
  } finally {
    exampleSwitching.value = false
  }
}
/** 자동 주입(환경변수·번들 예제)은 한 번만 시도한다. 사용자가 고른 뒤 되살아나면 안 된다. */
let autoRootTried = false

/**
 * iframe 을 붙이기 전에 자산이 실제로 있는지 본다.
 *
 * 없으면 셸이 `503 analyzer_ui_not_bundled` 를 준다(`desktop/src/main/webserver.js`).
 * 그걸 그대로 iframe 에 띄우면 사용자에게 JSON 이 보이므로, 여기서 먼저 걸러 안내한다.
 */
async function probe() {
  state.value = 'checking'
  try {
    const res = await fetch('/analyzer/index.html', { method: 'HEAD' })
    if (!res.ok) {
      detail.value = `/analyzer/index.html → HTTP ${res.status}`
      state.value = 'missing'
      return
    }
    syncAnalyzerSettings()
    state.value = 'ready'
  } catch (err) {
    detail.value = String(err)
    state.value = 'missing'
  }
}

/**
 * 테마·제품명 동기화. analyzer 는 마운트 시점에 localStorage 를 한 번 읽으므로,
 * iframe 을 붙이기 **전에** 값을 맞춰 두면 첫 렌더부터 스튜디오와 같은 모습이 된다.
 *
 * ## 제품명을 여기서 심는 이유
 *
 * analyzer 상단에 뜨는 이름의 기본값은 `Robo Analyzer` 다
 * (`robo-data-frontend/src/shared/config/appSettings.ts` 의 `DEFAULT_APP_TITLE`).
 * 이 제품 안에서는 `Ontologic` 이어야 하는데, **서브모듈의 기본값을 고치면
 * robo-architect 와 ontologic 까지 함께 바뀐다.** 세 저장소가 같은 소스를 공유하기
 * 때문이다(frontend-integration-decisions.md).
 *
 * 다행히 그 값은 localStorage 로 덮어쓸 수 있게 열려 있고, 우리는 analyzer 를 **같은
 * origin** 으로 서빙하므로 저장소를 공유한다. 그래서 서브모듈을 건드리지 않고 이
 * 제품에서만 이름을 바꾼다. 다른 호스트는 영향을 받지 않는다.
 */
function syncAnalyzerSettings() {
  try {
    localStorage.setItem(ANALYZER_THEME_KEY, theme.value === 'dark' ? 'dark' : 'light')
    localStorage.setItem(ANALYZER_TITLE_KEY, PRODUCT_NAME)
  } catch {
    // localStorage 가 막혀 있으면 analyzer 기본값으로 뜬다 — 기능에는 영향 없다.
  }
}

/**
 * 데이터소스 탭으로 이동시키고, 나머지 메뉴는 감춘다.
 *
 * 왜 iframe 밖에서 하는가: 현재 핀(ba69462)의 analyzer 는 진입 시 탭/기능 화이트리스트를
 * **URL 쿼리로 받지 못한다**. `main.ts` 가 `mount('#app')` 을 옵션 없이 부르고, 기본 탭은
 * `app/navigation/state.ts` 의 'upload' 로 고정돼 있다. 설계 문서 §6 의 상류 변경(§상류-1·2)이
 * 아직 그 저장소에 없다.
 *
 * 서브모듈은 세 저장소가 공유하므로 여기서 고치지 않는다. 대신 같은 origin 이라는 성질을
 * 이용해 호스트가 DOM 으로 조작한다. 상류가 `?features=` 를 지원하게 되면 이 함수는
 * 통째로 사라지고 iframe src 에 쿼리만 붙이면 된다.
 *
 * 데스크톱 팩에 없는 서비스를 부르는 메뉴(코드 그래프·OLAP·도메인 등)를 감추는 이유는
 * 사용자가 503 화면을 만나지 않게 하기 위해서다 — 설계 문서 §3 의 P0 범위와 같다.
 */
function focusDataSources(onSettled) {
  stopPolling()
  const started = Date.now()

  const settle = () => {
    stopPolling()
    // 메뉴 조정이 끝난 **뒤에** 후속 작업을 돌린다. 순서를 지키지 않으면 아래 클릭이
    // 경로 모드로 옮겨 둔 화면을 다시 데이터소스로 되돌린다.
    if (onSettled) onSettled()
  }

  pollTimer = setInterval(() => {
    let doc
    try {
      doc = frameEl.value?.contentDocument
    } catch {
      stopPolling()
      return
    }
    if (!doc) return

    const target = doc.querySelector(`[data-feature-id="${ENTRY_FEATURE}"]`)
    if (target) {
      injectScopeStyle(doc)
      watchTooltips(doc)
      target.click()
      settle()
      return
    }
    // analyzer 진입 청크가 커서 첫 페인트가 늦다. 10초를 넘기면 포기하고
    // 전체 메뉴 그대로 둔다 (사용자가 직접 데이터 소스를 고를 수 있다).
    if (Date.now() - started > 10000) settle()
  }, 120)
}

function injectScopeStyle(doc) {
  if (doc.getElementById('studio-analyzer-scope')) return
  const style = doc.createElement('style')
  style.id = 'studio-analyzer-scope'
  // 허용 목록에 든 항목과 그것이 속한 그룹 헤더(피지컬 레이어)만 남긴다.
  //
  // `:not(...)` 를 항목마다 이어 붙이는 방식이라, 허용 목록이 늘어도 이 문자열만 커진다.
  // 반대로 화이트리스트를 analyzer 쪽에 심으려면 서브모듈을 고쳐야 하는데, 그것은 세
  // 저장소에 영향이 가므로 여기서 가린다 (frontend-integration.md 참조).
  const notAllowed = TARGET_FEATURES.map((id) => `:not([data-feature-id="${id}"])`).join('')
  // `:has()` 는 선택자 목록을 받는다 — "이 중 아무거나 들어 있으면" 이 한 줄로 표현된다.
  const anyAllowed = TARGET_FEATURES.map((id) => `[data-feature-id="${id}"]`).join(', ')

  // 순서와 라벨을 **CSS 로** 바꾼다. DOM 을 직접 옮기거나 글자를 갈아 끼우면 Vue 가
  // 다음 렌더(메뉴를 누를 때마다 일어난다)에서 되돌린다 — `v-for` 로 그려지는 목록이라
  // 우리 수정이 patch 대상이 된다. CSS 는 렌더와 무관하므로 살아남는다.
  const order = TARGET_FEATURES.map(
    (id, i) => `.side-nav .nav-item[data-feature-id="${id}"] { order: ${i + 1}; }`,
  ).join('\n    ')

  // 라벨 교체: 원래 글자는 `font-size: 0` 으로 지우고 `::after` 로 새 글자를 넣는다.
  // 부모에서 폰트 크기를 물려받을 수 없으므로(0 이 되어 버린다) 값을 직접 준다.
  const labels = Object.entries(FEATURE_LABELS)
    .map(
      ([id, label]) => `
    .side-nav .nav-item[data-feature-id="${id}"] .nav-label { font-size: 0 !important; }
    .side-nav .nav-item[data-feature-id="${id}"] .nav-label::after {
      content: ${JSON.stringify(label)};
      font-size: 0.875rem;
    }`,
    )
    .join('')

  style.textContent = `
    .side-nav .nav-item${notAllowed}:not(.nav-group-header) { display: none !important; }
    .side-nav .nav-group:not(:has(${anyAllowed})) { display: none !important; }
    .side-nav .nav-divider { display: none !important; }
    /* order 는 flex 컨테이너 안에서만 듣는다. 원래 레이아웃이 무엇이든 세로 배치이므로
       flex column 으로 못 박아도 모양이 달라지지 않는다. */
    .side-nav .nav-group-children { display: flex !important; flex-direction: column; }
    ${order}
    ${labels}
  `
  doc.head.appendChild(style)
}

/**
 * 툴팁(`title` 속성)을 바뀐 라벨에 맞춘다.
 *
 * 라벨은 CSS 로 갈아 끼웠지만 `title` 은 속성이라 CSS 가 닿지 못한다. 그대로 두면 화면에는
 * "메타데이터 증강" 인데 마우스를 올리면 "코드" 가 뜬다.
 *
 * 한 번 고치고 끝낼 수 없다 — analyzer 가 메뉴를 다시 그릴 때(탭을 누를 때마다 일어난다)
 * `v-bind:title` 이 원래 값으로 되돌린다. 그래서 되돌아올 때마다 다시 맞춘다.
 */
function watchTooltips(doc) {
  const apply = () => {
    for (const [id, label] of Object.entries(FEATURE_LABELS)) {
      for (const el of doc.querySelectorAll(`.nav-item[data-feature-id="${id}"]`)) {
        if (el.getAttribute('title') !== label) el.setAttribute('title', label)
      }
    }
  }
  apply()

  const nav = doc.querySelector('.side-nav')
  if (!nav || tooltipObserver) return
  tooltipObserver = new (doc.defaultView?.MutationObserver || MutationObserver)(apply)
  tooltipObserver.observe(nav, {
    subtree: true,
    childList: true,
    attributes: true,
    attributeFilter: ['title'],
  })
}


/**
 * analyzer 가 기대하는 `window.desktop.fs` 를 iframe 의 window 에 심는다.
 *
 * ## 왜 preload 가 아니라 주입인가
 *
 * Electron 의 preload 는 기본적으로 **메인 프레임에만** 붙는다. iframe 까지 붙이려면
 * `nodeIntegrationInSubFrames` 를 켜야 하는데, 그것은 이 창이 여는 모든 하위 프레임에
 * Node 통로를 여는 것이라 얻는 것보다 잃는 것이 크다(analyzer 문서는 외부 폰트를
 * 부른다 — 즉 하위 프레임이 우리 코드만 도는 곳이 아니다).
 *
 * iframe 은 **같은 origin** 이므로(§ 위 iframe 주석) 부모가 `contentWindow` 에 직접
 * 프로퍼티를 붙일 수 있다. 붙는 함수는 부모 realm 의 것이지만, 넘기는 값은 전부
 * 평범한 객체/문자열이라 realm 을 건너도 문제가 없다.
 *
 * ## 시점 경쟁 — 어떻게 없앴는가
 *
 * analyzer 는 브리지를 **모듈 로드 시점에 캡처하지 않는다.** `ScopeBrowser.vue` 는
 * `getDesktopFileSystemBridge` 라는 *함수 자체*를 들고 있다가 폴더를 읽을 때마다
 * 호출하고(`const bridge = getDesktopFileSystemBridge`), 스토어도 분석을 시작할 때
 * 부른다. 즉 **읽는 시점이 전부 사용자 조작 이후**다.
 *
 * 게다가 그 화면(ScopeBrowser)은 `isPathMode && projectRoot` 일 때만 그려진다. 그래서
 * 우리가 지키는 순서 하나로 경쟁이 사라진다:
 *
 *     브리지 주입  →  그 다음에  →  projectRoot 주입
 *
 * `applyProjectRoot()` 가 이 순서를 강제한다. 문서가 새로 로드되면(패널 재장착 등)
 * window 도 새것이 되므로 `load` 마다 다시 심는다.
 */
function injectBridge(frameWindow) {
  if (!desktopFs || !frameWindow) return false
  if (frameWindow.desktop?.fs?.[BRIDGE_MARK]) return true
  const fs = {
    [BRIDGE_MARK]: true,
    listDir: (input) => desktopFs.listDir(input),
    readFile: (input) => desktopFs.readFile(input),
    writeFile: (input) => desktopFs.writeFile(input),
    rename: (input) => desktopFs.rename(input),
    copy: (input) => desktopFs.copy(input),
    trash: (input) => desktopFs.trash(input),
    mkdir: (input) => desktopFs.mkdir(input),
    // stageProject 가 있으면 analyzer 는 「분석 시작」에서 `project_root` 를 넘기는 대신
    // 이 함수로 폴더를 파서에 **반입한 뒤** 업로드 모드로 파싱한다. 컨테이너 안의 파서는
    // 사용자 PC 의 경로를 볼 수 없으므로 그 경로만 성립한다
    // (desktop/src/main/localfs.js 머리말).
    stageProject: (input) => desktopFs.stageProject(input),
    // 폴더 선택 대화상자와 번들 예제 전환. analyzer 의 「메타데이터 증강」 도구막대가
    // 직접 부른다 — 그 화면의 도구이므로 그 화면이 갖는 것이 맞다.
    chooseRoot: () => desktopFs.chooseRoot(),
    presetRoot: () => desktopFs.presetRoot(),
    tutorialRoot: () => desktopFs.tutorialRoot?.(),
    listExamples: () => desktopFs.listExamples?.(),
    chooseExample: (name) => desktopFs.chooseExample?.(name),
  }
  frameWindow.desktop = Object.assign(frameWindow.desktop || {}, {
    fs,
    // 임베딩 설정 확인은 메인 프로세스만 할 수 있다(설정 파일 → 컨테이너 환경).
    // 없으면 analyzer 는 묻지 않고 진행한다 — 브라우저 배포가 그 경우다.
    ensureEmbedding: () => window.ontologyStudioDesktop?.ensureEmbedding?.(),
  })
  return true
}

/**
 * iframe 안 analyzer 의 pinia 스토어를 찾는다.
 *
 * `setProjectRoot` 는 스토어 안에 있고 iframe 밖에서는 import 할 수 없다. 대신 Vue 와
 * pinia 가 남기는 **공개된 참조 사슬**을 탄다:
 *
 *   #app 엘리먼트 . __vue_app__            (Vue 가 mount 때 컨테이너에 붙인다)
 *     . config.globalProperties.$pinia     (pinia install 이 붙인다)
 *       . _s.get('analyzer')               (생성된 스토어 레지스트리)
 *
 * 셋 다 프로덕션 번들에 그대로 남아 있다(analyzer 는 `minify:false` 로 빌드된다).
 * 이것은 **상류가 보장한 API 가 아니다** — 상류가 `?projectRoot=` 같은 정식 입구를
 * 열어 주면 이 함수는 통째로 사라진다(§상류 변경 요청).
 */
function findAnalyzerStore(frameWindow) {
  try {
    const root = frameWindow?.document?.querySelector('#app')
    return root?.__vue_app__?.config?.globalProperties?.$pinia?._s?.get('analyzer') || null
  } catch {
    return null
  }
}

function waitForAnalyzerStore(frameWindow, timeoutMs = 15000) {
  return new Promise((resolve) => {
    const started = Date.now()
    const tick = () => {
      const store = findAnalyzerStore(frameWindow)
      if (store) return resolve(store)
      if (Date.now() - started > timeoutMs) return resolve(null)
      setTimeout(tick, 120)
    }
    tick()
  })
}

/**
 * 고른 경로를 analyzer 에 넣는다. 브리지를 **먼저** 심는다(위 시점 경쟁 설명).
 *
 * 스토어는 UploadTab 이 한 번이라도 그려져야 생긴다. analyzer 의 기본 화면이 그
 * 탭이라 보통 이미 있지만, 없을 수 있으므로 먼저 「메타데이터 증강」으로 옮긴 뒤 기다린다.
 */
async function applyProjectRoot(root) {
  const frame = frameEl.value
  const frameWindow = frame?.contentWindow
  const doc = frame?.contentDocument
  if (!frameWindow || !doc) {
    pickNote.value = '분석기 화면이 아직 준비되지 않았습니다.'
    return false
  }
  if (!injectBridge(frameWindow)) {
    pickNote.value = '데스크톱 파일 브리지를 사용할 수 없습니다.'
    return false
  }
  // 경로 모드 화면은 「메타데이터 증강」(analyzer 의 upload) 안에 있다.
  doc.querySelector('[data-feature-id="upload"]')?.click()

  const store = await waitForAnalyzerStore(frameWindow)
  if (!store || typeof store.setProjectRoot !== 'function') {
    pickNote.value = '분석기 상태에 접근하지 못했습니다. 화면을 다시 열어 주세요.'
    return false
  }
  store.setProjectRoot(root)
  // 스토어를 바꾼 뒤 다시 눌러 준다 — 위 클릭이 스토어 생성 전이었다면 화면이 아직
  // 업로드 모드일 수 있다. 같은 탭을 다시 눌러도 부작용이 없다.
  doc.querySelector('[data-feature-id="upload"]')?.click()
  pickNote.value = ''
  return true
}

/** 「폴더 선택」 — 네이티브 대화상자(메인 프로세스)를 띄우고 결과를 주입한다. */
async function pickFolder() {
  if (!desktopFs || picking.value) return
  picking.value = true
  pickNote.value = ''
  try {
    const res = await desktopFs.chooseRoot()
    if (!res?.ok) {
      pickNote.value = res?.error?.message || '폴더를 고르지 못했습니다.'
      return
    }
    if (!res.data) return // 사용자가 취소했다 — 조용히 돌아간다.
    projectRoot.value = res.data
    // 사용자의 선택은 세션 동안 기억한다(모듈 스코프 주석 참고). 이 값이 있으면
    // 자동 주입은 더 이상 개입하지 않는다.
    sessionPickedRoot = res.data
    rootIsTutorial.value = false
    await applyProjectRoot(res.data)
  } catch (err) {
    pickNote.value = String(err)
  } finally {
    picking.value = false
  }
}

/**
 * iframe 이 로드될 때마다 부르는 진입점.
 *
 * 순서가 중요하다: **브리지를 먼저** 심고, 그다음 기존 화면 조정(focusDataSources)을
 * 하고, 이미 고른 경로가 있으면 다시 주입한다(패널을 닫았다 열면 iframe 문서가 새로
 * 만들어지므로 이전 주입은 사라져 있다).
 */
function onFrameLoad() {
  injectBridge(frameEl.value?.contentWindow)
  focusDataSources(() => void restoreOrPresetRoot())
}

/**
 * 「메타데이터 증강」이 열릴 때 어떤 폴더를 넣을지 정한다. **우선순위가 규칙이다.**
 *
 *   1. 이 세션에서 **사용자가 고른 폴더**  — 있으면 다른 것으로 절대 덮어쓰지 않는다.
 *   2. `ONTOLOGY_STUDIO_PROJECT_ROOT`      — 자동 검증용 우회로(아래).
 *   3. **번들 예제**                        — 아무것도 준비하지 않은 첫 실행 사용자.
 *
 * 3번이 이 화면의 기본값인 이유: 경로 모드는 폴더가 하나 들어와야 켜지는데, 갓 설치한
 * 사용자에게는 올릴 코드가 없다. 매뉴얼 3장의 실습 자산을 설치본에 함께 넣고 여기서
 * 자동으로 물려 주면, 사용자는 「분석 시작」만 누르면 된다. 허가는 메인 프로세스가
 * 자기가 아는 고정 경로 하나에만 내준다(desktop/src/main/localfs.js `ensureTutorialRoot`).
 *
 * 2번의 환경변수 경로는 **자동 검증용 우회로**다. 네이티브 대화상자는 사람이 눌러야만
 * 열리므로 에이전트 세션에서는 그 뒤 단계(브리지 동작·경로 모드 UI)를 확인할 수
 * 없다. 환경변수는 앱을 띄우는 사람이 정하는 값이라 렌더러가 주장할 수 있는 것이
 * 아니므로 보안 경계를 깨지 않는다(desktop/src/main/localfs.js 참조).
 */
async function restoreOrPresetRoot() {
  if (!desktopFs) return

  // 1) 사용자의 선택이 최우선. 패널이 다시 붙었을 때도 그 폴더로 되돌린다.
  const chosen = projectRoot.value || sessionPickedRoot
  if (chosen) {
    projectRoot.value = chosen
    await applyProjectRoot(chosen)
    return
  }
  if (autoRootTried) return
  autoRootTried = true

  // 2) 검증용 환경변수.
  try {
    const res = await desktopFs.presetRoot()
    if (res?.ok && res.data) {
      projectRoot.value = res.data
      await applyProjectRoot(res.data)
      return
    }
  } catch {
    // 검증용 경로다. 실패해도 사용자 흐름에는 영향이 없다.
  }

  // 3) 번들 예제. 함수가 없는 옛 셸에서도 화면이 깨지지 않게 feature-detect 한다.
  try {
    const res = await desktopFs.tutorialRoot?.()
    if (res?.ok && res.data) {
      projectRoot.value = res.data
      rootIsTutorial.value = true
      await loadExamples()
      await applyProjectRoot(res.data)
    }
  } catch {
    // 예제를 못 펼쳐도 「폴더 선택」으로 직접 고르는 길은 그대로 열려 있다.
  }
}

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
  if (tooltipObserver) {
    tooltipObserver.disconnect()
    tooltipObserver = null
  }
}

onMounted(probe)
// 데이터소스 목록은 화면이 뜨자마자 채운다 — 「메타데이터 증강」의 대상 선택에 쓴다.
onMounted(loadDatasources)
onBeforeUnmount(stopPolling)
</script>

<style scoped>
.analyzer-panel {
  display: flex;
  flex: 1;
  min-height: 0;
  flex-direction: column;
}

/* 로컬 폴더 도구막대 — iframe 위에 한 줄. iframe 안쪽 레이아웃과 겹치지 않게 얇게.
   색은 **스튜디오의 테마 변수**(styles.css)를 쓴다. 아래 .analyzer-notice 계열이 쓰는
   `--color-*` 는 이 앱에 정의돼 있지 않아 항상 fallback(밝은 색)으로 떨어진다 — 그쪽은
   오류 화면이라 눈에 띌 일이 적지만, 이 막대는 늘 보이므로 다크 테마에서 흰 띠가 되면 안 된다. */
.analyzer-toolbar {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 10px;
  padding: 8px 12px;
  border-bottom: 1px solid var(--border);
  background: var(--surface);
  color: var(--text);
  font-size: 12px;
}

/* 전역 .btn-icon 은 정사각 아이콘 버튼이라 한글 라벨이 세로로 접힌다. 자체 스타일. */
.analyzer-pick {
  flex: 0 0 auto;
  padding: 5px 12px;
  border: 1px solid var(--border);
  border-radius: 4px;
  background: var(--surface2);
  color: var(--text);
  cursor: pointer;
  font-size: 12px;
  white-space: nowrap;
}

.analyzer-pick:hover:not(:disabled) {
  border-color: var(--accent);
}

.analyzer-pick:disabled {
  cursor: progress;
  opacity: 0.6;
}

.analyzer-root {
  overflow: hidden;
  flex: 1 1 auto;
  min-width: 0;
  color: var(--text-muted);
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
}

.analyzer-root-empty {
  font-family: inherit;
}

.analyzer-picknote {
  flex: 0 0 auto;
  color: var(--yellow);
}

/* 번들 예제 안내. 경로 옆에 붙되 경로를 밀어내지 않아야 하므로 줄어들 수 있게 둔다. */
.analyzer-tutorial-hint {
  overflow: hidden;
  flex: 1 1 auto;
  min-width: 0;
  color: var(--text-muted);
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 예제 선택기. 안내 문구가 `text-overflow: ellipsis` 로 잘리므로, 선택기는 잘리지 않게
   `flex-shrink: 0` 을 준다 — 잘리면 고를 수가 없다. */
.analyzer-example-pick {
  flex: 0 0 auto;
  margin-left: 8px;
  padding: 2px 6px;
  border: 1px solid var(--border, #3a3f4b);
  border-radius: 4px;
  background: var(--surface-2, #23262e);
  color: var(--text, #e6e8eb);
  font-size: 12px;
}

.analyzer-frame {
  flex: 1;
  width: 100%;
  min-height: 0;
  border: 0;
  background: var(--color-bg, #fff);
}

.analyzer-notice {
  padding: 16px;
  font-size: 13px;
  line-height: 1.6;
}

.analyzer-notice-error {
  color: var(--color-danger, #c0392b);
}

.analyzer-notice-detail {
  margin: 6px 0;
  opacity: 0.85;
}

.analyzer-notice-code {
  margin: 8px 0;
  padding: 8px;
  overflow-x: auto;
  border-radius: 4px;
  background: var(--color-bg-muted, #f2f2f2);
  color: var(--color-text, #222);
  font-size: 12px;
}

/* 전역 .btn-icon 은 정사각 아이콘 버튼이라 한글 라벨이 세로로 접힌다. 자체 스타일을 쓴다. */
.analyzer-retry {
  margin-top: 8px;
  padding: 6px 14px;
  border: 1px solid var(--color-border, #ccc);
  border-radius: 4px;
  background: transparent;
  color: inherit;
  cursor: pointer;
  font-size: 13px;
  white-space: nowrap;
}
</style>

<style scoped>
/* 메타데이터 증강 도구막대 (spec 007 T4). 기존 폴더 선택 막대와 같은 문법을 쓴다. */
.analyzer-toolbar-index {
  gap: 8px;
}
.analyzer-ds-select {
  padding: 4px 8px;
  border-radius: 6px;
  border: 1px solid var(--border, #33384a);
  background: transparent;
  color: inherit;
  font: inherit;
}
.analyzer-root[data-status='indexed'] strong { color: #3ba55d; }
.analyzer-root[data-status='stale'] strong,
.analyzer-root[data-status='unindexed'] strong { color: #e0a13a; }
.analyzer-root[data-status='indexing'] strong { color: #6aa0ff; }
</style>
