// 编程软件和猫猫盒子之间的小进程：编程软件按 stdio 起它，它把每条消息原样转给盒子的 /mcp。
// 盒子关着、重启都不影响这条连接，编程软件就不用重启。盒子没开时：工具列表用上次记下的，
// 派活回一句「盒子没开」；盒子回来以后发一次 tools/list_changed，让编程软件重新列工具。
// 这里不写任何工具说明：都从盒子来，所以升级盒子不用换这个脚本，也不用重装进编程软件。
'use strict';
const fs = require('fs');
const http = require('http');
const path = require('path');
const readline = require('readline');

// 参数：<编程助手名字> [盒子地址]，可选 --cache <目录>。名字用位置参数：PowerShell 调 npm 装的 claude / codex
// 外壳时会吃掉命令里的 --，带 -- 的参数会被它们当成自己的选项。
const pos = [];
const opt = {};
for (let i = 2; i < process.argv.length; i++) {
  const a = process.argv[i];
  if (a.startsWith('--') && i + 1 < process.argv.length) { opt[a.slice(2)] = process.argv[++i]; } else { pos.push(a); }
}

const station = pos[0] || '';
const core = new URL(pos[1] || 'http://127.0.0.1:8878');
const cacheDir = opt.cache || path.join(__dirname, 'cache');
const cacheFile = path.join(cacheDir, Buffer.from(station, 'utf8').toString('hex') + '.json');
const CALL_MS = 130000;      // 盒子的 wait_for_update 最多挂 100 秒，留够余量
const SHORT_MS = 15000;
// 从没连上过盒子、手上也没有它给的那句话时才用：中英各一句
const CLOSED = '猫猫盒子没开：打开后再说一遍，不用重启编程软件。 / agentboxbox isn\'t open. Open it and ask again; no need to restart your coding app.';

let cache = {};
try { cache = JSON.parse(fs.readFileSync(cacheFile, 'utf8')) || {}; } catch (e) { cache = {}; }

function saveCache() {
  try {
    fs.mkdirSync(cacheDir, { recursive: true });
    fs.writeFileSync(cacheFile + '.tmp', JSON.stringify(cache));
    fs.renameSync(cacheFile + '.tmp', cacheFile);
  } catch (e) { /* 记不下来只是下次离线时少一份工具列表 */ }
}

function send(obj) { process.stdout.write(JSON.stringify(obj) + '\n'); }

function post(msg, ms, sid) {
  return new Promise((resolve, reject) => {
    const body = Buffer.from(JSON.stringify(msg), 'utf8');
    const headers = { 'Content-Type': 'application/json', 'Content-Length': body.length };
    if (sid) headers['Mcp-Session-Id'] = sid;
    const req = http.request({ hostname: core.hostname, port: core.port, method: 'POST', headers,
      path: '/mcp?station=' + encodeURIComponent(station) }, (res) => {
      const parts = [];
      res.on('data', (c) => parts.push(c));
      res.on('end', () => {
        const text = Buffer.concat(parts).toString('utf8');
        try {
          resolve({ sid: res.headers['mcp-session-id'], body: text ? JSON.parse(text) : null });
        } catch (e) { reject(e); }
      });
      res.on('error', reject);
    });
    req.setTimeout(ms, () => req.destroy(new Error('timeout')));
    req.on('error', reject);
    req.end(body);
  });
}

let sid = '';
let linked = false;          // 断过一次就重新握手：盒子重启后才知道这是编程软件连上来的、是哪一家
let clientInit = null;
let handshake = null;
let listedOffline = false;

function ensureLinked() {
  if (linked) return Promise.resolve();
  if (!handshake) {
    const params = clientInit || { protocolVersion: '2025-06-18', capabilities: {}, clientInfo: { name: 'boxbox-bridge' } };
    handshake = post({ jsonrpc: '2.0', id: 'bridge-init', method: 'initialize', params }, SHORT_MS)
      .then((r) => {
        sid = r.sid || sid;
        if (r.body && r.body.result) { cache.init = r.body.result; saveCache(); }
        return post({ jsonrpc: '2.0', method: 'notifications/initialized' }, SHORT_MS, sid);
      })
      .then(() => { linked = true; })
      .finally(() => { handshake = null; });
  }
  return handshake;
}

function closedText() {
  const meta = (cache.init && cache.init._meta) || {};
  return meta['boxbox/offline'] || CLOSED;
}

function offlineReply(msg) {
  const base = { jsonrpc: '2.0', id: msg.id };
  if (msg.method === 'ping') return Object.assign(base, { result: {} });
  if (msg.method === 'tools/list') { listedOffline = true; return Object.assign(base, { result: { tools: cache.tools || [] } }); }
  if (msg.method === 'prompts/list') return Object.assign(base, { result: { prompts: cache.prompts || [] } });
  if (msg.method === 'tools/call') {
    return Object.assign(base, { result: { isError: true, content: [{ type: 'text', text: closedText() }] } });
  }
  return Object.assign(base, { error: { code: -32000, message: closedText() } });
}

function initReply(msg) {
  const base = cache.init || { capabilities: { tools: {} }, serverInfo: { name: 'boxbox', version: '0' } };
  const caps = Object.assign({}, base.capabilities);
  caps.tools = Object.assign({}, caps.tools, { listChanged: true });   // 盒子回来时要能叫编程软件重新列工具
  const pv = (msg.params && msg.params.protocolVersion) || base.protocolVersion || '2025-06-18';
  return { jsonrpc: '2.0', id: msg.id, result: Object.assign({}, base, { protocolVersion: pv, capabilities: caps }) };
}

async function onMessage(msg) {
  if (msg.method === 'initialize') {
    clientInit = msg.params || {};
    try { await ensureLinked(); } catch (e) { linked = false; }
    send(initReply(msg));
    return;
  }
  if (msg.id === undefined || msg.id === null) {             // 通知：连着就转，没连着丢掉
    if (linked && msg.method !== 'notifications/initialized') post(msg, SHORT_MS, sid).catch(() => {});
    return;
  }
  let r;
  try {
    await ensureLinked();
    r = await post(msg, CALL_MS, sid);
  } catch (e) {
    linked = false;
    send(offlineReply(msg));
    return;
  }
  const out = r.body || { jsonrpc: '2.0', id: msg.id, result: {} };
  if (out.result && msg.method === 'tools/list') { cache.tools = out.result.tools || []; listedOffline = false; saveCache(); }
  if (out.result && msg.method === 'prompts/list') { cache.prompts = out.result.prompts || []; saveCache(); }
  send(out);
  if (listedOffline) { listedOffline = false; send({ jsonrpc: '2.0', method: 'notifications/tools/list_changed' }); }
}

const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
rl.on('line', (line) => {
  const s = line.trim();
  if (!s) return;
  let msg;
  try { msg = JSON.parse(s); } catch (e) { return; }
  if (msg && typeof msg === 'object' && !Array.isArray(msg)) onMessage(msg);
});
rl.on('close', () => process.exit(0));
