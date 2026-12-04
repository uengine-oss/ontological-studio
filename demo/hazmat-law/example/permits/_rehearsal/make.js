// 인허가증 견본(시연용 가상 문서) — HTML → PDF(글자 층 있음) + 같은 내용의 .txt
//   node make.js
// 서식은 위험물안전관리법 시행규칙 [별지 제24호서식], 화학물질관리법 시행규칙 [별지 제45호서식]의 항목을 따랐다. 회사·번호는 가상이다(example/seed.py 의 대장과 같은 값).
'use strict'
const path = require('path'); const fs = require('fs'); const { execFileSync } = require('child_process')
const { chromium } = require(path.resolve(__dirname, '..', '..', '..', '..', '..', 'node_modules', 'playwright-core'))
const css = `
@page { size: A4; margin: 18mm 16mm; }
body { font-family: 'NanumMyeongjo', 'Nanum Myeongjo', 'NanumGothic', serif; color: #111; font-size: 11.5pt; line-height: 1.55; }
.form { font-size: 9pt; color: #333; } h1 { text-align: center; font-size: 22pt; letter-spacing: 6px; margin: 14mm 0 9mm; }
table { width: 100%; border-collapse: collapse; } td, th { border: 1px solid #222; padding: 7px 9px; vertical-align: top; }
th { width: 30%; background: #f3f3f3; text-align: left; font-weight: 700; }
.issue { margin-top: 9mm; } .date { text-align: right; margin: 8mm 4mm 4mm; } .by { text-align: right; font-size: 17pt; font-weight: 700; letter-spacing: 3px; margin-right: 4mm; }
.seal { display: inline-block; border: 2px solid #b22; color: #b22; border-radius: 6px; padding: 2px 8px; font-size: 11pt; margin-left: 8px; letter-spacing: 0; }
.note { font-size: 9pt; color: #333; margin-top: 8mm; border-top: 1px solid #999; padding-top: 3mm; }
.sample { position: fixed; top: 0; right: 0; font-size: 9pt; color: #a33; border: 1px solid #a33; padding: 2px 8px; }
`
const page1 = `<div class="sample">견본 · 시연용 가상 문서</div>
<div class="form">■ 위험물안전관리법 시행규칙 [별지 제24호서식]</div>
<h1>위험물제조소등 완공검사합격확인증</h1>
<table>
<tr><th>① 완공검사연월일 및 번호</th><td>2019년 6월 28일 / 제 2019-0147 호</td></tr>
<tr><th>② 제조소등의 구분</th><td>저장소</td></tr>
<tr><th>③ 저장소 또는 취급소의 구분</th><td>옥외탱크저장소</td></tr>
<tr><th>④ 설치자 성명</th><td>한울케미칼 주식회사 (대표자 정해준)</td></tr>
<tr><th>⑥ 설치자 주소</th><td>충청남도 아산시 둔포면 아산밸리로 120</td></tr>
<tr><th>⑦ 설치장소</th><td>충청남도 아산시 둔포면 아산밸리로 120 (아산공장 원료 옥외탱크저장소)</td></tr>
<tr><th>⑧ 설치 허가 연월일 및 허가번호</th><td>2019년 4월 12일 / 제 HZ-2019-0032 호</td></tr>
<tr><th>⑨ 비고</th><td>허가품명: 제4류 제1석유류(비수용성) 톨루엔<br>허가량: 60,000리터 (지정수량의 300배)<br>시설내역: 옥외저장탱크 30,000리터 2기, 방유제 1식<br>위험물안전관리자: 한지우</td></tr>
</table>
<p class="issue">「위험물안전관리법 시행령」 제10조제2항에 따라 위험물제조소등의 완공검사합격확인증을 교부합니다.</p>
<p class="date">2019년 6월 28일</p>
<p class="by">아 산 소 방 서 장 <span class="seal">직인</span></p>
<div class="note">공지사항<br>1. 허가받은 내용 중 중요사항을 변경하고자 하는 때에는 사전에 변경허가를 받아야 합니다.<br>
2. 제조소등의 설치자는 위험물을 저장 또는 취급하기 전에 안전관리자를 선임하여야 하고, 선임한 때에는 14일 이내에 소방본부장 또는 소방서장에게 신고하여야 합니다.<br>
3. 제조소등의 용도를 폐지한 때에는 14일 이내에 시·도지사 또는 소방서장에게 폐지신고를 하여야 합니다.<br>
4. 완공검사합격확인증은 이 제조소등의 용도를 폐지할 때까지 보관하여야 합니다.</div>`
const page2 = `<div class="sample">견본 · 시연용 가상 문서</div>
<div class="form">■ 화학물질관리법 시행규칙 [별지 제45호서식]</div>
<h1>유해화학물질 사용업 허가증</h1>
<table>
<tr><th>허가번호</th><td>제 CH-2021-0412 호</td></tr>
<tr><th>상호(명칭)</th><td>한울케미칼 주식회사</td></tr>
<tr><th>성명(대표자)</th><td>정해준</td></tr>
<tr><th>주소(사업장)</th><td>충청남도 아산시 둔포면 아산밸리로 120 (아산공장)</td></tr>
<tr><th>영업의 구분</th><td>유해화학물질 사용업</td></tr>
<tr><th>취급시설 보유 여부</th><td>자가</td></tr>
<tr><th>취급품목명</th><td>톨루엔</td></tr>
<tr><th>최대보유량 합계 / 전체연간취급량</th><td>12톤 / 45톤</td></tr>
<tr><th>취급시설 현황</th><td>아산 세정 공정 취급시설 · 용량 8㎥ · 톨루엔</td></tr>
<tr><th>유해화학물질관리자</th><td>서다온 (단독)</td></tr>
<tr><th>화학사고예방관리계획서 제출 대상 여부</th><td>대상</td></tr>
<tr><th>허가 조건</th><td>취급시설의 정기검사를 기한 내에 받을 것. 취급품목·시설을 변경하려면 변경허가를 받거나 변경신고를 할 것.</td></tr>
</table>
<p class="issue">「화학물질관리법」 제28조제4항·제5항·제6항, 같은 법 시행규칙 제28조제1항 및 제29조제7항에 따라 유해화학물질 사용업 허가증을 발급합니다.</p>
<p class="date">2021년 3월 22일</p>
<p class="by">금 강 유 역 환 경 청 장 <span class="seal">직인</span></p>`
const docs = [['위험물제조소등_완공검사합격확인증_HZ-2019-0032', page1], ['유해화학물질_사용업_허가증_CH-2021-0412', page2]]
;(async () => {
  const browser = await chromium.launch({ headless: true, executablePath: process.env.HOME + '/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome' })
  const page = await browser.newPage()
  for (const [name, body] of docs) {
    await page.setContent(`<html><head><meta charset="utf-8"><style>${css}</style></head><body>${body}</body></html>`, { waitUntil: 'load' })
    await page.evaluate(() => document.fonts.ready)
    await page.pdf({ path: path.join(__dirname, name + '.pdf'), format: 'A4', printBackground: true })
    const txt = execFileSync('pdftotext', ['-layout', path.join(__dirname, name + '.pdf'), '-'], { encoding: 'utf8' })
    fs.writeFileSync(path.join(__dirname, name + '.txt'), txt.replace(/[ \t]+\n/g, '\n').replace(/\n{3,}/g, '\n\n').trim() + '\n')
    await page.screenshot({ path: path.join(__dirname, name + '.png'), fullPage: true })
  }
  await browser.close()
})()
