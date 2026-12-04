// 업로드 파일의 역할 — 구축 흐름에서 문서가 무엇으로 쓰이는가.
//   source     적재 대상 (기본값). 내용을 파싱해 인스턴스로 적재한다.
//   reference  참고 자료. 표준·메타모델 문서(예: TM Forum 규격) — 클래스·관계의 이름과 구조를 정할 때
//              참고할 뿐 인스턴스로 적재하지 않는다.
// 역할은 백엔드가 파일마다 기억한다: GET /api/files 의 uploads[].role, PUT /api/files/{name}/role.
// `role` 이 없는 응답(이전 백엔드)은 모두 적재 대상이다.

export const FILE_ROLES = ['source', 'reference']

/** 파일 항목(또는 이름 문자열)의 역할 — 모르는 값은 적재 대상으로 본다. */
export function fileRole(file) {
  return file && typeof file === 'object' && file.role === 'reference' ? 'reference' : 'source'
}

export const isReferenceFile = (file) => fileRole(file) === 'reference'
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
    ;(isReferenceFile(f) ? references : documents).push(name)
  }
  return { documents, references }
}
