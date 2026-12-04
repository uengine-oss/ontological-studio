// HTML → PNG (1920×1080). node render.js <jobs.json>   jobs: [{ out, html, transparent }]
'use strict'
const path = require('path'); const fs = require('fs')
const { chromium } = require(path.resolve(__dirname, '..', '..', 'node_modules', 'playwright-core'))
;(async () => {
  const jobs = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'))
  const browser = await chromium.launch({ headless: true, executablePath: process.env.HOME + '/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome' })
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } })
  for (const j of jobs) {
    await page.setContent(j.html, { waitUntil: 'load' })
    await page.evaluate(() => document.fonts.ready)
    await page.screenshot({ path: j.out, omitBackground: !!j.transparent })
  }
  await browser.close()
  console.log(`rendered ${jobs.length}`)
})()
