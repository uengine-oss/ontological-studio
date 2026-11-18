// 쉬운 말 사전 — 화면의 기본 표면은 코드·점수·클래스 이름 대신 이 문장들을 쓴다.
// 기술 용어(원인 코드, S_c, 클래스 이름)는 '자세히 보기' 안에서만 보인다.

/** 클래스 이름 → 사람이 읽는 이름. 스키마 설명의 첫 단어를 쓴다 ("회사 (공급사·고객사)" → "회사"). */
export function classLabel(schema, className) {
  const cls = (schema?.classes || []).find((c) => c.class_name === className)
  const desc = (cls?.description || '').replace(/\(.*?\)/g, '').trim()
  if (!desc) return className
  return desc.length <= 12 ? desc : desc.split(/[\s,·]/)[0]
}

export function relationLabel(schema, name) {
  const rel = (schema?.relationships || []).find((r) => r.name === name)
  if (!rel) return `${name} (지도에 없는 관계)`
  return rel.description?.trim() || name
}

export function propertyLabel(schema, className, prop) {
  const cls = (schema?.classes || []).find((c) => c.class_name === className)
  const decl = (cls?.properties || []).find((p) => p?.name === prop)
  return decl?.label || decl?.description || PROPERTY_WORDS[prop] || prop
}

const PROPERTY_WORDS = {
  credit_score: '신용점수', region: '지역', biz_no: '사업자번호', contract_no: '계약번호',
  annual_quantity: '연간 수량', unit_price: '단가', signed_date: '체결일', name: '이름',
}

/** 후보 하나를 한 줄 문장으로. */
export function sentence(schema, c) {
  const s = c.subject || {}
  const o = c.object || {}
  if (c.kind === 'relation') return { a: s.name, verb: relationLabel(schema, c.predicate), b: o.name }
  if (c.kind === 'property') {
    return { a: `${s.name}의`, verb: propertyLabel(schema, s.class, c.predicate), b: String(c.value) }
  }
  if (c.kind === 'entity') return { a: s.name, verb: '은(는)', b: classLabel(schema, s.class) }
  if (c.kind === 'identity') return { a: s.name, verb: '와(과) 같은 대상', b: o.name }
  const t = c.object || {}
  return t.kind === 'relationship'
    ? { a: '새로운 관계', verb: '', b: `${t.description || t.name} (${classLabel(schema, t.from_class)} → ${classLabel(schema, t.to_class)})` }
    : { a: '새로운 종류', verb: '', b: t.description || t.name }
}

export function sentenceText(schema, c) {
  const { a, verb, b } = sentence(schema, c)
  return [a, verb, b].filter(Boolean).join(' ')
}

/** 왜 사람에게 묻는가 — 가장 큰 이유 하나를 쉬운 말로. */
export function whyAsked(c) {
  const sc = c.scores || {}
  const flags = new Set([...(c.reasons || []), ...(sc.flags || [])])
  const method = sc.method
  if (c.kind === 'tbox') return '지금 지식 지도에 없는 새로운 종류예요. 추가할지 정해 주세요.'
  if (c.kind === 'identity' || flags.has('SAME_AS_PROPOSAL')) return '이름이 비슷해서 같은 대상일 수 있어요.'
  if (flags.has('LINK_PREDICTED')) return 'AI가 지식 지도의 패턴을 보고 추측한 연결이에요. 원문 근거는 없어요.'
  if (flags.has('IMPUTED')) {
    if (method === 'same_as') return '같은 대상의 다른 시스템 값을 가져온 제안이에요.'
    if (method === 'neighbor_pattern') return '비슷한 항목들이 대부분 이 값이라서 추정했어요.'
    return '기본값으로 채운 제안이에요.'
  }
  if (flags.has('PREDICATE_SYNONYM')) return '비슷한 관계 이름으로 바꿔 읽었어요. 맞는지 봐 주세요.'
  if (flags.has('PROP_DATATYPE')) return '값의 형식이 예상과 달라요.'
  if (flags.has('ENTITY_AMBIGUOUS')) return '비슷한 이름이 여러 개 있어서 헷갈려요.'
  if (sc.freq != null && sc.freq < 1) {
    const hits = Math.round(sc.freq * 3)
    return `AI가 같은 문단을 세 번 읽었는데 ${hits}번만 이 내용을 찾았어요.`
  }
  if (sc.lexical != null && sc.lexical < 1) return '원문에서 이름을 그대로 찾지 못했어요.'
  if (sc.distance != null && sc.distance > 20) return '두 이름이 원문에서 멀리 떨어져 있어요.'
  if (sc.s_graph != null && sc.s_graph < 0.5) return '지금 지식 지도와 잘 맞지 않아요.'
  return '근거가 조금 부족해서 확인을 부탁드려요.'
}

export function confidence(score, policy = {}, reasons = []) {
  // 점수가 높아도 사유 플래그(형식 불일치·추측·제안)가 있으면 '확실함' 이 아니다 — 그래서 물어본 것이다.
  if (reasons?.length && score >= (policy.review_threshold ?? 0.6)) return { label: '확인 필요', cls: 'mid' }
  if (score >= (policy.auto_threshold ?? 0.85)) return { label: '확실함', cls: 'high' }
  if (score >= (policy.review_threshold ?? 0.6)) return { label: '애매함', cls: 'mid' }
  return { label: '약함', cls: 'low' }
}

/** 결정 버튼 문구 — 종류마다 질문이 다르다. */
export function decisionLabels(c) {
  if (c.kind === 'tbox') return { yes: '지도에 추가', edit: '이름 고쳐서 추가', no: '추가 안 함' }
  if (c.kind === 'identity') return { yes: '같은 대상 맞아요', edit: null, no: '서로 달라요' }
  if ((c.scores?.flags || []).includes('IMPUTED')) return { yes: '이 값 쓰기', edit: '다른 값 입력', no: '쓰지 않기' }
  return { yes: '맞아요', edit: '고쳐서 맞아요', no: '틀려요' }
}

// ── 보류함 ───────────────────────────────────────────────────────────────

/** 원인 코드 → 묶음 (제목 · 무엇을 하면 되는가 · 할 수 있는 조치). */
export const HOLD_GROUPS = [
  { id: 'unknown_relation', codes: ['ONTO_PREDICATE_UNKNOWN'], icon: '🧭',
    title: '지식 지도에 없는 관계', hint: '필요한 관계라면 지도에 추가하고 다시 넣으면 됩니다.', fix: 'add_relation' },
  { id: 'schema_mismatch', codes: ['ONTO_DOMAIN', 'ONTO_RANGE', 'ONTO_CLASS_UNKNOWN', 'ONTO_PROPERTY_UNKNOWN', 'ONTO_INVALID_NAME', 'ONTO_CARDINALITY'], icon: '🧩',
    title: '지도의 규칙과 맞지 않음', hint: '방향이 거꾸로이거나 정의되지 않은 종류입니다. 지도를 고친 뒤 다시 시도하세요.', fix: 'retry' },
  { id: 'source_row', codes: ['SRC_NULL_RATIO', 'SRC_UNIQUE', 'SRC_RANGE', 'SRC_FK', 'SRC_IN_SET', 'ID_MISSING'], icon: '📄',
    title: '원본 표의 잘못된 행', hint: '원본 시스템에서 고친 뒤 파일을 다시 올리고 "다시 시도"를 누르세요.', fix: 'retry' },
  { id: 'source_table', codes: ['SRC_TABLE_BLOCKED'], icon: '⛔',
    title: '파일 전체를 가져오지 않음', hint: '파일 전체의 품질 기준을 넘지 못했습니다. 원본을 정리한 뒤 다시 시도하세요.', fix: 'retry' },
  { id: 'missing_value', codes: ['SHAPE_MIN_COUNT', 'SHAPE_DATATYPE'], icon: '✏️',
    title: '꼭 있어야 할 값이 빠졌거나 형식이 틀림', hint: '값을 직접 입력하면 바로 반영됩니다.', fix: 'enter_value' },
  { id: 'link_rule', codes: ['SHAPE_MAX_COUNT', 'SHAPE_MIN_REL', 'SHAPE_DISJOINT'], icon: '🔗',
    title: '연결 규칙 위반', hint: '연결이 너무 많거나 모자라거나, 함께 가질 수 없는 종류입니다. 데이터를 정리한 뒤 다시 점검하세요.', fix: 'retry' },
  { id: 'orphan', codes: ['ORPHAN_NODE'], icon: '🏝️',
    title: '다른 항목과 연결이 없음', hint: '원문을 다시 읽어 연결을 찾아볼 수 있습니다. 찾은 연결은 확인하기로 갑니다.', fix: 'reextract' },
  { id: 'conflict', codes: ['ER_CONFLICT'], icon: '⚖️',
    title: '같은 대상인데 값이 서로 다름', hint: '어느 값을 대표로 쓸지 골라 주세요. 원래 값은 그대로 남습니다.', fix: 'pick_value' },
  { id: 'weak', codes: ['LOW_CONFIDENCE'], icon: '🌫️',
    title: '근거가 너무 약함', hint: '원문 근거가 약해 보류했습니다. 확실하다면 그래도 넣을 수 있습니다.', fix: 'force' },
  { id: 'other', codes: [], icon: '⚠️',
    title: '처리 중 오류', hint: '잠시 뒤 다시 시도하세요.', fix: 'retry' },
]

export function groupOf(code) {
  return HOLD_GROUPS.find((g) => g.codes.includes(code)) || HOLD_GROUPS[HOLD_GROUPS.length - 1]
}

const SRC_WORDS = {
  SRC_NULL_RATIO: '꼭 있어야 할 값(코드)이 비어 있어요', SRC_UNIQUE: '같은 코드가 두 번 나와요',
  SRC_RANGE: '값이 허용 범위를 벗어났어요', SRC_FK: '지식 지도에 없는 대상을 가리켜요',
  SRC_IN_SET: '허용되지 않은 값이에요', ID_MISSING: '코드나 이름이 없어요',
}

/** 보류 항목 한 줄 설명. */
export function holdText(schema, item) {
  const p = item.payload || {}
  if (p.kind) return sentenceText(schema, { ...p, object: p.object || p.tbox })
  if (p.source === 'tabular' && p.row) {
    const values = Object.entries(p.row).filter(([, v]) => v).slice(0, 4).map(([, v]) => v).join(' · ')
    const why = (item.reasons || [item.reason_code]).map((r) => SRC_WORDS[r] || r).join(', ')
    return `${p.filename} ${p.row_index + 2}번째 줄 (${values}) — ${why}`
  }
  if (p.source === 'tabular') return `${p.filename} 전체`
  if (p.source === 'shape') {
    const prop = p.shape?.property ? propertyLabel(schema, p.shape.class, p.shape.property) : ''
    if (p.shape?.kind === 'min_count') return `${p.node?.name || p.node?.key}의 ${prop} 값이 없어요`
    if (p.shape?.kind === 'datatype') return `${p.node?.name}의 ${prop} 값 '${p.value}' 형식이 틀려요`
    return `${p.node?.name || p.node?.key} — ${item.detail}`
  }
  if (p.source === 'lint') return `${classLabel(schema, p.node?.class)} '${p.node?.name}' 은(는) 아무것과도 연결되어 있지 않아요`
  if (p.source === 'identity') {
    return `${(p.members || []).map((m) => m.name).join(' = ')} 의 ${propertyLabel(schema, p.class, p.property)}`
  }
  if (p.node) return `${p.node.class} 항목 (코드 없음)`
  if (p.relationship) return `${p.relationship.from_id} → ${p.relationship.to_id}`
  return item.detail || item.reason_code
}

export function fmtTime(t) {
  return t ? new Date(t * 1000).toLocaleString() : ''
}
