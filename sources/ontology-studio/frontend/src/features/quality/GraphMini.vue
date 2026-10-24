<template>
  <div ref="el" class="graph-mini" data-testid="quality-graph"></div>
</template>

<script setup>
// 후보 주변의 작은 그래프. 아직 그래프에 없는(검수 대기) 관계는 점선으로 그린다.
import cytoscape from 'cytoscape'
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps({
  nodes: { type: Array, default: () => [] },
  edges: { type: Array, default: () => [] },
  candidate: { type: Object, default: null },
})
const el = ref(null)
let cy = null

function cssVar(name, fallback) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback
}

function draw() {
  if (!el.value) return
  if (cy) { cy.destroy(); cy = null }
  const c = props.candidate
  const elements = [
    ...props.nodes.map((n) => ({ data: { id: n.id, label: n.name || '?', focus: n.focus } })),
    ...props.edges.filter((e) => e.source && e.target)
      .map((e) => ({ data: { id: e.id, source: e.source, target: e.target, label: e.type } })),
  ]
  if (c?.kind === 'relation' && c.status === 'pending') {
    const s = props.nodes.find((n) => n.focus && n.name === c.subject?.name)
    const o = props.nodes.find((n) => n.focus && n.name === c.object?.name)
    const sid = s?.id || 'cand:s'
    const oid = o?.id || 'cand:o'
    if (!s) elements.push({ data: { id: sid, label: `${c.subject?.name} (새로)`, focus: true, ghost: true } })
    if (!o) elements.push({ data: { id: oid, label: `${c.object?.name} (새로)`, focus: true, ghost: true } })
    elements.push({ data: { id: 'cand:e', source: sid, target: oid, label: c.predicate, ghost: true } })
  }
  const text = cssVar('--text', '#1f2328')
  const muted = cssVar('--text-muted', '#656d76')
  const accent = cssVar('--accent', '#0969da')
  const surface = cssVar('--surface2', '#eaeef2')
  const count = elements.filter((e) => !e.data.source).length
  cy = cytoscape({
    container: el.value,
    elements,
    layout: count <= 4 ? { name: 'circle', animate: false, padding: 40 }
      : { name: 'cose', animate: false, padding: 30, idealEdgeLength: () => 150, nodeRepulsion: () => 40000, nodeOverlap: 40 },
    maxZoom: 1.2,
    minZoom: 0.3,
    style: [
      { selector: 'node', style: { label: 'data(label)', 'font-size': 11, color: text, 'background-color': surface, 'border-width': 1, 'border-color': muted, width: 22, height: 22 } },
      { selector: 'node[?focus]', style: { 'background-color': accent, 'border-color': accent } },
      { selector: 'node[?ghost]', style: { 'border-style': 'dashed', 'background-opacity': 0.3 } },
      { selector: 'edge', style: { label: 'data(label)', 'font-size': 9, color: muted, 'curve-style': 'bezier', 'target-arrow-shape': 'triangle', width: 1, 'line-color': muted, 'target-arrow-color': muted } },
      { selector: 'edge[?ghost]', style: { 'line-style': 'dashed', 'line-color': accent, 'target-arrow-color': accent, width: 2 } },
    ],
  })
}

onMounted(draw)
watch(() => [props.nodes, props.edges, props.candidate], draw)
onBeforeUnmount(() => { if (cy) cy.destroy() })
</script>

<style scoped>
.graph-mini { height: 220px; border: 1px solid var(--border); border-radius: 8px; background: var(--surface); }
</style>
