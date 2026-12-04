// 리허설(화면 밖): 법규 매핑 에이전트(law-mapper)를 §5 의 값으로 만들고, 스캔본을 붙여 한 번 부른다 — 걸린 초·답(JSON)·매핑 수.
//   DEMO_USER_DATA=<데이터 폴더> DEMO_DISPLAY=:94 bash run.sh rehearse-mapper.js [이미지]
// 끝나면 데이터 폴더를 복사본으로 되돌린다(이 스크립트는 되돌리지 않는다).
'use strict'
const fs = require('fs'); const path = require('path')
const { Rec, log } = require('./lib')
const { DEF } = require('./law-mapper-def')

;(async () => {
  const rec = new Rec('_rehearse-mapper')
  try {
    const { shell } = await rec.launchStudio(process.env.DEMO_USER_DATA)
    const st = await shell.evaluate(async () => (await fetch('/app/status')).json())
    const web = `http://127.0.0.1:${st.ports.web}`
    const person = { origin: web, 'content-type': 'application/json' }
    let r = await fetch(`${web}/codeapps/api/agent-defs/law-mapper`, { method: 'PUT', headers: person, body: JSON.stringify(DEF) })
    log('agent-def', r.status, (await r.text()).slice(0, 300))
    const file = process.argv[2] || path.join(__dirname, 'example/permits/위험물제조소등_완공검사합격확인증.png')
    const t = Date.now()
    r = await fetch(`${web}/codeapps/api/agent`, { method: 'POST', headers: { 'content-type': 'application/json', origin: 'null' },
      body: JSON.stringify({ agent: 'law-mapper', input: '', files: [{ name: path.basename(file), data: fs.readFileSync(file).toString('base64') }] }) })
    const raw = await r.text()
    const sec = Math.round((Date.now() - t) / 1000)
    let out; try { out = JSON.parse(raw) } catch { out = { raw } }
    log('agent', r.status, `${sec}s`, 'tools', JSON.stringify(out.tools || null).slice(0, 600))
    rec.fact('status', r.status); rec.fact('sec', sec); rec.fact('out', out)
    const text = out.text || ''
    console.log(text || raw.slice(0, 3000))
    let parsed = null
    const m = text.match(/\{[\s\S]*\}/)
    if (m) { try { parsed = JSON.parse(m[0]) } catch (e) { log('JSON parse fail', e.message) } }
    rec.fact('json_only', !!parsed && text.trim().startsWith('{'))
    if (parsed) {
      const by = {}
      for (const l of parsed.laws || []) by[l.law] = (by[l.law] || 0) + 1
      rec.fact('permit', parsed.permit); rec.fact('counts', by); rec.fact('n_laws', (parsed.laws || []).length)
      log('permit', JSON.stringify(parsed.permit)); log('counts', JSON.stringify(by))
    }
    r = await fetch(`${web}/codeapps/api/agent-runs`, { headers: { origin: web } })
    rec.fact('runs', await r.json().catch(() => null))
  } catch (e) { console.error(e); process.exitCode = 1 } finally {
    const done = await Promise.race([rec.close().then(() => true), new Promise((r) => setTimeout(() => r(false), 90000))])
    if (!done) log('close timeout')
    process.exit(process.exitCode || 0)
  }
})()
