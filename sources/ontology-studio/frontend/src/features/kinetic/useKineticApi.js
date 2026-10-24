// 키네틱 액션 (spec 014) 화면 공용 API.
//
// 정의 CRUD 는 스튜디오 저장소(`/api/schema/classes/{class}/actions`), 실행기 쪽은 스튜디오
// 백엔드가 kinetic-action 으로 넘겨 주는 프록시(`/api/act/*`)다. 화면은 kinetic-action 에 직접
// 붙지 않는다.
//
// 스튜디오에는 아직 사용자 로그인이 없다 — 백엔드에 설정된 KINETIC_STUDIO_TOKEN 의 주체가
// 이 화면에서 일어나는 모든 호출(승인 포함)의 행위자다. `/api/act/health` 의 `identity` 가
// 그 주체(sub·roles)를 알려 준다.

const DEFAULT_API = import.meta.env.VITE_API_BASE ?? 'http://localhost:8000'

export class KineticApiError extends Error {
  constructor(message, code = '', status = 0) {
    super(message)
    this.code = code
    this.status = status
  }
}

function errorOf(data, status) {
  const err = data?.error
  if (err && typeof err === 'object') return new KineticApiError(err.message || err.code, err.code, status)
  if (typeof err === 'string') return new KineticApiError(err, '', status)
  if (typeof data?.detail === 'string') return new KineticApiError(data.detail, '', status)
  return new KineticApiError(`HTTP ${status}`, '', status)
}

const enc = encodeURIComponent

// 신원은 앱 수명 동안 한 번만 묻는다. 실패하면 다음에 다시 묻도록 캐시를 비운다.
let healthPromise = null

export function useKineticApi(apiBase = DEFAULT_API) {
  const base = apiBase ?? DEFAULT_API

  async function call(path, options = {}) {
    const res = await fetch(`${base}${path}`, {
      headers: { 'Content-Type': 'application/json' },
      ...options,
    })
    const data = await res.json().catch(() => ({}))
    if (!res.ok || data?.error) throw errorOf(data, res.status)
    return data
  }
  const post = (path, body) => call(path, { method: 'POST', body: JSON.stringify(body || {}) })
  const patch = (path, body) => call(path, { method: 'PATCH', body: JSON.stringify(body || {}) })
  const del = (path) => call(path, { method: 'DELETE' })

  return {
    // ── 실행기 상태 · 서비스 레지스트리 ──
    health() {
      if (!healthPromise) {
        healthPromise = call('/api/act/health').catch((error) => {
          healthPromise = null
          throw error
        })
      }
      return healthPromise
    },
    listSystems: () => call('/api/act/systems'),
    listOperations: (system) => call(`/api/act/systems/${enc(system)}/operations`),
    // 레지스트리 쓰기는 kinetic_admin 역할이 필요하다 — 없으면 403(code: forbidden).
    registerSystem: (body) => post('/api/act/systems', body),
    testSystem: (body) => post('/api/act/systems/test', body),
    getSystem: (name) => call(`/api/act/systems/${enc(name)}`),
    updateSystem: (name, body) => patch(`/api/act/systems/${enc(name)}`, body),
    deleteSystem: (name) => del(`/api/act/systems/${enc(name)}`),
    refreshSystem: (name) => post(`/api/act/systems/${enc(name)}/refresh`),
    systemHealth: (name) => call(`/api/act/systems/${enc(name)}/health`),
    // 조회 경로 (계약 §9.2) — GET operation 만, 계획·승인 없음.
    querySystem: (name, body) => post(`/api/act/systems/${enc(name)}/query`, body),
    addOperation: (name, body) => post(`/api/act/systems/${enc(name)}/operations`, body),
    deleteOperation: (name, operationId) =>
      del(`/api/act/systems/${enc(name)}/operations/${enc(operationId)}`),

    // ── 정의 CRUD ──
    listActions: (className) => call(`/api/schema/classes/${enc(className)}/actions`),
    saveAction: (className, actionName, body) =>
      call(`/api/schema/classes/${enc(className)}/actions/${enc(actionName)}`, {
        method: 'PUT',
        body: JSON.stringify(body),
      }),
    deleteAction: (className, actionName) =>
      call(`/api/schema/classes/${enc(className)}/actions/${enc(actionName)}`, { method: 'DELETE' }),

    // ── plan · run ──
    createPlan: (className, action, where, params) =>
      post('/api/act/plans', { class: className, action, where, params }),
    getPlan: (planId) => call(`/api/act/plans/${enc(planId)}`),
    approvePlan: (planId, note = '') => post(`/api/act/plans/${enc(planId)}/approve`, { note }),
    executePlan: (planId) => post(`/api/act/plans/${enc(planId)}/execute`),
    getRun: (runId) => call(`/api/act/runs/${enc(runId)}`),
    compensateRun: (runId, reason = '') => post(`/api/act/runs/${enc(runId)}/compensate`, { reason }),
  }
}

/** 목록에 쓰는 사람이 읽는 상태 이름. */
export const PLAN_STATUS_LABEL = {
  planned: '계획됨',
  awaiting_approval: '승인 대기',
  approved: '승인됨',
  executed: '실행됨',
  expired: '만료',
  rejected: '거부',
}

export const RUN_STATUS_LABEL = {
  running: '실행 중',
  succeeded: '성공',
  partial: '일부 실패',
  failed: '실패',
  compensated: '보상 완료',
  partially_compensated: '일부 보상',
}

export const TARGET_STATUS_LABEL = {
  succeeded: '성공',
  failed: '실패',
  compensated: '보상됨',
  dead: '사람 처리 필요',
  skipped: '건너뜀',
}

export const STEP_STATUS_LABEL = {
  succeeded: '성공',
  failed: '실패',
  skipped: '건너뜀',
  pending: '대기',
}

export const COMPENSATION_STATUS_LABEL = {
  succeeded: '보상 성공',
  failed: '보상 실패',
  none: '보상 없음',
}

export const COMPENSATION_TRIGGER_LABEL = {
  auto: '자동(실패)',
  cancel: '취소',
}

/** 403 을 사람이 읽는 말로. 레지스트리·승인 모두 역할 문제다. */
export function roleErrorMessage(error, role) {
  if (error?.status === 403 || error?.code === 'forbidden') {
    return `권한이 없습니다 — 스튜디오 신원(KINETIC_STUDIO_TOKEN)에 ${role} 역할이 필요합니다. (${error.message})`
  }
  return error?.message || String(error)
}
