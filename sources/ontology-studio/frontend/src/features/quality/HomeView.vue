<template>
  <section class="home" data-testid="quality-home">
    <p class="headline">
      지식 지도에 확인된 사실이 <b>{{ inGraph }}</b>개 들어 있어요.
    </p>

    <div class="cards">
      <button class="card warn" data-testid="quality-home-review" @click="$emit('go', 'review')">
        <span class="icon">🙋</span>
        <span class="num">{{ pending }}</span>
        <span class="what">확인이 필요한 내용</span>
        <span class="go">확인하기 →</span>
      </button>
      <button class="card hold" data-testid="quality-home-hold" @click="$emit('go', 'hold')">
        <span class="icon">🗂️</span>
        <span class="num">{{ held }}</span>
        <span class="what">문제가 있어 보류된 항목</span>
        <span class="go">보류함 열기 →</span>
      </button>
      <button class="card in" data-testid="quality-home-build" @click="$emit('go', 'build')">
        <span class="icon">🏗</span>
        <span class="num">+</span>
        <span class="what">문서·표는 온톨로지 구축에서 넣어요</span>
        <span class="go">온톨로지 구축으로 →</span>
      </button>
    </div>

    <h3 class="sub">지금 할 일</h3>
    <ul class="todo" data-testid="quality-home-todo">
      <li v-if="pending"><span>🙋 확인을 기다리는 내용이 {{ pending }}건 있어요.</span>
        <button class="btn" @click="$emit('go', 'review')">확인하기</button></li>
      <li v-if="held"><span>🗂️ 보류된 항목이 {{ held }}건 있어요. 원인별로 바로 고칠 수 있어요.</span>
        <button class="btn" @click="$emit('go', 'hold')">보류함 열기</button></li>
      <li v-if="!lastCheckup"><span>🩺 아직 지식 지도를 점검하지 않았어요.</span>
        <button class="btn" @click="$emit('go', 'hold')">점검하기</button></li>
      <li v-if="!pending && !held && lastCheckup" class="done">🎉 지금은 할 일이 없어요. 모두 깔끔해요.</li>
    </ul>

    <details class="how">
      <summary>어떻게 동작하나요?</summary>
      <div class="lanes">
        <div class="lane ok"><b>✅ 확실한 내용</b>원문에 분명히 있고 여러 번 확인된 내용은 바로 지식 지도에 들어갑니다.</div>
        <div class="lane mid"><b>🙋 애매한 내용</b>근거가 부족하거나 추측한 내용은 사람에게 물어봅니다.</div>
        <div class="lane bad"><b>🗂️ 문제가 있는 내용</b>규칙에 맞지 않거나 원본이 틀린 내용은 보류함에 원인과 함께 모아 둡니다. 고친 뒤 다시 넣을 수 있어요.</div>
      </div>
      <p class="muted">데이터는 온톨로지 구축 대화에서 넣습니다. 구축 에이전트가 마지막 ‘검수 단계’에서 이 화면과 구축 화면의 검수 탭으로 판단할 것을 넘겨 줍니다.</p>
      <p class="muted">AI가 직접 승인하거나 보류를 풀 수는 없습니다. 판단은 항상 사람이 합니다.</p>
    </details>

    <h3 class="sub">최근 활동</h3>
    <ul class="activity" data-testid="quality-home-activity">
      <li v-for="r in (summary.runs || []).slice(0, 6)" :key="r.run_id">
        <span class="when">{{ fmtTime(r.started_at) }}</span>
        <span>{{ activity(r) }}</span>
      </li>
      <li v-if="!(summary.runs || []).length" class="muted">아직 활동이 없어요.</li>
    </ul>
  </section>
</template>

<script setup>
import { computed } from 'vue'
import { fmtTime } from './friendly'

const props = defineProps({
  summary: { type: Object, default: () => ({}) },
  schema: { type: Object, default: null },
})
defineEmits(['go'])

const totals = computed(() => props.summary.totals || {})
const inGraph = computed(() => (totals.value.auto_ingested || 0) + (totals.value.approved || 0) + (totals.value.edited || 0))
const pending = computed(() => totals.value.pending || 0)
const held = computed(() => props.summary.dlq_open_total || 0)
// 실행 기록(최근 10건)은 직접 입력·추출로 금방 밀려난다 — 저장된 마지막 점검 보고서로 판단한다.
const lastCheckup = computed(() => !!props.summary.last_checkup)

const KIND = {
  llm_extract: '문서에서 뽑기', structured: '표 가져오기', identity: '점검 (같은 대상 찾기)',
  impute: '점검 (빠진 값 제안)', manual: '직접 입력', redrive: '다시 시도', parser: '파일 파싱',
}

function activity(r) {
  const s = r.stats || {}
  const name = KIND[r.source_kind] || r.source_kind
  const src = r.source_ref && !r.source_ref.startsWith('dlq_') && !r.source_ref.startsWith('run') ? ` '${r.source_ref}'` : ''
  if (r.source_kind === 'structured') {
    return `${name}${src} — ${s.rows_loaded ?? 0}줄 넣음, ${s.rows_quarantined ?? 0}줄 보류`
  }
  if (r.source_kind === 'identity') {
    return `${name} — 자동 연결 ${s.auto_linked ?? 0}, 확인 요청 ${s.proposals ?? 0}, 값 충돌 ${s.conflicts ?? 0}`
  }
  if (r.source_kind === 'impute') return `${name} — 제안 ${s.pending ?? 0}건을 확인하기로 보냄`
  if (s.total != null) {
    return `${name}${src} — ${s.total}개 찾음 (바로 넣음 ${s.auto_ingested ?? 0} · 확인 ${s.pending ?? 0} · 보류 ${s.dlq ?? 0})`
  }
  return name + src
}
</script>

<style scoped>
.home { padding: 24px 28px; overflow: auto; max-width: 1100px; }
.headline { font-size: 22px; margin: 4px 0 20px; }
.headline b { color: var(--green); font-size: 28px; }
.cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 14px; }
.card { display: grid; grid-template-columns: auto 1fr; grid-template-rows: auto auto auto; column-gap: 12px; text-align: left; padding: 18px 20px; border-radius: 14px; border: 1px solid var(--border); background: var(--surface); color: var(--text); cursor: pointer; font: inherit; }
.card:hover { border-color: var(--accent); }
.card .icon { grid-row: 1 / 4; font-size: 30px; align-self: center; }
.card .num { font-size: 30px; font-weight: 700; }
.card .what { color: var(--text-muted); font-size: 14px; }
.card .go { font-size: 13px; color: var(--accent); margin-top: 6px; }
.card.warn .num { color: var(--yellow); }
.card.hold .num { color: var(--purple); }
.sub { font-size: 15px; margin: 26px 0 10px; }
.todo, .activity { list-style: none; padding: 0; margin: 0; }
.todo li { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 12px 14px; border: 1px solid var(--border); border-radius: 10px; margin-bottom: 8px; background: var(--surface); font-size: 15px; }
.todo li.done { justify-content: flex-start; color: var(--green); }
.btn { background: var(--accent); color: var(--bg); border: none; border-radius: 8px; padding: 7px 14px; cursor: pointer; font: inherit; font-size: 14px; white-space: nowrap; }
.how { margin-top: 22px; border: 1px solid var(--border); border-radius: 10px; padding: 10px 14px; background: var(--surface); }
.how summary { cursor: pointer; font-weight: 600; }
.lanes { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 10px; margin-top: 12px; }
.lane { border-radius: 10px; padding: 12px 14px; border: 1px solid var(--border); font-size: 14px; line-height: 1.55; }
.lane b { display: block; margin-bottom: 4px; }
.lane.ok { border-color: var(--green); } .lane.mid { border-color: var(--yellow); } .lane.bad { border-color: var(--purple); }
.activity li { display: flex; gap: 14px; padding: 7px 2px; border-bottom: 1px solid var(--border); font-size: 14px; }
.when { color: var(--text-muted); min-width: 170px; font-size: 13px; }
.muted { color: var(--text-muted); font-size: 13px; }
</style>
