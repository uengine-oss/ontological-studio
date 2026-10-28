<template>
  <div class="wa-modal" data-testid="widget-actions" @click.self="close">
    <div class="wa-card">
      <div class="wa-head">
        <h4>액션 — <code>{{ className }}</code></h4>
        <span class="wa-sub">계획 → 승인 → 실행 → 취소(보상). 업무 시스템은 액션 실행기를 거쳐서만 호출됩니다.</span>
        <button class="wa-x" data-testid="wa-close" title="닫기" @click="close">×</button>
      </div>

      <template v-if="!plan">
        <div class="wa-actions">
          <button v-for="a in actions" :key="a.action" type="button" class="wa-pick"
                  :class="{ on: a.action === chosen }" :data-testid="'wa-pick-' + a.action" @click="choose(a.action)">
            <b>{{ titleOf(a) }} <code>{{ a.action }}</code></b>
            <span>{{ a.description }}</span>
            <span v-if="goldenOf[a.action]" class="wa-gc" :data-testid="'wa-gc-' + a.action">
              <em>Golden Command</em> “{{ goldenOf[a.action] }}”
            </span>
          </button>
        </div>

        <div v-if="action" class="wa-section">
          <div class="wa-label">대상 — {{ className }} 중에서</div>
          <div v-for="(c, i) in conditions" :key="i" class="wa-cond">
            <select v-model="c.prop" :data-testid="'wa-prop-' + i">
              <option v-for="p in propertyNames" :key="p" :value="p">{{ p }}</option>
            </select>
            <select v-model="c.op">
              <option v-for="o in OPS" :key="o" :value="o">{{ o }}</option>
            </select>
            <input v-model="c.value" :data-testid="'wa-value-' + i" />
            <button class="wa-mini" title="조건 빼기" @click="conditions.splice(i, 1)">−</button>
          </div>
          <button class="wa-mini" data-testid="wa-add-cond" @click="addCondition">+ 조건</button>
          <p v-if="fromSelection" class="wa-hint">차트에서 고른 「{{ fromSelection }}」 로 채웠습니다.</p>
          <p v-else-if="!conditions.length" class="wa-hint">조건이 없으면 모든 인스턴스가 후보이고, 정책이 대상마다 허용·거부를 정합니다.</p>
        </div>

        <div v-if="action && paramNames.length" class="wa-section">
          <div class="wa-label">입력</div>
          <label v-for="p in paramNames" :key="p" class="wa-param">
            <span>{{ paramSchema(p).description || p }}<b v-if="required.has(p)" class="wa-req">*</b></span>
            <input v-model="params[p]" :data-testid="'wa-param-' + p" />
          </label>
        </div>

        <p v-if="error" class="wa-error" data-testid="wa-error">{{ error }}</p>
        <div class="wa-foot">
          <button class="ds-btn" @click="close">닫기</button>
          <button class="ds-btn primary" data-testid="wa-plan" :disabled="!canPlan || busy" @click="makePlan">
            {{ busy ? '계획 세우는 중…' : '계획 세우기' }}
          </button>
        </div>
      </template>

      <template v-else>
        <KineticPlanCard :key="plan.id" :initial-plan="plan" :api-base="apiBase" />
        <div class="wa-foot">
          <button class="ds-btn" data-testid="wa-back" @click="plan = null">다른 대상으로</button>
          <button class="ds-btn primary" data-testid="wa-done" @click="close">닫기</button>
        </div>
      </template>
    </div>
  </div>
</template>

<script setup>
// 대시보드 위젯의 「액션」 — 위젯의 클래스에 발행된 액션이 있을 때 연다.
// 채팅과 같은 길을 쓴다: Studio /api/act/plans(dry-run) → KineticPlanCard 의 승인·실행·취소.
// 화면은 업무 시스템을 직접 부르지 않는다. 대상은 구조화 조건(where)으로만 넘긴다(원문 Cypher 없음).
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import KineticPlanCard from '../../features/kinetic/KineticPlanCard.vue'
import { useKineticApi } from '../../features/kinetic/useKineticApi.js'

const OPS = ['=', '!=', '>', '>=', '<', '<=', 'contains']

const props = defineProps({
  className: { type: String, required: true },
  actions: { type: Array, default: () => [] },
  properties: { type: Array, default: () => [] },
  selection: { type: Object, default: null },
  apiBase: { type: String, default: '' },
})
const emit = defineEmits(['close', 'changed'])

const api = useKineticApi(props.apiBase)
const chosen = ref(props.actions.length === 1 ? props.actions[0].action : '')
const conditions = ref([])
const params = reactive({})
const plan = ref(null)
const busy = ref(false)
const error = ref('')
const planned = ref(false)
//: 액션마다 그것을 만든 골든 커맨드(구축 브리프의 원문) — 정의 저장소에서 읽는다.
const goldenOf = ref({})
api.listActions(props.className).then((out) => {
  goldenOf.value = Object.fromEntries((out.actions || []).filter((a) => a.golden_command).map((a) => [a.name, a.golden_command]))
}).catch(() => {})

const action = computed(() => props.actions.find((a) => a.action === chosen.value) || null)
const propertyNames = computed(() => {
  const names = props.properties.map((p) => (typeof p === 'string' ? p : p.name)).filter(Boolean)
  for (const c of conditions.value) if (c.prop && !names.includes(c.prop)) names.push(c.prop)
  return names
})
const schemaProps = computed(() => (action.value && action.value.parameters && action.value.parameters.properties) || {})
const paramNames = computed(() => Object.keys(schemaProps.value))
const required = computed(() => new Set((action.value && action.value.parameters && action.value.parameters.required) || []))
const paramSchema = (p) => schemaProps.value[p] || {}

// 차트에서 고른 값(대시보드 선택)이 이 클래스의 것이면 첫 조건으로 쓴다.
const fromSelection = ref('')
if (props.selection && props.selection.source_class === props.className && props.selection.property) {
  conditions.value.push({ prop: props.selection.property, op: '=', value: String(props.selection.value) })
  fromSelection.value = `${props.selection.property} = ${props.selection.label ?? props.selection.value}`
}

const canPlan = computed(() => Boolean(action.value)
  && [...required.value].every((p) => String(params[p] ?? '').trim())
  && conditions.value.every((c) => c.prop && c.op))

/** 설명의 첫 마디(— 앞)를 버튼 제목으로: 「구매 발주를 보류(ON_HOLD)한다 — …」 → 「구매 발주를 보류(ON_HOLD)」.
 *  영문 설명은 첫 마디가 더 길다(「Put a purchase order on hold (ON_HOLD)」) — 48자까지. */
function titleOf(a) {
  const head = String(a.description || '').split(' — ')[0].trim()
  return head && head.length <= 48 ? head.replace(/(한다|하다)$/, '').trim() : a.action
}

function choose(name) { chosen.value = name; error.value = '' }

function addCondition() {
  conditions.value.push({ prop: propertyNames.value[0] || '', op: '=', value: '' })
}

/** 문자열 입력을 그 값의 모양대로(숫자·참거짓) 넘긴다 — 정책·조건 비교가 타입을 본다. */
function typed(v) {
  const s = String(v ?? '').trim()
  if (/^-?\d+(\.\d+)?$/.test(s)) return Number(s)
  if (s === 'true' || s === 'false') return s === 'true'
  return s
}

async function makePlan() {
  busy.value = true
  error.value = ''
  try {
    const where = conditions.value.map((c) => ({ prop: c.prop, op: c.op, value: c.op === 'contains' ? String(c.value) : typed(c.value) }))
    const body = Object.fromEntries(paramNames.value.filter((p) => String(params[p] ?? '').trim()).map((p) => [p, String(params[p]).trim()]))
    plan.value = await api.createPlan(props.className, chosen.value, where, body)
    planned.value = true
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}

// 실행·취소가 끝날 때마다 알린다 — 대시보드가 위젯을 다시 읽어, 원천이 바뀐 것이 서랍 옆에서 바로 보인다.
let timer = null
let lastRun = ''
async function watchRun() {
  clearTimeout(timer)
  if (!plan.value) return
  try {
    const p = await api.getPlan(plan.value.id)
    if (p.run_id) {
      const r = await api.getRun(p.run_id)
      const key = `${r.status}|${(r.targets || []).map((t) => t.status).join(',')}`
      if (key !== lastRun && !['running', 'compensating'].includes(r.status)) { lastRun = key; emit('changed', { status: r.status }) }
    }
  } catch { /* 다음 차례에 다시 */ }
  timer = setTimeout(watchRun, 1500)
}
watch(plan, (p) => { lastRun = ''; if (p) watchRun(); else clearTimeout(timer) })
onBeforeUnmount(() => clearTimeout(timer))

function close() { clearTimeout(timer); emit('close', { planned: planned.value }) }
</script>

<style scoped>
/* 오른쪽 서랍 — 왼쪽의 위젯이 가려지지 않아 실행·취소의 결과가 차트에 바로 보인다 */
.wa-modal { position: absolute; inset: 0; background: rgba(0, 0, 0, 0.08); display: flex;
  align-items: stretch; justify-content: flex-end; z-index: 60; }
.wa-card { width: min(500px, 42%); height: 100%; overflow: auto; padding: 18px 20px;
  background: var(--bd-panel); border-left: 1px solid var(--bd-line-2); color: var(--bd-fg);
  box-shadow: -12px 0 30px rgba(0, 0, 0, 0.25); }
.wa-head { position: relative; margin-bottom: 12px; padding-right: 28px; }
.wa-head h4 { margin: 0 0 4px; font-size: 16px; }
.wa-head code { font-size: 14px; color: var(--bd-accent); }
.wa-sub { font-size: 12px; color: var(--bd-fg-mute); }
.wa-x { position: absolute; top: -4px; right: -6px; border: 0; background: none; color: var(--bd-fg-mute);
  font-size: 22px; cursor: pointer; }
.wa-actions { display: grid; grid-template-columns: 1fr; gap: 8px; }
.wa-pick { text-align: left; padding: 10px 12px; border: 1px solid var(--bd-line-2); border-radius: 8px;
  background: var(--bd-raised); color: var(--bd-fg); cursor: pointer; display: flex; flex-direction: column; gap: 4px; }
.wa-pick b { font-size: 14px; }
.wa-pick b code { font-size: 11px; font-weight: 400; color: var(--bd-fg-mute); margin-left: 4px; }
.wa-pick span { font-size: 12px; color: var(--bd-fg-mute); line-height: 1.45; }
.wa-pick.on { border-color: var(--bd-accent); box-shadow: 0 0 0 1px var(--bd-accent) inset; }
.wa-gc { font-size: 12px; color: var(--bd-fg-2); border-top: 1px dashed var(--bd-line-2); padding-top: 6px; margin-top: 2px; }
.wa-gc em { font-style: normal; font-weight: 600; color: var(--bd-accent); margin-right: 4px; }
.wa-section { margin-top: 14px; }
.wa-label { font-size: 12px; font-weight: 600; color: var(--bd-fg-2); margin-bottom: 6px; }
.wa-cond { display: flex; gap: 6px; margin-bottom: 6px; }
.wa-cond select, .wa-cond input, .wa-param input { font-size: 13px; padding: 5px 8px; border-radius: 6px;
  border: 1px solid var(--bd-line-2); background: var(--bd-bg); color: var(--bd-fg); }
.wa-cond input { flex: 1; }
.wa-param { display: flex; align-items: center; gap: 10px; margin-bottom: 6px; font-size: 13px; }
.wa-param span { width: 120px; color: var(--bd-fg-2); }
.wa-param input { flex: 1; }
.wa-req { color: var(--bd-danger); margin-left: 2px; }
.wa-mini { font-size: 12px; padding: 4px 9px; border-radius: 6px; border: 1px solid var(--bd-line-2);
  background: var(--bd-raised); color: var(--bd-fg-2); cursor: pointer; }
.wa-hint { font-size: 12px; color: var(--bd-fg-mute); margin: 6px 0 0; }
.wa-error { font-size: 12px; color: var(--bd-danger); margin: 10px 0 0; white-space: pre-wrap; }
.wa-foot { display: flex; justify-content: flex-end; gap: 8px; margin-top: 16px; }
</style>
