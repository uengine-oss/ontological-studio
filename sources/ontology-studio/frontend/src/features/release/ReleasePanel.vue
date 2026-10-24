<template>
  <!--
    배포 — 개발 DB 에서 테스트한 스키마·인스턴스를 운영 DB 로.
    Studio 는 조율만 한다: 패키지 생성·차이 계산·반영·릴리스 기록은 각 DB 의 Ontological 관리 API 가 한다.
  -->
  <div class="rp">
    <div class="rp-envs">
      <div class="rp-env" :class="{ down: !ov?.dev?.ok }">
        <div class="rp-env-h">개발 <small>Ontology Studio</small></div>
        <div class="rp-env-v">스키마 v{{ ov?.dev?.schema_version ?? '–' }}</div>
        <div class="rp-env-s">{{ ov?.dev?.types?.length ?? 0 }}개 타입 · 변경 {{ ov?.dev?.changes?.length ?? 0 }}건</div>
      </div>
      <div class="rp-arrow">→</div>
      <div class="rp-env prod" :class="{ down: !ov?.prod?.ok }">
        <div class="rp-env-h">운영 <small>Ontologic 플랫폼</small></div>
        <div class="rp-env-v">스키마 v{{ ov?.prod?.schema_version ?? '–' }}</div>
        <div class="rp-env-s">릴리스 {{ ov?.prod?.releases?.length ?? 0 }}건</div>
      </div>
    </div>
    <div v-if="error" class="rp-error">{{ error }}</div>

    <div class="rp-actions">
      <button class="rp-btn primary" :disabled="busy" @click="doExport">패키지 만들기</button>
      <select v-model="selected" class="rp-sel" :disabled="busy || !ov?.packages?.length">
        <option v-for="p in [...(ov?.packages || [])].reverse()" :key="p.name" :value="p.name">
          {{ p.name }} · 인스턴스 {{ p.instances }} · 조각 {{ p.slices }}
        </option>
      </select>
      <button class="rp-btn" :disabled="busy || !selected" @click="doPlan">계획 보기</button>
      <button class="rp-btn go" :disabled="busy || !planResult || planResult.already_applied" @click="doApply">운영에 적용</button>
      <button class="rp-btn ghost" :disabled="busy" @click="refresh">새로고침</button>
    </div>

    <section v-if="exported" class="rp-card">
      <h4>패키지 {{ exported.name }}</h4>
      <div class="rp-kv">
        <span>개발 스키마 v{{ exported.schema_version }}</span>
        <span>타입 {{ exported.counts.types }}</span>
        <span>인스턴스 {{ exported.counts.instances }}</span>
        <span>유효 구간 조각 {{ exported.counts.slices }}</span>
        <span>관계 {{ exported.counts.edges }}</span>
      </div>
      <code class="rp-hash">{{ exported.hash }}</code>
    </section>

    <section v-if="planResult" class="rp-card">
      <h4>계획 — {{ selected }} 를 운영에 적용하면
        <span v-if="planResult.already_applied" class="rp-badge done">이미 적용됨</span>
      </h4>
      <table v-if="planResult.schema.length" class="rp-table">
        <tr><th>스키마 변경</th><th>대상</th><th>내용</th></tr>
        <tr v-for="(c, i) in planResult.schema" :key="i" :class="'k-' + c.kind">
          <td>{{ kindLabel(c.kind) }}</td>
          <td>{{ c.type }}<span v-if="c.property">.{{ c.property }}</span></td>
          <td>{{ detail(c) }}</td>
        </tr>
      </table>
      <div v-else class="rp-dim">스키마 차이 없음</div>
      <div class="rp-kv">
        <span>새 인스턴스 {{ planResult.instances.create }}</span>
        <span>바뀌는 인스턴스 {{ planResult.instances.update }}</span>
        <span>같음 {{ planResult.instances.same }}</span>
        <span>쓸 조각 {{ planResult.instances.slices }}</span>
        <span>관계 {{ planResult.edges }}</span>
      </div>
      <ul v-if="planResult.instances.items.length" class="rp-items">
        <li v-for="(it, i) in planResult.instances.items.slice(0, 12)" :key="i">
          <b>{{ it.action === 'create' ? '추가' : '변경' }}</b> {{ it.type }} {{ it.key }}
          <span v-for="(c, j) in it.changed" :key="j" class="rp-dim"> · {{ c.valid_from?.slice(0, 10) }}부터 {{ c.props.join(', ') }}</span>
        </li>
      </ul>
    </section>

    <section v-if="applied" class="rp-card ok">
      <h4>적용 완료 — 릴리스 #{{ applied.release.release_id }} {{ applied.release.name }}</h4>
      <div class="rp-kv">
        <span>운영 스키마 v{{ applied.release.from_version }} → v{{ applied.release.to_version }}</span>
        <span>스키마 변경 {{ applied.release.change_ids.length }}건</span>
        <span>인스턴스 쓰기 {{ applied.release.instances }}</span>
        <span>{{ applied.elapsed_ms }} ms</span>
      </div>
      <table class="rp-table">
        <tr><th>변경</th><th>단계</th><th>ms</th><th>결과</th></tr>
        <tr v-for="(l, i) in applied.log" :key="i">
          <td>{{ kindLabel(l.kind) }} {{ l.type }}<span v-if="l.property">.{{ l.property }}</span></td>
          <td>{{ l.phase }}</td>
          <td>{{ l.ms ?? '' }}</td>
          <td class="rp-dim">{{ phaseResult(l) }}</td>
        </tr>
      </table>
    </section>

    <section class="rp-card">
      <h4>운영 릴리스 이력</h4>
      <table v-if="ov?.prod?.releases?.length" class="rp-table">
        <tr><th>#</th><th>이름</th><th>상태</th><th>스키마</th><th>변경</th><th>쓰기</th><th>배포자</th><th>시각</th></tr>
        <tr v-for="r in ov.prod.releases" :key="r.release_id">
          <td>{{ r.release_id }}</td><td>{{ r.name }}</td>
          <td><span class="rp-badge" :class="r.status">{{ r.status }}</span></td>
          <td>v{{ r.from_version }} → v{{ r.to_version }}</td>
          <td>{{ r.change_ids?.length }}</td><td>{{ r.instances }}</td>
          <td>{{ r.actor || r.created_by }}</td><td>{{ fmt(r.finished_at || r.started_at) }}</td>
        </tr>
      </table>
      <div v-else class="rp-dim">아직 없음</div>
    </section>

    <section class="rp-card">
      <h4>개발 스키마 변경 이력</h4>
      <table v-if="ov?.dev?.changes?.length" class="rp-table">
        <tr><th>#</th><th>종류</th><th>대상</th><th>단계</th><th>시각</th></tr>
        <tr v-for="c in ov.dev.changes" :key="c.change_id">
          <td>{{ c.change_id }}</td><td>{{ kindLabel(c.kind) }}</td>
          <td>{{ c.spec?.type }}<span v-if="c.spec?.property">.{{ c.spec.property }}</span>
            <span v-if="c.spec?.new_name"> → {{ c.spec.new_name }}</span>
            <span v-if="c.spec?.to"> → {{ c.spec.to }}</span></td>
          <td>{{ c.phase }}</td><td>{{ fmt(c.updated_at) }}</td>
        </tr>
      </table>
      <div v-else class="rp-dim">아직 없음</div>
    </section>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'

const props = defineProps({ apiBase: { type: String, default: '' } })

const ov = ref(null)
const selected = ref('')
const exported = ref(null)
const planResult = ref(null)
const applied = ref(null)
const busy = ref(false)
const error = ref('')

const KIND = {
  create_type: '타입 추가', add_property: '속성 추가', rename_property: '속성 이름 변경',
  alter_property_type: '속성 타입 변경', rename_type: '타입 이름 변경', enable_temporal: '시점 관리 켜기',
  drop_property: '속성 삭제(적용 안 함)', set_required: '필수로', add_unique: '유일성', add_parent: '상위 타입 추가',
  remove_parent: '상위 타입 제거', alter_role: '역할 변경',
}
const kindLabel = (k) => KIND[k] || k

function detail(c) {
  if (c.kind === 'create_type') return `${c.type_kind === 'r' ? '관계' : '엔티티'}${c.parents?.length ? ' · 상위 ' + c.parents.join(', ') : ''}`
  if (c.kind === 'add_property') return c.data_type
  if (c.kind === 'rename_property' || c.kind === 'rename_type') return `→ ${c.new_name}`
  if (c.kind === 'alter_property_type') return `${c.from} → ${c.to} (기존 데이터 이관)`
  return ''
}
function phaseResult(l) {
  const r = l.result
  if (r == null) return ''
  if (typeof r !== 'object') return String(r)
  if ('moved' in r) return `옮긴 행 ${r.moved}${r.done ? ' · 완료' : ''}`
  if ('violations' in r) return `위반 ${r.violations}`
  return ''
}
const fmt = (t) => (t ? new Date(t).toLocaleString('ko-KR', { hour12: false }) : '')

async function req(method, path, body) {
  const r = await fetch(`${props.apiBase}${path}`, {
    method, headers: body ? { 'content-type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined,
  })
  const data = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(data?.detail?.error || data?.detail || data?.error || `HTTP ${r.status}`)
  return data
}
async function run(fn) {
  busy.value = true; error.value = ''
  try { await fn() } catch (e) { error.value = String(e.message || e) } finally { busy.value = false }
}
async function refresh() {
  ov.value = await req('GET', '/api/release/overview')
  if (!selected.value && ov.value.packages?.length) selected.value = ov.value.packages.at(-1).name
}
const doExport = () => run(async () => {
  exported.value = await req('POST', '/api/release/export', {})
  planResult.value = null; applied.value = null
  await refresh(); selected.value = exported.value.name
})
const doPlan = () => run(async () => {
  applied.value = null
  planResult.value = await req('POST', '/api/release/plan', { name: selected.value })
})
const doApply = () => run(async () => {
  applied.value = await req('POST', '/api/release/apply', { name: selected.value })
  planResult.value = null
  await refresh()
})

onMounted(() => run(refresh))
defineExpose({ refresh })
</script>

<style scoped>
.rp { display: flex; flex-direction: column; gap: 12px; padding: 12px; font-size: 13px; }
.rp-envs { display: grid; grid-template-columns: 1fr auto 1fr; gap: 8px; align-items: center; }
.rp-env { border: 1px solid var(--border, #2b3445); border-radius: 10px; padding: 10px 12px; background: rgba(90, 140, 255, 0.06); }
.rp-env.prod { background: rgba(40, 190, 130, 0.07); }
.rp-env.down { opacity: 0.5; }
.rp-env-h { font-weight: 700; }
.rp-env-h small { font-weight: 400; opacity: 0.7; margin-left: 4px; }
.rp-env-v { font-size: 20px; font-weight: 700; margin-top: 4px; font-family: Menlo, monospace; }
.rp-env-s { opacity: 0.75; font-size: 12px; }
.rp-arrow { font-size: 22px; opacity: 0.6; }
.rp-actions { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.rp-btn { border: 1px solid var(--border, #2b3445); background: transparent; color: inherit; border-radius: 6px; padding: 5px 10px; cursor: pointer; font-size: 12.5px; }
.rp-btn.primary { background: #3b6fd8; border-color: #3b6fd8; color: #fff; }
.rp-btn.go { background: #1f9d6b; border-color: #1f9d6b; color: #fff; }
.rp-btn.ghost { opacity: 0.7; }
.rp-btn:disabled { opacity: 0.4; cursor: default; }
.rp-sel { background: transparent; color: inherit; border: 1px solid var(--border, #2b3445); border-radius: 6px; padding: 4px 6px; font-size: 12.5px; max-width: 260px; }
.rp-card { border: 1px solid var(--border, #2b3445); border-radius: 10px; padding: 10px 12px; }
.rp-card.ok { border-color: #1f9d6b; }
.rp-card h4 { margin: 0 0 8px; font-size: 13.5px; }
.rp-kv { display: flex; flex-wrap: wrap; gap: 6px 14px; margin: 6px 0; }
.rp-kv span { font-family: Menlo, monospace; font-size: 12px; }
.rp-hash { font-size: 11px; opacity: 0.7; word-break: break-all; }
.rp-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.rp-table th, .rp-table td { border-bottom: 1px solid var(--border, #2b3445); padding: 4px 6px; text-align: left; vertical-align: top; }
.rp-table th { opacity: 0.7; font-weight: 600; }
.k-rename_property td:first-child, .k-alter_property_type td:first-child { color: #d9902f; font-weight: 600; }
.k-create_type td:first-child, .k-add_property td:first-child { color: #3b8fd8; }
.k-enable_temporal td:first-child { color: #9a6ad8; }
.rp-items { margin: 6px 0 0; padding-left: 16px; font-size: 12px; }
.rp-dim { opacity: 0.65; }
.rp-badge { font-size: 11px; border-radius: 4px; padding: 1px 6px; border: 1px solid currentColor; }
.rp-badge.applied, .rp-badge.done { color: #1f9d6b; }
.rp-badge.failed { color: #e05757; }
.rp-badge.applying { color: #d9902f; }
.rp-error { color: #f87171; white-space: pre-wrap; }
</style>
