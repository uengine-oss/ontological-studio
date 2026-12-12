'use strict'
// Actions (kinetic layer): kinetic-action + three sample microservices, as child processes.
//
//   kinetic-action  plans an action over graph instances, checks policy, waits for a person's
//                   approval and runs the steps against registered systems (direct mode: it
//                   calls each system's base_url itself and adds that system's auth).
//   erp · wms · crm the sample business systems. Each owns one schema of the sample DB, so an
//                   action's effect shows up in the fabric (virtual nodes, 데이터소스 tab) as is.
//
// kinetic-action only accepts RS256 JWTs it can verify against a JWKS. There is no identity
// provider in this package, so the app holds one signing key (secrets.json) and serves its
// public half at /kinetic-idp/jwks.json on the local origin. Tokens are minted at start-up
// for Studio (approve · register systems) and for the agent (plan · execute).
const crypto = require('crypto')
const path = require('path')
const procs = require('./procs')

const AUDIENCE = 'kinetic-action'
const ISSUER = 'ontology-studio-lite'
const TOKEN_DAYS = 30
const english = () => require('./lang').lang === 'en'

// Execution roles: the names an action policy's `roles` may use. Studio shows this list to the build
// agent so it does not invent role names (KINETIC_ROLE_CATALOG), and the desktop's tokens carry them.
// Where it comes from, first found:
//   <project folder>/kinetic-roles.json   this project's roles (JSON — see parseRoles)
//   studio.env KINETIC_ROLES               the app's, every project (`role=description; role=description` or JSON)
//   the sample's scm_operator              nothing set — as before
const SAMPLE_ROLE = 'scm_operator'
const defaultRoles = () => [
  { role: SAMPLE_ROLE, description: english()
    ? 'Supply chain operator — may request shipment priority changes, purchase order holds and customer notices'
    : '공급망 운영 담당 — 출하 우선순위·발주 보류·고객 안내를 요청할 수 있다', claims: [] },
]
const ROLE_NAME = /^[A-Za-z][A-Za-z0-9_.:-]{0,63}$/
// kinetic-action's own roles (administer, approve) — the tokens hold them anyway; a policy that asks for them is not an execution role
const SYSTEM_ROLES = new Set(['kinetic_admin', 'kinetic_approver'])
const ROLES_FILE = 'kinetic-roles.json'

/**
 * A role list as written by a person → { roles: [{ role, description, claims }], rejected: [reasons] }.
 *   JSON:  [{"role": "plan_officer", "description": "…", "claims": ["unit"]}, "quota_manager", …]
 *   text:  plan_officer=부대계획 담당 — …; quota_manager=정원 관리 책임자   (`;` or a line break between roles)
 * A bad entry is left out (and said why); a name twice keeps the first.
 */
function parseRoles(value) {
  const text = String(value == null ? '' : value).trim()
  const roles = []
  const rejected = []
  if (!text) return { roles, rejected }
  let items
  if (text.startsWith('[')) {
    try { items = JSON.parse(text) } catch (e) { return { roles, rejected: [`JSON 이 아닙니다: ${e.message}`] } }
    if (!Array.isArray(items)) return { roles, rejected: ['JSON 배열이 아닙니다'] }
  } else {
    items = text.split(/[;\n]/).map((x) => x.trim()).filter(Boolean).map((x) => {
      const i = x.indexOf('=')
      return i < 0 ? { role: x } : { role: x.slice(0, i).trim(), description: x.slice(i + 1).trim() }
    })
  }
  for (const it of items) {
    const r = typeof it === 'string' ? { role: it } : it && typeof it === 'object' ? it : {}
    const role = String(r.role || '').trim()
    if (!ROLE_NAME.test(role)) { rejected.push(`역할 이름으로 쓸 수 없음: ${JSON.stringify(r.role ?? it)}`); continue }
    if (SYSTEM_ROLES.has(role)) { rejected.push(`실행기의 관리 역할이라 뺌: ${role}`); continue }
    if (roles.some((x) => x.role === role)) { rejected.push(`두 번 적힘: ${role}`); continue }
    const claims = Array.isArray(r.claims) ? r.claims.map(String).filter(Boolean) : []
    roles.push({ role, description: String(r.description || '').trim(), claims })
  }
  return { roles, rejected }
}

/**
 * This project's execution roles: { roles, source, rejected }. `dirs.userData` is the project's folder,
 * `dirs.userEnv` the app's studio.env. A source that is there but yields no role is skipped (and said why).
 * Claims are left out: the desktop's tokens carry no claim values, so a policy the agent scoped by one
 * would match nobody — the agent should not be offered them (said in `rejected`).
 */
function roleCatalog(dirs = null) {
  const found = findRoles(dirs)
  const withClaims = found.roles.filter((r) => r.claims.length)
  if (!withClaims.length) return found
  return { ...found, roles: found.roles.map((r) => ({ ...r, claims: [] })),
    rejected: [...found.rejected, ...withClaims.map((r) => `클레임은 데스크톱 토큰에 값이 없어 뺌: ${r.role} (${r.claims.join(', ')})`)] }
}

function findRoles(dirs) {
  const fs = require('fs')
  const tried = []
  if (dirs && dirs.userData) {
    const file = path.join(dirs.userData, ROLES_FILE)
    let text = null
    try { text = fs.readFileSync(file, 'utf8') } catch {}
    if (text !== null) {
      const r = parseRoles(text.trim().startsWith('[') ? text : `[${text}]`)
      if (r.roles.length) return { roles: r.roles, source: ROLES_FILE, rejected: r.rejected }
      tried.push(...r.rejected.map((x) => `${ROLES_FILE}: ${x}`), ...(r.rejected.length ? [] : [`${ROLES_FILE}: 역할이 없음`]))
    }
  }
  if (dirs && dirs.userEnv) {
    const value = require('./services').readUserEnv(dirs.userEnv).KINETIC_ROLES
    if (value) {
      const r = parseRoles(value)
      if (r.roles.length) return { roles: r.roles, source: 'studio.env KINETIC_ROLES', rejected: [...tried, ...r.rejected] }
      tried.push(...r.rejected.map((x) => `KINETIC_ROLES: ${x}`), ...(r.rejected.length ? [] : ['KINETIC_ROLES: 역할이 없음']))
    }
  }
  return { roles: defaultRoles(), source: '기본값', rejected: tried }
}

/**
 * The roles the desktop's tokens carry: the catalog's, and the sample's scm_operator always — the sample
 * ontology's policies and those built before roles could be set ask for it. One person plans, approves and
 * runs on the desktop, so an extra role in its own token widens nothing.
 */
const tokenRoles = (roles) => [...new Set([...roles.map((r) => r.role), SAMPLE_ROLE])]

/** Fills the per-install secrets this module needs into `sec` (and says whether it added any). */
function ensureSecrets(sec) {
  let added = false
  const put = (k, make) => { if (!sec[k]) { sec[k] = make(); added = true } }
  const rnd = () => crypto.randomBytes(18).toString('base64url')
  put('svcPassword', rnd)
  put('erpApiKey', rnd)
  put('wmsBasic', () => `kinetic:${rnd()}`)
  put('crmToken', rnd)
  put('kineticInternal', rnd)
  put('kineticKey', () => crypto.generateKeyPairSync('rsa', { modulusLength: 2048 }).privateKey.export({ type: 'pkcs8', format: 'pem' }))
  return added
}

function kid(sec) { return crypto.createHash('sha256').update(sec.kineticKey).digest('base64url').slice(0, 16) }

function jwks(sec) {
  const jwk = crypto.createPublicKey(sec.kineticKey).export({ format: 'jwk' })
  return { keys: [{ ...jwk, kid: kid(sec), alg: 'RS256', use: 'sig' }] }
}

function token(sec, sub, roles, claims = {}) {
  const now = Math.floor(Date.now() / 1000)
  const b64 = (o) => Buffer.from(JSON.stringify(o)).toString('base64url')
  const data = `${b64({ alg: 'RS256', typ: 'JWT', kid: kid(sec) })}.${b64({ sub, roles, ...claims, aud: AUDIENCE, iss: ISSUER, iat: now, exp: now + TOKEN_DAYS * 86400 })}`
  return `${data}.${crypto.sign('RSA-SHA256', Buffer.from(data), sec.kineticKey).toString('base64url')}`
}

const SERVICES = ['erp', 'wms', 'crm']

function pyEnv(rt, extra) {
  const site = path.join(rt.root, 'kinetic', 'site')
  return { ...baseEnv(), PATH: process.env.PATH || process.env.Path || '', PYTHONPATH: extra ? `${site}${path.delimiter}${extra}` : site,
    PYTHONDONTWRITEBYTECODE: '1', PYTHONUNBUFFERED: '1', PYTHON_DOTENV_DISABLED: '1', STUDIO_LANG: require('./lang').lang }
}
const { python, baseEnv } = require('./services')
const secretsEnv = (sec) => ({ ERP_API_KEY: sec.erpApiKey, WMS_BASIC: sec.wmsBasic, CRM_TOKEN: sec.crmToken })

/** Starts the three sample services (unless the project has no sample set) and kinetic-action; resolves when all answer. */
async function start(rt, dirs, ports, sec, { superuser, graph, sample = true }) {
  const svcDir = path.join(rt.resources, 'sample', 'services')
  const samples = sample ? SERVICES : []
  for (const name of samples) {
    procs.start(name, python(rt), ['-m', 'uvicorn', `${name}:app`, '--host', '127.0.0.1', '--port', String(ports[name]), '--log-level', 'warning', '--timeout-graceful-shutdown', '1'], {
      cwd: svcDir,
      env: { ...pyEnv(rt, svcDir), ...secretsEnv(sec), SAMPLE_DSN: `postgresql://sample_svc:${encodeURIComponent(sec.svcPassword)}@127.0.0.1:${ports.pg}/sample` },
    })
  }
  const app = path.join(rt.root, 'kinetic', 'app')
  procs.start('kinetic', python(rt), ['-m', 'uvicorn', 'app.main:_default_app', '--factory', '--host', '127.0.0.1', '--port', String(ports.kinetic), '--timeout-graceful-shutdown', '1'], {
    cwd: dirs.userData,
    env: {
      ...pyEnv(rt, app), ...secretsEnv(sec),
      KINETIC_DB_URL: `sqlite:///${path.join(dirs.userData, 'kinetic.db')}`,
      KINETIC_NEO4J_URI: `bolt://127.0.0.1:${ports.bolt}`, KINETIC_NEO4J_USER: superuser, KINETIC_NEO4J_PASSWORD: sec.pgPassword, KINETIC_NEO4J_DATABASE: graph,
      KINETIC_JWKS_URL: `http://127.0.0.1:${ports.web}/kinetic-idp/jwks.json`, KINETIC_AUDIENCE: AUDIENCE, KINETIC_ISSUER: ISSUER,
      KINETIC_INTERNAL_SECRET: sec.kineticInternal,
      KINETIC_PUBLIC_BASE: `http://127.0.0.1:${ports.kinetic}`, KINETIC_PORT: String(ports.kinetic), KINETIC_SVC_DIRECT: '1',
    },
  })
  await Promise.all([
    ...samples.map((n) => procs.waitFor(`예제 ${n.toUpperCase()} 서비스`, () => procs.probeHttp(`http://127.0.0.1:${ports[n]}/health`), { name: n, timeoutMs: 60000 })),
    procs.waitFor('kinetic-action', () => procs.probeHttp(`http://127.0.0.1:${ports.kinetic}/api/kinetic/health`), { name: 'kinetic', timeoutMs: 60000 }),
  ])
}

/**
 * What Studio needs to reach kinetic-action (studio.env may point at another one instead).
 * `roles`: this project's execution roles (roleCatalog(dirs).roles; the sample's when not given).
 */
function studioEnv(ports, sec, roles = defaultRoles()) {
  return {
    KINETIC_URL: `http://127.0.0.1:${ports.kinetic}`,
    KINETIC_MCP_URL: `http://127.0.0.1:${ports.kinetic}/mcp/`,
    // The desktop's one person is also the operator: the dashboard's and the code apps' action
    // buttons plan with this token, so it carries the roles the policies ask for. The chat agent
    // plans and runs as itself, with the same execution roles.
    KINETIC_STUDIO_TOKEN: token(sec, 'lite-user', ['kinetic_admin', 'kinetic_approver', ...tokenRoles(roles)]),
    KINETIC_AGENT_TOKEN: token(sec, 'lite-agent', tokenRoles(roles)),
    KINETIC_ROLE_CATALOG: JSON.stringify(roles),
  }
}

// The sample systems as a company would register them: who owns it, how to reach it, how it
// authenticates (the secret itself stays in kinetic-action's environment, only its name here).
const SYSTEMS = {
  erp: { display_name: '구매 ERP', description: '발주 보류·해제, 협력사 납기 독촉', owner_team: '구매팀', icon: 'erp',
    tags: ['erp', 'purchasing', 'sample'], auth: { kind: 'api_key', header: 'X-API-Key', secret_env: 'ERP_API_KEY' } },
  wms: { display_name: '물류 WMS', description: '입고 선적 조회·우선순위 변경', owner_team: '물류팀', icon: 'wms',
    tags: ['wms', 'logistics', 'sample'], auth: { kind: 'basic', secret_env: 'WMS_BASIC' } },
  crm: { display_name: '고객 CRM', description: '고객 안내 발송·철회', owner_team: '고객지원팀', icon: 'crm',
    tags: ['crm', 'customer', 'sample'], auth: { kind: 'bearer', secret_env: 'CRM_TOKEN' } },
}
// English mode registers them under the English sample set's names (i18n/GLOSSARY.md)
const SYSTEMS_EN = {
  erp: { display_name: 'Purchasing ERP', description: 'Hold and release purchase orders, expedite requests to suppliers', owner_team: 'Purchasing' },
  wms: { display_name: 'Logistics WMS', description: 'Inbound shipment lookup and priority changes', owner_team: 'Logistics' },
  crm: { display_name: 'Customer CRM', description: 'Send and withdraw customer notices', owner_team: 'Customer Support' },
}
const systemSpec = (n) => (english() ? { ...SYSTEMS[n], ...SYSTEMS_EN[n] } : SYSTEMS[n])
const systemName = (n) => `sample-${n}`

/** Registers the sample systems that are not registered yet (an edited registration is kept). */
async function registerSystems(ports, sec, log) {
  const base = `http://127.0.0.1:${ports.kinetic}/api/kinetic`
  const headers = { authorization: `Bearer ${token(sec, 'lite-setup', ['kinetic_admin'])}`, 'content-type': 'application/json' }
  const r = await fetch(`${base}/systems`, { headers })
  if (!r.ok) throw new Error(`kinetic-action systems: ${r.status} ${await r.text()}`)
  const have = new Set((await r.json()).map((s) => s.name))
  const added = []
  for (const n of SERVICES) {
    if (have.has(systemName(n))) continue
    const url = `http://127.0.0.1:${ports[n]}`
    const body = { name: systemName(n), base_url: url, openapi_url: `${url}/openapi.json`, health_path: '/health', protocol: 'rest',
      timeout_ms: 5000, retries: 2, environments: [{ name: 'local', base_url: url }], active_environment: 'local', ...systemSpec(n) }
    const res = await fetch(`${base}/systems`, { method: 'POST', headers, body: JSON.stringify(body) })
    if (!res.ok) throw new Error(`register ${systemName(n)}: ${res.status} ${await res.text()}`)
    added.push(systemName(n))
  }
  if (added.length) log(`시스템 등록: ${added.join(', ')}`)
  return added
}

/**
 * The sample systems' base_url carries their port. Ports are sticky, but when one had to move
 * the registration is pointed at the new address (other settings are left as they are).
 */
async function repointSystems(ports, sec, log) {
  const base = `http://127.0.0.1:${ports.kinetic}/api/kinetic`
  const headers = { authorization: `Bearer ${token(sec, 'lite-setup', ['kinetic_admin'])}`, 'content-type': 'application/json' }
  const list = await (await fetch(`${base}/systems`, { headers })).json()
  for (const n of SERVICES) {
    const s = list.find((x) => x.name === systemName(n))
    const url = `http://127.0.0.1:${ports[n]}`
    if (!s || s.base_url === url) continue
    const body = { ...s, base_url: url, openapi_url: `${url}/openapi.json`, environments: [{ name: 'local', base_url: url }], active_environment: 'local' }
    const res = await fetch(`${base}/systems`, { method: 'POST', headers, body: JSON.stringify(body) })
    log(`시스템 주소 갱신 ${s.name}: ${s.base_url} → ${url} (${res.status})`)
  }
}

module.exports = { ensureSecrets, jwks, token, start, studioEnv, registerSystems, repointSystems, SERVICES, roleCatalog, parseRoles, tokenRoles, systemName, ROLES_FILE }
