// 확인용: 실제 Studio 앱에서 og.agent 의 파일 첨부가 끝까지 도는지 — Agent 를 하나 만들고 이미지(스캔본)를 넘겨 읽은 내용을 받는다.
//   DEMO_USER_DATA=<시험용 데이터 폴더> DEMO_DISPLAY=:94 bash run.sh verify-attach.js <이미지 파일>
'use strict'
const fs = require('fs'); const path = require('path')
const { Rec, sleep, log } = require('./lib')
;(async () => {
  const rec = new Rec('_verify-attach')
  try {
    const { shell } = await rec.launchStudio(process.env.DEMO_USER_DATA)
    const st = await shell.evaluate(async () => (await fetch('/app/status')).json())
    const web = `http://127.0.0.1:${st.ports.web}`
    const person = { origin: web, 'content-type': 'application/json' }
    const def = { name: '문서 판독', description: '올린 문서를 읽는다', mode: 'answer', input_hint: '문서 파일',
      instructions: '첨부된 문서 이미지를 직접 읽고, 문서 제목 · 허가(확인) 번호 · 설치자 · 품명과 수량을 한국어로 항목별로 적는다. 읽지 못한 항목은 「읽지 못함」이라고 쓴다. 온톨로지는 조회하지 않는다.' }
    let r = await fetch(`${web}/codeapps/api/agent-defs/doc-reader`, { method: 'PUT', headers: person, body: JSON.stringify(def) })
    log('agent-def', r.status)
    const file = process.argv[2]
    const t = Date.now()
    r = await fetch(`${web}/codeapps/api/agent`, { method: 'POST', headers: { 'content-type': 'application/json', origin: 'null' },
      body: JSON.stringify({ agent: 'doc-reader', input: '', files: [{ name: path.basename(file), data: fs.readFileSync(file).toString('base64') }] }) })
    const out = await r.json()
    log('agent', r.status, `${((Date.now() - t) / 1000).toFixed(0)}s`, 'tools', out.tools)
    console.log(out.text || JSON.stringify(out))
    const left = fs.existsSync(path.join(process.env.DEMO_USER_DATA, 'sandbox', 'uploads')) ? fs.readdirSync(path.join(process.env.DEMO_USER_DATA, 'sandbox', 'uploads')).filter((n) => n.startsWith('agent-')) : []
    log('남은 첨부 파일(루트):', JSON.stringify(left))
    const sess = path.join(process.env.DEMO_USER_DATA, 'sandbox', 'sessions')
    const inSess = fs.existsSync(sess) ? fs.readdirSync(sess).flatMap((s) => { try { return fs.readdirSync(path.join(sess, s, 'uploads')).filter((n) => n.startsWith('agent-')) } catch { return [] } }) : []
    log('남은 첨부 파일(대화 폴더):', JSON.stringify(inSess))
    r = await fetch(`${web}/codeapps/api/agent-defs/doc-reader`, { method: 'DELETE', headers: person })
    log('agent-def removed', r.status)
  } catch (e) { console.error(e); process.exitCode = 1 } finally { await rec.close() }
})()
