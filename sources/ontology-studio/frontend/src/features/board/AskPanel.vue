<template>
  <div class="ask-panel" data-testid="ask-panel">
    <div class="ap-head">
      <span class="ap-title">AI 로 고치기</span>
      <span class="ap-target" data-testid="ask-target">{{ targetLabel }}</span>
    </div>

    <div ref="logEl" class="ap-log" data-testid="ask-log">
      <p v-if="!turns.length" class="ap-hint">{{ placeholder }}</p>

      <div v-for="(t, i) in turns" :key="i" class="ap-turn" :class="t.role">
        <template v-if="t.role === 'user'">
          <span class="ap-you">나</span><span class="ap-text">{{ t.text }}</span>
        </template>

        <template v-else>
          <!-- 에이전트 실행 로그. 스튜디오 채팅과 같은 이벤트 어휘를 쓴다. -->
          <div v-for="(e, j) in t.events" :key="j" class="ap-event" :class="e.kind">
            <template v-if="e.kind === 'tool_start'">
              <span class="ap-tool" :data-testid="'ask-tool-' + e.name">⚙ {{ e.name }}</span>
              <code v-if="e.argsText" class="ap-args">{{ e.argsText }}</code>
            </template>
            <template v-else-if="e.kind === 'tool_result'">
              <span class="ap-done">↳</span><code class="ap-args">{{ e.content }}</code>
            </template>
            <template v-else-if="e.kind === 'error'">
              <span class="ap-err">{{ e.message }}</span>
            </template>
            <span v-else class="ap-text">{{ e.text }}</span>
          </div>

          <div v-if="t.note" class="ap-note">{{ t.note }}</div>

          <div v-if="t.result" class="ap-result" :class="{ bad: !t.result.valid }">
            <template v-if="t.result.no_patch">
              <span class="ap-badge warn">바꿀 것 없음</span>
            </template>
            <template v-else-if="t.result.valid">
              <span class="ap-badge ok" data-testid="ask-valid">
                {{ t.result.applied ? '적용됨' : '승인 대기' }}
              </span>
              <ul class="ap-diff">
                <li v-for="(d, k) in t.result.diff" :key="k">
                  <code>{{ d.op }}</code> {{ d.field || d.widget_kind || '' }}
                  <template v-if="d.before !== undefined">
                    : <s>{{ short(d.before) }}</s> → <b>{{ short(d.after) }}</b>
                  </template>
                </li>
              </ul>
              <div v-if="!t.result.applied" class="ap-actions">
                <button class="ap-btn" @click="$emit('discard', i)">취소</button>
                <button class="ap-btn primary" data-testid="ask-apply"
                        @click="$emit('apply', t.result)">적용</button>
              </div>
            </template>
            <template v-else>
              <span class="ap-badge bad">거부됨</span>
              <ul class="ap-errors">
                <li v-for="(e, k) in t.result.errors" :key="k">{{ e.path }} — {{ e.reason }}</li>
              </ul>
            </template>
          </div>

          <span v-if="t.busy" class="ap-busy">생각 중…</span>
        </template>
      </div>
    </div>

    <div class="ap-input">
      <textarea
        v-model="text"
        class="ap-box"
        data-testid="ask-input"
        rows="2"
        :placeholder="busy ? '기다리는 중…' : '예) 지역별로 쪼개줘 · 평균 말고 합계로'"
        :disabled="busy"
        @keydown.enter.exact.prevent="send"
      ></textarea>
      <button class="ap-btn primary" data-testid="ask-send"
              :disabled="busy || !text.trim()" @click="send">보내기</button>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, ref, watch } from 'vue'

const props = defineProps({
  turns: { type: Array, default: () => [] },
  selectedLabel: { type: String, default: '' },
  busy: { type: Boolean, default: false },
})
const emit = defineEmits(['ask', 'apply', 'discard'])

const text = ref('')
const logEl = ref(null)

// 대상이 무엇인지 늘 보인다. 위젯을 고른 줄 모르고 전체를 고치려다 엉뚱한 것이 바뀌면
// 되돌리기 전까지 원인을 알 수 없다.
const targetLabel = computed(() => props.selectedLabel || '대시보드 전체')
const placeholder = computed(() => props.selectedLabel
  ? `'${props.selectedLabel}' 위젯을 말로 고칩니다.`
  : '위젯을 클릭하면 그 위젯이 대상이 됩니다.')

const short = (v) => {
  const s = typeof v === 'string' ? v : JSON.stringify(v)
  return s && s.length > 60 ? s.slice(0, 60) + '…' : s
}

function send() {
  const q = text.value.trim()
  if (!q || props.busy) return
  emit('ask', q)
  text.value = ''
}

// 새 이벤트가 오면 아래로 따라간다.
watch(() => props.turns.map((t) => (t.events || []).length + (t.result ? 1 : 0)).join(','),
  async () => {
    await nextTick()
    if (logEl.value) logEl.value.scrollTop = logEl.value.scrollHeight
  })
</script>

<style scoped>
.ask-panel { display: flex; flex-direction: column; min-height: 0; flex: 1;
  border-top: 1px solid rgba(255,255,255,0.1); }
.ap-head { display: flex; align-items: center; gap: 6px; padding: 8px 12px 6px; flex: none; }
.ap-title { font-size: 10px; color: #6b7280; text-transform: uppercase; letter-spacing: 0.4px; }
.ap-target { font-size: 10px; padding: 1px 6px; border-radius: 3px;
  background: rgba(91,143,249,0.16); color: #5B8FF9; margin-left: auto;
  max-width: 140px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ap-log { flex: 1; min-height: 90px; overflow-y: auto; padding: 0 12px 8px;
  font-size: 11px; line-height: 1.55; }
.ap-hint { color: #4b5563; margin: 4px 0; }
.ap-turn { margin-bottom: 10px; }
.ap-turn.user { display: flex; gap: 6px; }
.ap-you { font-size: 9px; padding: 1px 5px; height: fit-content; border-radius: 3px;
  background: #2b3341; color: #9aa0a6; flex: none; }
.ap-text { color: #c8ccd1; white-space: pre-wrap; word-break: break-word; }
.ap-event { display: flex; gap: 5px; align-items: baseline; margin-bottom: 3px; }
.ap-tool { color: #5AD8A6; font-size: 10px; white-space: nowrap; }
.ap-done { color: #6b7280; }
.ap-args { color: #6b7280; font-size: 10px; overflow: hidden;
  text-overflow: ellipsis; white-space: nowrap; }
.ap-err { color: #ff8a80; }
.ap-note { color: #9aa0a6; margin: 4px 0; }
.ap-busy { color: #5B8FF9; font-size: 10px; }
.ap-result { margin-top: 6px; padding: 7px 8px; border-radius: 5px;
  background: #1b2028; border: 1px solid rgba(255,255,255,0.08); }
.ap-result.bad { border-color: rgba(255,138,128,0.35); }
.ap-badge { font-size: 9px; padding: 1px 6px; border-radius: 3px; }
.ap-badge.ok { background: rgba(90,216,166,0.16); color: #5AD8A6; }
.ap-badge.warn { background: rgba(246,189,22,0.18); color: #f6bd16; }
.ap-badge.bad { background: rgba(255,138,128,0.16); color: #ff8a80; }
.ap-diff, .ap-errors { margin: 5px 0 0; padding-left: 15px; color: #c8ccd1; }
.ap-errors { color: #ff8a80; }
.ap-actions { display: flex; justify-content: flex-end; gap: 5px; margin-top: 7px; }
.ap-input { display: flex; gap: 5px; padding: 8px 12px 10px; flex: none;
  border-top: 1px solid rgba(255,255,255,0.08); }
.ap-box { flex: 1; min-width: 0; padding: 5px 7px; font-size: 11px; resize: none;
  background: #1b2028; color: #e8eaed; border: 1px solid rgba(255,255,255,0.12);
  border-radius: 4px; font-family: inherit; }
.ap-btn { font-size: 10px; padding: 4px 9px; background: #232a34; color: #c8ccd1;
  border: 1px solid rgba(255,255,255,0.12); border-radius: 4px; cursor: pointer;
  white-space: nowrap; height: fit-content; align-self: flex-end; }
.ap-btn.primary { background: #2f6feb; color: #fff; border-color: #2f6feb; }
.ap-btn:disabled { opacity: 0.45; cursor: not-allowed; }
</style>
