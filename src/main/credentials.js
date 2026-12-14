'use strict'
// Credentials keeper — where the data fabric's source passwords live, and the app's own secrets.
//
// The database never holds a source password. A datasource names a reference
// (`credentials: 'keychain:ds/erp'`, or `'vault:kv/ontological/erp#password'`) and its connector
// reads the password from a file under ontological.fabric_credentials_dir (patches/ontological/0012).
// This module is the other half:
//   at rest  <userData>/credentials.json — every value encrypted with Electron safeStorage
//            (macOS Keychain, Windows DPAPI, libsecret on Linux), never in clear
//   in use   <userData>/run/creds/ (0700) — the files the connectors read: a libpq passfile, a
//            MySQL option file, or the bare password (oracle_fdw / tds_fdw password_file). Written
//            while the app runs, removed when it quits.
//   Vault    `vault:` references are read from Vault or OpenBao (KV v2; AppRole or a token, from
//            studio.env) each time the files are written. Nothing of them is stored here.
// A reference that cannot be read leaves no file behind: the datasource then fails with "could not
// read password file", it does not silently go missing or fall back to anything.
const fs = require('fs')
const path = require('path')

// The engine's server name rule (og_ds_ + ASCII letters and digits, lowercased, anything else '_').
const sanitize = (ds) => String(ds).replace(/[^A-Za-z0-9]/g, '_').toLowerCase()
const EXT = { postgres: 'pgpass', postgresql: 'pgpass', mysql: 'cnf', mariadb: 'cnf', mindsdb: 'cnf' }
const extOf = (engine) => EXT[String(engine || '').toLowerCase()] || 'pw'
// The kinds of file a datasource of `engine` may be given. MySQL is read by mysql_fdw (an option file)
// or, where og_connectors is installed, by og_mysql_fdw (the bare password, `password_file`) — the
// engine picks the connector when the datasource is made, so before that both are written.
const kindsOf = (engine) => (extOf(engine) === 'cnf' ? ['cnf', 'pw'] : [extOf(engine)])
// the kind of an existing file the engine named (SHOW CREDENTIALS `file`)
const kindOfFile = (file, engine) => { const m = /\.(pgpass|cnf|pw)$/.exec(String(file || '')); return m ? m[1] : extOf(engine) }

/** What a connector reads: a passfile line, a [client] group, or the password on one line. `kind`: the file's kind, or an engine. */
function render(kind, row, password) {
  const pw = String(password)
  const k = ['pgpass', 'cnf', 'pw'].includes(kind) ? kind : extOf(kind)
  // a passfile line and an option file hold one line; a bare password file (og_connectors, databricks_fdw,
  // oracle_fdw, tds_fdw) may hold a key that spans lines (a service account JSON, a PEM private key)
  if (k !== 'pw' && /[\r\n]/.test(pw)) throw new Error('암호에 줄바꿈을 쓸 수 없습니다')
  switch (k) {
    case 'pgpass': {
      const esc = (s) => String(s).replace(/\\/g, '\\\\').replace(/:/g, '\\:')
      return `*:*:*:${esc(row.user)}:${esc(pw)}\n`
    }
    case 'cnf': {
      const q = (s) => '"' + String(s).replace(/\\/g, '\\\\').replace(/"/g, '\\"') + '"'
      const lines = ['[client]', `host=${q(row.host)}`, `port=${Number(row.port) || 3306}`, `user=${q(row.user)}`, `password=${q(pw)}`]
      if (row.database) lines.push(`database=${q(row.database)}`)
      lines.push('default-character-set=utf8mb4', '')
      return lines.join('\n')
    }
    default:
      return pw + '\n'
  }
}

function splitRef(ref) {
  const s = String(ref || '')
  const i = s.indexOf(':')
  if (i < 1) throw new Error(`자격 증명 참조가 아닙니다: ${s}`)
  return [s.slice(0, i), s.slice(i + 1)]
}

/** Vault or OpenBao, KV v2. `vault:<mount>/<path>#<field>` — field defaults to `password`. */
function createVault(env, log) {
  const addr = String(env.VAULT_ADDR || '').replace(/\/+$/, '')
  const configured = !!addr && !!(env.VAULT_TOKEN || (env.VAULT_ROLE_ID && env.VAULT_SECRET_ID))
  let token = null
  let until = 0
  const headers = (extra = {}) => ({ 'content-type': 'application/json', ...(env.VAULT_NAMESPACE ? { 'X-Vault-Namespace': env.VAULT_NAMESPACE } : {}), ...extra })

  async function login() {
    if (env.VAULT_TOKEN) return env.VAULT_TOKEN
    if (token && Date.now() < until - 30000) return token
    const mount = env.VAULT_AUTH_PATH || 'approle'
    const r = await fetch(`${addr}/v1/auth/${mount}/login`, {
      method: 'POST', headers: headers(), body: JSON.stringify({ role_id: env.VAULT_ROLE_ID, secret_id: env.VAULT_SECRET_ID }),
    })
    if (!r.ok) throw new Error(`Vault 로그인 실패 (HTTP ${r.status})`)
    const j = await r.json()
    token = j.auth && j.auth.client_token
    until = Date.now() + (Number(j.auth && j.auth.lease_duration) || 300) * 1000
    if (!token) throw new Error('Vault 가 토큰을 주지 않았습니다')
    log(`vault: AppRole 로그인 (${Math.round((until - Date.now()) / 1000)}초)`)
    return token
  }

  async function read(spec) {
    if (!configured) throw new Error('Vault 가 설정되지 않았습니다 (studio.env 의 VAULT_ADDR · VAULT_ROLE_ID · VAULT_SECRET_ID)')
    const [where, field = 'password'] = String(spec).split('#')
    const [mount, ...rest] = where.split('/').filter(Boolean)
    if (!mount || !rest.length) throw new Error(`Vault 경로는 <마운트>/<경로>#<필드> 형식입니다: ${spec}`)
    const r = await fetch(`${addr}/v1/${mount}/data/${rest.map(encodeURIComponent).join('/')}`, { headers: headers({ 'X-Vault-Token': await login() }) })
    if (r.status === 403) token = null
    if (!r.ok) throw new Error(`Vault 에서 ${where} 를 읽지 못했습니다 (HTTP ${r.status})`)
    const j = await r.json()
    const v = j && j.data && j.data.data ? j.data.data[field] : undefined
    if (v === undefined || v === null) throw new Error(`Vault ${where} 에 '${field}' 가 없습니다`)
    return String(v)
  }

  return { configured, read, addr }
}

/**
 * @param {object} o
 * @param {string} o.userData    the app's data folder
 * @param {object} [o.safeStorage] Electron's safeStorage (absent in plain Node: keychain refs are then unavailable)
 * @param {object} [o.env]       studio.env values (VAULT_*)
 */
// `remote`: where a process without the keychain (a project the desktop app runs in the background,
// src/server/worker.js) gets a secret of its own project's store decrypted — the app's main process,
// over the fork channel: { get(name) → Promise<string> }. Only reads; such a keeper stores nothing.
function createKeeper({ userData, safeStorage = null, env = {}, log = () => {}, remote = null }) {
  const storeFile = path.join(userData, 'credentials.json')
  const dir = path.join(userData, 'run', 'creds')
  const vault = createVault(env, log)
  let last = { written: [], failed: [], inline: [], at: null }
  // secrets the remote handed over, in memory only (never written, never logged)
  const fetched = new Map()

  const encrypted = () => {
    try { return !!(safeStorage && safeStorage.isEncryptionAvailable()) } catch { return false }
  }
  const backend = () => (process.platform === 'darwin' ? 'macOS 키체인' : process.platform === 'win32' ? 'Windows DPAPI' : 'libsecret')

  function load() {
    try {
      const s = JSON.parse(fs.readFileSync(storeFile, 'utf8'))
      return s && s.items ? s : { version: 1, items: {} }
    } catch { return { version: 1, items: {} } }
  }
  function save(store) {
    const tmp = storeFile + '.tmp'
    fs.writeFileSync(tmp, JSON.stringify(store, null, 2), { mode: 0o600 })
    fs.renameSync(tmp, storeFile)
  }
  function put(name, value) {
    if (!encrypted()) throw new Error(`이 PC 에서는 ${backend()} 를 쓸 수 없어 암호를 안전하게 보관할 수 없습니다`)
    const store = load()
    store.items[name] = safeStorage.encryptString(String(value)).toString('base64')
    save(store)
    return `keychain:${name}`
  }
  function get(name) {
    const v = load().items[name]
    if (v === undefined) throw new Error(`키체인에 '${name}' 이 없습니다`)
    if (fetched.has(name)) return fetched.get(name)
    if (!encrypted()) throw new Error(`이 프로세스는 ${backend()} 를 쓸 수 없어 '${name}' 을 풀지 못합니다`)
    try { return safeStorage.decryptString(Buffer.from(v, 'base64')) } catch (e) {
      throw new Error(`${backend()} 에서 '${name}' 을 풀지 못했습니다 — 접근을 허용했는지 확인하세요 (${e.message})`)
    }
  }
  function remove(name) {
    const store = load()
    if (name in store.items) { delete store.items[name]; save(store) }
  }

  /** A stored secret: decrypted here, or by the remote when this process has no keychain. */
  async function read(name) {
    if (encrypted() || fetched.has(name) || !remote) return get(name)
    if (load().items[name] === undefined) throw new Error(`키체인에 '${name}' 이 없습니다`)
    const value = String(await remote.get(name))
    fetched.set(name, value)
    return value
  }

  async function resolve(ref) {
    const [scheme, rest] = splitRef(ref)
    if (scheme === 'keychain') return read(rest)
    if (scheme === 'vault') return vault.read(rest)
    throw new Error(`이 앱이 읽을 수 없는 참조입니다: ${scheme}:`)
  }

  function ensureDir() {
    fs.mkdirSync(dir, { recursive: true, mode: 0o700 })
    try { fs.chmodSync(dir, 0o700) } catch {}
  }
  function writeFile(file, content) {
    ensureDir()
    fs.writeFileSync(file, content, { mode: 0o600 })
    try { fs.chmodSync(file, 0o600) } catch {}
  }
  const fileFor = (ds, engine, kind = extOf(engine)) => path.join(dir, `og_ds_${sanitize(ds)}.${kind}`)

  return {
    dir,
    vault,
    encrypted,
    /** Can it read what is kept — itself (keychain) or through the remote. */
    canRead: () => encrypted() || !!remote,
    /** Before the app's secrets are read synchronously (pg.secrets): fetch them through the remote. */
    async ready() {
      if (!encrypted() && remote && load().items['app/secrets'] !== undefined) await read('app/secrets')
    },
    backend,
    fileFor,
    resolve,

    /**
     * Before CREATE DATASOURCE (it connects at once): keep the password and write its file.
     * `secret` is the password, or an existing `vault:` reference. Returns the reference.
     */
    async prepare(ds, engine, row, secret) {
      let ref, password
      if (/^vault:/.test(String(secret))) { ref = String(secret); password = await resolve(ref) } else if (!encrypted() && remote) {
        // a keeper that only reads (a background project): it can register a datasource again (the sample after a
        // port change) with the reference already kept — when that reference holds this very password
        password = String(secret == null ? '' : secret)
        ref = `keychain:ds/${ds}`
        if (load().items[`ds/${ds}`] === undefined || (await read(`ds/${ds}`)) !== password) {
          throw new Error(`이 프로세스는 ${backend()} 에 새 암호를 보관할 수 없습니다 — 프로젝트를 열고 연결하세요`)
        }
      } else {
        password = String(secret == null ? '' : secret)
        ref = put(`ds/${ds}`, password)
      }
      for (const kind of kindsOf(engine)) writeFile(fileFor(ds, engine, kind), render(kind, row, password))
      return ref
    },

    /** Every file the engine expects (rows of SHOW CREDENTIALS), from the keychain or Vault. */
    async materialize(rows) {
      ensureDir()
      const out = { written: [], failed: [], inline: [], at: new Date().toISOString() }
      for (const r of rows) {
        if (!r.credentials || r.credentials === 'inline') { out.inline.push(r.name); continue }
        const file = r.file || fileFor(r.name, r.engine)
        try {
          writeFile(file, render(kindOfFile(file, r.engine), r, await resolve(r.credentials)))
          out.written.push(r.name)
        } catch (e) {
          fs.rmSync(file, { force: true })
          out.failed.push({ name: r.name, credentials: r.credentials, error: e.message })
          log(`credentials: ${r.name} (${r.credentials}) — ${e.message}`)
        }
      }
      last = out
      return out
    },

    /** A datasource dropped: its secret and file go too (Vault entries are not ours to delete). */
    forget(ds, engine, ref) {
      for (const kind of kindsOf(engine)) fs.rmSync(fileFor(ds, engine, kind), { force: true })
      if (/^keychain:/.test(String(ref || ''))) remove(splitRef(ref)[1])
    },

    /** Quit: the connectors' files are only for while the app runs. */
    clear() { fs.rmSync(dir, { recursive: true, force: true }) },

    status() {
      return { encrypted: encrypted(), remote: !encrypted() && !!remote, backend: backend(), vault: vault.configured, dir, last }
    },

    // The app's own secrets (PostgreSQL superuser, sample systems, token keys): one encrypted item.
    getApp() {
      const v = load().items['app/secrets']
      return v === undefined ? null : JSON.parse(get('app/secrets'))
    },
    putApp(sec) { put('app/secrets', JSON.stringify(sec)) },
  }
}

module.exports = { createKeeper, createVault, render, sanitize, splitRef }
