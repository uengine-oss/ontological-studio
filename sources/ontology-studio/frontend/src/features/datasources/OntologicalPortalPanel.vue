<template>
  <div class="analyzer-panel">
    <div v-if="state === 'checking'" class="analyzer-notice">
      Ontological Portal 을 준비하는 중입니다…
    </div>

    <div v-else-if="state === 'missing'" class="analyzer-notice analyzer-notice-error">
      <p><strong>Ontological Portal 에 연결하지 못했습니다.</strong></p>
      <p class="analyzer-notice-detail">{{ detail }}</p>
      <p class="analyzer-notice-detail">
        포털은 그래프 엔진 옆에서 함께 뜹니다. <code>scripts/ontological-up.sh</code> 또는
        <code>docker compose -f docker-compose.yml -f docker-compose.ontological.yml up</code>
        으로 기동했는지 확인하세요.
      </p>
      <p class="analyzer-notice-detail">
        직접 열기: <a :href="portalUrl" target="_blank" rel="noreferrer">{{ portalUrl }}</a>
      </p>
      <button class="analyzer-retry" type="button" @click="probe">다시 시도</button>
    </div>

    <template v-else>
      <!--
        Neo4j Browser 와 달리 로그인 폼이 없다. 포털은 브라우저가 아니라 **서버가**
        PostgreSQL 에 붙고, 자격증명은 포털 프로세스의 환경변수다. 그래서 여기서
        비밀번호를 대신 채워 넣을 일이 없다 — Neo4jBrowserPanel 의 자동 접속 코드가
        통째로 사라진 이유다.
      -->
      <div class="portal-conninfo">
        <span><strong>Portal</strong> {{ portalUrl }}</span>
        <span><strong>그래프</strong> {{ graph }}</span>
        <span class="portal-hint">Cypher 가 컴파일된 SQL 은 포털의 SQL 탭에서 볼 수 있습니다.</span>
        <a :href="portalUrl" target="_blank" rel="noreferrer">새 창</a>
      </div>

      <iframe
        ref="frameEl"
        class="analyzer-frame"
        :src="portalUrl"
        title="Ontological Portal"
      ></iframe>
    </template>
  </div>
</template>

<script setup>
/**
 * Ontological Portal 을 iframe 으로 끼운다.
 *
 * ## 왜 프록시가 없는가
 *
 * Neo4j 는 Browser 를 `X-Frame-Options: DENY` 로 내보내서 데스크톱 셸이 헤더를 벗기는
 * 프록시를 거쳐야 했다(`Neo4jBrowserPanel.vue` 참고). 포털은 그 헤더를 내보내지 않으므로
 * **자기 origin 그대로 iframe 에 걸린다.** 프록시를 두지 않는 두 번째 이유는 포털이
 * 정적 자원과 API 를 전부 절대 경로(`/app.js`, `/api/health`)로 부른다는 것이다 —
 * `/portal/` 같은 하위 경로에 얹으려면 그 경로들을 다시 써야 하고, 그러면 서브모듈의
 * 클라이언트 코드를 우리가 관리하게 된다.
 *
 * ## 도달 확인은 왜 `no-cors` 인가
 *
 * 포털은 CORS 헤더를 붙이지 않는다. 그래서 응답 본문도 상태 코드도 읽을 수 없다.
 * 하지만 우리가 알아야 하는 것은 "떠 있는가" 하나뿐이고, `no-cors` 요청은 **네트워크가
 * 죽어 있으면 reject** 된다. 읽을 수 없는 응답이 돌아오는 것만으로 충분한 신호다.
 * 이렇게 하면 서브모듈에 CORS 를 추가하지 않아도 되고, 실패했을 때 빈 흰 화면 대신
 * 무엇이 잘못됐는지 말해 줄 수 있다.
 */
import { onMounted, ref } from 'vue'

const BUILT_IN_URL = (import.meta.env.VITE_PORTAL_URL || 'http://localhost:7474').replace(/\/$/, '')

const portalUrl = ref(BUILT_IN_URL)
const graph = ref(import.meta.env.VITE_PORTAL_GRAPH || 'ontology')
const state = ref('checking')
const detail = ref('')
const frameEl = ref(null)

/**
 * The desktop shell assigns ports at runtime, so a URL baked in at build time
 * is only right for the compose stack. Ask the shell first and fall back to the
 * built-in value — `/app/portal-info` 404s in a plain browser, which is the
 * signal that the build-time address is the one to use.
 */
async function resolvePortal() {
  try {
    const res = await fetch('/app/portal-info', { cache: 'no-store' })
    if (!res.ok) return
    const info = await res.json()
    if (info.url) portalUrl.value = String(info.url).replace(/\/$/, '')
    if (info.graph) graph.value = info.graph
  } catch {
    // No shell to ask. The built-in address stands.
  }
}

async function probe() {
  state.value = 'checking'
  detail.value = ''
  await resolvePortal()
  try {
    await fetch(`${portalUrl.value}/api/health`, { mode: 'no-cors', cache: 'no-store' })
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
  Neo4jBrowserPanel 과 같은 이유로 여기에 다시 적는다: scoped 스타일은 컴포넌트 밖으로
  나가지 않아서, 이 규칙이 없으면 iframe 이 기본 크기(300×150)로 쪼그라든다.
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

.portal-conninfo {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 18px;
  padding: 7px 12px;
  font-size: 0.74rem;
  background: var(--surface, #f5f5f5);
  border-bottom: 1px solid var(--border, #ddd);
}

.portal-conninfo strong {
  opacity: 0.65;
  margin-right: 5px;
  font-weight: 600;
}

.portal-hint {
  opacity: 0.7;
}
</style>
