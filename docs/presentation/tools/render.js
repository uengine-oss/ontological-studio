// 사용: node docs/presentation/tools/render.js [슬라이드id…]  → docs/presentation/tools/shots/NN-id.png
// playwright-core는 저장소 루트 node_modules에서 찾고, 브라우저는 CHROME_PATH 또는 playwright 기본값을 씁니다.
const path=require('path'); const ROOT=path.resolve(__dirname,'..');
const { chromium } = require(path.resolve(ROOT,'../../node_modules/playwright-core'));
const fs=require('fs'); const D=ROOT+'/source/project'; const ONLY=process.argv.slice(2);
const deck=JSON.parse(fs.readFileSync(D+'/deck.json')); let css=fs.readFileSync(D+'/deck.css','utf8').replaceAll('/_blob/cc7c13e1df851728336ba7c9db9671ca','file://'+ROOT+'/img/cover-bg.jpg');const FF=`@font-face{font-family:'Gmarket Sans TTF';src:url(file://${ROOT}/fonts/GmarketSansMedium.woff);font-weight:500}@font-face{font-family:'Gmarket Sans TTF';src:url(file://${ROOT}/fonts/GmarketSansBold.woff);font-weight:700}@font-face{font-family:Freesentation;src:url(file://${ROOT}/fonts/Freesentation-4Regular.woff2);font-weight:400}@font-face{font-family:Freesentation;src:url(file://${ROOT}/fonts/Freesentation-7Bold.woff2);font-weight:700}`;
const map={'/_blob/8e3f7ed71721fdff40641645d9bf3074':'img/01-studio-home.jpg','/_blob/0724a413dea565a8e7dbb8a4b826ddb4':'img/05-virtual-graph.jpg','/_blob/ae10cd52ac46f43ffcb763e263c6e931':'img/03-portal-fabric-query.jpg','/_blob/cc7c13e1df851728336ba7c9db9671ca':'img/cover-bg.jpg','/_blob/3a882647c595857359ab2b7e8d9d4c6d':'img/uengine-logo-s.png'};
(async()=>{
 const b=await chromium.launch(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{}); const p=await b.newPage({viewport:{width:1920,height:1080}});
 fs.mkdirSync(__dirname+'/shots',{recursive:true});
 for(const [i,id] of deck.order.entries()){ if(ONLY.length&&!ONLY.includes(id))continue;
  let s=fs.readFileSync(`${D}/slides/${id}.html`,'utf8');
  for(const k in map) s=s.replaceAll(k,'file://'+ROOT+'/'+map[k]);
  const html=`<!doctype html><html><head><meta charset=utf-8><link rel=stylesheet href="${deck.faces['noto-sans-kr'].href}"><link rel=stylesheet href="${deck.faces['jetbrains-mono'].href}"><style>body{margin:0}section{width:1920px;height:1080px;box-sizing:border-box;position:relative;overflow:hidden}aside{display:none}*{animation:none!important}${FF}${css}</style></head><body>${s}</body></html>`;
  fs.writeFileSync(__dirname+'/shots/p.html',html);
  await p.goto('file://'+__dirname+'/shots/p.html'); await p.waitForTimeout(700);
  const over=await p.evaluate(()=>{const sec=document.querySelector('section');const lim=sec.classList.contains('foot')?935:975;const r=[];
   for(const el of sec.querySelectorAll('*')){ if(el.closest('aside')||el.classList.contains('source')||['eyebrow','pg','logo','clogo','cd'].some(c=>el.classList.contains(c))||el.closest('svg')&&el.tagName!=='svg')continue; const bb=el.getBoundingClientRect(); if(bb.height&&bb.bottom>lim+1) r.push(el.tagName+'.'+el.className+':'+Math.round(bb.bottom)); if(bb.right>1826) r.push('R '+el.tagName+'.'+el.className+':'+Math.round(bb.right)); if(el.scrollWidth>el.clientWidth+2 && getComputedStyle(el).overflow!=='visible') r.push('scroll '+el.tagName);}
   return r.slice(0,6);});
  console.log(String(i+1).padStart(2), id, over.length?over.join(' | '):'ok');
  await p.screenshot({path:`${__dirname}/shots/${String(i+1).padStart(2,'0')}-${id}.png`});
 }
 await b.close();})();
