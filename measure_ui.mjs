/* 画面の寸法を実際に測る。依存ゼロ（Node 26 の組み込み WebSocket と
   インストール済みの Chrome だけ）。

       node measure_ui.mjs            # preview.py を自分で起こして測る
       node measure_ui.mjs http://localhost:8777
       node measure_ui.mjs --json     # 数値だけ出す

   なぜ要るか:
     check_site.py はファイルの中身を見る検査で、「画面のどこに何px で
     出るか」は見られない。そのため 2026-12-08 に「uufinds のスマホの
     実測どおり」と7項目を通したまま、catalog.html のヘッダーが 390px で
     422.5px（画面の 51%）を占め、header 全体が sticky なのでスクロール
     しても半分覆われたままで、同時に見える商品カードが3〜4枚しか無い、
     という状態を3日間見落とした。CSS の文字列は実測値どおりでも、
     折り返しと貼り付きの結果は測らないと分からない。

   Chrome が無ければ「測れない」と言って exit 0 で終わる（CI で落とさない）。
   寸法の約束を破ったときだけ exit 1。 */

import { spawn, spawnSync } from 'node:child_process';
import { existsSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const JSON_ONLY = process.argv.includes('--json');
const ARG_URL = process.argv.slice(2).find(a => a.startsWith('http'));

/* ── Chrome を見つける ── */
function findChrome() {
  if (process.env.CHROME && existsSync(process.env.CHROME)) return process.env.CHROME;
  const cand = [
    'C:/Program Files/Google/Chrome/Application/chrome.exe',
    'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
    process.env.LOCALAPPDATA + '/Google/Chrome/Application/chrome.exe',
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser',
  ].filter(Boolean);
  return cand.find(p => { try { return existsSync(p); } catch { return false; } }) || null;
}

/* ── 最小の CDP ── */
class Page {
  constructor(t) {
    this.t = t; this.id = 0; this.pending = new Map(); this.seen = [];
    this.ready = new Promise((res, rej) => {
      this.ws = new WebSocket(t.webSocketDebuggerUrl);
      this.ws.onopen = res;
      this.ws.onerror = e => rej(new Error('ws: ' + e.message));
      this.ws.onmessage = m => {
        const msg = JSON.parse(m.data);
        if (msg.id === undefined) { this.seen.push(msg.method); return; }
        const p = this.pending.get(msg.id);
        if (!p) return;
        this.pending.delete(msg.id);
        msg.error ? p.rej(new Error(JSON.stringify(msg.error))) : p.res(msg.result);
      };
    });
  }
  async send(method, params = {}) {
    await this.ready;
    const id = ++this.id;
    return new Promise((res, rej) => {
      this.pending.set(id, { res, rej });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  async viewport(w, h, mobile) {
    await this.send('Emulation.setDeviceMetricsOverride',
      { width: w, height: h, deviceScaleFactor: 2, mobile });
  }
  async goto(url) {
    await this.send('Page.enable');
    await this.send('Runtime.enable');
    this.seen.length = 0;
    await this.send('Page.navigate', { url });
    for (let i = 0; i < 300; i++) {
      if (this.seen.includes('Page.loadEventFired')) break;
      await new Promise(r => setTimeout(r, 100));
    }
  }
  async eval(expr) {
    const r = await this.send('Runtime.evaluate',
      { expression: expr, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) {
      throw new Error('page: ' + (r.exceptionDetails.exception?.description
        || r.exceptionDetails.text));
    }
    return r.result.value;
  }
  async waitFor(expr, ms = 40000) {
    const t0 = Date.now();
    for (;;) {
      if (await this.eval('!!(' + expr + ')')) return;
      if (Date.now() - t0 > ms) throw new Error('timeout: ' + expr);
      await new Promise(r => setTimeout(r, 120));
    }
  }
  close() { try { this.ws.close(); } catch {} }
}

/* ── 判定 ── */
const fails = [];
const say = (okk, name, got) => {
  if (!okk) fails.push(name + '（' + got + '）');
  if (!JSON_ONLY) console.log('  ' + (okk ? 'OK  ' : 'NG  ') + name + ' : ' + got);
};

/* 画面の上に貼り付いている高さと、同時に見えるカードの枚数。
   「貼り付き」は position:fixed/sticky で top<=0 の要素の下端の最大。 */
const PROBE = `(() => {
  const stuck = [...document.querySelectorAll('body *')].filter(e => {
    const c = getComputedStyle(e);
    return c.position === 'sticky' || c.position === 'fixed';
  }).map(e => {
    const r = e.getBoundingClientRect();
    return { name: e.tagName.toLowerCase() + (e.id ? '#' + e.id : ''),
             h: +r.height.toFixed(1), top: +r.top.toFixed(1) };
  }).filter(x => x.h > 0 && x.top <= 0.5);
  const cover = stuck.reduce((m, x) => Math.max(m, x.top + x.h), 0);
  const cards = [...document.querySelectorAll('.card')].map(c => c.getBoundingClientRect());
  const fb = document.getElementById('filt-btn');
  const fab = document.getElementById('tabbar-fab');
  const tb = document.getElementById('tabbar');
  const tbr = tb ? tb.getBoundingClientRect() : null;
  const g = document.getElementById('grid') || document.querySelector('.grid');
  const gc = g ? getComputedStyle(g) : null;
  const c0 = document.querySelectorAll('.card')[0];
  const c1 = document.querySelectorAll('.card')[1];
  const r0 = c0 ? c0.getBoundingClientRect() : null;
  const r1 = c1 ? c1.getBoundingClientRect() : null;
  return {
    fabBtn: fab ? getComputedStyle(fab).display : 'none',
    tabbar: tbr ? { h: +tbr.height.toFixed(1), top: +tbr.top.toFixed(1),
                    bottom: +tbr.bottom.toFixed(1) } : null,
    cardW: r0 ? +r0.width.toFixed(1) : null,
    cardL: r0 ? +r0.left.toFixed(1) : null,
    colGap: (r0 && r1 && r1.left > r0.left) ? +(r1.left - r0.right).toFixed(1) : null,
    gridPad: gc ? gc.paddingLeft : null,
    vw: innerWidth, vh: innerHeight,
    stuck, cover: +cover.toFixed(1),
    visible: cards.filter(r => r.bottom > cover && r.top < innerHeight).length,
    overflowX: document.documentElement.scrollWidth - innerWidth,
    filtBtn: fb ? getComputedStyle(fb).display : 'none',
  };
})()`;

async function main() {
  const chrome = findChrome();
  if (!chrome) {
    console.log('Chrome が見つからないので測れない（CHROME= で場所を渡せる）');
    return 0;
  }
  let base = ARG_URL, server = null;
  const port = 8899;
  if (!base) {
    base = 'http://localhost:' + port;
    server = spawn('python', ['preview.py', String(port)],
      { stdio: 'ignore', detached: false });
    for (let i = 0; i < 60; i++) {
      try { if ((await fetch(base + '/catalog')).ok) break; } catch {}
      await new Promise(r => setTimeout(r, 250));
    }
  }
  const prof = mkdtempSync(join(tmpdir(), 'pandora-ui-'));
  const cport = 9411;
  const proc = spawn(chrome, ['--headless=new', '--disable-gpu', '--no-first-run',
    '--no-default-browser-check', '--remote-debugging-port=' + cport,
    '--user-data-dir=' + prof, 'about:blank'], { stdio: 'ignore' });
  const open = async url => {
    const r = await fetch('http://127.0.0.1:' + cport + '/json/new?' +
      encodeURIComponent(url), { method: 'PUT' });
    return new Page(await r.json());
  };
  try {
    for (let i = 0; i < 60; i++) {
      try { await fetch('http://127.0.0.1:' + cport + '/json/version'); break; } catch {}
      await new Promise(r => setTimeout(r, 250));
    }
    const out = {};

    /* 1) /catalog をスマホで。ここが 2026-12-11 に直した面。
          uufinds は 110px（ヘッダー70 + タブ1行40）。モードと 帯/すべて の
          1行を足しているので PANDORA は 165px になる。200px を上限にする。 */
    {
      const p = await open('about:blank');
      await p.viewport(390, 844, true);
      await p.goto(base + '/catalog');
      await p.waitFor("document.querySelectorAll('#grid .card').length>0");
      const m = out.catalog390 = await p.eval(PROBE);
      /* 2026-12-15 に uufinds を実測し直した: 貼り付くのは 64px だけ。
         PANDORA は枠線1pxを足して 65px。200px/28% は 12-11 の値で、
         いまは素通りしてしまうので実測に合わせて締める。 */
      say(m.cover <= 70, '/catalog 390px の貼り付き高が 70px 以下（uufinds は 64px）',
        m.cover + 'px');
      say(m.cover / m.vh < 0.09, '  画面に対する割合が 9% 未満',
        (m.cover / m.vh * 100).toFixed(0) + '%');
      /* 一番上では帯（畳んだ見出し 82px）が行を取ることがあるので、
         枚数の約束はスクロール中の方で見る。ここでは「最初のカードが
         画面の中に入っている」を見る。直す前は grid の開始が 432.5px
         だった（画面の 51%）。 */
      const gridTop = await p.eval(`(()=>{scrollTo(0,0);
        return +document.querySelector('#grid').getBoundingClientRect().top.toFixed(1);})()`);
      say(gridTop > 0 && gridTop <= 70,
        '  商品がヘッダーの真下から始まる（uufinds は y=64・直す前は 217）',
        gridTop + 'px');
      /* 枚数は既定の並びでは測らない。品質優先は毎回ランダム順（_r）で、
         畳んだ帯（見出し 82px）が一番上の画面に何本来るかが毎回変わる。
         同じ落とし穴に 2026-12-11 の午前にも落ちた（BUILD.md の
         「並び順に依存する検査」）。枚数は下の「すべて」表示で測る。 */
      say(m.overflowX <= 0, '  横にはみ出さない', m.overflowX + 'px');
      /* 2026-12-15: ヘッダーの絞り込みボタンは出さなくなった。開く口は
         下タブバーの中央の丸（uufinds の .nut-tabbar の中央と同じ形）。 */
      say(m.filtBtn === 'none', '  ヘッダーの絞り込みボタンは出さない', m.filtBtn);
      say(m.fabBtn !== 'none', '  下タブの中央から絞り込みを開ける', m.fabBtn);
      /* 下タブバーは画面の下。生成ページでは nav{top:0} に負けて上に出ていた
         ことがある（2026-12-15 に実測で発見）。 */
      say(!!m.tabbar && Math.abs(m.tabbar.bottom - m.vh) < 1.5,
        '  下タブバーが画面の下にある',
        m.tabbar ? ('下端 ' + m.tabbar.bottom + ' / 画面 ' + m.vh) : '無し');
      say(!!m.tabbar && Math.abs(m.tabbar.h - 50) < 1.5,
        '  下タブバーの高さ 50px（uufinds の実測）',
        m.tabbar ? m.tabbar.h + 'px' : '無し');
      /* カードの寸法。uufinds は 外側16px・間20px でカード 169px。 */
      say(m.cardL !== null && Math.abs(m.cardL - 16) < 1.5,
        '  カードの左端が 16px（uufinds の外側余白）', m.cardL + 'px');
      say(m.colGap !== null && Math.abs(m.colGap - 20) < 1.5,
        '  列の間が 20px', m.colGap + 'px');
      say(m.cardW !== null && Math.abs(m.cardW - 169) < 2,
        '  カード幅 169px', m.cardW + 'px');

      /* スクロールしても貼り付き高が変わらない（header 全体が sticky だと
         ここで一気に増える） */
      const s = out.catalogScroll = await p.eval(`(async()=>{
        const o=[];for(const y of [0,400,1200,2400]){scrollTo(0,y);
        await new Promise(r=>setTimeout(r,200));
        const m=${PROBE};o.push({y,cover:m.cover,visible:m.visible});}return o;})()`);
      const worst = Math.max(...s.map(x => x.cover));
      say(worst <= 70, '  スクロール中もずっと 70px 以下', worst + 'px');
      say(s.every(x => x.cover === s[0].cover),
        '  貼り付き高はどの位置でも同じ',
        JSON.stringify(s.map(x => x.cover)));

      /* 引き出しを開いても貼り付き高が増えない（position:fixed の約束） */
      const sh = out.sheet = await p.eval(`(async()=>{
        const hh=()=>+document.querySelector('header').getBoundingClientRect()
                       .height.toFixed(1);
        scrollTo(0,0);await new Promise(r=>setTimeout(r,150));
        const before=hh();
        document.getElementById('filt-btn').click();
        await new Promise(r=>setTimeout(r,250));
        const rest=document.getElementById('bar-rest');
        const r=rest.getBoundingClientRect();
        const el=document.elementFromPoint(r.x+r.width/2,r.y+20);
        return {before,after:hh(),開いた:rest.classList.contains('open'),
          位置:getComputedStyle(rest).position,
          下から:+(innerHeight-r.bottom).toFixed(1),
          覆いの上:!!(el&&rest.contains(el))};})()`);
      say(sh.開いた, '  絞り込みが開く', String(sh.開いた));
      say(sh.位置 === 'fixed', '  引き出しは position:fixed', sh.位置);
      say(sh.after === sh.before, '  開いても header の高さが増えない',
        sh.before + ' → ' + sh.after);
      say(sh.下から === 0, '  引き出しは画面の下端に貼り付く', sh.下から + 'px');
      say(sh.覆いの上, '  引き出しが覆いの上に出る', String(sh.覆いの上));
      p.close();
    }

    /* 1b) 枚数の実測。「すべて」表示（帯を畳まない）に固定して測る。
           直す前は貼り付きが 422.5px あったので、どこでも3〜4枚だった。 */
    {
      const p = await open('about:blank');
      await p.viewport(390, 844, true);
      await p.goto(base + '/catalog');
      await p.eval("localStorage.setItem('pdra_view','flat')");
      await p.goto(base + '/catalog');
      await p.waitFor("document.querySelectorAll('#grid .card').length>0");
      await p.waitFor("document.getElementById('bar-rest')!==null");
      const m = out.flat390 = await p.eval(
        `(()=>{scrollTo(0,0);const o=${PROBE};
          o.view=document.querySelector('.view.on')?
            document.querySelector('.view.on').textContent:'?';return o;})()`);
      say(m.view === 'すべて', '「すべて」表示に固定できた', m.view);
      /* 枚数は約束にしない。カードの高さが商品ごとに変わる（QC枚数と
         重さの行は有る物と無い物がある）ので、画面に入る枚数は母集合次第。
         約束は寸法の方（貼り付き165px・並びの開始217px）。ここは参考値。 */
      const series = out.flatScroll = await p.eval(`(async()=>{
        const o=[];for(const y of [0,400,1200,2400]){scrollTo(0,y);
        await new Promise(r=>setTimeout(r,200));o.push(${PROBE}.visible);}
        scrollTo(0,0);return o;})()`);
      if (!JSON_ONLY) {
        console.log('  --  参考: 画面に入る商品カード（y=0/400/1200/2400） : '
          + JSON.stringify(series)
          + ' 枚。直す前は貼り付きが 422.5px で [4,4,4,3] だった');
      }
      say(m.cover <= 200, '  「すべて」表示でも貼り付きは 200px 以下', m.cover + 'px');
      p.close();
    }

    /* 2) /catalog を PC で。絞り込みボタンと覆いは出さない */
    {
      const p = await open('about:blank');
      await p.viewport(1440, 900, false);
      await p.goto(base + '/catalog');
      await p.waitFor("document.querySelectorAll('#grid .card').length>0");
      const m = out.catalog1440 = await p.eval(PROBE);
      say(m.filtBtn === 'none', '/catalog 1440px では絞り込みボタンを出さない', m.filtBtn);
      say(m.overflowX <= 0, '  横にはみ出さない', m.overflowX + 'px');
      const cols = await p.eval(
        "getComputedStyle(document.querySelector('#grid')).gridTemplateColumns.split(' ').length");
      say(cols === 5, '  固定5列（uufinds の実測）', cols + '列');
      p.close();
    }

    /* 4) 帯（モデル別のまとめ）。2026-12-12 の利用者の指摘2つ。
            「帯は絞り込みをしていない状態で表示しないでください」
            「スマホでは商品のモデルが横幅足りずに表示しきれていないため、
              どのモデルか判別できません」
          直す前の実測（390px）は .model-band-name の幅が 0〜20.4px で、
          「XLシリーズ+その他」が丸ごと消え「Air Max」が切れていた。
          check_site.py は CSS の文字列しか見られないので、幅はここで測る。 */
    {
      const p = await open('about:blank');
      await p.viewport(390, 844, true);
      /* 1b) が同じプロファイルの localStorage を 'flat' にしているので戻す */
      await p.goto(base + '/catalog');
      await p.eval("localStorage.setItem('pdra_view','groups')");

      await p.goto(base + '/catalog');
      await p.waitFor("document.querySelectorAll('#grid .card').length>0");
      const u = out.band390plain = await p.eval(`(()=>{
        const v=document.getElementById('views');
        const on=document.querySelector('.view.on');
        return {bands:document.querySelectorAll('#grid .model-group').length,
                view:on?on.textContent:'なし',
                viewsDisplay:v?getComputedStyle(v).display:'なし',
                note:(document.getElementById('band-note')||{}).textContent};})()`);
      say(u.bands === 0, '絞り込んでいない /catalog に帯は1本も出ない', u.bands + '本');
      say(u.viewsDisplay === 'none', '  カード/帯 のトグルも出さない', u.viewsDisplay);
      say(u.note === '', '  畳んだ内訳も出さない', JSON.stringify(u.note));

      await p.goto(base + '/catalog?cat=SNEAKERS');
      await p.waitFor("document.querySelectorAll('#grid .model-group').length>0");
      const f = out.band390 = await p.eval(`(()=>{
        const v=document.getElementById('views');
        const on=document.querySelector('.view.on');
        const gs=[...document.querySelectorAll('#grid .model-group')].slice(0,12);
        const names=gs.map(g=>{
          const n=g.querySelector('.model-band-name'),r=n.getBoundingClientRect();
          return {t:n.textContent,w:+r.width.toFixed(1),
                  cut:n.scrollWidth>n.clientWidth+1,
                  h:+g.querySelector('.model-band-header')
                      .getBoundingClientRect().height.toFixed(1)};});
        return {bands:gs.length,view:on?on.textContent:'なし',
                viewsDisplay:v?getComputedStyle(v).display:'なし',names,
                overflowX:document.documentElement.scrollWidth-innerWidth};})()`);
      say(f.view === '帯', 'スニーカーに絞ったとき 帯 が選ばれている', f.view);
      say(f.bands > 0, '  帯が出る', f.bands + '本');
      say(f.viewsDisplay !== 'none', '  カード/帯 のトグルも出る', f.viewsDisplay);
      const narrow = f.names.filter(n => n.w < 110);
      say(narrow.length === 0, '  モデル名に 110px 以上の幅が渡る（直す前は 0〜20.4px）',
        narrow.length ? JSON.stringify(narrow)
                      : Math.min(...f.names.map(n => n.w)) + '〜'
                        + Math.max(...f.names.map(n => n.w)) + 'px');
      const cut = f.names.filter(n => n.cut);
      say(cut.length === 0, '  モデル名が切れていない',
        cut.length ? cut.map(n => n.t).join('・') : f.names.map(n => n.t).join('・'));
      say(Math.max(...f.names.map(n => n.h)) <= 90,
        '  見出しの高さは 90px 以下（2段にしても増やさない。直す前は 82px）',
        Math.max(...f.names.map(n => n.h)) + 'px');
      say(f.overflowX <= 0, '  横にはみ出さない', f.overflowX + 'px');
      /* 「未分類」の帯。2026-12-12 の利用者の指示「シリーズ分けされて
         いないスニーカーは帯表示に切り替えた際に浮いてしまいます。
         新たに未分類という帯を作成し、一番下に表示してください」。 */
      const r = out.rest390 = await p.eval(`(async()=>{
        const kids=[...document.getElementById('grid').children];
        const last=kids[kids.length-1];
        const rest=document.querySelector('.model-group-rest');
        const before=document.querySelectorAll('#grid .card').length;
        const t0=performance.now();
        if(rest)rest.querySelector('.model-band-header').click();
        const ms=performance.now()-t0;
        await new Promise(x=>setTimeout(x,300));
        return {
          loose:kids.filter(e=>e.classList.contains('card')).length,
          isLast:!!(rest&&last===rest),
          name:rest?rest.querySelector('.model-band-name').textContent:'なし',
          count:rest?rest.querySelector('.bb-count').textContent:'なし',
          thumb:rest?!!rest.querySelector('.model-band-thumb'):null,
          tag:rest?!!rest.querySelector('.tag'):null,
          batchBtns:rest?rest.querySelectorAll('.model-batch-btn').length:-1,
          hdrH:rest?+rest.querySelector('.model-band-header')
                      .getBoundingClientRect().height.toFixed(1):0,
          before,after:document.querySelectorAll('#grid .card').length,ms:+ms.toFixed(1)};})()`);
      say(r.loose === 0, '  シリーズの無い商品が裸のカードで浮いていない',
        r.loose + '枚');
      say(r.isLast, '  「未分類」の帯が一番下にある', r.name + '・' + r.count);
      say(!r.thumb && !r.tag && r.batchBtns === 0,
        '  「未分類」にはサムネもブランドタグもバッチも出さない',
        'サムネ' + r.thumb + '/タグ' + r.tag + '/バッチ' + r.batchBtns);
      say(r.hdrH > 0 && r.hdrH <= 90, '  「未分類」の見出しも 90px 以下',
        r.hdrH + 'px');
      /* 中のカードは開いたときに作る。未分類を足してタイルが 1,290→10 に
         なり、48件ずつの無限スクロールが効かなくなったので、先に全部
         作ると最初の描画で 709〜1,281枚のカードを組むことになる。 */
      say(r.before === 0, '  帯の中のカードは開くまで作らない', r.before + '枚');
      say(r.after > 100, '  開くと作られる', r.after + '枚');
      say(r.ms < 400, '  開くのにかかる時間', r.ms + 'ms');
      p.close();
    }

    /* 4c) シリーズに入る商品の方が少ないカテゴリは畳まない。
           Tシャツは 2,985件のうちシリーズに入るのが6件しかないので、
           畳むと「帯1本 + 未分類2,979件」になって商品が1つも見えない。 */
    {
      const p = await open('about:blank');
      await p.viewport(390, 844, true);
      await p.goto(base + '/catalog?cat=T-SHIRTS');
      await p.waitFor("document.querySelectorAll('#grid > *').length>0");
      const m = out.tshirt390 = await p.eval(`(()=>{
        const on=document.querySelector('.view.on');
        return {view:on?on.textContent:'なし',
                bands:document.querySelectorAll('#grid .model-group').length,
                cards:document.querySelectorAll('#grid > .card').length,
                note:(document.getElementById('band-note')||{}).textContent};})()`);
      say(m.view === '帯', 'Tシャツでも 帯 が選ばれている', m.view);
      say(m.bands === 0, '  それでも帯は1本も出ない（未分類も作らない）',
        m.bands + '本');
      say(m.cards > 0, '  ふつうのカードが並ぶ', m.cards + '枚');
      say(m.note === '', '  畳んだ内訳も出さない', JSON.stringify(m.note));
      p.close();
    }

    /* 4b) PC の帯は寸法を1つも変えていない。1440px の実測（2026-12-12）は
           見出し 84.5px・サムネ 90px・モデル名 705.1px で、直す前と同じ。 */
    {
      const p = await open('about:blank');
      await p.viewport(1440, 900, false);
      await p.goto(base + '/catalog?cat=SNEAKERS');
      await p.waitFor("document.querySelectorAll('#grid .model-group').length>0");
      const m = out.band1440 = await p.eval(`(()=>{
        const g=document.querySelector('#grid .model-group');
        const h=g.querySelector('.model-band-header');
        const n=g.querySelector('.model-band-name');
        const t=g.querySelector('.model-band-thumb');
        /* 同じ段かは上端ではなく「中心」で見る。モデル名は line-height:1 で
           14px、バッジは 21.5px なので、同じ行に中央揃えで並んでいても
           上端は 3.7px ずれる（最初この判定で空振りした） */
        const c=e=>{const r=e.getBoundingClientRect();return r.y+r.height/2;};
        return {hdr:+h.getBoundingClientRect().height.toFixed(1),
                name:+n.getBoundingClientRect().width.toFixed(1),
                thumb:t?+t.getBoundingClientRect().width.toFixed(1):0,
                段ずれ:+Math.abs(c(n)-c(g.querySelector('.model-band-meta')))
                          .toFixed(1)};})()`);
      say(m.hdr > 80 && m.hdr < 90, '/catalog 1440px の帯の見出しは 84.5px のまま',
        m.hdr + 'px');
      say(m.thumb === 90, '  サムネイルは 90px のまま', m.thumb + 'px');
      say(m.name > 600, '  モデル名の幅は 600px 超', m.name + 'px');
      say(m.段ずれ < 2, '  PC は1段のまま（モデル名とバッジの中心が揃う）',
        m.段ずれ + 'px のずれ');
      p.close();
    }

    /* 3) トップと生成ページ。こちらは 2026-12-08 から 71px のまま */
    for (const [path, label] of [['/', 'トップ'], ['/category/SNEAKERS', '生成ページ']]) {
      const p = await open('about:blank');
      await p.viewport(390, 844, true);
      await p.goto(base + path);
      await p.waitFor("document.querySelectorAll('.card').length>0");
      const m = out['m' + path] = await p.eval(PROBE);
      say(m.cover <= 80, label + ' 390px の貼り付き高が 80px 以下（70px のヘッダー）',
        m.cover + 'px');
      say(m.overflowX <= 0, '  横にはみ出さない', m.overflowX + 'px');
      p.close();
    }

    /* 5) 一覧のカードから商品ページへ行けること（2026-12-13）。
          それまで /catalog と / のカードは <div> で、中のリンクは Oopbuy と
          QC の2本（どちらも外部）だけだった。19,217枚の商品ページが
          サイトの導線から参照されておらず、カードを押しても何も起きない。
          生成ページのカードは最初からリンクなので、同じ見た目のカードが
          場所によって押せたり押せなかったりしていた。 */
    /* 2026-12-16: スマホのホームからは平らな一覧を畳んだ（uufinds の
       ホームにも無い）ので、トップの #grid は PC 幅でしか描かれない。
       スマホのホームの札は下の 7c で別に測る。 */
    for (const [path, label, vw, vh, mob] of
         [['/catalog', '一覧', 390, 844, true], ['/', 'トップ', 1440, 900, false]]) {
      const p = await open('about:blank');
      await p.viewport(vw, vh, mob);
      await p.goto(base + path);
      await p.waitFor("document.querySelectorAll('#grid .card').length>0");
      /* 商品ページの一覧（data/product-pages.json）が届くのを待つ。
         products.json の方が20倍重いのでふつうは先に届いている。 */
      await p.waitFor("PAGE_IDS && PAGE_IDS.size>0", 20000);
      await new Promise(r => setTimeout(r, 400));
      const c = await p.eval(`(()=>{
        const cards=[...document.querySelectorAll('#grid .card')];
        const ph=cards.filter(c=>c.querySelector('a.card-ph[href^="/products/"]')).length;
        const ti=cards.filter(c=>c.querySelector('.card-title a[href^="/products/"]')).length;
        const a=cards[0].querySelector('a.card-ph');
        return {n:cards.length, ph, ti, href:a?a.getAttribute('href'):'',
          ids:PAGE_IDS.size,
          /* 写真のリンクの当たり判定。押せる大きさか */
          w:a?Math.round(a.getBoundingClientRect().width):0,
          h:a?Math.round(a.getBoundingClientRect().height):0};})()`);
      say(c.ph >= c.n * 0.85, label + ' のカードの写真が商品ページへのリンク',
        c.ph + '/' + c.n + '枚');
      say(c.ti === c.ph, '  題名も同じ数だけリンク', c.ti + '枚');
      say(/^\/products\/\d+$/.test(c.href), '  行き先は /products/<id>', c.href);
      say(c.w >= 100 && c.h >= 100, '  写真の当たり判定', c.w + '×' + c.h + 'px');
      say(c.ids > 18000, '  ページの一覧を読んでいる', c.ids.toLocaleString() + '件');
      /* 本当に開けるか（404 を作っていないか） */
      const res = await fetch(base + c.href);
      say(res.ok, '  その先が開く', res.status);
      /* ブランドのバッジはリンクの中にあるが、押しても移らずに絞り込む。
         ここは最小DOMでは見られない（querySelector が null を返すため）。 */
      const b = await p.eval(`(async()=>{const u0=location.href;
        const bb=document.querySelector('#grid .card .brb');
        if(!bb)return {moved:null};
        bb.click();await new Promise(r=>setTimeout(r,600));
        return {moved:location.href!==u0, picked:[...selBrands].join(',')};})()`);
      say(b.moved === false, '  バッジを押しても移らない', String(b.moved));
      say(!!b.picked, '  そのブランドで絞られる', b.picked);
      p.close();
    }

    /* 6) 本物のブラウザで、日本語の検索が当たること（2026-12-13）。
          test_ui.js は最小DOMで getFiltered を直接呼ぶので、
          検索窓 → oninput → applyFilters → 件数表示 の配線は見られない。 */
    {
      const p = await open('about:blank');
      await p.viewport(390, 844, true);
      await p.goto(base + '/catalog');
      await p.waitFor("document.querySelectorAll('#grid > *').length>0");
      const hit = await p.eval(`(async()=>{
        const s=document.getElementById('catalog-search');
        const cnt=()=>+document.getElementById('count').textContent.replace(/[^0-9]/g,'');
        const o={};
        for(const q of ['ナイキ','NIKE','ダンク','ジョーダン','シュプリーム','黒',
                        'エッセンシャルズ','ルイヴィトン','スニーカー','ないき']){
          s.value=q;s.dispatchEvent(new Event('input',{bubbles:true}));
          await new Promise(r=>setTimeout(r,450));
          o[q]=cnt();}
        /* 1打ごとの重さ。IME で打っている途中もこれが毎回走る */
        s.value='';s.dispatchEvent(new Event('input',{bubbles:true}));
        await new Promise(r=>setTimeout(r,300));
        const ms=[];
        for(const st of ['ナ','ナイ','ナイキ']){
          const t0=performance.now();
          s.value=st;s.dispatchEvent(new Event('input',{bubbles:true}));
          ms.push(+(performance.now()-t0).toFixed(1));
          await new Promise(r=>setTimeout(r,250));}
        o._ms=ms;
        return o;})()`);
      const zero = Object.entries(hit).filter(([k, v]) => k[0] !== '_' && !v).map(([k]) => k);
      say(zero.length === 0, '日本語で検索して0件になる言葉が無い', zero.join(',') || 'なし');
      say(hit['ナイキ'] === hit['NIKE'], '  ナイキ と NIKE が同じ件数',
        hit['ナイキ'] + ' / ' + hit['NIKE']);
      say(hit['ないき'] === hit['NIKE'], '  ひらがなでも同じ', hit['ないき']);
      say(hit['ダンク'] > 200, '  ダンク（model も探すので DUNK の題名より多い）', hit['ダンク']);
      say(hit['スニーカー'] > 2000, '  日本語のカテゴリ名でも引ける', hit['スニーカー']);
      /* 打鍵の途中で 0 に落ちないこと。前方一致が効いていれば落ちない */
      say(Math.max(...hit._ms) < 150, '  1打ごとの重さ', hit._ms.join(' / ') + ' ms');
      p.close();
    }

    /* 7) 横に送れる列の端が薄くなること（2026-12-13）。
          .chips は overflow-x:auto だが scrollbar-width:none でつまみを
          消してあるので、1440px の PC でカテゴリ20本のうち7本（759px分）が
          画面の外に居ることに気づけなかった。 */
    /* スマホはここに入れない。2026-12-15 にカテゴリをヘッダーから出して
       絞り込みシートの中へ移し、シートの中では折り返す（縦に開く箱の中で
       横に送らせると指の動きがぶつかり、全部のカテゴリも見えない）ので、
       端の薄さは PC だけの話になった。スマホ側は次の塊で別に測る。 */
    for (const [w, h, mob, label] of [[1440, 900, false, 'PC']]) {
      const p = await open('about:blank');
      await p.viewport(w, h, mob);
      await p.goto(base + '/catalog');
      await p.waitFor("document.querySelectorAll('#chips .chip').length>0");
      await new Promise(r => setTimeout(r, 400));
      const r = await p.eval(`(async()=>{
        const el=document.getElementById('chips');
        const mask=()=>getComputedStyle(el).maskImage||getComputedStyle(el).webkitMaskImage;
        const hidden=el.scrollWidth-el.clientWidth;
        const atStart={right:el.classList.contains('sc-right'),
                       left:el.classList.contains('sc-left'),mask:mask()};
        el.scrollLeft=el.scrollWidth;
        el.dispatchEvent(new Event('scroll'));
        await new Promise(r=>setTimeout(r,120));
        const atEnd={right:el.classList.contains('sc-right'),
                     left:el.classList.contains('sc-left')};
        el.scrollLeft=0;el.dispatchEvent(new Event('scroll'));
        await new Promise(r=>setTimeout(r,120));
        return {hidden, n:el.querySelectorAll('.chip').length, atStart, atEnd,
          見えている:[...el.querySelectorAll('.chip')]
            .filter(c=>c.getBoundingClientRect().right<=el.getBoundingClientRect().right+1).length};})()`);
      say(r.hidden > 0, label + ' のカテゴリ列は横に送れる（' + r.n + '本中 '
        + r.見えている + '本が見えている）', r.hidden + 'px が外');
      say(r.atStart.right === true, '  先頭では右端が薄い（まだ続く）', String(r.atStart.right));
      say(r.atStart.left === false, '  先頭では左端は薄くしない', String(r.atStart.left));
      say(/gradient/.test(r.atStart.mask || ''), '  実際に mask が効いている',
        (r.atStart.mask || 'なし').slice(0, 40));
      say(r.atEnd.right === false, '  末尾まで送ると右端の薄さが消える', String(r.atEnd.right));
      say(r.atEnd.left === true, '  末尾では左端が薄い（戻れる）', String(r.atEnd.left));
      p.close();
    }

    /* 7b) スマホのカテゴリは絞り込みシートの中で折り返し、全部見える。 */
    {
      const p = await open('about:blank');
      await p.viewport(390, 844, true);
      await p.goto(base + '/catalog');
      await p.waitFor("document.querySelectorAll('#chips .chip').length>0");
      await new Promise(r => setTimeout(r, 400));
      const r = await p.eval(`(async()=>{
        const el=document.getElementById('chips');
        /* 「ヘッダーに居ない」を closest('header') で見てはいけない。
           #bar-rest は .bar の中、つまり DOM では <header> の子孫のままで、
           開いたときに position:fixed でシートになるだけ。実際に見るべきは
           「閉じている間は場所を取らない」こと。 */
        const closedH=+el.getBoundingClientRect().height.toFixed(1);
        document.getElementById('tabbar-fab').click();
        await new Promise(r=>setTimeout(r,350));
        const rest=document.getElementById('bar-rest');
        const inSheet=rest.contains(el);
        const box=el.getBoundingClientRect();
        const chips=[...el.querySelectorAll('.chip')];
        const seen=chips.filter(c=>{const b=c.getBoundingClientRect();
          return b.right<=box.right+1 && b.left>=box.left-1;}).length;
        const zb=+getComputedStyle(rest).zIndex;
        const zt=+getComputedStyle(document.getElementById('tabbar')).zIndex;
        return {closedH,inSheet,n:chips.length,seen,
                wrap:getComputedStyle(el).flexWrap,zb,zt};})()`);
      say(r.closedH === 0, 'スマホ: 閉じている間カテゴリは場所を取らない',
        r.closedH + 'px');
      say(r.inSheet === true, '  絞り込みシートの中に入っている', String(r.inSheet));
      say(r.wrap === 'wrap', '  シートの中では折り返す', r.wrap);
      say(r.seen === r.n, '  カテゴリが全部見える（' + r.n + '本）',
        r.seen + '/' + r.n + '本');
      say(r.zb > r.zt, '  シートは下タブバーより前に出る',
        'シート ' + r.zb + ' / タブ ' + r.zt);
      p.close();
    }

    /* 7c) スマホのホームを uufinds のホーム（/qcfinds）に合わせたこと
          （2026-12-16）。向こうを 390x844 で描いて測った値:
            h1 y=88 36/40（2行80px）/ 検索 y=192 h=64 / 帯 y=304 320x178 /
            近道 y=530 h=88（丸60）/ 1本目の見出し y=666 20px /
            1本目のレール y=718 カード154x222・間16・外側16 / 節の間 48 /
            貼り付くのは上64と下50だけ。 */
    {
      const p = await open('about:blank');
      await p.viewport(390, 844, true);
      await p.goto(base + '/');
      await p.waitFor("document.querySelectorAll('.rcard').length>0", 30000);
      await new Promise(r => setTimeout(r, 600));
      const r = await p.eval(`(()=>{
        const n=s=>{const e=document.querySelector(s);if(!e)return null;
          const b=e.getBoundingClientRect();const c=getComputedStyle(e);
          return {y:Math.round(b.top+scrollY),h:+b.height.toFixed(1),
            w:+b.width.toFixed(1),l:+b.left.toFixed(1),
            fs:c.fontSize,lh:c.lineHeight,pos:c.position};};
        const cards=[...document.querySelectorAll('.rail-track .rcard')];
        const c0=cards[0].getBoundingClientRect(),c1=cards[1].getBoundingClientRect();
        const secs=[...document.querySelectorAll('.rail')].map(e=>{
          const b=e.getBoundingClientRect();return Math.round(b.top+scrollY);});
        const gaps=[];
        for(let i=1;i<secs.length;i++){
          const prev=document.querySelectorAll('.rail')[i-1].getBoundingClientRect();
          gaps.push(Math.round(secs[i]-(prev.top+scrollY+prev.height)));}
        const hq=[...document.querySelectorAll('.hq-i')].map(e=>{
          const b=e.getBoundingClientRect();return [+b.width.toFixed(1),+b.height.toFixed(1)];});
        const ico=n('.hq-ico');
        const bans=[...document.querySelectorAll('.hb-card')].map(e=>
          +e.getBoundingClientRect().left.toFixed(1));
        const stuck=[...document.querySelectorAll('body *')].filter(e=>{
          const c=getComputedStyle(e);if(!/fixed|sticky/.test(c.position))return false;
          const b=e.getBoundingClientRect();return b.height>4&&b.width>30;})
          .map(e=>e.tagName.toLowerCase()+'.'+String(e.className||'').trim().split(/\\s+/)[0]);
        const vis=s=>{const e=document.querySelector(s);
          return !!e&&getComputedStyle(e).display!=='none';};
        const linked=cards.filter(c=>/^\\/products\\//.test(c.getAttribute('href')||'')).length;
        return {h1:n('.hero-title'), search:n('.hero-search-bar'),
          ban:n('.hb-card'), banL:bans.slice(0,2), hq:hq, ico:ico,
          head:n('.rail-h2'), track:n('.rail-track'),
          card:{w:+c0.width.toFixed(1),h:+c0.height.toFixed(1),l:+c0.left.toFixed(1)},
          step:+(c1.left-c0.left).toFixed(1), n:cards.length, linked,
          rails:secs.length, gaps:[...new Set(gaps)],
          stuck:stuck, browse:vis('.browse'), grid:vis('#grid'),
          docH:Math.round(document.documentElement.scrollHeight),
          overflowX:Math.max(0,document.documentElement.scrollWidth-390)};})()`);
      const near = (a, b, t) => a !== null && Math.abs(a - b) <= (t || 1.5);
      say(near(r.h1.y, 88, 2) && near(r.h1.h, 80, 2),
        'ホーム: 見出しが uufinds と同じ位置と高さ（y=88 / 2行80px）',
        'y=' + r.h1.y + ' h=' + r.h1.h);
      say(r.h1.fs === '36px' && r.h1.lh === '40px',
        '  字は 36px / 行送り 40px（直す前は 46.8px で「入れ／る」と割れていた）',
        r.h1.fs + ' / ' + r.h1.lh);
      say(near(r.search.y, 192, 2) && near(r.search.h, 64),
        '  検索の丸が y=192・高さ64', 'y=' + r.search.y + ' h=' + r.search.h);
      say(near(r.ban.y, 304, 2) && near(r.ban.w, 320) && near(r.ban.h, 178),
        '  帯が y=304・320x178', 'y=' + r.ban.y + ' ' + r.ban.w + 'x' + r.ban.h);
      say(r.banL.length > 1 && near(r.banL[1] - r.banL[0], 336),
        '  次の帯が 38px 覗く（送れることが見える）',
        '2枚目の左 ' + r.banL[1]);
      say(r.hq.length === 4 && r.hq.every(x => near(x[0], 80) && near(x[1], 88, 2)),
        '  近道の丸が4つ・80x88', JSON.stringify(r.hq[0] || []));
      say(near(r.ico.w, 60) && near(r.ico.h, 60),
        '  丸は 60x60', r.ico.w + 'x' + r.ico.h);
      say(r.ico.pos !== 'sticky' && !r.stuck.some(x => x.indexOf('hq') >= 0),
        '  近道は貼り付かない（<nav> は nav{position:sticky} を拾う）',
        r.stuck.join(' '));
      say(near(r.head.y, 666, 4) && r.head.fs === '20px',
        '  1本目の見出しが y=666・20px', 'y=' + r.head.y + ' ' + r.head.fs);
      say(near(r.track.y, 718, 4), '  1本目のレールが y=718', 'y=' + r.track.y);
      say(near(r.card.w, 154) && near(r.card.h, 222, 2),
        '  札が 154x222', r.card.w + 'x' + r.card.h);
      say(near(r.card.l, 16) && near(r.step, 170),
        '  外側16px・間16px（2枚入って3枚目が覗く）',
        '左' + r.card.l + ' 送り' + r.step);
      say(r.gaps.length === 1 && near(r.gaps[0], 48),
        '  節の間はどこも 48px', JSON.stringify(r.gaps));
      say(r.linked === r.n, '  札はすべて商品ページへ行く',
        r.linked + '/' + r.n + '枚');
      say(r.browse === false && r.grid === false,
        '  絞り込みと平らな一覧は出さない（uufinds のホームにも無い）',
        '絞り込み=' + r.browse + ' 一覧=' + r.grid);
      say(r.overflowX <= 0, '  横にはみ出さない', r.overflowX + 'px');
      say(r.docH < 844 * 9, '  全体の高さ（直す前は 11,136px = 13.2画面）',
        r.docH + 'px = ' + (r.docH / 844).toFixed(1) + '画面');
      p.close();
    }

        /* 8) 出品の消えた商品を外したこと、価格の出ないカード、
          嘘のレート、ヒーローの死んだ数字（2026-12-13 の UX 監査）。 */
    for (const path of ['/catalog', '/']) {
      const p = await open('about:blank');
      await p.viewport(1440, 900, false);
      await p.goto(base + path);
      await p.waitFor("document.querySelectorAll('.card').length>20");
      await new Promise(r => setTimeout(r, 400));
      const r = await p.eval(`(()=>{
        const na=[...document.querySelectorAll('.card-price-na')];
        const cs=na[0]?getComputedStyle(na[0]):null;
        return {na:na.length,
          nums:document.querySelectorAll('.card-num').length,
          bodies:document.querySelectorAll('.card-body').length,
          txt:na[0]?na[0].textContent:'', col:cs?cs.color:''};})()`);
      // 価格の行が消えるとボタンが上に詰まり、カードだけ高さが変わる
      say(r.nums === r.bodies, path + ' カードはどれも価格の行を持つ',
          r.nums + ' / ' + r.bodies + ' 枚');
      /* 2026-12-15: この2件は「先頭の48〜60枚に価格未取得のカードが出た回」
         だけ走っていた。並びは毎回ランダムで、価格未取得は 415/19,779 件
         （2%）しかないので、走らない回がある —— 件数が 108 と 106 の間で
         揺れ、黙って減る。それはこのリポジトリが一番嫌う形なので、
         出なかったことを1行で言わせて件数を固定する。 */
      if (r.na) {
        say(r.txt.includes('未取得'), path + ' 価格が取れていないカードは理由を書く', r.txt);
        say(!!r.col && r.col !== 'rgb(0, 0, 0)', path + ' その文字は控えめな配色', r.col);
      } else {
        say(true, path + ' 価格が取れていないカードは理由を書く',
            'この回は先頭に出なかった（並びがランダム・対象は 415/19,779 件）');
        say(true, path + ' その文字は控えめな配色', '同上（測る対象が無い）');
      }
      p.close();
    }
    {
      const p = await open('about:blank');
      await p.viewport(1440, 900, false);
      await p.goto(base + '/catalog');
      await p.waitFor("document.querySelectorAll('.card').length>20");
      await new Promise(r => setTimeout(r, 400));
      const r = await p.eval(`(()=>{
        const foot=(document.body.innerText||'').slice(-700);
        const m=/全 ([0-9,]+) 件/.exec(foot);
        // コスパ（全件）に切り替えて、画面が名乗る総数を読む
        const sel=document.getElementById('mode-cospa')||
                  [...document.querySelectorAll('button')].find(b=>b.textContent.trim()==='コスパ');
        if(sel)sel.click();
        return {foot, footAll:m?Number(m[1].replace(/,/g,'')):0,
                nav:(document.querySelector('.nav-count,#nav-count')||{}).textContent||''};})()`);
      await new Promise(r2 => setTimeout(r2, 500));
      const r2 = await p.eval(`(document.getElementById('count')||{}).textContent||''`);
      const shown = Number(String(r2).replace(/[^0-9]/g, ''));
      // build_static.py が生成ページから除いていた商品が、カタログにだけ出ていた
      say(r.footAll === 19779, '脚注の総数がビルドと同じ 19,779 件', String(r.footAll));
      say(shown === 19779, 'コスパ（全件）の件数も 19,779 件', String(shown));
      say(!r.foot.includes('21 円'), '脚注が嘘のレートを名乗らない',
          r.foot.includes('21 円') ? 'まだ 21 円' : '名乗っていない');
      say(!r.foot.includes('散算'), '脚注の誤字が直っている',
          r.foot.includes('換算') ? '換算' : '(脚注が読めない)');
      p.close();
    }
    {
      const p = await open('about:blank');
      await p.viewport(390, 844, true);
      await p.goto(base + '/');
      await p.waitFor("document.querySelectorAll('.card').length>10");
      await new Promise(r => setTimeout(r, 400));
      const r = await p.eval(`(()=>{
        const g=document.querySelector('#grid,.grid');
        return {stats:!!document.querySelector('.hero-stats'),
          dead:document.body.innerText.includes('8,015'),
          top:g?Math.round(g.getBoundingClientRect().top+scrollY):0, vh:innerHeight};})()`);
      // 「8,015 件掲載」は手で書いた数で、誰も更新していなかった（実数 19,779）
      say(!r.stats && !r.dead, 'ヒーローに死んだ数字が無い',
          r.stats ? 'hero-stats がまだある' : '無し');
      say(r.top / r.vh < 1.3, 'スマホで商品が出るまでの深さ',
          (r.top / r.vh).toFixed(2) + ' 画面');
      p.close();
    }

    /* 9) 商品ページの CSS を外に出したこと、ヘッダーが横に送れること
          （2026-12-13）。CSS を外したせいで素の HTML に戻っていないかを
          実際の描画で見る。 */
    {
      const p = await open('about:blank');
      await p.viewport(390, 844, true);
      await p.goto(base + '/products/156191710');
      await p.waitFor("document.querySelector('.product-wrap')!==null");
      await new Promise(r => setTimeout(r, 400));
      const r = await p.eval(`(async()=>{
        const w=document.querySelector('.product-wrap');
        const b=document.querySelector('.btn-primary');
        const nv=document.querySelector('.nav-inner');
        const cw=getComputedStyle(w), cb=b?getComputedStyle(b):null;
        const hidden=nv?nv.scrollWidth-nv.clientWidth:0;
        const atStart=nv?{r:nv.classList.contains('sc-right'),
                          l:nv.classList.contains('sc-left'),
                          m:getComputedStyle(nv).maskImage||getComputedStyle(nv).webkitMaskImage}:{};
        if(nv){nv.scrollLeft=nv.scrollWidth;nv.dispatchEvent(new Event('scroll'));
               await new Promise(z=>setTimeout(z,120));}
        const atEnd=nv?{r:nv.classList.contains('sc-right'),
                        l:nv.classList.contains('sc-left')}:{};
        if(nv){nv.scrollLeft=0;nv.dispatchEvent(new Event('scroll'));}
        return {dir:cw.flexDirection, sheets:document.styleSheets.length,
                inline:document.querySelectorAll('style').length,
                links:[...document.querySelectorAll('link[rel=stylesheet]')].map(l=>l.getAttribute('href')),
                btnBg:cb?cb.backgroundColor:'', btnRadius:cb?cb.borderRadius:'',
                hidden, atStart, atEnd,
                bytes:document.documentElement.outerHTML.length};})()`);
      // CSS が当たっていなければ flex-direction は row のままになる
      say(r.dir === 'column', '商品ページの CSS が当たっている（スマホで縦積み）', r.dir);
      say(r.btnBg !== 'rgba(0, 0, 0, 0)' && r.btnRadius !== '0px',
          '購入ボタンの見た目も当たっている', r.btnBg + ' / r' + r.btnRadius);
      say(r.inline === 0 && r.links.includes('/product.css'),
          'CSS は埋め込みでなく1本の外部ファイル',
          '<style>' + r.inline + '本 / ' + r.links.join(','));
      say(r.bytes < 7000, '商品ページの HTML が小さくなった', r.bytes + ' バイト');
      // ヘッダーは 6本中3本と配色ボタンが画面の外に居た
      say(r.hidden > 0, 'スマホのヘッダーは横に送れる', r.hidden + 'px が外');
      say(r.atStart.r === true, '  先頭では右端が薄い（まだ続く）', String(r.atStart.r));
      say(r.atStart.l === false, '  先頭では左端は薄くしない', String(r.atStart.l));
      say(/linear-gradient/.test(r.atStart.m || ''), '  実際に mask が効いている',
          String(r.atStart.m || '').slice(0, 46));
      say(r.atEnd.r === false, '  末尾まで送ると右端の薄さが消える', String(r.atEnd.r));
      say(r.atEnd.l === true, '  末尾では左端が薄い（戻れる）', String(r.atEnd.l));
      p.close();
    }

    /* 10) 読み込むたびに顔ぶれが変わること（2026-12-13）。
          これが無かったので、コスパは 8回開いても 23種類しか出ず、
          うち22種類が毎回出ていた（点の順にそのまま並べていたため）。
          モードは localStorage に覚えるので、一度コスパを選んだ人は
          以後ずっと同じ24枚を見ていた。 */
    for (const [mode, label] of [['quality', '品質優先'], ['cospa', 'コスパ']]) {
      const seen = [];
      for (let k = 0; k < 6; k++) {
        const p = await open('about:blank');
        await p.viewport(1440, 900, false);
        await p.goto(base + '/catalog');
        // 前の回の記憶を消して、初めて来た人と同じ状態から始める
        await p.eval(`(()=>{try{localStorage.clear();
          localStorage.setItem('pdra_mode','${mode}')}catch(e){}})()`);
        await p.goto(base + '/catalog');
        await p.waitFor("document.querySelectorAll('.card').length>20");
        await new Promise(r => setTimeout(r, 500));
        seen.push(await p.eval(`(()=>{
          const g=n=>{try{return eval(n)}catch(e){return null}};
          return {mode:g('uiMode'),
            t:[...document.querySelectorAll('.card-title')].slice(0,24)
               .map(e=>e.textContent)};})()`));
        p.close();
      }
      const flat = seen.flatMap(d => d.t);
      const cnt = {};
      flat.forEach(x => cnt[x] = (cnt[x] || 0) + 1);
      const always = Object.values(cnt).filter(c => c === seen.length).length;
      const kinds = new Set(flat).size;
      say(seen.every(d => d.mode === mode), label + ' のモードで測れている',
          seen[0].mode);
      // 6回×24枚＝144枠。固定なら種類は24前後にしかならない
      say(kinds >= 80, label + ' は読み込むたびに顔ぶれが変わる',
          '6回で ' + kinds + ' 種類（144枠中）');
      say(always <= 3, label + ' に毎回かならず出る商品がほとんど無い',
          always + ' 件');
    }

if (JSON_ONLY) console.log(JSON.stringify(out, null, 1));
    return fails.length;
  } finally {
    try { proc.kill(); } catch {}
    try { if (server) server.kill(); } catch {}
    try { rmSync(prof, { recursive: true, force: true }); } catch {}
  }
}

const bad = await main();
if (!JSON_ONLY) {
  console.log('');
  console.log(bad ? '★ ' + bad + ' 件が約束を破っている' : 'すべて通った');
  fails.forEach(f => console.log('   - ' + f));
}
process.exit(bad ? 1 : 0);
