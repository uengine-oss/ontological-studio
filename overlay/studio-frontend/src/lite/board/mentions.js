/**
 * 멘션 자원 — 클래스 · 속성 · 위젯. 앱 만들기 입력창과 "AI 로 고치기" 입력창이 같은 것을 쓴다.
 * (ainaru-portal 의 PromptComposer · ResourceTree 방식: 고른 자원이 문장 안에 칩으로 들어간다.)
 *
 * 칩에는 `ref` 만 남는다. 클래스 이름·속성은 ref 에서 다시 읽는다 — 칩 DOM 에 객체를 실을 수
 * 없고, 이름을 따로 들고 있으면 칩을 지운 뒤에도 남는다.
 *   class:<schema>/<Class>         prop:<schema>/<Class>.<property>         widget:<id>
 */
import { displayName } from '../../features/board/label.js'

export const KIND_LABEL = { class: '클래스', property: '속성', widget: '위젯' }

export const classNode = (c) => ({
  ref: `class:${c.schema_name || ''}/${c.class_name}`,
  kind: 'class',
  name: c.class_name,
  label: displayName(c),
  sub: c.schema_name || '',
  description: c.description || '',
})

export const propertyNode = (c, property) => ({
  ref: `prop:${c.schema_name || ''}/${c.class_name}.${property}`,
  kind: 'property',
  name: `${c.class_name}.${property}`,
  label: property,
  sub: displayName(c),
})

export const widgetNode = (w, title) => ({
  ref: `widget:${w.id}`,
  kind: 'widget',
  name: title || w.class_name,
  label: title || w.class_name,
  sub: `${w.widget_kind} · ${w.class_name}`,
})

export function parseRef(ref) {
  const m = /^(class|prop|widget):(.*)$/.exec(ref || '')
  if (!m) return null
  if (m[1] === 'widget') return { kind: 'widget', widget_id: m[2] }
  const slash = m[2].indexOf('/')
  const schema_name = m[2].slice(0, slash)
  const rest = m[2].slice(slash + 1)
  if (m[1] === 'class') return { kind: 'class', schema_name, class_name: rest }
  const dot = rest.indexOf('.')
  return { kind: 'property', schema_name, class_name: rest.slice(0, dot), property: rest.slice(dot + 1) }
}

/**
 * 끌어다 놓은 것 → 칩으로 넣을 노드. 두 모양을 받는다:
 *   {node, parent}                                — 자원 트리 (ainaru 방식)
 *   {kind:'ontology-class', class_name, schema_name} — Studio 의 객체 팔레트
 */
export function nodeFromDrop(payload) {
  if (payload && payload.node && payload.node.ref) return { node: payload.node, parent: payload.parent || null }
  if (payload && payload.kind === 'ontology-class' && payload.class_name) return { node: classNode(payload), parent: null }
  return null
}

/** `@` 자동완성 후보. 클래스 → 위젯 → 속성 순서 — 앞의 것일수록 자주 고른다. */
export function candidatesFor(classes, widgets = [], titleOf = (w) => w.title || w.class_name) {
  const out = []
  for (const c of classes || []) out.push(classNode(c))
  for (const w of widgets || []) out.push(widgetNode(w, titleOf(w)))
  for (const c of classes || []) {
    for (const p of c.property_names || []) {
      if (p.startsWith('_')) continue
      out.push({ ...propertyNode(c, p), parent: classNode(c) })
    }
  }
  return out
}

/** 멘션한 클래스와, 멘션한 속성의 클래스. 팔레트 항목 그대로 — `addClass` 에 넘긴다. */
export function classesToAdd(resources, classes) {
  const seen = new Set()
  const out = []
  for (const r of resources || []) {
    const p = parseRef(r.ref)
    if (!p || p.kind === 'widget') continue
    const entry = (classes || []).find((c) => c.class_name === p.class_name
      && (!p.schema_name || (c.schema_name || '') === p.schema_name))
    const key = entry ? `${entry.schema_name}/${entry.class_name}` : ''
    if (entry && !seen.has(key)) { seen.add(key); out.push(entry) }
  }
  return out
}

/** 멘션을 뺀 나머지 말. 비어 있으면 "자원만 골랐다" 는 뜻이다. */
export const withoutMentions = (text, resources) =>
  (resources || []).reduce((t, r) => t.split(`@${r.name}`).join(' '), text || '').replace(/\s+/g, ' ').trim()

/**
 * 에이전트에게 넘길 **값** — 고른 자원이 무엇인지. 문장 안의 `@이름` 만으로는 클래스인지
 * 위젯인지, 어느 스키마인지 알 수 없다.
 */
export function resourceBlock(resources, classes, widgets = []) {
  const lines = []
  for (const r of resources || []) {
    const p = parseRef(r.ref)
    if (!p) continue
    if (p.kind === 'class') {
      // 같은 이름의 클래스가 여러 모델에 있다 (예: 예제 Supplier 와 직접 만든 Supplier) — 모델까지 맞춘다
      const c = (classes || []).find((x) => x.class_name === p.class_name
        && (!p.schema_name || (x.schema_name || '') === p.schema_name)) || {}
      const props = (c.property_names || []).filter((n) => !n.startsWith('_')).slice(0, 20)
      lines.push(`- 클래스 ${p.class_name}${p.schema_name ? ` (모델 ${p.schema_name})` : ''}`
        + (props.length ? ` — 속성: ${props.join(', ')}` : ''))
    } else if (p.kind === 'property') {
      lines.push(`- 속성 ${p.class_name}.${p.property}`)
    } else {
      const w = (widgets || []).find((x) => x.id === p.widget_id)
      lines.push(`- 위젯 ${p.widget_id}「${r.name}」${w ? ` (${w.widget_kind}, ${w.class_name})` : ''}`)
    }
  }
  return lines.length ? `\n\n[사람이 고른 자원]\n${lines.join('\n')}` : ''
}
