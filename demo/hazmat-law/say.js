// 화면 밖 작업: 그 프로젝트의 대화 에이전트에 한 마디를 보내고 답을 받는다(녹화하지 않는다).
//   DEMO_USER_DATA=<폴더> bash run.sh say.js <session> <mode> "<할 말>"
'use strict'
const { Rec, sleep, log } = require('./lib')
;(async () => {
  const [sid, mode, text] = process.argv.slice(2)
  const rec = new Rec('_say')
  try {
    await rec.launchStudio(process.env.DEMO_USER_DATA)
    const tab = await rec.openCard('온톨로지 구축', 'view=build', { show: false })
    const out = await tab.evaluate(async ([sid, mode, text]) => {
      const res = await fetch(`/api/stream?${new URLSearchParams({ prompt: text, session_id: sid, mode })}`, { headers: { accept: 'text/event-stream' } })
      const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
      let buf = '', said = '', tools = [], err = ''
      for (;;) {
        const { value, done } = await reader.read()
        if (done) break
        buf += value.replace(/\r\n/g, '\n')
        let i
        while ((i = buf.indexOf('\n\n')) >= 0) {
          const block = buf.slice(0, i); buf = buf.slice(i + 2)
          const type = (/^event: *(.*)$/m.exec(block) || [])[1] || 'message'
          const data = block.split('\n').filter((l) => l.startsWith('data:')).map((l) => l.slice(5).replace(/^ /, '')).join('\n')
          let d = data; try { d = JSON.parse(data) } catch {}
          if (type === 'token' && d && d.text) said += d.text
          else if (type === 'tool_start') { tools.push(d && d.name); said += '\n' }
          else if (type === 'error_event') err = (d && d.message) || 'error'
        }
      }
      return { status: res.status, said, tools, err }
    }, [sid, mode, text])
    log('tools', out.tools.length, JSON.stringify([...new Set(out.tools)]))
    if (out.err) log('ERROR', out.err)
    console.log(out.said.slice(-3500))
  } catch (e) { console.error(e); process.exitCode = 1 } finally { await rec.close() }
})()
