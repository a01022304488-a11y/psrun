// ==UserScript==
// @name         抖店上架 · 方案A（页面内 DOM 直填）
// @namespace    https://127.0.0.1:8761/
// @version      0.1.0
// @description  在抖店发品页内直接操作 DOM 上架，素材字节从本机 listing-hub 取，不需要 ego-browser / TaskSpace
// @match        https://fxg.jinritemai.com/ffa/g/*
// @grant        none
// @run-at       document-idle
// ==/UserScript==

(function () {
  'use strict';

  const HUB = 'http://127.0.0.1:8761';
  const S = { pid: 0, prep: null, busy: false };

  // ---------------- 基础 ----------------
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const norm = (s) => (s || '').replace(/\s+/g, ' ').trim();

  function panel() {
    let el = document.getElementById('dd-panel');
    if (el) return el;
    el = document.createElement('div');
    el.id = 'dd-panel';
    el.style.cssText = `
      position:fixed;right:14px;bottom:14px;width:340px;max-height:70vh;z-index:2147483000;
      background:#111827;color:#e5e7eb;border:1px solid #374151;border-radius:10px;
      font:12px/1.6 ui-monospace,Consolas,monospace;box-shadow:0 8px 32px rgba(0,0,0,.45);
      display:flex;flex-direction:column;overflow:hidden`;
    el.innerHTML = `
      <div style="padding:8px 10px;background:#1f2937;display:flex;align-items:center;gap:6px;cursor:move" id="dd-hd">
        <b style="font-size:12px">抖店上架</b>
        <span style="flex:1"></span>
        <span id="dd-st" style="color:#9ca3af">待准备</span>
        <button id="dd-min" style="background:none;border:0;color:#9ca3af;cursor:pointer">—</button>
      </div>
      <div style="padding:8px 10px;display:flex;gap:6px;align-items:center;border-bottom:1px solid #374151">
        <input id="dd-pid" placeholder="需求编号" style="width:88px;background:#0b1220;border:1px solid #374151;color:#e5e7eb;border-radius:6px;padding:3px 6px">
        <button id="dd-prep" class="dd-b">准备</button>
        <button id="dd-clear" class="dd-b" style="background:#374151">清日志</button>
      </div>
      <div style="padding:8px 10px;display:flex;flex-wrap:wrap;gap:6px;border-bottom:1px solid #374151">
        <button class="dd-b" data-act="main">主图5</button>
        <button class="dd-b" data-act="detail">详情全部</button>
        <button class="dd-b" data-act="t34">3:4 五张</button>
        <button class="dd-b" data-act="white">白底</button>
        <button class="dd-b" data-act="video">视频</button>
        <button class="dd-b" data-act="size">尺码备注</button>
        <button class="dd-b" data-act="sku">SKU 图</button>
      </div>
      <div id="dd-log" style="padding:6px 10px;overflow:auto;flex:1;white-space:pre-wrap;color:#cbd5e1"></div>`;
    document.body.appendChild(el);

    el.querySelectorAll('.dd-b').forEach((b) => {
      b.style.cssText += 'background:#2563eb;border:0;color:#fff;border-radius:6px;padding:4px 8px;cursor:pointer';
    });
    el.querySelector('#dd-min').onclick = () => {
      const body = [...el.children].slice(1);
      const hide = body[0].style.display !== 'none';
      body.forEach((c) => (c.style.display = hide ? 'none' : ''));
    };
    el.querySelector('#dd-clear').onclick = () => (el.querySelector('#dd-log').textContent = '');
    el.querySelector('#dd-prep').onclick = doPrepare;
    el.querySelectorAll('[data-act]').forEach((b) => (b.onclick = () => act(b.dataset.act)));
    drag(el, el.querySelector('#dd-hd'));
    return el;
  }

  function drag(el, hd) {
    let sx = 0, sy = 0, ox = 0, oy = 0, on = false;
    hd.onmousedown = (e) => {
      on = true; sx = e.clientX; sy = e.clientY;
      const r = el.getBoundingClientRect(); ox = r.left; oy = r.top;
      el.style.right = 'auto'; el.style.bottom = 'auto';
      el.style.left = ox + 'px'; el.style.top = oy + 'px';
    };
    document.addEventListener('mousemove', (e) => {
      if (!on) return;
      el.style.left = ox + e.clientX - sx + 'px';
      el.style.top = oy + e.clientY - sy + 'px';
    });
    document.addEventListener('mouseup', () => (on = false));
  }

  function log(msg, level = 'I') {
    const box = panel().querySelector('#dd-log');
    const t = new Date().toTimeString().slice(0, 8);
    const color = level === 'E' ? '#f87171' : level === 'W' ? '#fbbf24' : level === 'D' ? '#34d399' : '#cbd5e1';
    const line = document.createElement('div');
    line.style.color = color;
    line.textContent = `[${t}] ${msg}`;
    box.appendChild(line);
    box.scrollTop = box.scrollHeight;
    if (S.pid) {
      fetch(`${HUB}/api/listing/${S.pid}/log`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ msg, level }),
      }).catch(() => {});
    }
  }

  // ---------------- 素材字节 → File ----------------
  async function toFile(url, name) {
    const r = await fetch(HUB + url, { credentials: 'omit' });
    if (!r.ok) throw new Error(`${name} 取字节失败 HTTP ${r.status}`);
    const b = await r.blob();
    return new File([b], name, { type: b.type || (name.endsWith('.mp4') ? 'video/mp4' : 'image/jpeg') });
  }

  async function getFiles(items) {
    const out = [];
    for (const it of items) out.push(await toFile(it.url, it.name));
    return out;
  }

  /** 把 File[] 塞进 <input type=file> 并触发 React onChange */
  function inject(input, files) {
    const dt = new DataTransfer();
    files.forEach((f) => dt.items.add(f));
    input.files = dt.files;
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.dispatchEvent(new Event('change', { bubbles: true }));
    return input.files.length;
  }

  /** 找 file input：向上 12 层找含关键词的容器 */
  function findSlot(kws) {
    const ins = [...document.querySelectorAll('input[type=file]')];
    for (const inp of ins) {
      let p = inp, ctx = '';
      for (let k = 0; k < 12 && p; k++) {
        ctx = norm(p.innerText);
        if (ctx.length > 3) break;
        p = p.parentElement;
      }
      if (kws.some((k) => ctx.includes(k))) return inp;
    }
    return null;
  }

  async function waitUntil(fn, label, ms = 30000) {
    const t0 = Date.now();
    while (Date.now() - t0 < ms) {
      if (await fn()) return true;
      await sleep(800);
    }
    log(`${label} 超时 ${ms / 1000}s`, 'W');
    return false;
  }

  const countImg = (kw) => {
    const hits = [...document.querySelectorAll('div,section')].filter(
      (d) => norm(d.innerText).startsWith(kw)
    );
    if (!hits.length) return 0;
    const scope = hits[0].parentElement || hits[0];
    return scope.querySelectorAll('img').length;
  };

  // ---------------- 动作 ----------------
  async function doPrepare() {
    const pid = +panel().querySelector('#dd-pid').value.trim();
    if (!pid) return log('先填需求编号', 'E');
    S.pid = pid;
    panel().querySelector('#dd-st').textContent = '准备中…';
    try {
      const d = await (await fetch(`${HUB}/api/listing/${pid}/prepare`)).json();
      if (!d.ok) { log('准备失败：' + d.msg, 'E'); return; }
      S.prep = d;
      const f = d.files;
      log(`准备 OK ${d.project.stall}-${d.project.style_no}`, 'D');
      log(`主图 ${f.main.length} / 详情 ${f.detail.length} / 3:4 ${f.t34.length} / SKU ${f.sku.length}`);
      if (d.missing.length) log('缺料：' + d.missing.join('、'), 'W');
      panel().querySelector('#dd-st').textContent = '就绪';
      try { localStorage.setItem('dd_pid', String(pid)); } catch (e) {}
    } catch (e) {
      log('连不上本机服务 8761：' + e.message, 'E');
      panel().querySelector('#dd-st').textContent = '服务未启动';
    }
  }

  async function act(kind) {
    if (S.busy) return log('正在执行，等这一步结束', 'W');
    if (!S.prep) return log('先点「准备」', 'E');
    S.busy = true;
    try {
      if (kind === 'main') await upMain();
      else if (kind === 'detail') await upDetail();
      else if (kind === 't34') await upT34();
      else if (kind === 'white') await upWhite();
      else if (kind === 'video') await upVideo();
      else if (kind === 'size') await upSize();
      else if (kind === 'sku') await upSku();
    } catch (e) {
      log(`${kind} 失败：${e.message}`, 'E');
    } finally {
      S.busy = false;
    }
  }

  async function upMain() {
    const items = S.prep.files.main;
    if (!items.length) return log('没有主图', 'E');
    const slot = findSlot(['上传主图', '商品正面图']);
    if (!slot) return log('主图槽未找到（页面还没渲染完？）', 'E');
    log(`传主图 ${items.length} 张…`);
    const files = await getFiles(items);
    const n = inject(slot, files);
    log(`已注入 ${n} 个文件`, 'D');
    await waitUntil(() => countImg('商品主图') >= 5, '主图出现 5 张', 40000);
    log(`主图区域 img = ${countImg('商品主图')}`, 'D');
  }

  async function upDetail() {
    const items = S.prep.files.detail;
    if (!items.length) return log('没有详情图', 'E');
    const slot = findSlot(['上传图片', '商品详情', '详情图片', '商品描述']);
    if (!slot) return log('详情槽未找到', 'E');
    const BATCH = 8;
    log(`传详情 ${items.length} 张，每批 ${BATCH}`);
    for (let i = 0; i < items.length; i += BATCH) {
      const part = items.slice(i, i + BATCH);
      const files = await getFiles(part);
      inject(slot, files);
      log(`  ${i + 1}-${i + part.length} → ${part[0].name}…`);
      await sleep(1200 + Math.random() * 1800);
    }
    log('详情上传完成', 'D');
  }

  async function upT34() {
    const items = S.prep.files.t34;
    if (!items.length) return log('没有 3:4 图', 'E');
    const slot = findSlot(['上传辅助图', '3:4', '视频图']);
    if (!slot) return log('3:4 槽未找到', 'E');
    log(`传 3:4 ${items.length} 张…`);
    const n = inject(slot, await getFiles(items));
    log(`已注入 ${n} 个`, 'D');
  }

  async function upWhite() {
    const w = S.prep.files.white;
    if (!w) return log('没有白底图', 'E');
    const slot = findSlot(['白底', '透明图']);
    if (!slot) return log('白底槽未找到', 'E');
    inject(slot, await getFiles([w]));
    log('白底已注入', 'D');
  }

  async function upVideo() {
    const v = S.prep.files.video;
    if (!v) return log('没有视频（素材目录缺 视频.mp4）', 'E');
    const slot = findSlot(['主图视频', '上传视频']);
    if (!slot) return log('视频槽未找到', 'E');
    inject(slot, await getFiles([v]));
    log('视频已注入，平台转码需等待', 'D');
  }

  async function upSize() {
    const s = S.prep.files.size_img;
    if (!s) return log('没识别到尺码备注图', 'E');
    const slot = findSlot(['尺码备注', '尺码表备注']);
    if (!slot) return log('尺码备注槽未找到', 'E');
    inject(slot, await getFiles([s]));
    log(`尺码备注已注入 ${s.name}`, 'D');
  }

  async function upSku() {
    const list = S.prep.files.sku;
    if (!list.length) return log('没有 SKU 图', 'E');
    const tl = findSlot(['规格图', '颜色图']);
    if (!tl) return log('规格图槽未找到', 'E');
    log(`SKU 图 ${list.length} 张，逐色注入…`);
    for (const s of list) {
      inject(tl, await getFiles([s]));
      log(`  ${s.color}`);
      await sleep(900);
    }
    log('SKU 图完成', 'D');
  }

  // ---------------- 启动 ----------------
  const boot = () => {
    if (!/\/ffa\/g\/(create|edit)/.test(location.pathname)) return;
    const p = panel();
    const saved = localStorage.getItem('dd_pid');
    if (saved) p.querySelector('#dd-pid').value = saved;
    log('面板已就绪；填需求编号 → 准备 → 逐个上传验证');
  };

  if (document.readyState === 'complete' || document.readyState === 'interactive') setTimeout(boot, 1200);
  else window.addEventListener('load', () => setTimeout(boot, 1200));
})();
