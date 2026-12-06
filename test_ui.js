// 絞り込みUIの振る舞いを実データで検査する。壊れていたら終了コード1。
//
//     node test_ui.js
//     python check_site.py   （こちらからも呼ばれる）
//
// なぜこれが必要か:
//   2026-12-06、同じ規則の3重コピーのうち一部だけを直したせいで
//   「財布」1,766件が検索0件になる不具合を出した。共有部分は
//   /catalog-ui.js に切り出したが、ページ側の init と resetPageExtras は
//   別なので、両ページを実データで走らせて
//     (1) 題名の整形が日本語を保つこと
//     (2) 2ページが同じ答えを返し、既知の件数と一致すること
//     (3) /catalog の URLパラメータの経路が効くこと
//     (4) クリック・選択・リセットが配線されていること
//   を確かめる。
//
// ブラウザは使わない。最小限の DOM を用意して <script> をそのまま eval する。
// 罠が2つあるので注意:
//   eval の中の top-level const/let は外から見えない → 中から globalThis に渡す
//   git の改行変換で CRLF のファイルがある（Python は読むとき自動で揃えるが
//   node は揃えない）→ 読んだ直後に \r\n を落とす

const fs = require('fs');
const path = require('path');
const ROOT = __dirname;

// ── 最小 DOM ───────────────────────────────────
function makeDom() {
  const els = {};
  const mk = (id) => ({
    id, value: '', textContent: '', innerHTML: '', title: '', className: '',
    children: [], _h: {},
    classList: {
      _s: new Set(),
      add(c) { this._s.add(c); }, remove(c) { this._s.delete(c); },
      toggle(c, on) { on ? this._s.add(c) : this._s.delete(c); },
      contains(c) { return this._s.has(c); },
    },
    style: {}, dataset: {},
    addEventListener(ev, fn) { this._h[ev] = fn; },
    insertAdjacentHTML(_, h) { this.innerHTML += h; },
    insertAdjacentElement() {},
    appendChild(c) { this.children.push(c); return c; },
    querySelector() { return null; }, querySelectorAll() { return []; },
    remove() {}, closest() { return null; }, scrollIntoView() {},
  });
  return {
    els, mk,
    document: {
      getElementById(id) { return (els[id] = els[id] || mk(id)); },
      createElement() { return mk('new'); },
      querySelector() { return mk('q'); },
      querySelectorAll() { return []; },
    },
  };
}

// ── ページの <script> を取り出して走らせる ───────────
function loadPage(file, search, seed) {
  const rd = (f) => fs.readFileSync(path.join(ROOT, f), 'utf8').replace(/\r\n/g, '\n');
  const html = rd(file);
  const m = html.match(/<script>\n([\s\S]*?)\n<\/script>/);
  if (!m) throw new Error(file + ' に <script> が無い');
  // ブラウザと同じ順で読む: 共有ファイル → ページ固有のインライン
  const shared = /catalog-ui\.js/.test(html) ? rd('catalog-ui.js') : '';

  const dom = makeDom();
  global.document = dom.document;
  global.window = { open() {} };
  global.location = { search: search || '' };
  global.history = { replaceState() {} };
  global.localStorage = {
    _d: Object.assign({}, seed), getItem(k) { return this._d[k] || null; },
    setItem(k, v) { this._d[k] = v; },
  };
  global.IntersectionObserver = class { observe() {} disconnect() {} };
  global.scrollTo = () => {};
  global.fetch = async (p) => {
    const f = path.join(ROOT, p.replace(/^\.\//, ''));
    if (!fs.existsSync(f)) return { ok: false };
    return { ok: true, json: async () => JSON.parse(fs.readFileSync(f, 'utf8')) };
  };

  const EXPORT = `
globalThis.__T = {
  cleanTitle, getFiltered, buildChips, buildBrandSel, buildSellerSel, applyFilters,
  selCats, selBrands, selSellers, resetFilters, init,
  setMode, buildModeBar, MODES, getMode: () => uiMode,
  setALL: v => { ALL = v; },
  setCats: v => { allCats = v; },
  getALL: () => ALL, getCats: () => allCats,
  order: buildPageOrder,
  CAT_ORDER,
};`;
  // init() の自動実行は外す（こちらから呼ぶ）
  eval(shared + '\n' + m[1].replace(/\ninit\(\);\s*$/, '\n') + EXPORT);
  return { dom, T: globalThis.__T };
}

// ── 判定 ──────────────────────────────────────
const NL = String.fromCharCode(10);
const pad = (s, n) => String(s) + ' '.repeat(Math.max(0, n - [...String(s)].length));
const fails = [];
function check(name, got, want) {
  const okk = String(got) === String(want);
  if (!okk) fails.push(name + '（' + got + ' / 期待 ' + want + '）');
  console.log('  ' + (okk ? 'OK  ' : '★NG ') + pad(name, 38) + got);
}

const DATA = path.join(ROOT, 'products.json');
if (!fs.existsSync(DATA)) {
  console.log('products.json が無いので飛ばす');
  process.exit(0);
}
const raw = JSON.parse(fs.readFileSync(DATA, 'utf8')).products;
raw.forEach((p, i) => { p._i = i; });

const JA_WORDS = ['財布', '腕時計', '帽子', '刺繍'];

// 両ページに同じ条件を与えて件数を比べる
const CASES = [
  ['条件なし', {}],
  ['検索「財布」', { search: '財布' }],
  ['検索「腕時計」', { search: '腕時計' }],
  ['検索「nike」', { search: 'nike' }],
  ['QC写真1枚以上', { qc: '1' }],
  ['QC写真10枚以上', { qc: '10' }],
  ['仕入先 Weidian', { ch: 'w' }],
  ['仕入先 Taobao', { ch: 't' }],
  ['仕入先 1688', { ch: 'a' }],
  ['価格5,000円以下', { p2: '5000' }],
  ['価格1万〜3万', { p1: '10000', p2: '30000' }],
];

// 既知の正しい件数。2026-12-07 の products.json（21,284件）で測り、
// /catalog-ui.js への切り出しの前後で一致することを確認した値。
// products.json を更新したら当然ずれる。そのときはここを直すが、
// 直す前に「ずれ方が商品の増減として説明できるか」を必ず確かめる。
const BASELINE = {
  '条件なし': 21284, '検索「財布」': 1766, '検索「腕時計」': 55, '検索「nike」': 2096,
  'QC写真1枚以上': 2020, 'QC写真10枚以上': 1418,
  '仕入先 Weidian': 13925, '仕入先 Taobao': 6207, '仕入先 1688': 715,
  '価格5,000円以下': 8134, '価格1万〜3万': 3799,
};

function setBar(dom, o) {
  const d = { search: '', p1: '', p2: '', qc: '0', ch: '', so: 'default' };
  Object.assign(d, o);
  for (const k in d) dom.document.getElementById(k).value = d[k];
}

async function main() {
  // ── 1. 両ページを同じ条件で走らせる ──────────────
  const results = {};
  for (const file of ['catalog.html', 'index.html']) {
    console.log('\n=== ' + file + ' ===');
    const { dom, T } = loadPage(file);
    T.setALL(T.order(raw));
    const types = new Set(raw.map(p => p.type).filter(Boolean));
    T.setCats([...T.CAT_ORDER.filter(c => types.has(c)),
               ...[...types].filter(c => !T.CAT_ORDER.includes(c)).sort()]);

    const kept = JA_WORDS.filter(w =>
      T.cleanTitle('Louis Vuitton ' + w + ' M13901-1').includes(w));
    check('題名の整形が日本語を保つ', kept.length, JA_WORDS.length);

    const r = {};
    for (const [name, o] of CASES) {
      T.selCats.clear(); T.selBrands.clear(); T.selSellers.clear();
      setBar(dom, o);
      r[name] = T.getFiltered().length;
    }
    results[file] = r;

    check('全件', r['条件なし'] > 20000, 'true');
    check('検索「財布」が1,000件超', r['検索「財布」'] > 1000, 'true');
    check('検索「腕時計」が0件でない', r['検索「腕時計」'] > 0, 'true');
    check('検索「nike」が1,000件超', r['検索「nike」'] > 1000, 'true');
    check('仕入先がどれも0件でない',
      r['仕入先 Weidian'] > 0 && r['仕入先 Taobao'] > 0 && r['仕入先 1688'] > 0, 'true');
    check('価格の範囲が効く',
      r['価格5,000円以下'] > 0 && r['価格5,000円以下'] < r['条件なし'], 'true');
    check('QC写真の段階が効く',
      r['QC写真1枚以上'] >= r['QC写真10枚以上'] && r['QC写真10枚以上'] > 0, 'true');

    T.selCats.clear(); T.selBrands.clear(); T.selSellers.clear();
    setBar(dom, {});
    T.buildChips(); T.buildBrandSel(); T.buildSellerSel();
    check('chips が十分ある',
      (dom.els.chips.innerHTML.match(/class="chip/g) || []).length > 10, 'true');
    check('ブランドが十分ある',
      (dom.els.br.innerHTML.match(/<option/g) || []).length > 50, 'true');
    check('セラーが十分ある',
      (dom.els.se.innerHTML.match(/<option/g) || []).length > 10, 'true');
    // chips は <button>。<div> だと Tab で辿れずマウス専用になる
    check('chips が button である', /<button[^>]*class="chip/.test(dom.els.chips.innerHTML), 'true');

    T.applyFilters();
    check('グリッドに描画された', dom.els.grid.children.length > 0, 'true');
    check('件数を表示した', dom.els.count.textContent.length > 0, 'true');
  }

  // ── 2. 2ページの一致と既知の件数 ────────────────
  console.log('\n=== 件数（2ページの一致と既知の値との照合） ===');
  console.log('  ' + pad('', 26) + 'catalog'.padStart(8)
    + 'トップ'.padStart(9) + '既知'.padStart(8));
  const a = results['catalog.html'], b = results['index.html'];
  for (const [name] of CASES) {
    const want = BASELINE[name];
    const same = a[name] === b[name], base = a[name] === want;
    if (!same) fails.push('2ページで件数が違う: ' + name
      + '（catalog ' + a[name] + ' / トップ ' + b[name] + '）');
    if (!base) fails.push('既知の件数と違う: ' + name
      + '（' + a[name] + ' / 既知 ' + want + '）');
    console.log('  ' + (same && base ? 'OK  ' : '★NG ') + pad(name, 26)
      + String(a[name]).padStart(8) + String(b[name]).padStart(10)
      + String(want).padStart(9));
  }

  // ── 3. /catalog の URLパラメータの経路 ───────────
  // 商品ページ・カテゴリページ・ブランドページからのリンクが全部ここを通る
  console.log('\n=== /catalog の URLパラメータの経路 ===');

  console.log('  ── パラメータ無し');
  {
    const { dom, T } = loadPage('catalog.html', '');
    await T.init();
    check('全件を読む', T.getALL().length, BASELINE['条件なし']);
    check('カテゴリの数', T.getCats().length, 19);
    check('件数表示', dom.els.count.textContent, '21,284');
    check('loading を隠す', dom.els.loading.style.display, 'none');
    check('app を出す', dom.els.app.style.display, 'block');
    check('1ページ分を描く', dom.els.grid.children.length, 48);
  }

  console.log('  ── ?cat=SNEAKERS（カテゴリJSONだけ読む速い経路）');
  {
    const { dom, T } = loadPage('catalog.html', '?cat=SNEAKERS');
    await T.init();
    const n = T.getALL().length;
    check('全件より少ない', n > 1000 && n < BASELINE['条件なし'], 'true');
    check('カテゴリが選ばれている', [...T.selCats][0], 'SNEAKERS');
    check('_i が入っている（新着順に使う）', typeof T.getALL()[5]._i, 'number');
    check('chips が on になる',
      /class="chip on" data-c="SNEAKERS"/.test(dom.els.chips.innerHTML), 'true');
  }

  console.log('  ── ?brand=NIKE（表記はデータそのまま）');
  {
    const { dom, T } = loadPage('catalog.html', '?brand=NIKE');
    await T.init();
    check('全件を読む', T.getALL().length, BASELINE['条件なし']);
    check('ブランドが選ばれている', [...T.selBrands][0], 'NIKE');
    check('絞られている', T.getFiltered().length, BASELINE['検索「nike」']);
    check('select に反映される', /value="NIKE" selected/.test(dom.els.br.innerHTML), 'true');
  }

  console.log('  ── ?new=1');
  {
    const { dom, T } = loadPage('catalog.html', '?new=1');
    await T.init();
    check('末尾120件', T.getALL().length, 120);
    check('件数表示', dom.els.count.textContent, '120');
  }

  // ── 4. 操作の配線 ──────────────────────────
  console.log('\n=== 操作の配線（クリック・選択・リセット） ===');
  {
    const { dom, T } = loadPage('catalog.html', '');
    await T.init();
    const all = T.getFiltered().length;

    // chips のクリック（本物は closest('.chip') で拾う）
    const chip = dom.mk('chip'); chip.dataset.c = 'WALLETS';
    dom.els.chips._h.click({ target: { closest: () => chip },
      preventDefault() {}, stopPropagation() {} });
    check('chips で財布を選ぶ', [...T.selCats][0], 'WALLETS');
    check('財布の件数', T.getFiltered().length, BASELINE['検索「財布」']);
    check('件数表示が変わる', dom.els.count.textContent, '1,766');
    check('ブランド select が連動して減る',
      (dom.els.br.innerHTML.match(/<option/g) || []).length < 117, 'true');

    // 並びを変える
    dom.els.so.value = 'pa';
    dom.els.so._h.change({ target: dom.els.so });
    const asc = T.getFiltered();
    check('価格が安い順になる',
      Number(asc[0].price_jpy) <= Number(asc[10].price_jpy), 'true');

    // ブランド select を変える
    dom.els.br.value = 'Prada';
    dom.els.br._h.change({ target: dom.els.br });
    check('ブランドで絞れる', [...T.selBrands][0], 'Prada');

    // リセット（ページ固有の後片付けも走る）
    T.resetFilters();
    check('カテゴリが消える', T.selCats.size, 0);
    check('ブランドが消える', T.selBrands.size, 0);
    check('並びが標準に戻る', dom.els.so.value, 'default');
    check('件数が戻る', T.getFiltered().length, all);
  }

  // ── 5. 並べ方のモード ──
  // QC写真の枚数を持つのは全体の 9.5% しかないので、絞り込みではなく
  // 並べ替えにだけ使う。どのモードでも件数が変わらないことが要点
  console.log(NL + '=== 並べ方のモード（品質優先 / コスパ） ===');
  {
    const { dom, T } = loadPage('catalog.html', '');
    await T.init();
    const qc = p => Number(p.qc_photos) || 0;
    const yen = p => Number(p.price_jpy) || 0;
    const all = BASELINE['条件なし'];

    check('モードは3つ', Object.keys(T.MODES).join('/'), 'std/quality/cospa');
    check('初期は標準', T.getMode(), 'std');
    check('ボタンが3つ描かれる',
      (dom.els.modes.innerHTML.match(/class="mode/g) || []).length, 3);
    // 標準のときは説明を出さない（既定の挙動の説明は邪魔）
    check('標準では説明文を隠す', dom.els['mode-hint'].style.display, 'none');

    T.setMode('quality');
    const q = T.getFiltered();
    check('品質優先でも件数は変わらない', q.length, all);
    check('先頭が最多のQC枚数', qc(q[0]), Math.max(...q.map(qc)));
    check('QC枚数が降順', qc(q[0]) >= qc(q[1]) && qc(q[1]) >= qc(q[2]), 'true');
    check('QCなしは後ろ', qc(q[q.length - 1]), 0);
    check('説明文が出る',
      dom.els['mode-hint'].textContent.includes('QC写真が多い順'), 'true');
    check('説明文が表示される', dom.els['mode-hint'].style.display, 'block');

    T.setMode('cospa');
    const c = T.getFiltered();
    const score = p => (qc(p) && yen(p)) ? qc(p) / yen(p) : 0;
    check('コスパでも件数は変わらない', c.length, all);
    check('先頭が最高の枚数/円', score(c[0]).toFixed(3),
      Math.max(...c.map(score)).toFixed(3));
    check('枚数/円が降順',
      score(c[0]) >= score(c[1]) && score(c[1]) >= score(c[2]), 'true');
    check('品質優先とコスパで先頭が違う',
      q[0] === c[0] ? 'same' : 'differ', 'differ');

    // モードと「並び」は同時に効かない
    T.setMode('quality');
    check('モードを選ぶと並びが標準に戻る', dom.els.so.value, 'default');
    dom.els.so.value = 'pa';
    dom.els.so._h.change({ target: dom.els.so });
    check('並びを触るとモードが解除される', T.getMode(), 'std');
    const asc = T.getFiltered();
    check('並びが効いている（価格の安い順）', yen(asc[0]) <= yen(asc[10]), 'true');

    T.setMode('cospa');
    T.resetFilters();
    check('リセットでモードも標準に戻る', T.getMode(), 'std');
    check('リセット後の件数', T.getFiltered().length, all);
  }

  // 前回選んだモードが次の訪問で復元されるか
  console.log('  ── 前回のモードの復元');
  {
    const { dom, T } = loadPage('catalog.html', '', { pdra_mode: 'cospa' });
    await T.init();
    check('localStorage から復元される', T.getMode(), 'cospa');
    check('ボタンに反映される',
      /class="mode on" data-m="cospa"/.test(dom.els.modes.innerHTML), 'true');
  }
  {
    // 変な値が入っていても標準に落とす
    const { dom, T } = loadPage('catalog.html', '', { pdra_mode: 'nonsense' });
    await T.init();
    check('知らない値は標準に落とす', T.getMode(), 'std');
  }

  console.log(NL + '='.repeat(58));
  if (fails.length) {
    console.log('★ ' + fails.length + ' 件が壊れている');
    fails.forEach(f => console.log('   - ' + f));
    process.exit(1);
  }
  console.log('すべて通った');
}

main().catch(e => {
  console.log('★ テストが例外で落ちた: ' + (e && e.stack || e));
  process.exit(1);
});
