// 화면 밖 확인: 실제 앱의 백엔드에 실제 Claude Code CLI 로 「의무 추출」(extract_triples)을 부른다 (녹화하지 않는다).
//   DEMO_USER_DATA=<폴더 복사본> bash run.sh verify-extract.js <project> <source 경로> "<스키마 이름>" [무응답 제한 ms]
// 보는 것: ① CLI 가 호출을 버리지 않는다(진행 알림) ② 도는 동안 백엔드가 다른 요청에 답한다 ③ 걸린 시간.
// 추출은 그래프·검수 큐에 쓰므로 복사본에서만 돌린다.
'use strict'
const fs = require('fs')
const path = require('path')
const http = require('http')
const { spawn } = require('child_process')
const { Rec, sleep, log } = require('./lib')

const get = (url) => new Promise((resolve) => {
  const t0 = Date.now()
  const req = http.get(url, { timeout: 30000 }, (res) => { res.resume(); res.on('end', () => resolve({ ms: Date.now() - t0, status: res.statusCode })) })
  req.on('timeout', () => { req.destroy(); resolve({ ms: Date.now() - t0, status: 0 }) })
  req.on('error', () => resolve({ ms: Date.now() - t0, status: -1 }))
})

;(async () => {
  const [project, source, schema, idle = '60000'] = process.argv.slice(2)
  const rec = new Rec('_verify')
  try {
    await rec.launchStudio(process.env.DEMO_USER_DATA)
    await rec.openCard('온톨로지 구축', 'view=build', { show: false })
    const logFile = path.join(process.env.DEMO_USER_DATA, 'projects', project, 'logs', 'backend.log')
    const ports = [...fs.readFileSync(logFile, 'utf8').matchAll(/ start .*--port (\d+)/g)]
    const port = ports[ports.length - 1][1]
    const base = `http://127.0.0.1:${port}`
    log('backend', base, JSON.stringify(await get(`${base}/api/neo4j/status`)))

    const config = JSON.stringify({ mcpServers: { 'ontology-studio': { type: 'http', url: `${base}/mcp/agent-bridge/build/` } } })
    const prompt = `Call the tool mcp__ontology-studio__extract_triples exactly once with source="${source}" and schema_name="${schema}" (no other arguments). Then reply with only the tool's raw result text, or the raw error text if it fails.`
    const t0 = Date.now()
    const cli = spawn('claude', ['-p', prompt, '--mcp-config', config, '--strict-mcp-config', '--allowed-tools', 'mcp__ontology-studio__extract_triples', '--model', 'haiku', '--output-format', 'text'],
      { cwd: require('os').tmpdir(), env: { ...process.env, CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT: idle }, stdio: ['ignore', 'pipe', 'pipe'] })
    let out = ''
    cli.stdout.on('data', (d) => { out += d }); cli.stderr.on('data', (d) => { out += d })
    let done = false
    const exited = new Promise((resolve) => cli.on('close', (code) => { done = true; resolve(code) }))
    const polls = []
    while (!done) {
      polls.push(await get(`${base}/api/neo4j/status`))
      await Promise.race([sleep(2000), exited])
    }
    const code = await exited
    const seconds = Math.round((Date.now() - t0) / 1000)
    const slow = polls.filter((p) => p.ms > 1000 || p.status !== 200)
    log('cli exit', code, `${seconds}s`, `idle limit ${idle}ms`)
    log('backend polls', polls.length, 'max ms', Math.max(...polls.map((p) => p.ms)), 'slow or failed', slow.length)
    console.log(out.replace(/^Warning: this sign-in.*\n/m, '').slice(-2500))
  } catch (e) { console.error(e); process.exitCode = 1 } finally { await rec.close() }
})()
