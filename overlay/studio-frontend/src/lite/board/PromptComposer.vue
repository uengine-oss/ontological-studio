<script setup>
/**
 * 자원을 멘션 칩으로 물고 있는 프롬프트 입력창 — ainaru-portal 의 PromptComposer 를
 * 이 앱의 보드로 옮긴 것. 거기에 `@` 자동완성을 더했다.
 *
 * 왜 `<textarea>` 가 아닌가: 고른 자원이 **문장 안에** 있어야 한다. `@PurchaseOrder 를
 * 공급사별로 보여 줘` 는 그 자체로 완결된 지시다.
 *
 * 왜 v-model 로 묶지 않는가: **한글 IME 때문이다.** contenteditable 을 상태로 제어하면 조합
 * 중에 innerHTML 을 되돌려 써서 글자가 깨지고 캐럿이 튄다. DOM 을 진실로 삼는 비제어
 * 입력이고, 칩을 꽂을 때만 Range 로 국소 조작한다. 조합 중의 Enter 는 글자를 확정하는
 * 키라 보내기·고르기로 읽지 않는다.
 *
 * 칩은 `contenteditable="false"` 라 백스페이스 한 번에 통째로 지워지고, 칩 글자가
 * `@<이름>` 그대로라 `innerText` 가 곧 프롬프트다.
 */
import { computed, onMounted, ref } from 'vue'
import { KIND_LABEL, nodeFromDrop } from './mentions.js'

const props = defineProps({
  placeholder: { type: String, default: '' },
  maxlength: { type: Number, default: 3000 },
  //: `@` 를 치면 뜨는 후보 — {ref, kind, name, label, sub, parent?}
  candidates: { type: Array, default: () => [] },
  //: Enter 로 보낸다 (Shift+Enter 줄바꿈). 아니면 ⌘/Ctrl+Enter.
  submitOnEnter: { type: Boolean, default: false },
  disabled: { type: Boolean, default: false },
  compact: { type: Boolean, default: false },
  testid: { type: String, default: '' },
})
const emit = defineEmits(['change', 'submit'])

const root = ref(null)
const box = ref(null)
const empty = ref(true)
/** 포커스를 잃기 직전의 캐럿. 트리에서 클릭으로 넣을 때 여기에 꽂는다. */
let savedRange = null
let composing = false

function currentText () {
  return box.value ? box.value.innerText.replace(/ /g, ' ') : ''
}

function currentRefs () {
  if (!box.value) return []
  return [...box.value.querySelectorAll('.chip[data-ref]')].map((el) => ({
    ref: el.dataset.ref,
    kind: el.dataset.kind || '',
    name: el.dataset.name || '',
    note: el.dataset.note || '',
  }))
}

function announce () {
  empty.value = currentText().trim() === '' && !box.value?.querySelector('.chip')
  emit('change', { text: currentText(), resources: currentRefs() })
}

function saveRange () {
  const sel = window.getSelection()
  if (sel && sel.rangeCount && box.value?.contains(sel.anchorNode)) {
    savedRange = sel.getRangeAt(0).cloneRange()
  }
}

function makeChip (node, parent) {
  const el = document.createElement('span')
  el.className = 'chip'
  el.contentEditable = 'false'
  el.dataset.ref = node.ref
  el.dataset.kind = node.kind || ''
  el.dataset.name = node.name || ''
  el.dataset.note = parent ? `${parent.name} 안` : ''
  el.title = [KIND_LABEL[node.kind] || node.kind, node.label !== node.name ? node.label : '', node.sub]
    .filter(Boolean).join(' · ')
  el.textContent = `@${node.name}`
  return el
}

/** 이미 물고 있는 자원인지. 같은 것을 두 번 꽂아 봐야 프롬프트만 지저분해진다. */
function has (ref) {
  return !!box.value?.querySelector(`.chip[data-ref="${CSS.escape(ref)}"]`)
}

function insertAt (range, node, parent) {
  range.deleteContents()
  if (has(node.ref)) { announce(); return }
  const chip = makeChip(node, parent)
  range.insertNode(chip)
  // 칩 뒤에 공백을 둔다. 없으면 이어 치는 글자가 칩에 달라붙어 보인다.
  const space = document.createTextNode(' ')
  chip.after(space)
  const sel = window.getSelection()
  const after = document.createRange()
  after.setStartAfter(space)
  after.collapse(true)
  sel.removeAllRanges()
  sel.addRange(after)
  announce()
}

function endRange () {
  const r = document.createRange()
  r.selectNodeContents(box.value)
  r.collapse(false)
  return r
}

/** 트리에서 클릭으로 넣기 — 마지막 캐럿, 없으면 맨 뒤. */
function insert (node, parent = null) {
  if (!box.value || has(node.ref)) return
  box.value.focus()
  let range = savedRange
  if (!range || !box.value.contains(range.startContainer)) range = endRange()
  insertAt(range, node, parent)
  savedRange = null
}

/**
 * 끌어다 놓기 — 글자 위에 놓았으면 그 자리(낱말 경계로 물러서서), 아니면 끝에 꽂는다.
 * 빈 자리나 다른 칩 위에서 `caretRangeFromPoint` 를 믿으면 칩이 문장 맨 앞에 꽂힌다.
 */
function onDrop (ev) {
  let payload
  try { payload = JSON.parse(ev.dataTransfer.getData('application/json')) } catch { return }
  const got = nodeFromDrop(payload)
  if (!got) return
  ev.preventDefault()
  ev.stopPropagation()
  if (props.disabled || has(got.node.ref)) return
  box.value.focus()
  const range = document.caretRangeFromPoint ? document.caretRangeFromPoint(ev.clientX, ev.clientY) : null
  const onText = range && box.value.contains(range.startContainer) && range.startContainer.nodeType === 3
  if (onText) {
    snapToWord(range)
    insertAt(range, got.node, got.parent)
  } else {
    insertAt(endRange(), got.node, got.parent)
  }
}

/** 낱말 한가운데면 가까운 공백으로 물러선다. 글자가 쪼개지는 것을 막는다. */
function snapToWord (range) {
  const node = range.startContainer
  if (node.nodeType !== 3) return
  const text = node.nodeValue || ''
  const i = range.startOffset
  const isSpace = (c) => !c || /\s/.test(c)
  if (isSpace(text[i - 1]) || isSpace(text[i])) return
  let back = i
  while (back > 0 && !isSpace(text[back - 1])) back -= 1
  let fwd = i
  while (fwd < text.length && !isSpace(text[fwd])) fwd += 1
  range.setStart(node, (i - back) <= (fwd - i) ? back : fwd)
  range.collapse(true)
}

// ── `@` 자동완성 ────────────────────────────────────────────────────
const pop = ref(null)          // {node, start, end, q, top|bottom, left}
const popIndex = ref(0)

const popItems = computed(() => {
  if (!pop.value) return []
  const q = pop.value.q.toLowerCase()
  const hit = (c) => !q || [c.name, c.label, c.sub].some((s) => String(s || '').toLowerCase().includes(q))
  const list = props.candidates.filter((c) => hit(c) && !has(c.ref))
  if (!q) return list.slice(0, 8)
  // 이름이 정확히 같은 것 → 앞이 같은 것 → 들어 있는 것 순. `@supplier` 의 첫 후보가
  // QualitySupplier 가 되던 것을 고친다 (Enter 는 첫 후보를 고른다). 같으면 클래스·위젯·속성
  // 순, 그다음 짧은 이름, 그다음 원래 순서.
  const KIND = { class: 0, widget: 1, property: 2 }
  const rank = (c) => {
    const names = [c.name, c.label].map((s) => String(s || '').toLowerCase())
    const tier = names.includes(q) ? 0 : names.some((n) => n.startsWith(q)) ? 1
      : names.some((n) => n.includes(q)) ? 2 : 3
    return [tier, KIND[c.kind] ?? 3, String(c.name || c.label || '').length]
  }
  return list.map((c, i) => ({ c, i, r: rank(c) }))
    .sort((a, b) => a.r[0] - b.r[0] || a.r[1] - b.r[1] || a.r[2] - b.r[2] || a.i - b.i)
    .map((x) => x.c).slice(0, 8)
})

/** 캐럿 앞이 `@낱말` 이면 그 범위. 낱말 중간의 `@` (메일 주소 같은 것) 는 아니다. */
function mentionAtCaret () {
  const sel = window.getSelection()
  if (!sel || !sel.rangeCount || !sel.isCollapsed) return null
  const node = sel.anchorNode
  if (!node || node.nodeType !== 3 || !box.value.contains(node)) return null
  const before = (node.nodeValue || '').slice(0, sel.anchorOffset)
  const m = /(?:^|[\s ])@([^\s@ ]*)$/.exec(before)
  if (!m) return null
  return { node, start: sel.anchorOffset - m[1].length - 1, end: sel.anchorOffset, q: m[1] }
}

function refreshPop () {
  const at = props.candidates.length ? mentionAtCaret() : null
  if (!at) { pop.value = null; return }
  const r = document.createRange()
  r.setStart(at.node, at.start)
  r.setEnd(at.node, at.end)
  const rect = r.getBoundingClientRect()
  const base = root.value.getBoundingClientRect()
  const below = rect.bottom + 230 < window.innerHeight
  pop.value = {
    ...at,
    left: Math.max(0, Math.min(rect.left - base.left, base.width - 240)),
    ...(below ? { top: rect.bottom - base.top + 4 } : { bottom: base.bottom - rect.top + 4 }),
  }
  popIndex.value = 0
}

function pick (item) {
  const at = pop.value
  pop.value = null
  if (!at || !item) return
  const r = document.createRange()
  r.setStart(at.node, at.start)
  r.setEnd(at.node, Math.min(at.end, (at.node.nodeValue || '').length))
  insertAt(r, item, item.parent || null)
}

function onInput () {
  announce()
  if (!composing) refreshPop()
}

function onCompositionEnd () {
  composing = false
  refreshPop()
}

function onKeydown (ev) {
  if (ev.isComposing || ev.keyCode === 229) return
  if (pop.value && popItems.value.length) {
    if (ev.key === 'ArrowDown') { ev.preventDefault(); popIndex.value = (popIndex.value + 1) % popItems.value.length; return }
    if (ev.key === 'ArrowUp') { ev.preventDefault(); popIndex.value = (popIndex.value + popItems.value.length - 1) % popItems.value.length; return }
    if (ev.key === 'Enter' || ev.key === 'Tab') { ev.preventDefault(); pick(popItems.value[popIndex.value]); return }
  }
  if (pop.value && ev.key === 'Escape') { ev.preventDefault(); pop.value = null; return }
  const send = ev.key === 'Enter' && (ev.metaKey || ev.ctrlKey || (props.submitOnEnter && !ev.shiftKey))
  if (send) {
    ev.preventDefault()
    if (!props.disabled) emit('submit', { text: currentText(), resources: currentRefs() })
  }
}

/** 붙여넣기는 서식 없이. 다른 곳에서 복사한 서식이 들어오면 칩 구조가 망가진다. */
function onPaste (ev) {
  ev.preventDefault()
  const text = (ev.clipboardData || window.clipboardData).getData('text/plain')
  document.execCommand('insertText', false, text.slice(0, props.maxlength))
}

/** 예시 문구 넣기 — 이미 쓰던 내용을 지우지 않고 캐럿 자리에 보탠다. */
function insertText (text) {
  if (!box.value) return
  box.value.focus()
  const sel = window.getSelection()
  let range = savedRange
  if (!range || !box.value.contains(range.startContainer)) range = endRange()
  sel.removeAllRanges()
  sel.addRange(range)
  document.execCommand('insertText', false, text)
  savedRange = null
  announce()
}

function clear () {
  if (box.value) box.value.innerHTML = ''
  pop.value = null
  announce()
}

/**
 * 내용을 통째로 바꾼다 — 추천 앱 아이디어를 고를 때(AppIdeas). 글 안의 `@이름` 가운데 `nodes`(멘션 후보)에
 * 있는 이름은 칩이 된다. 같은 자리에서 맞는 이름이 여럿이면 가장 긴 것("@Shipment" 와 "@ShipmentLine")을,
 * 이미 칩으로 넣은 것은 이름만 글로 둔다. 포커스는 옮기지 않는다(사람이 아직 고르는 중일 수 있다).
 */
function setContent (text, nodes = []) {
  if (!box.value) return
  box.value.innerHTML = ''
  const byName = nodes.filter((n) => n && n.name).sort((a, b) => b.name.length - a.name.length)
  const s = String(text || '').replace(/\s*\n\s*/g, ' ').slice(0, props.maxlength)
  let buf = ''
  const flush = () => { if (buf) { box.value.appendChild(document.createTextNode(buf)); buf = '' } }
  for (let i = 0; i < s.length; i++) {
    const n = s[i] === '@' && byName.find((x) => s.startsWith(x.name, i + 1))
    if (!n) { buf += s[i]; continue }
    i += n.name.length
    if (has(n.ref)) { buf += n.name; continue }
    flush()
    box.value.appendChild(makeChip(n, null))
  }
  flush()
  savedRange = null
  pop.value = null
  announce()
}

const focus = () => box.value && box.value.focus()

onMounted(announce)
defineExpose({ insert, insertText, setContent, clear, focus, text: currentText, resources: currentRefs })
</script>

<template>
  <div ref="root" class="pc" :class="{ empty, compact, disabled }">
    <div
      ref="box"
      class="pc-box"
      :contenteditable="disabled ? 'false' : 'true'"
      role="textbox"
      aria-multiline="true"
      :data-testid="testid || null"
      :data-placeholder="placeholder"
      @input="onInput"
      @compositionstart="composing = true"
      @compositionend="onCompositionEnd"
      @blur="saveRange(); pop = null"
      @keyup="saveRange"
      @mouseup="saveRange"
      @keydown="onKeydown"
      @paste="onPaste"
      @dragover.prevent
      @drop="onDrop"
    ></div>
    <ul v-if="pop && popItems.length" class="pc-pop" data-testid="mention-popup"
        :style="{ left: pop.left + 'px', top: pop.top != null ? pop.top + 'px' : null,
                  bottom: pop.bottom != null ? pop.bottom + 'px' : null }">
      <li v-for="(c, i) in popItems" :key="c.ref" :class="{ on: i === popIndex }"
          :data-kind="c.kind" @mousedown.prevent="pick(c)" @mouseenter="popIndex = i">
        <span class="pc-dot"></span>
        <span class="pc-name">{{ c.kind === 'property' ? c.label : c.name }}</span>
        <span v-if="c.kind !== 'property' && c.label && c.label !== c.name" class="pc-label">{{ c.label }}</span>
        <span class="pc-sub">{{ c.sub }}</span>
        <span class="pc-kind">{{ KIND_LABEL[c.kind] }}</span>
      </li>
      <li class="pc-help">↑↓ 고르기 · Enter 넣기 · Esc 닫기</li>
    </ul>
  </div>
</template>

<style scoped>
.pc { position: relative; }
.pc-box {
  min-height: 92px;
  max-height: 40vh;
  overflow: auto;
  padding: 12px 16px;
  font-size: 13px;
  line-height: 1.85;
  color: var(--bd-fg);
  outline: none;
  white-space: pre-wrap;
  word-break: break-word;
}
.pc.compact .pc-box { min-height: 44px; max-height: 160px; padding: 6px 8px; font-size: 11.5px; line-height: 1.7; }
.pc.disabled .pc-box { opacity: 0.55; cursor: not-allowed; }
.pc.empty .pc-box::before {
  content: attr(data-placeholder);
  color: var(--bd-fg-faint);
  pointer-events: none;
}

/* 칩. ::before 로 종류를 그리되 글자는 넣지 않는다 — innerText 가 곧 프롬프트다. */
.pc-box :deep(.chip) {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  margin: 0 1px;
  padding: 0 7px 0 6px;
  border-radius: 6px;
  background: var(--accent-soft);
  border: 1px solid var(--accent-line);
  color: var(--og-accent);
  font-size: 0.94em;
  font-weight: 550;
  white-space: nowrap;
  vertical-align: baseline;
  user-select: all;
}
.pc-box :deep(.chip::before) {
  content: '';
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--og-accent);
  flex: none;
}
.pc-box :deep(.chip[data-kind='property']) { color: var(--og-purple); border-color: color-mix(in srgb, var(--og-purple) 45%, transparent);
  background: color-mix(in srgb, var(--og-purple) 10%, transparent); }
.pc-box :deep(.chip[data-kind='property']::before) { background: var(--og-purple); }
.pc-box :deep(.chip[data-kind='widget']) { color: var(--og-warn); border-color: color-mix(in srgb, var(--og-warn) 45%, transparent);
  background: color-mix(in srgb, var(--og-warn) 10%, transparent); }
.pc-box :deep(.chip[data-kind='widget']::before) { background: var(--og-warn); border-radius: 1px; }

.pc-pop {
  position: absolute; z-index: 80; width: 300px; max-width: calc(100% + 40px);
  margin: 0; padding: 4px; list-style: none;
  background: var(--bd-panel); border: 1px solid var(--bd-line-2); border-radius: 8px;
  box-shadow: var(--shadow-pop);
}
.pc-pop li { display: flex; align-items: center; gap: 6px; padding: 5px 7px; border-radius: 5px;
  font-size: 12px; cursor: pointer; color: var(--bd-fg); white-space: nowrap; }
.pc-pop li.on { background: var(--accent-soft); }
.pc-dot { width: 6px; height: 6px; border-radius: 50%; background: var(--og-accent); flex: none; }
.pc-pop li[data-kind='property'] .pc-dot { background: var(--og-purple); }
.pc-pop li[data-kind='widget'] .pc-dot { background: var(--og-warn); border-radius: 1px; }
.pc-name { font-weight: 550; overflow: hidden; text-overflow: ellipsis; }
.pc-label { color: var(--bd-fg-dim); overflow: hidden; text-overflow: ellipsis; }
.pc-sub { color: var(--bd-fg-mute); font-size: 10.5px; overflow: hidden; text-overflow: ellipsis; min-width: 0; flex: 1; text-align: right; }
.pc-kind { font-size: 9.5px; color: var(--bd-fg-mute); border: 1px solid var(--bd-line-2); border-radius: 4px; padding: 0 4px; flex: none; }
.pc-pop li.pc-help { cursor: default; color: var(--bd-fg-faint); font-size: 10px; padding: 4px 7px 2px; }
.pc-pop li.pc-help:hover { background: none; }
</style>
