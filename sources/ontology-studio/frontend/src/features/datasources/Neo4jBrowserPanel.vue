<template>
  <div class="analyzer-panel">
    <div v-if="state === 'checking'" class="analyzer-notice">
      Neo4j Browser 를 준비하는 중입니다…
    </div>

    <div v-else-if="state === 'missing'" class="analyzer-notice analyzer-notice-error">
      <p><strong>Neo4j Browser 에 연결하지 못했습니다.</strong></p>
      <p class="analyzer-notice-detail">{{ detail }}</p>
      <p class="analyzer-notice-detail">
        데스크톱 앱이 Neo4j 컨테이너를 띄웠는지 확인하세요. 브라우저에서 직접 열려면
        앱 로그의 <code>bolt:</code> 포트 옆 HTTP 포트를 씁니다.
      </p>
      <button class="analyzer-retry" type="button" @click="probe">다시 시도</button>
    </div>

    <template v-else>
      <!--
        접속 정보를 화면에 띄운다. Bolt 포트는 실행마다 달라지고 비밀번호는 설치 때
        난수로 만들어지므로, 알려 주지 않으면 사용자가 로그인 폼을 채울 방법이 없다.
      -->
      <div v-if="conn" class="neo4j-conninfo">
        <span><strong>Bolt</strong> {{ conn.boltUrl }}</span>
        <span><strong>사용자</strong> {{ conn.user }}</span>
        <span>
          <strong>비밀번호</strong>
          <code>{{ revealed ? conn.password : '••••••••' }}</code>
          <button type="button" @click="revealed = !revealed">{{ revealed ? '숨기기' : '보기' }}</button>
          <button type="button" @click="copyPassword">{{ copied ? '복사됨' : '복사' }}</button>
        </span>
        <span v-if="autoState" class="neo4j-autostate">{{ autoState }}</span>
      </div>

      <iframe
        ref="frameEl"
        class="analyzer-frame"
        :src="frameSrc"
        title="Neo4j Browser"
        @load="autoConnect"
      ></iframe>
    </template>
  </div>
</template>

<script setup>
/**
 * Neo4j Browser 를 같은 origin iframe 으로 끼운다.
 *
 * ## 왜 프록시를 거치는가
 *
 * Neo4j 는 Browser 를 `X-Frame-Options: DENY` 와 CSP `frame-ancestors 'none'` 로 내보낸다
 * (실측). 컨테이너 포트로 직접 iframe 을 걸면 **브라우저가 로드를 거부**한다. 그래서
 * 데스크톱 셸의 webserver 가 `/browser/`·`/db/`·`/dbms/`·`/manage/` 를 컨테이너 HTTP 로
 * 넘기면서 그 두 헤더만 벗긴다. 근거와 위협 모델 판단은 `desktop/src/main/webserver.js`
 * 의 `stripFrameGuards()` 주석에 있다.
 *
 * ## Bolt 는 이 경로를 지나지 않는다
 *
 * 화면은 HTTP 로 오지만 질의는 Browser 가 **렌더러에서 직접 Bolt 로** 붙는다. 그래서
 * 접속 대화상자에 뜨는 주소는 우리 origin 이 아니라 `bolt://127.0.0.1:<호스트 포트>` 다.
 * 포트는 실행마다 달라질 수 있다 — 데스크톱은 포트를 동적 배정한다(`ports.js`).
 */
import { computed, onMounted, ref } from 'vue'

const state = ref('checking')
const detail = ref('')
const conn = ref(null)
const revealed = ref(false)
const copied = ref(false)
const frameEl = ref(null)
const autoState = ref('')

/**
 * `dbms=` 로 접속 대상을 미리 채운다. 비밀번호는 URL 에 싣지 않는다 — 히스토리·로그에
 * 남는다. 대신 위쪽 막대에서 복사할 수 있게 했다.
 */
const frameSrc = computed(() => {
  if (!conn.value) return '/browser/'
  const target = conn.value.boltUrl.replace('bolt://', `neo4j://${conn.value.user}@`)
  return `/browser/?dbms=${encodeURIComponent(target)}&db=neo4j`
})

/**
 * 접속 폼을 대신 채우고 눌러 준다.
 *
 * ## 왜 DOM 을 만지는가
 *
 * 비밀번호를 URL(`?connectURL=`)에 실으면 히스토리·로그에 남는다. Neo4j Browser 는
 * 비밀번호를 미리 채우는 정식 수단을 주지 않는다. 남는 방법은 폼을 직접 채우는 것이고,
 * **같은 origin 으로 프록시하고 있어서** `contentDocument` 에 닿을 수 있다
 * (`webserver.js` 가 `/browser/` 를 우리 origin 으로 넘긴다).
 *
 * ## 실패해도 괜찮게 만든다
 *
 * Neo4j Browser 의 DOM 은 우리 계약이 아니다. 버전이 바뀌면 셀렉터가 깨진다. 그래서
 * 실패를 정상 경로로 취급하고 **위쪽 접속 정보 막대를 그대로 남긴다** — 자동 접속이
 * 안 되면 사용자가 복사해서 붙여 넣으면 된다. 무엇이 일어났는지는 막대에 적는다.
 */
async function autoConnect() {
  if (!conn.value || !frameEl.value) return
  autoState.value = '접속하는 중…'

  const deadline = Date.now() + 20_000
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

  // React 로 만든 입력이라 `.value =` 만으로는 상태가 바뀌지 않는다. 네이티브 setter 로
  // 값을 넣고 input 이벤트를 직접 쏴야 React 가 변경을 인지한다.
  const win = frameEl.value.contentWindow
  const setReactValue = (el, value) => {
    // 프로토타입은 **iframe 쪽 window** 의 것을 써야 한다. 부모 window 의 것을 쓰면
    // 다른 realm 이라 setter 가 그 요소에 걸리지 않는다 — 값이 조용히 안 들어간다.
    const proto = win?.HTMLInputElement?.prototype || HTMLInputElement.prototype
    const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set
    el.focus()
    if (setter) setter.call(el, value)
    else el.value = value
    const Ev = win?.Event || Event
    el.dispatchEvent(new Ev('input', { bubbles: true }))
    el.dispatchEvent(new Ev('change', { bubbles: true }))
  }

  const manual = '자동 접속 실패 — 위 비밀번호를 복사해 직접 입력하세요'

  try {
    let clicked = false
    // 폼을 **한 번이라도 본 적이 있는가.** 이것이 없으면 "칸이 없다"를 "이미 접속됐다"로
    // 오해한다. 로드 직후에는 Neo4j Browser 가 아직 아무것도 그리지 않은 상태라 칸이
    // 없는 것이 정상이고, 거기서 빠져나오면 자동 접속이 통째로 건너뛰어진다.
    // (2026-08-02: 실제로 이 때문에 동작하지 않았고, 저장된 세션이 복원된 것을 성공으로
    //  착각했다. 저장소를 비우고 다시 띄워서야 드러났다.)
    let seenForm = false

    while (Date.now() < deadline) {
      const doc = frameEl.value.contentDocument
      if (!doc) {
        autoState.value = ''
        return
      }

      // 접속에 실패하면 Browser 가 접속 폼을 **하나 더** 쌓는다. 항상 마지막 것이
      // 사용자가 보고 있는 폼이다.
      const fields = doc.querySelectorAll('input[type="password"]')
      const pw = fields[fields.length - 1]

      if (!pw) {
        if (!seenForm) {
          // 아직 안 그려졌을 뿐일 수 있다. 계속 기다린다.
          await sleep(400)
          continue
        }
        // 봤던 폼이 사라졌다 = 접속됐다. 이것이 유일하게 믿을 수 있는 성공 신호다.
        autoState.value = clicked ? '자동 접속됨' : ''
        return
      }
      seenForm = true

      setReactValue(pw, conn.value.password)
      await sleep(200)

      // **값이 실제로 들어갔는지 확인하고 나서** 누른다. 확인 없이 누르면 빈 비밀번호로
      // 접속을 시도하게 되고, 그 실패가 새 폼을 쌓아 무한히 반복된다.
      // (2026-08-02: 확인 없이 눌러서 "자동 접속함" 이라고 보고해 놓고 실제로는 폼이
      //  하나 더 생긴 상태였다.)
      if (pw.value !== conn.value.password) {
        await sleep(500)
        continue
      }

      const connect = [...doc.querySelectorAll('button')].filter((b) =>
        /^\s*connect\s*$/i.test(b.textContent || ''),
      )
      const btn = connect[connect.length - 1]
      if (btn && !btn.disabled) {
        btn.click()
        clicked = true
        // 눌렀다고 끝이 아니다. 다음 바퀴에서 폼이 사라졌는지로 성공을 판정한다.
        await sleep(1200)
        continue
      }
      await sleep(400)
    }
    // 시간이 다 됐다. 폼을 본 적조차 없다면 접속돼 있었다는 뜻이므로 조용히 넘어간다.
    autoState.value = seenForm ? manual : ''
  } catch {
    // contentDocument 접근이 막히는 등 예상 못 한 경우. 막대는 남아 있으므로 수동으로 된다.
    autoState.value = '자동 접속 불가 — 위 비밀번호를 복사해 직접 입력하세요'
  }
}

async function copyPassword() {
  if (!conn.value) return
  try {
    await navigator.clipboard.writeText(conn.value.password)
    copied.value = true
    setTimeout(() => (copied.value = false), 1500)
  } catch {
    // 클립보드가 막힌 환경이면 '보기' 로 직접 읽으면 된다.
    revealed.value = true
  }
}

/**
 * 붙이기 전에 도달 가능한지 먼저 본다.
 *
 * 확인 없이 iframe 을 걸면 실패했을 때 **빈 흰 화면**만 남는다 — 사용자는 앱이 멈춘
 * 것으로 읽는다. 여기서 미리 물어보면 무엇이 잘못됐는지 말해 줄 수 있다.
 */
async function probe() {
  state.value = 'checking'
  detail.value = ''
  try {
    const res = await fetch('/browser/', { method: 'HEAD' })
    if (!res.ok) {
      state.value = 'missing'
      detail.value = `Neo4j HTTP 응답이 ${res.status} 입니다.`
      return
    }
    // 접속 정보는 데스크톱 셸만 준다. 브라우저에서 SPA 를 직접 열었을 때는 404 가 나므로
    // 실패해도 화면은 띄운다 — 그때는 사용자가 직접 접속 정보를 입력하면 된다.
    try {
      const info = await fetch('/app/neo4j-info')
      if (info.ok) conn.value = await info.json()
    } catch {
      conn.value = null
    }
    state.value = 'ready'
  } catch (err) {
    state.value = 'missing'
    detail.value = err instanceof Error ? err.message : String(err)
  }
}

onMounted(probe)
</script>

<style scoped>
/*
  이 컴포넌트는 AnalyzerDataSourcePanel 과 같은 클래스 이름을 쓰지만, scoped 스타일은
  컴포넌트 밖으로 나가지 않는다. 여기에 다시 적지 않으면 iframe 이 기본 크기(300×150)로
  쪼그라든다 — 실제로 그렇게 나왔다.
*/
.analyzer-panel {
  display: flex;
  flex: 1;
  min-width: 0;
  min-height: 0;
  flex-direction: column;
}

.analyzer-frame {
  flex: 1;
  width: 100%;
  min-height: 0;
  border: 0;
  background: #fff;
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

.analyzer-retry {
  margin-top: 8px;
  padding: 5px 12px;
  cursor: pointer;
}

.neo4j-conninfo {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 18px;
  padding: 7px 12px;
  font-size: 0.74rem;
  background: var(--surface, #f5f5f5);
  border-bottom: 1px solid var(--border, #ddd);
}

.neo4j-conninfo strong {
  opacity: 0.65;
  margin-right: 5px;
  font-weight: 600;
}

.neo4j-conninfo code {
  font-family: ui-monospace, monospace;
}

.neo4j-conninfo button {
  margin-left: 6px;
  padding: 2px 7px;
  font-size: 0.7rem;
  cursor: pointer;
}
</style>
