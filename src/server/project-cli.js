'use strict'
// node src/server/index.js project … — projects from the command line (see index.js for the forms).
const fs = require('fs')
const path = require('path')
const graphStore = require('../main/graph-store')

/** A line typed at the terminal without echoing it. */
function askSecret(question) {
  if (!process.stdin.isTTY) return Promise.reject(new Error('Neo4j 비밀번호를 환경 변수 NEO4J_PASSWORD 로 지정하세요.'))
  const rl = require('readline').createInterface({ input: process.stdin, output: process.stdout })
  return new Promise((resolve) => {
    rl.question(question, (a) => { rl.close(); process.stdout.write('\n'); resolve(a) })
    rl._writeToOutput = () => {}
  })
}

async function run({ projects, userData, op, args }) {
  const flag = (f) => { const i = args.indexOf(f); if (i >= 0) args.splice(i, 1); return i >= 0 }
  const value = (f) => { const i = args.indexOf(f); return i >= 0 ? args.splice(i, 2)[1] || '' : undefined }
  const serverRuns = () => {
    let pid = 0
    try { pid = Number(fs.readFileSync(path.join(userData, 'server.pid'), 'utf8')) } catch {}
    try { return pid > 0 && process.kill(pid, 0) } catch { return false }
  }
  // the password: NEO4J_PASSWORD or typed — an argument would show in the process list and the shell history
  const neo4jArgs = async () => {
    const uri = value('--neo4j'), user = value('--user') || 'neo4j', database = value('--database'), accept = flag('--accept-data')
    if (uri === undefined) return {}
    return { store: graphStore.NEO4J, neo4j: { uri, user, database, password: process.env.NEO4J_PASSWORD || await askSecret('Neo4j 비밀번호: ') }, accept }
  }
  if (op === 'create') {
    const sample = flag('--sample'), open = flag('--open')
    const checked = await graphStore.requested(projects, await neo4jArgs()).catch((e) => {
      throw e.code === 'store_in_use' ? new Error(`${e.message}\n계속하려면 --accept-data 를 지정하세요.`) : e
    })
    const p = projects.create({ name: args.join(' '), sample, neo4j: checked && checked.conn })
    if (open) projects.setActive(p.id)
    console.log(`${p.id}\t${p.name}${checked ? `  (Neo4j ${checked.found.version}, ${p.neo4j.uri}/${p.neo4j.database})` : ''}${open ? '  (처음 접속하는 사람이 엽니다)' : ''}`)
  } else if (op === 'neo4j') {
    const p = projects.get(args[0])
    if (!p || p.store !== graphStore.NEO4J) throw new Error('그래프가 Neo4j에 있는 프로젝트의 ID를 지정하세요 (project list).')
    const checked = await graphStore.requested(projects, await neo4jArgs(), p).catch((e) => {
      throw e.code === 'store_in_use' ? new Error(`${e.message}\n계속하려면 --accept-data 를 지정하세요.`) : e
    })
    if (!checked) throw new Error('--neo4j <주소> 를 지정하세요.')
    projects.update(p.id, { neo4j: checked.conn })
    console.log(`변경했습니다: ${p.name} — ${checked.conn.uri}/${checked.conn.database}${serverRuns() ? '. 실행 중인 프로젝트에는 다음 시작부터 적용됩니다.' : ''}`)
  } else if (op === 'open') { projects.setActive(args[0]); console.log(`처음 접속하는 사람이 엽니다: ${args[0]}`) }
  else if (op === 'remove') {
    if (serverRuns()) throw new Error('서버가 실행 중입니다. 멈춘 뒤 지우세요.')
    projects.remove(args[0]); console.log(`삭제했습니다: ${args[0]}`)
  } else {
    const l = projects.list()
    for (const p of l.projects) console.log(`${p.id === l.active ? '*' : ' '} ${p.id}\t${p.name}${p.store === graphStore.NEO4J ? `\t(Neo4j ${p.neo4j.uri}/${p.neo4j.database})` : ''}${p.sample ? '\t(예제 포함)' : ''}${p.initialized ? '' : '\t(아직 열지 않음)'}`)
  }
}

module.exports = (o) => run(o).then(() => process.exit(0), (e) => { console.error(e.message); process.exit(1) })
