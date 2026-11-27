// 逐帧导出：页面渲染 canvas -> POST PNG -> 服务器落盘。
// 用法: node lab/video/frames.js <port> <htmlFile> <outDir> <t1,t2,...>
const http = require('http');
const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');

const port = Number(process.argv[2] || 8961);
const htmlFile = path.resolve(process.argv[3]);
const outDir = path.resolve(process.argv[4]);
const startIdx = Number(process.argv[5] || 0);

const CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const DATA = path.resolve(__dirname, '../../data/processed/video');
fs.mkdirSync(outDir, { recursive: true });

let done = false, saved = 0;
const logs = [];

const server = http.createServer((req, res) => {
  const u = req.url.split('?')[0];
  if (u === '/assets.json') {
    res.writeHead(200, { 'Content-Type': 'application/json' });
    fs.createReadStream(path.join(DATA, 'assets.json')).pipe(res);
    return;
  }
  if (u === '/voice/timeline.json') {
    res.writeHead(200, { 'Content-Type': 'application/json' });
    fs.createReadStream(path.join(DATA, 'voice', 'timeline.json')).pipe(res);
    return;
  }
  if (u === '/frame' && req.method === 'POST') {
    const t = new URL(req.url, 'http://x').searchParams.get('t');
    const f = path.join(outDir, 'f' + String(Math.round(t * 1000)).padStart(8, '0') + '.jpg');
    const ws = fs.createWriteStream(f);
    req.pipe(ws);
    ws.on('finish', () => { res.writeHead(200); res.end('ok'); saved++; });
    return;
  }
  if (u === '/log' && req.method === 'POST') {
    let b = '';
    req.on('data', c => b += c);
    req.on('end', () => { logs.push(b); res.writeHead(200); res.end('ok'); });
    return;
  }
  if (u === '/frames-done') {
    done = true; res.writeHead(200); res.end('ok'); return;
  }
  res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
  fs.createReadStream(htmlFile).pipe(res);
});

server.listen(port, '127.0.0.1', () => {
  const prof = path.join(require('os').tmpdir(), 'malfframes_' + Date.now());
  const url = 'http://127.0.0.1:' + port + '/' + path.basename(htmlFile) + '?mode=frames&fps=30&start=' + startIdx;
  const chrome = spawn(CHROME, [
    '--headless=new', '--disable-gpu', '--no-sandbox', '--hide-scrollbars',
    '--user-data-dir=' + prof, '--window-size=1920,1080', url
  ], { stdio: 'ignore' });
  const t0 = Date.now();
  const timer = setInterval(() => {
    if (done) {
      clearInterval(timer);
      console.log('[frames] 已保存 ' + saved + ' 张 -> ' + outDir);
      if (logs.length) console.log('[frames] 日志:\n' + logs.slice(0, 10).join('\n'));
      chrome.kill(); server.close(); process.exit(0);
    } else if ((Date.now() - t0) / 1000 > 180) {
      clearInterval(timer);
      console.error('[frames] 超时，已保存 ' + saved + ' 张');
      if (logs.length) console.error('[frames] 日志:\n' + logs.slice(0, 10).join('\n'));
      chrome.kill(); server.close(); process.exit(2);
    }
  }, 400);
});
