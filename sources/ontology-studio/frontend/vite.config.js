import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// 데스크톱 셸(`desktop/src/main/webserver.js`)이 하는 두 가지를 dev 서버에서도 한다.
// 그 둘이 없으면 「데이터소스」 탭은 dev 에서 아예 쓸 수 없다.
//
//  1. `/api/gateway/<서비스>/…` 라우팅. analyzer(robo-data-frontend)는 모든 HTTP 를
//     이 상대 경로로 보낸다. 데스크톱은 Spring api-gateway 를 띄우는 대신 같은 접두사
//     rewrite 를 직접 구현했고(webserver.js `gatewayRoute`), 여기서도 그대로 재현한다.
//     **접두사를 떼느냐 남기느냐가 서비스마다 다르다** — data-fabric 은 떼고,
//     text2sql·robo 는 남긴다. 뒤집으면 전부 404 가 되는데, 프론트는 그 404 를
//     "서비스가 내려갔다" 문구로 바꿔 보여 주므로 원인이 라우팅인 줄 알기 어렵다.
//
//  2. `/analyzer/` 정적 서빙. vite 는 디렉터리 요청을 SPA 폴백으로 넘기므로
//     `public/analyzer/index.html` 이 있어도 스튜디오 자신의 index.html 이 돌아간다.
//     iframe 은 `/analyzer/index.html` 을 직접 가리켜 이를 피한다
//     (AnalyzerDataSourcePanel.vue 참조).
const PORTS = {
  dataFabric: process.env.DATAFABRIC_PORT || '8004',
  text2sql: process.env.TEXT2SQL_PORT || '8020',
  antlr: process.env.ANTLR_PORT || '8081',
  roboAnalyzer: process.env.ROBO_ANALYZER_PORT || '5502',
  roboCatalog: process.env.ROBO_CATALOG_PORT || '5503',
}

const at = (port) => `http://localhost:${port}`

export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: {
      // RewritePath=/api/gateway/data-fabric/(?<s>.*), /${s}  — 접두사를 뗀다
      '/api/gateway/data-fabric': {
        target: at(PORTS.dataFabric),
        changeOrigin: true,
        rewrite: (p) => p.replace(/^\/api\/gateway\/data-fabric/, ''),
      },
      // RewritePath=/api/gateway(?<s>.*), ${s}  — `/text2sql` 접두사가 그대로 남는다
      '/api/gateway/text2sql': {
        target: at(PORTS.text2sql),
        changeOrigin: true,
        rewrite: (p) => p.replace(/^\/api\/gateway/, ''),
      },
      // `/antlr` 접두사가 남는다 (파서 컨트롤러가 @RequestMapping("/antlr"))
      '/api/gateway/antlr': {
        target: at(PORTS.antlr),
        changeOrigin: true,
        rewrite: (p) => p.replace(/^\/api\/gateway/, ''),
      },
      // `/robo` 하나가 두 서비스로 갈린다. analyze·pipeline·source·search 는 분석기,
      // 나머지는 카탈로그. **구체적 경로를 먼저** 둔다 — http-proxy 의 `router` 옵션은
      // vite 를 거치면 기대대로 동작하지 않아, 경로별 항목으로 나눠 적는다.
      // 순서가 뒤집히면 화면은 "ROBO 백엔드 서비스가 동작하지 않습니다" 만 보여 준다.
      ...Object.fromEntries(
        ['analyze', 'pipeline', 'source', 'search'].map((seg) => [
          `/api/gateway/robo/${seg}`,
          {
            target: at(PORTS.roboAnalyzer),
            changeOrigin: true,
            rewrite: (p) => p.replace(/^\/api\/gateway/, ''),
          },
        ])
      ),
      '/api/gateway/robo': {
        target: at(PORTS.roboCatalog),
        changeOrigin: true,
        rewrite: (p) => p.replace(/^\/api\/gateway/, ''),
      },
      // 스튜디오 자체 API. 위 게이트웨이 규칙보다 **뒤에** 와야 한다 — 앞서면
      // `/api/gateway/**` 까지 삼켜 스튜디오 백엔드로 보내 버린다.
      '/api': {
        target: at(process.env.STUDIO_PORT || '8000'),
        changeOrigin: true,
      },
    },
  },
})
