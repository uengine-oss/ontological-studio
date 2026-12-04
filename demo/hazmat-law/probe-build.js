// 확인용: 구축 탭의 상태(세션·사이드바·칩·업로드·파일 보기·초안)를 살핀다 — 찍지 않는다. 끝나면 데이터 폴더를 복사본으로 되돌릴 것.
//   DEMO_USER_DATA=<폴더> bash run.sh probe-build.js [--draft]
'use strict'
const path = require('path')
const fs = require('fs')
const { Rec, sleep, log } = require('./lib')
;(async () => {
  const rec = new Rec('_probe-build')
  let tab = null
  try {
    const { shell } = await rec.launchStudio(process.env.DEMO_USER_DATA)
    log('hello', await shell.locator('#hello-proj').innerText().catch(() => '?'))
    tab = await rec.openCard('온톨로지 구축', 'view=build', { show: false })
    log('url', tab.url())
    await sleep(3000)
    await rec.shot(tab, 'p1-build')
    const st = () => tab.evaluate(async () => ({
      sessions: await fetch('/api/sessions').then((r) => r.json()).catch((e) => String(e)),
      rehandle: !!document.querySelector('.sidebar-rehandle'),
      sidebarNew: !!document.querySelector('.sidebar-new'),
      chips: [...document.querySelectorAll('.datasource-chip')].map((e) => e.innerText),
      upload: [...document.querySelectorAll('.build-upload-chip')].length,
      status: document.querySelector('[data-brief-status]')?.dataset.briefStatus,
      inputs: [...document.querySelectorAll('input[type=file]')].map((i) => [i.multiple, i.accept, !!i.closest('.build-upload-zone')]),
    }))
    log('state0', JSON.stringify(await st()).slice(0, 1500))
    // 새 대화
    await tab.locator('.sidebar-rehandle').click()
    await sleep(1000)
    await rec.shot(tab, 'p2-sidebar')
    log('sidebar html', (await tab.locator('aside, .sidebar').first().innerText().catch(() => '?')).slice(0, 800))
    await tab.locator('.sidebar-new').click()
    await sleep(1500)
    await tab.locator('.sidebar-toggle').click().catch(() => {})
    await sleep(1000)
    log('state1', JSON.stringify(await st()).slice(0, 1500))
    const files = []
    const base = path.join(process.env.HOME, 'hoseo/법규')
    for (const d of fs.readdirSync(base).sort().filter((d) => fs.statSync(path.join(base, d)).isDirectory())) for (const f of fs.readdirSync(path.join(base, d)).sort()) if (f.endsWith('.txt')) files.push(path.join(base, d, f))
    log('files', files.length)
    await tab.locator('input[type=file]').first().setInputFiles(files)
    const t0 = Date.now()
    while (Date.now() - t0 < 60000 && (await tab.locator('.build-upload-chip').count()) < 19) await sleep(300)
    log('chips after', (Date.now() - t0) / 1000, await tab.locator('.build-upload-chip').count())
    await sleep(1500)
    await rec.shot(tab, 'p3-uploaded')
    log('state2', JSON.stringify(await st()).slice(0, 1500))
    log('toasts', JSON.stringify(await tab.locator('.toast, [class*=toast]').allInnerTexts()))
    await tab.locator('.sidebar-rehandle').click()
    await sleep(1000)
    const label = tab.locator('.file-panel-label')
    log('labels', JSON.stringify(await label.allInnerTexts()), await tab.locator('.file-panel-item').count())
    await rec.shot(tab, 'p4-files')
    if (await label.count() && !(await tab.locator('.file-panel-item').count())) await label.first().click()
    await sleep(500)
    log('items', JSON.stringify(await tab.locator('.file-panel-item').allInnerTexts()))
    await tab.locator('.file-panel-item', { hasText: '위험물안전관리법.txt' }).first().click()
    await tab.locator('.fv-dialog').waitFor({ timeout: 15000 })
    await sleep(1500)
    await rec.shot(tab, 'p5-viewer')
    log('viewer classes', JSON.stringify(await tab.evaluate(() => [...document.querySelectorAll('.fv-dialog [class]')].slice(0, 40).map((e) => e.className))))
    log('viewer text', (await tab.locator('.fv-dialog').innerText()).slice(0, 900))
    await tab.locator('.fv-close').click()
    await sleep(500)
    await tab.locator('.sidebar-toggle').click().catch(() => {})
    await sleep(800)
    log('state3', JSON.stringify(await st()).slice(0, 600))
    await rec.shot(tab, 'p6-back')
    if (process.argv.includes('--draft')) {
      for (const c of await tab.locator('.datasource-chip').all()) { await c.click(); await sleep(600) }
      await sleep(1000)
      log('schema chips', JSON.stringify(await tab.locator('.datasource-schema-chip').allInnerTexts()))
      await rec.shot(tab, 'p7-selected')
      await tab.locator('.btn-step-next').click(); await sleep(800)
      await rec.shot(tab, 'p8-step2')
      await tab.locator('.build-brief-input').fill('위험물 관리 법률'); await sleep(500)
      await tab.locator('.btn-step-next').click(); await sleep(1500)
      const d0 = Date.now()
      let last = ''
      while (Date.now() - d0 < 420000) {
        const s = await tab.locator('[data-brief-status]').getAttribute('data-brief-status')
        if (s !== last) { log('brief status', s, (Date.now() - d0) / 1000); last = s }
        if (s === 'ready' || s === 'error') break
        await sleep(1000)
      }
      await sleep(1000)
      await rec.shot(tab, 'p9-draft')
      log('form', (await tab.locator('.build-brief-form').innerText()).slice(0, 3000))
      log('gq values', JSON.stringify(await tab.evaluate(() => [...document.querySelectorAll('.golden-question-item input')].map((i) => i.value))))
    }
  } catch (e) { console.error(e); if (tab) await rec.shot(tab, 'FAIL'); process.exitCode = 1 } finally { await rec.close() }
})()
