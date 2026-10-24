import { createApp } from '/apps/_runtime/vue.js'
import '/apps/_runtime/og.js'

// 에이전트가 이 파일을 앱으로 바꾼다.
createApp({
  template: `<main class="pending"><p>에이전트가 앱을 만들고 있습니다…</p></main>`,
}).mount('#app')
