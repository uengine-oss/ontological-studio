// 업로드 파일의 역할 — 구축 흐름에서 문서가 무엇으로 쓰이는가.
//   source     적재 대상 (기본값). 내용을 파싱해 인스턴스로 적재한다.
//   reference  참고 자료. 표준·메타모델 문서(예: TM Forum 규격) — 클래스·관계의 이름과 구조를 정할 때
//              참고할 뿐 인스턴스로 적재하지 않는다.
//   standard   기준 온톨로지. 구축이 **지켜야 하는** OWL 파일(앵커 클래스·네임스페이스) — 대상 스키마 그룹에
//              표준 프로필로 걸리고 발행 때 검사된다. 대화에 하나만(다른 파일을 지정하면 이전 것은 참고 자료).
// 역할은 백엔드가 파일마다 기억한다: GET /api/files 의 uploads[].role, PUT /api/files/{name}/role.
// `role` 이 없는 응답(이전 백엔드)은 모두 적재 대상이다.

export const FILE_ROLES = ['source', 'reference', 'standard']

/** 파일 항목(또는 이름 문자열)의 역할 — 모르는 값은 적재 대상으로 본다. */
export function fileRole(file) {
  const role = file && typeof file === 'object' ? file.role : ''
  return role === 'reference' || role === 'standard' ? role : 'source'
}

export const isReferenceFile = (file) => fileRole(file) === 'reference'
export const isStandardFile = (file) => fileRole(file) === 'standard'
export const isSourceFile = (file) => fileRole(file) === 'source'

function fileName(file) {
  return (file && typeof file === 'object' ? file.name : file) || ''
}

/**
 * 구축 요청에 실을 문서 이름 — 적재 대상(documents)과 참고 자료(references)를 가른다.
 * 참고 자료는 「소스」가 아니다: 구축 시작 조건·전략 추천·초안의 근거에는 documents 만 쓴다.
 */
export function splitDocuments(files = []) {
  const documents = []
  const references = []
  for (const f of files || []) {
    const name = String(fileName(f))
    if (!name) continue
    // 기준 온톨로지는 적재 대상이 아니다 — 백엔드가 역할 표로 다시 가려 `[기준 온톨로지]` 로 싣는다.
    if (isStandardFile(f)) continue
    ;(isReferenceFile(f) ? references : documents).push(name)
  }
  return { documents, references }
}
