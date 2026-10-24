<script setup>
/**
 * 발행된 온톨로지의 자원 트리 — 모델 › 클래스 › 속성. ainaru-portal 의 ResourceTree 와 같은
 * 방식이다: 끌어다 프롬프트에 놓거나 + 를 누르면 `@이름` 칩으로 들어간다.
 */
import { computed, reactive, ref } from 'vue'
import { classNode, propertyNode } from './mentions.js'

const props = defineProps({
  classes: { type: Array, default: () => [] },
})
const emit = defineEmits(['pick'])

const query = ref('')
const open = reactive({})

/** 모델(스키마)별로 묶는다. 잎까지 훑어 걸리는 것만 남긴다. */
const groups = computed(() => {
  const q = query.value.trim().toLowerCase()
  const hit = (s) => String(s || '').toLowerCase().includes(q)
  const by = new Map()
  for (const c of props.classes) {
    const node = classNode(c)
    const kids = (c.property_names || []).filter((p) => !p.startsWith('_'))
      .map((p) => propertyNode(c, p))
    let item = { node, kids, virtual: c.binding_kind === 'virtual' }
    if (q) {
      const kidHits = kids.filter((k) => hit(k.label))
      if (hit(node.name) || hit(node.label) || hit(c.description)) item = { ...item }
      else if (kidHits.length) item = { ...item, kids: kidHits, forced: true }
      else continue
    }
    const key = c.schema_name || '—'
    if (!by.has(key)) by.set(key, [])
    by.get(key).push(item)
  }
  return [...by.entries()].map(([schema, items]) => ({ schema, items }))
})

const total = computed(() => groups.value.reduce((n, g) => n + g.items.length, 0))

const isOpen = (it) => it.forced || open[it.node.ref] || false
const toggle = (it) => { open[it.node.ref] = !isOpen(it) }

function onDragStart (ev, node, parent) {
  ev.dataTransfer.effectAllowed = 'copy'
  ev.dataTransfer.setData('application/json', JSON.stringify({ node, parent }))
  // 프롬프트 창 밖에 떨어뜨렸을 때 이름이라도 들어가게 텍스트도 같이 싣는다.
  ev.dataTransfer.setData('text/plain', `@${node.name}`)
}
</script>

<template>
  <div class="rt" data-testid="mention-tree">
    <input v-model="query" class="rt-search" placeholder="자원 찾기 (클래스·속성)" />
    <p v-if="!total" class="rt-msg">{{ classes.length ? '걸리는 자원이 없습니다.' : '발행된 클래스가 없습니다.' }}</p>
    <div v-else class="rt-tree">
      <div v-for="g in groups" :key="g.schema" class="rt-group">
        <div class="rt-group-head"><b>{{ g.schema }}</b><span class="rt-count">{{ g.items.length }}</span></div>
        <div v-for="it in g.items" :key="it.node.ref">
          <div class="rt-row" draggable="true" :data-testid="'tree-' + it.node.name"
               @dragstart="onDragStart($event, it.node, null)"
               @dblclick="emit('pick', { node: it.node, parent: null })">
            <button v-if="it.kids.length" class="rt-caret" @click="toggle(it)">{{ isOpen(it) ? '▾' : '▸' }}</button>
            <span v-else class="rt-caret spacer"></span>
            <span class="rt-name" :title="it.node.description || it.node.name">{{ it.node.label }}</span>
            <span v-if="it.node.label !== it.node.name" class="rt-id">{{ it.node.name }}</span>
            <span v-if="it.virtual" class="rt-badge" title="데이터소스에 바인딩됨 — 질의하면 원천 데이터가 나옵니다">가상</span>
            <button class="rt-add" title="프롬프트에 넣기" :data-testid="'tree-add-' + it.node.name"
                    @click="emit('pick', { node: it.node, parent: null })">+</button>
          </div>
          <div v-if="isOpen(it)" class="rt-children">
            <div v-for="k in it.kids" :key="k.ref" class="rt-row leaf" draggable="true"
                 @dragstart="onDragStart($event, k, it.node)"
                 @dblclick="emit('pick', { node: k, parent: it.node })">
              <span class="rt-dot"></span>
              <span class="rt-name">{{ k.label }}</span>
              <button class="rt-add" title="프롬프트에 넣기" @click="emit('pick', { node: k, parent: it.node })">+</button>
            </div>
          </div>
        </div>
      </div>
    </div>
    <p class="rt-foot">클래스 {{ total }}개 · 끌어다 놓거나 + 를 누르세요</p>
  </div>
</template>

<style scoped>
.rt { display: flex; flex-direction: column; min-height: 0; height: 100%; }
.rt-search { border: 1px solid var(--bd-line-2); border-radius: 7px; padding: 6px 9px; font-size: 12px;
  margin-bottom: 8px; flex: none; background: var(--bd-surface); color: var(--bd-fg); }
.rt-msg { margin: 2px 0 8px; font-size: 11.5px; color: var(--bd-fg-mute); flex: none; }
.rt-tree { flex: 1; min-height: 0; overflow: auto; }
.rt-group + .rt-group { margin-top: 10px; }
.rt-group-head { display: flex; align-items: center; gap: 6px; padding: 3px 2px 5px; margin-bottom: 3px;
  border-bottom: 1px solid var(--bd-line-faint); position: sticky; top: 0; background: var(--bd-panel); }
.rt-group-head b { font-size: 11px; color: var(--bd-fg-dim); font-weight: 600; letter-spacing: 0.04em; }
.rt-count { font-size: 10px; color: var(--bd-fg-mute); background: var(--bd-surface-2); border-radius: 999px; padding: 0 6px; }
.rt-row { display: flex; align-items: center; gap: 6px; padding: 3px 4px; border-radius: 6px; cursor: grab; font-size: 12px; }
.rt-row:hover { background: var(--og-hover); }
.rt-row.leaf { padding-left: 12px; }
.rt-caret { border: 0; background: none; cursor: pointer; color: var(--bd-fg-mute); width: 13px; font-size: 10px; padding: 0; flex: none; }
.rt-caret.spacer { cursor: default; }
.rt-dot { width: 5px; height: 5px; border-radius: 50%; background: var(--og-purple); flex: none; margin: 0 3px; }
.rt-name { color: var(--bd-fg); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.rt-id { font-size: 9.5px; color: var(--bd-fg-mute); font-family: var(--mono); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.rt-badge { font-size: 9px; border-radius: 4px; padding: 0 4px; flex: none; background: var(--accent-soft); color: var(--og-accent); }
.rt-add { margin-left: auto; border: 0; background: none; color: var(--bd-fg-mute); cursor: pointer; font-size: 14px; line-height: 1; padding: 0 3px; flex: none; }
.rt-add:hover { color: var(--og-accent); }
.rt-children { border-left: 1px solid var(--bd-line-faint); margin-left: 6px; }
.rt-foot { margin: 8px 0 0; font-size: 10.5px; color: var(--bd-fg-faint); flex: none; }
</style>
