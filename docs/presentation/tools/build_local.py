# 사용: python3 docs/presentation/tools/build_local.py  → index.html, script.ko.md 재생성 (source/project 기준)
import json,re,html,os
OUT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))+'/'
D=OUT+'source/project'; deck=json.load(open(D+'/deck.json')); css=open(D+'/deck.css').read()
mp={'/_blob/8e3f7ed71721fdff40641645d9bf3074':'img/01-studio-home.jpg','/_blob/0724a413dea565a8e7dbb8a4b826ddb4':'img/05-virtual-graph.jpg','/_blob/ae10cd52ac46f43ffcb763e263c6e931':'img/03-portal-fabric-query.jpg','/_blob/cc7c13e1df851728336ba7c9db9671ca':'img/cover-bg.jpg','/_blob/3a882647c595857359ab2b7e8d9d4c6d':'img/uengine-logo-s.png'}
secs=[];md=['# Ontological Studio 소개 발표 — 대본','','시각자료: `docs/presentation/index.html`(브라우저로 열고 ←/→ 키로 이동, N 키로 대본 표시, F 키로 전체 화면). 온라인판: https://claude.ai/artifact/BSajjLWqEPHi9PGemvynti','',
'흐름: 시장의 흐름(제언) → 제품의 의도와 역할 → 주요 기능 → 활용 → 차별점 → 도입 전/후 비교 → 앞으로의 변화. 발표자 혼자 설명하는 형식이며, 예상 시간은 1분에 약 330자로 계산했습니다.','']
secname={v['start']:v['description'] for v in deck['sections'].values()}
total=0
for i,sid in enumerate(deck['order'],1):
    s=open(f'{D}/slides/{sid}.html').read()
    for k,v in mp.items(): s=s.replace(k,v)
    secs.append(s)
    m=re.search(r'<h[12][^>]*>(.*?)</h[12]>',s,re.S) or re.search(r'<p class="quote[^"]*">(.*?)</p>',s,re.S)
    t=html.unescape(re.sub(r'<[^>]+>',' ',m.group(1))); t=re.sub(r'\s+',' ',t).strip()
    note=html.unescape(re.search(r'<aside>(.*?)</aside>',s,re.S).group(1)).strip()
    if sid in secname: md+=[f'## {secname[sid]}','']
    n=len(note.replace(' ','')); sec_t=round(n/330*60); total+=sec_t
    md+=[f'### {i}. {t}  _(약 {sec_t//60}분 {sec_t%60:02d}초)_','']+[l for line in note.split('\n') for l in (line,'')]
md+=['---','',f'전체 예상 시간: 약 {total//60}분 {total%60:02d}초 (질의응답 제외)','','## 수치 출처','',
'- 시연 진행 순서·입력 문장·대응: `docs/presentation/demo-scenario.ko.md`',
'- 외부 조사 수치: `docs/blog-draft-why-ontology.ko.md` 출처 목록 [1]~[20]',
'- 공급망 장면의 데이터(SHP-03·SHP-02, Shenzhen Goldline PCB): 설치 시 함께 들어 있는 예제 온톨로지 「공급망 운영」',
'- 제품 구성·Platform 기능: `~/ontologic-platform/README.ko.md`, 고도화 항목: `docs/ontological-suite-improvement-directions.ko.md` §4.5',
'- 10억 건 1~10홉 질의: `docs/br-1b-load-build-nl-hops.ko.md` (2026-12-07)',
'- Neo4j Virtual Graph 비교: `docs/br-1b-neo4j-virtual-graph-vs-ontological.ko.md` (2026-12-09)',
'- 도입 전/후(MindsDB 대비) 11문항: `docs/br-nl-studio-improved-vs-mindsdb.ko.md` (2026-12-03~04)','']
open(OUT+'script.ko.md','w').write('\n'.join(md))
f=deck['faces']
CSS=css
for k,v in mp.items(): CSS=CSS.replace(k,v)
FF='@font-face{font-family:\'Gmarket Sans TTF\';src:url(fonts/GmarketSansMedium.woff);font-weight:500}@font-face{font-family:\'Gmarket Sans TTF\';src:url(fonts/GmarketSansBold.woff);font-weight:700}@font-face{font-family:Freesentation;src:url(fonts/Freesentation-4Regular.woff2);font-weight:400}@font-face{font-family:Freesentation;src:url(fonts/Freesentation-7Bold.woff2);font-weight:700}\n'
tpl=open(OUT+'index.html').read()
start=tpl.index('<div id="stage">')+len('<div id="stage">'); end=tpl.index('<div id="notes">')
tpl=tpl[:start]+'\n'+''.join(secs)+'\n</div>\n'+tpl[end:]
cs=tpl.index('aside{display:none}')+len('aside{display:none}'); ce=tpl.index('</style>')
tpl=tpl[:cs]+'\n#notes{position:fixed;left:0;right:0;bottom:0;max-height:38%;overflow:auto;background:rgba(11,20,34,.95);color:#E8EDF3;font:18px/1.6 \'Noto Sans KR\',sans-serif;padding:16px 32px;white-space:pre-wrap;display:none}\n#pg{position:fixed;right:16px;bottom:10px;color:#8A9BB3;font:14px sans-serif}\n'+FF+CSS+'\n'+tpl[ce:]
open(OUT+'index.html','w').write(tpl)
print(total//60, total%60, len(secs))
