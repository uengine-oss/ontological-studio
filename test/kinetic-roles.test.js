'use strict'
// 실행 역할 목록(KINETIC_ROLE_CATALOG)과 데스크톱 토큰의 역할 — 프로젝트 kinetic-roles.json > studio.env KINETIC_ROLES > 예제 scm_operator.
// 구축 에이전트는 이 목록의 이름만 액션 정책 roles 에 쓴다(Studio agent_session/service.py 「[실행 역할]」).
const test = require('node:test')
const assert = require('node:assert')
const crypto = require('node:crypto')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')

const kinetic = require('../src/main/kinetic')

const sec = { kineticKey: crypto.generateKeyPairSync('rsa', { modulusLength: 2048 }).privateKey.export({ type: 'pkcs8', format: 'pem' }) }
const claims = (jwt) => JSON.parse(Buffer.from(jwt.split('.')[1], 'base64url').toString())
const ports = { kinetic: 1 }

function folder(t, files = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'kinetic-roles-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  for (const [name, text] of Object.entries(files)) fs.writeFileSync(path.join(dir, name), text)
  return { userData: dir, userEnv: path.join(dir, 'studio.env') }
}

// 형식은 studio.env KINETIC_ROLES 로 넣어 roleCatalog 로 읽는다(파서는 내보내지 않음)
const fromEnv = (t, value) => kinetic.roleCatalog(folder(t, { 'studio.env': `KINETIC_ROLES=${value}\n` }))

test('KINETIC_ROLES — 글 꼴 · JSON · 잘못 적은 것', (t) => {
  assert.deepStrictEqual(fromEnv(t, 'plan_officer=부대계획 담당 — 초안을 올린다; quota_manager=정원 관리 책임자').roles, [
    { role: 'plan_officer', description: '부대계획 담당 — 초안을 올린다', claims: [] },
    { role: 'quota_manager', description: '정원 관리 책임자', claims: [] },
  ])
  assert.deepStrictEqual(fromEnv(t, 'a_role; b_role=설명=그대로').roles.map((r) => [r.role, r.description]), [['a_role', ''], ['b_role', '설명=그대로']])
  assert.deepStrictEqual(fromEnv(t, '[{"role":"x_role","description":"d"},"y_role"]').roles,
    [{ role: 'x_role', description: 'd', claims: [] }, { role: 'y_role', description: '', claims: [] }])
  const bad = fromEnv(t, 'ok_role; 정원 담당; kinetic_admin; ok_role; 1abc')
  assert.deepStrictEqual(bad.roles.map((r) => r.role), ['ok_role'])
  assert.strictEqual(bad.rejected.length, 4)
  assert.match(bad.rejected.join('\n'), /실행기의 관리 역할이라 뺌: kinetic_admin/)
  const broken = fromEnv(t, '[not json')
  assert.strictEqual(broken.source, '기본값')
  assert.match(broken.rejected[0], /KINETIC_ROLES: JSON/)
})

test('kinetic-roles.json — 여러 줄 JSON 배열', (t) => {
  const multi = kinetic.roleCatalog(folder(t, { 'kinetic-roles.json': '[\n  "a_role",\n  {"role": "b_role", "description": "설명"}\n]\n' }))
  assert.deepStrictEqual(multi.roles.map((r) => r.role), ['a_role', 'b_role'])
})

test('roleCatalog — 아무것도 없으면 예전 그대로 scm_operator', (t) => {
  const rc = kinetic.roleCatalog(folder(t))
  assert.strictEqual(rc.source, '기본값')
  assert.deepStrictEqual(rc.roles.map((r) => r.role), ['scm_operator'])
  assert.deepStrictEqual(kinetic.roleCatalog().roles.map((r) => r.role), ['scm_operator'])
})

test('roleCatalog — studio.env KINETIC_ROLES', (t) => {
  const dirs = folder(t, { 'studio.env': 'AGENT_BACKEND=cliagents\nKINETIC_ROLES=plan_officer=부대계획 담당; quota_manager=정원 관리 책임자\n' })
  const rc = kinetic.roleCatalog(dirs)
  assert.strictEqual(rc.source, 'studio.env KINETIC_ROLES')
  assert.deepStrictEqual(rc.roles.map((r) => r.role), ['plan_officer', 'quota_manager'])
})

test('roleCatalog — 프로젝트의 kinetic-roles.json 이 studio.env 보다 먼저', (t) => {
  const dirs = folder(t, {
    'studio.env': 'KINETIC_ROLES=plan_officer=부대계획 담당\n',
    'kinetic-roles.json': JSON.stringify([{ role: 'quota_manager', description: '정원 관리 책임자', claims: ['org_unit'] }], null, 2),
  })
  const rc = kinetic.roleCatalog(dirs)
  assert.strictEqual(rc.source, 'kinetic-roles.json')
  // 클레임은 데스크톱 토큰에 값이 없어 목록에서 뺀다(그 클레임으로 건 정책은 아무에게도 맞지 않으므로) — 까닭은 남긴다
  assert.deepStrictEqual(rc.roles, [{ role: 'quota_manager', description: '정원 관리 책임자', claims: [] }])
  assert.match(rc.rejected.join('\n'), /클레임은 데스크톱 토큰에 값이 없어 뺌: quota_manager \(org_unit\)/)
})

test('roleCatalog — 잘못 적은 파일은 건너뛰고 다음 출처, 까닭은 남긴다', (t) => {
  const dirs = folder(t, { 'kinetic-roles.json': '{ broken', 'studio.env': 'KINETIC_ROLES=plan_officer=부대계획 담당\n' })
  const rc = kinetic.roleCatalog(dirs)
  assert.strictEqual(rc.source, 'studio.env KINETIC_ROLES')
  assert.match(rc.rejected.join('\n'), /kinetic-roles\.json: JSON/)
  const none = folder(t, { 'studio.env': 'KINETIC_ROLES=정원 담당\n' })
  const rc2 = kinetic.roleCatalog(none)
  assert.strictEqual(rc2.source, '기본값')
  assert.match(rc2.rejected.join('\n'), /KINETIC_ROLES: 역할 이름으로 쓸 수 없음/)
})

test('studioEnv — 토큰과 목록이 역할을 따른다(scm_operator 는 호환으로 늘 함께)', () => {
  const before = kinetic.studioEnv(ports, sec)
  assert.deepStrictEqual(claims(before.KINETIC_STUDIO_TOKEN).roles, ['kinetic_admin', 'kinetic_approver', 'scm_operator'])
  assert.deepStrictEqual(claims(before.KINETIC_AGENT_TOKEN).roles, ['scm_operator'])
  assert.deepStrictEqual(JSON.parse(before.KINETIC_ROLE_CATALOG).map((r) => r.role), ['scm_operator'])

  const roles = [{ role: 'plan_officer', description: '부대계획 담당', claims: [] }, { role: 'quota_manager', description: '정원 관리 책임자', claims: [] }]
  const env = kinetic.studioEnv(ports, sec, roles)
  assert.deepStrictEqual(JSON.parse(env.KINETIC_ROLE_CATALOG), roles, '구축 에이전트에는 설정한 역할만')
  assert.deepStrictEqual(claims(env.KINETIC_STUDIO_TOKEN).roles, ['kinetic_admin', 'kinetic_approver', 'plan_officer', 'quota_manager', 'scm_operator'])
  assert.deepStrictEqual(claims(env.KINETIC_AGENT_TOKEN).roles, ['plan_officer', 'quota_manager', 'scm_operator'])
  assert.strictEqual(claims(env.KINETIC_AGENT_TOKEN).sub, 'lite-agent')
})
