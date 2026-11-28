// tmux 창 하나를 xterm.js 로 실시간 미러링하는 페이지. 녹화기(rec-term.mjs)가 이 페이지를 찍는다.
// usage: TMUX_SOCKET=<tmux -L 이름> node term-live.mjs [port=7700]   (AX School NVIDIA 실습판: 따로 둔 tmux 서버에 붙는다)   →  http://127.0.0.1:7700/?t=<tmux 대상>&title=<머리말>
// tmux 는 녹화와 상관없이 그대로 쓰고(send-keys), 이 페이지는 capture-pane 결과를 0.1초마다 덮어 그린다.
import http from 'node:http'; import fs from 'node:fs'; import { execFile } from 'node:child_process';
const port = +(process.argv[2] || 7700);
const NM = '/Users/uengine/uengine-platform/course-ai-planning/tools/render/node_modules/@xterm';
const files = { '/xterm.js': `${NM}/xterm/lib/xterm.js`, '/xterm.css': `${NM}/xterm/css/xterm.css`, '/u11.js': `${NM}/addon-unicode11/lib/addon-unicode11.js`,
  '/d2.ttf': '/Users/uengine/uengine-platform/course-ai-planning/speckit/tools/fonts/D2Coding.ttf', '/d2b.ttf': '/Users/uengine/uengine-platform/course-ai-planning/speckit/tools/fonts/D2CodingBold.ttf' };
const SOCK = process.env.TMUX_SOCKET ? ['-L', process.env.TMUX_SOCKET] : [];
const tmux = (...a) => new Promise((res, rej) => execFile('tmux', [...SOCK, ...a], { maxBuffer: 8 << 20 }, (e, o) => e ? rej(e) : res(o)));
async function snap(t) {
  const [text, info] = await Promise.all([tmux('capture-pane', '-p', '-e', '-t', t), tmux('display', '-p', '-t', t, '#{cursor_x},#{cursor_y},#{cursor_flag},#{pane_width},#{pane_height}')]);
  const [cx, cy, cf, w, h] = info.trim().split(',').map(Number);
  return { text, cx, cy, cf, w, h };
}
const PAGE = `<!doctype html><meta charset=utf-8><title>terminal</title><link rel=stylesheet href=/xterm.css>
<style>
@font-face{font-family:D2;src:url(/d2.ttf);font-weight:400}@font-face{font-family:D2;src:url(/d2b.ttf);font-weight:700}
html,body{margin:0;height:100%;background:#14171d;overflow:hidden}
#bar{height:34px;display:flex;align-items:center;gap:8px;padding:0 14px;background:#232833;color:#aeb6c4;font:600 14px -apple-system,"Apple SD Gothic Neo",sans-serif;border-bottom:1px solid #2e3440}
#bar i{width:12px;height:12px;border-radius:50%;display:inline-block}
#bar b{margin-left:10px;font-weight:600;color:#d7dce5}
#wrap{display:flex;justify-content:center;padding-top:8px}
.xterm .xterm-viewport{overflow:hidden!important;background:#14171d!important}
</style>
<div id=bar><i style=background:#ff5f57></i><i style=background:#febc2e></i><i style=background:#28c840></i><b id=title></b></div>
<div id=wrap><div id=t></div></div>
<script src=/xterm.js></script><script src=/u11.js></script>
<script>
const qs = new URLSearchParams(location.search), T = qs.get('t') || 'vp', FS = +(qs.get('fs') || 19);
document.getElementById('title').textContent = qs.get('title') || '';
let term, cols = 0, rows = 0, last = '';
function make(w, h) {
  if (term) term.dispose();
  term = new Terminal({ cols: w, rows: h, fontSize: FS, lineHeight: 1.12, allowProposedApi: true, scrollback: 0, cursorBlink: false,
    fontFamily: 'D2, Menlo, "Apple SD Gothic Neo", monospace', theme: { background: '#14171d', foreground: '#e6e8ec', cursor: '#e6e8ec' } });
  term.loadAddon(new Unicode11Addon.Unicode11Addon()); term.unicode.activeVersion = '11';
  term.open(document.getElementById('t')); cols = w; rows = h;
}
async function tick() {
  try {
    const s = await (await fetch('/snap?t=' + encodeURIComponent(T))).json();
    if (s.w !== cols || s.h !== rows) { make(s.w, s.h); last = ''; }
    const key = s.text + '|' + s.cx + ',' + s.cy + ',' + s.cf;
    if (key !== last) {
      last = key;
      const lines = s.text.replace(/\\n$/, '').split('\\n');
      let out = '\\x1b[?25l';
      for (let i = 0; i < rows; i++) out += '\\x1b[' + (i + 1) + ';1H\\x1b[0m' + (lines[i] || '') + '\\x1b[0m\\x1b[K';
      out += '\\x1b[' + (s.cy + 1) + ';' + (s.cx + 1) + 'H' + (s.cf ? '\\x1b[?25h' : '');
      term.write(out);
    }
  } catch (e) { /* tmux 가 잠깐 없을 때 */ }
  setTimeout(tick, 100);
}
Promise.all([document.fonts.load(FS + 'px D2'), document.fonts.load('bold ' + FS + 'px D2')]).finally(tick);
</script>`;
http.createServer(async (req, res) => {
  const u = new URL(req.url, 'http://x');
  if (files[u.pathname]) { res.writeHead(200, { 'content-type': u.pathname.endsWith('.css') ? 'text/css' : u.pathname.endsWith('.ttf') ? 'font/ttf' : 'text/javascript' }); return fs.createReadStream(files[u.pathname]).pipe(res); }
  if (u.pathname === '/snap') {
    try { const s = await snap(u.searchParams.get('t') || 'vp'); res.writeHead(200, { 'content-type': 'application/json' }); res.end(JSON.stringify(s)); }
    catch (e) { res.writeHead(500); res.end(String(e.message)); }
    return;
  }
  res.writeHead(200, { 'content-type': 'text/html; charset=utf-8' }); res.end(PAGE);
}).listen(port, '127.0.0.1', () => console.log(`term-live http://127.0.0.1:${port}/`));
