/**
 * 온톨로지 객체의 **사람이 읽는 이름**.
 *
 * 클래스명은 기계가 쓰는 식별자다 — `UsSubstation`, `MfgDailyEquipment`. 화면에 그것만
 * 띄우면 도메인을 아는 사람도 한 번 더 번역해서 읽어야 한다. 발행된 온톨로지에는
 * `description` 이 이미 들어 있으니 그것을 앞에 세운다.
 *
 * 설명의 관례가 둘이다.
 *   "변전소 — 위·경도를 가진 지점 자산"        → 이름은 `변전소`, 뒤는 부연
 *   "Mfg product (manufacturing.mfg_product)"  → 이름은 `Mfg product`, 괄호는 출처
 *
 * 둘 다 **앞부분이 이름**이라 같은 규칙으로 자른다. 설명이 없거나 클래스명을 그대로
 * 옮긴 것뿐이면 클래스명을 쓴다 — 없는 이름을 지어내지 않는다.
 */

const SPLITTERS = [' — ', ' – ', ' - ']

export function displayName(entry) {
  if (!entry) return ''
  const cls = entry.class_name || ''
  const desc = (entry.description || '').trim()
  if (!desc) return cls

  let head = desc
  for (const sep of SPLITTERS) {
    const at = head.indexOf(sep)
    if (at > 0) { head = head.slice(0, at); break }
  }
  head = head.replace(/\s*\([^)]*\)\s*$/, '').trim()

  if (!head) return cls
  // 설명이 클래스명을 띄어 쓴 것뿐이면 두 번 보여 줄 이유가 없다.
  const squash = (s) => s.toLowerCase().replace(/[\s_-]/g, '')
  if (squash(head) === squash(cls)) return cls
  return head
}

/** 이름 뒤에 붙일 부연. 없으면 빈 문자열. */
export function subtitle(entry) {
  if (!entry) return ''
  const desc = (entry.description || '').trim()
  const name = displayName(entry)
  if (!desc || desc === name) return ''
  for (const sep of SPLITTERS) {
    const at = desc.indexOf(sep)
    if (at > 0) return desc.slice(at + sep.length).trim()
  }
  const paren = desc.match(/\(([^)]*)\)\s*$/)
  return paren ? paren[1] : ''
}
