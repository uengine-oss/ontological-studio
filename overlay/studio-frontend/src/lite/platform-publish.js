/**
 * Platform 발행 API (앱 main 의 src/main/platform-publish.js — 같은 origin 의 /platform-publish/api).
 * 발행본을 만들고 올리는 일은 main 이 띄우는 Platform 발행 도구가 한다. 로그인은 없다 — Supabase 주소와 그 키(토큰)로 올린다.
 * 토큰은 저장할 때 한 번 보내고(main 이 0600 파일에 둔다) 돌려받지 않는다: 응답에는 token_set 뿐이다.
 */
const API = '/platform-publish/api'

async function call(path, options = {}) {
  let res
  try {
    res = await fetch(`${API}${path}`, { headers: { 'content-type': 'application/json' }, cache: 'no-store', ...options })
  } catch {
    throw new Error('서버에 닿지 못했습니다.')
  }
  let body = {}
  try { body = await res.json() } catch { /* 본문 없음 */ }
  if (!res.ok) throw Object.assign(new Error(body.error || `HTTP ${res.status}`), { code: body.code || '', body })
  return body
}

/** 올리는 곳(Supabase 주소 · token_set · 프로젝트 키(없으면 key_suggestion) · 발행자) + 올라갈 온톨로지 + 지난 발행 */
export const publishStatus = () => call('/status')
/** { supabase_url, token, key, published_by, exclude } 가운데 바꿀 것만. token: 문자열 = 바꾸기, null = 지우기 → 저장된 설정 */
export const saveSettings = (settings) => call('/settings', { method: 'POST', body: JSON.stringify(settings) })
/** { exclude, key, full } → { unchanged } | { sequence, kind, object, size, counts … } */
export const publish = (request) => call('/publish', { method: 'POST', body: JSON.stringify(request) })
/** 진행 중인 발행의 단계 ({ job: { stage, started_at } | null }) */
export const publishJob = () => call('/job')
/**
 * Storage 의 체인에서 이 PC 가 아직 받지 않은 단계 — Platform 이 낸 데이터 갱신 등.
 * → { configured, head: { sequence, at, by } | null, local, behind, pull(받아야 발행할 수 있다), steps: [{ sequence, at, by, origin, job?, classes }] }
 */
export const remoteStatus = () => call('/remote')
/**
 * 그 단계들을 이 프로젝트의 그래프에 합친다. { prefer?: 'remote' | 'local' } → { unchanged } | { head, applied, conflicts, kept_local, … }
 * 양쪽이 같은 것을 다르게 고쳤으면 409 code 'conflicts' (e.body.conflicts · count) — 어느 쪽을 둘지 골라 prefer 로 다시 부른다.
 */
export const pullRemote = (request = {}) => call('/pull', { method: 'POST', body: JSON.stringify(request) })
