'use strict'
// 파일 › 의미 모델 내보내기 / 가져오기 (Ossie YAML) — NVIDIA Auto Ontology 와 주고받는 의미 모델.
// 변환은 resources/interchange/ossie.py 가 Studio 와 같은 인터프리터·환경에서 한다(services.runStudioScript):
// stdin JSON {op: list | inspect | export | import} → stdout JSON 한 줄. 여기서는 스키마 고르기, 파일 대화상자,
// 결과 보고만 한다. 형식과 대응표: docs/interchange/ossie-format.md
const fs = require('fs')
const path = require('path')
const { app, BrowserWindow, dialog, clipboard } = require('electron')
const { tr } = require('./lang')

// The YAML goes to the script on stdin and (export) comes back on stdout, under runStudioScript's 16 MB buffer.
const MAX_FILE_BYTES = 8 << 20
// More choices than this do not fit a message box's buttons: a small list window instead.
const MAX_BUTTONS = 8

const safeFile = (s) => String(s).replace(/[\\/:*?"<>|\u0000-\u001f]/g, '_').trim() || 'semantic-model'
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])

/**
 * @param {{ runScript: (input: string) => Promise<string>, isReady: () => boolean, log: (msg: string) => void }} deps
 *   runScript runs ossie.py with `input` on stdin (services.runStudioScript) and resolves to its stdout.
 */
function createInterchange({ runScript, isReady, log }) {
  let busy = false

  async function call(req) {
    const out = await runScript(JSON.stringify(req))
    return JSON.parse(String(out).trim().split('\n').pop())
  }

  const parent = () => BrowserWindow.getFocusedWindow() || BrowserWindow.getAllWindows().find((w) => w.isVisible()) || null
  const box = (opts) => { const w = parent(); return w ? dialog.showMessageBox(w, opts) : dialog.showMessageBox(opts) }

  async function report(ok, title, text) {
    const { response } = await box({
      type: ok ? 'info' : 'error', title, message: title, detail: text || '',
      buttons: [tr('확인'), tr('보고서 복사')], defaultId: 0, cancelId: 0, noLink: true,
    })
    if (response === 1) clipboard.writeText(text || '')
  }

  /** One of `options` (its index), or -1. Buttons when few (Windows shows them as command links), else a list. */
  async function choose(title, message, options) {
    if (options.length <= MAX_BUTTONS) {
      const { response } = await box({
        type: 'question', title, message: title, detail: message,
        buttons: [...options, tr('취소')], defaultId: 0, cancelId: options.length, noLink: false,
      })
      return response >= options.length ? -1 : response
    }
    return pickFromList(title, message, options)
  }

  /** A modal list window (data: URL, no preload/IPC): the page reports the pick through its title. */
  function pickFromList(title, message, options) {
    return new Promise((resolve) => {
      const p = parent()
      const w = new BrowserWindow({
        parent: p || undefined, modal: !!p, width: 560, height: Math.min(620, 220 + options.length * 22),
        title, show: false, minimizable: false, maximizable: false, autoHideMenuBar: true,
        webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false },
      })
      let picked = -1
      w.on('page-title-updated', (e, t) => {
        e.preventDefault()
        const m = /^pick:(-?\d+)$/.exec(t)
        if (m) { picked = Number(m[1]); w.close() }
      })
      w.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
      w.webContents.on('will-navigate', (e) => e.preventDefault())
      w.once('ready-to-show', () => w.show())
      w.on('closed', () => resolve(picked >= 0 && picked < options.length ? picked : -1))
      const html = `<!doctype html><html><head><meta charset="utf-8"><title>${esc(title)}</title><style>
        :root{color-scheme:light dark}body{font:13px -apple-system,system-ui,"Segoe UI",sans-serif;margin:16px;display:flex;flex-direction:column;height:calc(100vh - 32px)}
        p{margin:0 0 10px;white-space:pre-wrap}select{flex:1;width:100%;font:inherit}div{display:flex;justify-content:flex-end;gap:8px;margin-top:12px}
        button{font:inherit;padding:4px 14px}</style></head><body><p>${esc(message)}</p>
        <select id="s" size="12">${options.map((o, i) => `<option value="${i}"${i ? '' : ' selected'}>${esc(o)}</option>`).join('')}</select>
        <div><button id="c">${esc(tr('취소'))}</button><button id="o">${esc(tr('확인'))}</button></div>
        <script>const s=document.getElementById('s');const pick=(i)=>{document.title='pick:'+i};
        document.getElementById('o').onclick=()=>pick(s.value);document.getElementById('c').onclick=()=>pick(-1);
        s.ondblclick=()=>pick(s.value);addEventListener('keydown',(e)=>{if(e.key==='Enter')pick(s.value);if(e.key==='Escape')pick(-1)});s.focus()</script></body></html>`
      w.loadURL('data:text/html;charset=utf-8,' + encodeURIComponent(html))
    })
  }

  /** Menu handler: one run at a time, only once Studio is up; failures end in a message box and the log. */
  const guard = (title, fn) => async () => {
    if (busy) return
    if (!isReady()) { await box({ type: 'info', title, message: tr('아직 시작하는 중입니다.'), buttons: [tr('확인')] }); return }
    busy = true
    try { await fn(title) } catch (e) {
      log(`interchange: ${e && e.message || e}`)
      await report(false, title, String(e && e.message || e))
    } finally { busy = false }
  }

  async function exportModel(title) {
    const { schemas = [] } = await call({ op: 'list' })
    if (!schemas.length) { await box({ type: 'info', title, message: tr('내보낼 온톨로지 스키마가 없습니다.'), buttons: [tr('확인')] }); return }
    const i = await choose(title, tr('내보낼 스키마를 고르세요'), schemas.map((s) => s.name))
    if (i < 0) return
    const name = schemas[i].name
    const res = await call({ op: 'export', schema: name })
    if (!res.ok) { await report(false, tr('내보내지 못했습니다'), res.report && res.report.text); return }
    const opts = {
      title, defaultPath: path.join(app.getPath('documents'), `${safeFile(name)}.ossie.yaml`),
      filters: [{ name: 'Apache Ossie YAML', extensions: ['yaml', 'yml'] }],
    }
    const w = parent()
    const { canceled, filePath } = w ? await dialog.showSaveDialog(w, opts) : await dialog.showSaveDialog(opts)
    if (canceled || !filePath) return
    fs.writeFileSync(filePath, res.yaml, 'utf8')
    log(`의미 모델 내보내기: ${name} → ${filePath}`)
    await report(true, tr('내보냈습니다'), `${res.report.text}\n\n${filePath}`)
  }

  async function importModel(title) {
    const opts = { title, properties: ['openFile'], filters: [{ name: 'Apache Ossie / NVIDIA Auto Ontology YAML', extensions: ['yaml', 'yml'] }] }
    const w = parent()
    const { canceled, filePaths } = w ? await dialog.showOpenDialog(w, opts) : await dialog.showOpenDialog(opts)
    const file = !canceled && filePaths && filePaths[0]
    if (!file) return
    if (fs.statSync(file).size > MAX_FILE_BYTES) { await report(false, tr('가져오지 못했습니다'), tr('파일이 너무 큽니다 (8MB 초과).')); return }
    const yaml = fs.readFileSync(file, 'utf8')
    const info = await call({ op: 'inspect', yaml })
    if (!info.ok) { await report(false, tr('가져오지 못했습니다'), (info.errors || []).join('\n')); return }
    const fmt = info.format === 'ossie' ? 'Apache Ossie' : 'NVIDIA Auto Ontology'
    const options = [`${tr('새 스키마')}: ${info.suggested_new}`, ...info.schemas.map((n) => `${tr('기존 스키마에 합치기')}: ${n}`)]
    const what = `${path.basename(file)} · ${fmt} · dataset ${info.datasets}`
    const i = await choose(title, `${what}\n${tr('가져올 곳을 고르세요')}`, options)
    if (i < 0) return
    const target = i === 0 ? { schema: info.suggested_new, mode: 'new' } : { schema: info.schemas[i - 1], mode: 'merge' }
    const res = await call({ op: 'import', yaml, file: path.basename(file), ...target })
    log(`의미 모델 가져오기: ${path.basename(file)} → ${target.schema} (${target.mode}) ${res.ok ? 'ok' : 'failed'}`)
    await report(res.ok, res.ok ? tr('가져왔습니다') : tr('가져오지 못했습니다'), res.report && res.report.text)
  }

  /** Items for the 파일 menu. */
  function menuItems() {
    return [
      { label: tr('의미 모델 내보내기 (Ossie YAML)…'), click: guard(tr('의미 모델 내보내기'), exportModel) },
      { label: tr('의미 모델 가져오기 (Ossie YAML)…'), click: guard(tr('의미 모델 가져오기'), importModel) },
    ]
  }

  return { menuItems }
}

module.exports = { createInterchange }
