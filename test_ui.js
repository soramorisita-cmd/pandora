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
    id, value: '', textContent: '', title: '', className: '',
    children: [], _h: {},
    // innerHTML='' はブラウザでは子要素も消える。スタブが消さないと
    // applyFilters が2回走ったときに children が二重に数えられる
    _html: '',
    get innerHTML() { return this._html; },
    set innerHTML(v) { this._html = v; if (v === '') this.children.length = 0; },
    classList: {
      _s: new Set(),
      add(c) { this._s.add(c); }, remove(c) { this._s.delete(c); },
      // 第2引数を省くと「裏返す」のが本来の挙動。省いた呼び方は帯の
      // 開閉（makeModelGroupCard の header の click）が使っている。
      toggle(c, on) {
        const v = (on === undefined) ? !this._s.has(c) : !!on;
        v ? this._s.add(c) : this._s.delete(c);
        return v;
      },
      contains(c) { return this._s.has(c); },
    },
    // 属性。aria-expanded を読み書きするので要る（2026-12-11）
    _a: {},
    setAttribute(k, v) { this._a[k] = String(v); },
    getAttribute(k) { return (k in this._a) ? this._a[k] : null; },
    removeAttribute(k) { delete this._a[k]; },
    hasAttribute(k) { return (k in this._a); },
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
      // 2026-12-11。Esc で絞り込みの引き出しを閉じるため wireUI が
      // document に直接付ける。無いと wireUI がそこで落ちる。
      _h: {},
      addEventListener(ev, fn) { (this._h[ev] = this._h[ev] || []).push(fn); },
      // テストから Esc を投げるため
      fire(ev, obj) { (this._h[ev] || []).forEach(fn => fn(obj)); },
    },
  };
}

// ── ページの <script> を取り出して走らせる ───────────
function loadPage(file, search, seed) {
  const rd = (f) => fs.readFileSync(path.join(ROOT, f), 'utf8').replace(/\r\n/g, '\n');
  const html = rd(file);
  // head に配色用の <script> が増えたので、最初の <script> では当たらない。
  // ページ自身の処理（init() を持つ方）だと明示して狙う。
  let m = null;
  for (const c of html.matchAll(/<script>\n([\s\S]*?)\n<\/script>/g)) {
    if (c[1].includes('function init(')) { m = c; break; }
  }
  if (!m) throw new Error(file + ' に init() を持つ <script> が無い');
  // ブラウザと同じ順で読む: 共有ファイル → ページ固有のインライン。
  // ファイル名を名指しせず、ページの <script src="/xxx.js"> を順番どおりに
  // 読む（2026-12-08 に oopbuy-link.js が増えたとき名指しだと取りこぼした）。
  const shared = [...html.matchAll(/<script[^>]+src="\/([^"?]+\.js)"/g)]
    .map((c) => c[1])
    .filter((f) => f !== 'click-tracker.js' && fs.existsSync(path.join(ROOT, f)))
    .map(rd)
    .join('\n');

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
  setMode, buildModeBar, MODES, DEFAULT_MODE, modePool, getMode: () => uiMode,
  forceMode: m => { uiMode = m; },
  setALL: v => { ALL = v; },
  setCats: v => { allCats = v; },
  getALL: () => ALL, getCats: () => allCats,
  order: buildPageOrder,
  CAT_ORDER,
  pinFirst,
  pinnedFirst: typeof pinnedFirst === 'function' ? pinnedFirst : null,
  // index.html にしか無い。catalog.html から呼ぶと undefined になるのが正しい
  catalogHref: typeof catalogHref === 'function' ? catalogHref : null,
  scrollEndBlock: typeof scrollEndBlock === 'function' ? scrollEndBlock : null,
  prepData,
  buyLinkOf, oopbuyUseShortlinks, makeCard,
  facetPool, refreshFacets, pickBrand, pickCat,
  buildPageGroups, bandSummary, appendPage, setView, buildViewBar,
  VIEWS, DEFAULT_VIEW, getView: () => viewMode,
  forceView: v => { viewMode = v; },
  getGroups: () => pageGroups,
  sheetFilterCount, syncFilterBtn, toggleFilterSheet,
  hasFilter, bandsOn, syncViewBar, REST_BAND,
  productUid, productUrl, loadProductPages, isDeadListing, dropDeadListings,
  JA_ALIAS, normQuery, searchTerms,
  setPageIds: v => { PAGE_IDS = v; }, getPageIds: () => PAGE_IDS,
};

// build_static.py の split_products_json が data/cat/*.json を書くときに
// 足している項目（oopbuy・c）を、products.json から同じ手順で作る。
// ブラウザは必ずこの形で受け取るので、これを作らずに数えると
// 本番に無い経路を測ることになる（短縮リンク 479 件分ずれる）。
// 短縮リンクの展開表は Python 側（oopbuy.py）しか読まない。
// ブラウザは c が入った状態で受け取るので読む必要がないため。
function prepData(items, short) {
  for (const p of items) {
    let src = String(p.purchase || '');
    if (!/^https?:/i.test(src)) {
      const m = String(p.kakobuy || '').match(/[?&]url=([^&]+)/);
      src = m ? decodeURIComponent(m[1]) : '';
    }
    const u = short[src] || src;
    p.oopbuy = toOopbuyLink(u);
    const c = oopbuyChannelLetter(u);
    if (c) p.c = c;
  }
}`;
  // init() の自動実行は外す（こちらから呼ぶ）
  eval(shared + '\n' + m[1].replace(/\ninit\(\);\s*$/, '\n') + EXPORT);
  // 1 回だけ。21,284件×2ページ×全ケース分やると目に見えて遅くなる。
  if (!_prepped && globalThis.__T.prepData) {
    globalThis.__T.prepData(raw, SHORTLINKS);
    _prepped = true;
  }
  return { dom, T: globalThis.__T };
}
let _prepped = false;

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

// 短縮リンク（k.youshop10.com/xxxx）の展開表。resolve_shortlinks.py が作る。
// prepData が使う。無くても落ちない（その分 Weidian の件数が減る）。
const SL = path.join(ROOT, 'shortlinks.json');
const SHORTLINKS = fs.existsSync(SL) ? JSON.parse(fs.readFileSync(SL, 'utf8')) : {};

const JA_WORDS = ['財布', '腕時計', '帽子', '刺繍'];

// 両ページに同じ条件を与えて件数を比べる
const CASES = [
  ['条件なし', {}],
  ['検索「財布」', { search: '財布' }],
  ['検索「腕時計」', { search: '腕時計' }],
  ['検索「nike」', { search: 'nike' }],
  ['仕入先 Weidian', { ch: 'w' }],
  ['仕入先 Taobao', { ch: 't' }],
  ['仕入先 1688', { ch: 'a' }],
  // 価格（p1/p2）と QC写真の枚数（qc）の条件は 2026-12-08 に消した。
  // 絞り込み自体が無くなったので、残しても「条件なし」と同じ件数を
  // 測るだけになる。消した値は下の BASELINE の注に書いてある。
];

// 既知の正しい件数。2026-12-07 の products.json（21,284件）で測り、
// /catalog-ui.js への切り出しの前後で一致することを確認した値。
// products.json を更新したら当然ずれる。そのときはここを直すが、
// 直す前に「ずれ方が商品の増減として説明できるか」を必ず確かめる。
// 消した絞り込みの件数も記録として残す。戻すときはこの値に戻るはず。
//   QC写真1枚以上 2020 / QC写真10枚以上 1418 /
//   価格5,000円以下 8134 / 価格1万〜3万 3799
// 仕入先 Weidian は 2026-12-08 の Oopbuy 移行で 13925 → 14092 に増えた。
// 内訳を全部数えて確かめてある（商品は 1 件も増減していない）:
//   +169  mulebuy.com/product?id=...&platform=WEIDIAN が読めるようになった。
//         旧判定はホスト名の部分一致だけで、他社エージェントのリンクは
//         weidian.com を含まないので取りこぼしていた。
//   +2    `https://https://weidian.com/...` のスキーム2重を直した
//         （oopbuy.py / oopbuy-link.js の normalize）。
//   -2    `d.weidian.com/weidian-pc/...item/edit` を外した。
//         これは Weidian の出品者管理画面で、商品ページではない。
//         旧判定は weidian.com を含むだけで w に数えていた。
const BASELINE = {
  // 2026-12-13、数が一斉に動いた。原因は1つ。出品が消えた商品
  // （Taobao の購入リンクがあるのに価格が無い）1,505件 を、ブラウザ側でも
  // 外すようにした（dropDeadListings）。build_static.py は前から同じ条件で
  // 除いて生成ページを作っていたので、カタログだけが生成ページに無い商品を
  // 並べていた。21,284 → 19,779 は、ヒーローの「19,779 アイテム掲載中」と
  // フッターの件数が一致するようになったということ。
  // 「財布」は 2026-12-13 に 1766 → 1767 へ。探す場所に CAT_JA[type]
  // （日本語のカテゴリ名）を足したので、題名に「財布」と書いていない
  // WALLETS も当たるようになった。増えた1件は type が WALLETS でない
  // のに題名に「財布」と書いてある商品。
  // カテゴリで WALLETS を選んだときの件数は別物。2026-12-13 まで
  // 「検索『財布』」と同じ 1766 だったので1つの数を2箇所で使っていた。
  // 財布は動かない（WALLETS に出品の消えた商品が無かった）。
  // 大きく減ったのは Taobao（6,207 → 4,702）。消えた1,505件は全部 Taobao。
  '条件なし': 19779, '検索「財布」': 1767, 'カテゴリ WALLETS': 1766,
  '検索「腕時計」': 55, '検索「nike」': 2094,
  '仕入先 Weidian': 14092, '仕入先 Taobao': 4702, '仕入先 1688': 715,
};

function setBar(dom, o) {
  const d = { search: '', ch: '', so: 'default' };
  Object.assign(d, o);
  for (const k in d) dom.document.getElementById(k).value = d[k];
}

// BASELINE は「全 21,284件を母集合にしたときの件数」。既定のモードは
// 品質優先＝uufinds の 2,020件だけなので、絞り込みそのものを測るときは
// 母集合を絞らない cospa に寄せる（モード自体の検査は section 5）。
function setBarAll(dom, T, o) {
  T.forceMode('cospa');
  setBar(dom, o);
}

async function main() {
  // ── 1. 両ページを同じ条件で走らせる ──────────────
  const results = {};
  for (const file of ['catalog.html', 'index.html']) {
    console.log('\n=== ' + file + ' ===');
    const { dom, T } = loadPage(file);
    // ページと同じ下ごしらえ。catalog.html / index.html は
    // dropDeadListings(data.products) を通してから order に渡している
    const live = T.dropDeadListings(raw);
    T.setALL(T.order(live));
    const types = new Set(live.map(p => p.type).filter(Boolean));
    T.setCats([...T.CAT_ORDER.filter(c => types.has(c)),
               ...[...types].filter(c => !T.CAT_ORDER.includes(c)).sort()]);

    const kept = JA_WORDS.filter(w =>
      T.cleanTitle('Louis Vuitton ' + w + ' M13901-1').includes(w));
    check('題名の整形が日本語を保つ', kept.length, JA_WORDS.length);

    const r = {};
    for (const [name, o] of CASES) {
      T.selCats.clear(); T.selBrands.clear(); T.selSellers.clear();
      setBarAll(dom, T, o);
      r[name] = T.getFiltered().length;
    }
    results[file] = r;

    check('全件', r['条件なし'] > 19000, 'true');
    check('検索「財布」が1,000件超', r['検索「財布」'] > 1000, 'true');
    check('検索「腕時計」が0件でない', r['検索「腕時計」'] > 0, 'true');
    check('検索「nike」が1,000件超', r['検索「nike」'] > 1000, 'true');
    check('仕入先がどれも0件でない',
      r['仕入先 Weidian'] > 0 && r['仕入先 Taobao'] > 0 && r['仕入先 1688'] > 0, 'true');
    // 「価格の範囲が効く」「QC写真の段階が効く」はここにあった。
    // その2つの絞り込みを 2026-12-08 に消したので検査も消した。
    // 価格と QC枚数は「並び」で扱う。並びの検査は section 3。
    check('仕入先はどれも全件より少ない',
      r['仕入先 Weidian'] < r['条件なし'] && r['仕入先 Taobao'] < r['条件なし'], 'true');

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
    // 既定のモードは品質優先なので、最初に出るのは uufinds の 2,020件。
    // ALL（読み込んだ母集合）は全件のままであることは上で見ている
    check('件数表示（既定=品質優先）', dom.els.count.textContent,
      T.dropDeadListings(raw).filter(p => p.yupoo).length.toLocaleString());
    T.setMode('cospa');
    check('コスパに切り替えると全件', T.getFiltered().length, BASELINE['条件なし']);
    T.setMode('quality');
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
    const nikeUU = T.dropDeadListings(raw)
      .filter(p => p.brand === 'NIKE' && p.yupoo).length;
    check('絞られている（既定=品質優先）', T.getFiltered().length, nikeUU);
    T.setMode('cospa');
    check('絞られている（コスパ=全件）', T.getFiltered().length, BASELINE['検索「nike」']);
    T.setMode('quality');
    check('select に反映される', /value="NIKE" selected/.test(dom.els.br.innerHTML), 'true');
  }

  // ?seller= は 2026-12-17 まで**死んでいた**。catalog.html が読む
  // パラメータは cat / brand / new の3つだけで params.get('seller') が
  // どこにも無く、/catalog?seller=godmall は全件のまま出ていた。
  // それでも6ファイルのコメントは「今までどおり動く」と書いてあった。
  // ここに ?brand= と同じ検査が無かったから、誰も気づかなかった。
  console.log('  ── ?seller=godmall（セラーページの「すべて見る」の行き先）');
  {
    const { dom, T } = loadPage('catalog.html', '?seller=godmall');
    await T.init();
    check('全件を読む', T.getALL().length, BASELINE['条件なし']);
    check('セラーが選ばれている', [...T.selSellers][0], 'godmall');
    const gm = T.dropDeadListings(raw)
      .filter(p => p.seller === 'godmall' && p.yupoo).length;
    check('絞られている（既定=品質優先）', T.getFiltered().length, gm);
    check('  全件のままではない', T.getFiltered().length < BASELINE['条件なし'], 'true');
    check('select に反映される', /value="godmall" selected/.test(dom.els.se.innerHTML), 'true');
  }

  // 絞り込みは重ねられる（2026-12-09 の決め事）。URL から2つ来ても同じ。
  console.log('  ── ?seller=godmall&cat=BAGS（2つ重ねる）');
  {
    const { T } = loadPage('catalog.html', '?seller=godmall&cat=BAGS');
    await T.init();
    check('セラーが選ばれている', [...T.selSellers][0], 'godmall');
    check('カテゴリも選ばれている', [...T.selCats][0], 'BAGS');
    const both = T.dropDeadListings(raw)
      .filter(p => p.seller === 'godmall' && p.type === 'BAGS' && p.yupoo).length;
    check('両方で絞られている', T.getFiltered().length, both);
  }

  console.log('  ── ?new=1');
  {
    const { dom, T } = loadPage('catalog.html', '?new=1');
    await T.init();
    check('末尾120件', T.getALL().length, 120);
    check('件数表示', dom.els.count.textContent, '120');
    // 2026-12-11、利用者の指示で「新着はすべてコスパモードの商品」に寄せた。
    // 以前は ?new=1 のときだけモードの絞りを迂回していた。いまは迂回せず
    // コスパから始める。品質優先のまま絞ると新着は全部 uufinds 側なので0件になる
    check('  新着はコスパから始まる', T.getMode(), 'cospa');
    check('  120件すべて出る（モードで消えない）', T.getFiltered().length, 120);
    T.forceMode('quality');
    check('  品質優先に切り替えると0件（新着はコスパ側の商品）',
      T.getFiltered().length, 0);
  }

  // ── 3b. トップの「全カタログを見る」が絞り込みを引き継ぐか ──
  // 上の 3 が見ているのは**受け取る側**だけ。index.html の catalogHref() が
  // 何を渡しているかは誰も見ていなかった。
  // 2026-12-17 に ?seller= を読めるようにしたとき「?brand= と同じ検査が
  // 無かったから誰も気づかなかった」と上に書いたのに、**送る側に同じ穴が
  // そのまま残っていた**。catalogHref() は「どれか1つしか効かない」という
  // 直す前の catalog.html のつもりのままで、
  //   ・セラーを選ぶと丸ごと捨てる（`if(selSellers.size)return '/catalog'`）
  //   ・カテゴリとブランドを両方選ぶとどちらも渡さない
  // ので、押すと素の 19,779件が出て、画面で「on」になっていた絞り込みが
  // 消えた（2026-12-19 に直した）。
  // だから**往復で**見る。作ったリンクをそのまま catalog.html に食わせて、
  // 向こうで同じ絞り込みになることまで確かめる。片側だけ直しても通らない。
  console.log('\n=== トップの「全カタログを見る」が絞り込みを引き継ぐか ===');
  {
    const { T } = loadPage('index.html', '');
    check('index.html に catalogHref がある', typeof T.catalogHref, 'function');
    const href = (o) => {
      T.selCats.clear(); T.selBrands.clear(); T.selSellers.clear();
      if (o.cat) T.selCats.add(o.cat);
      if (o.brand) T.selBrands.add(o.brand);
      if (o.seller) T.selSellers.add(o.seller);
      return T.catalogHref();
    };

    check('何も選ばなければ素の /catalog', href({}), '/catalog');
    check('カテゴリだけ', href({ cat: 'BAGS' }), '/catalog?cat=BAGS');
    check('ブランドだけ', href({ brand: 'NIKE' }), '/catalog?brand=NIKE');
    // ここが 2026-12-19 まで '/catalog' だった
    check('セラーだけ', href({ seller: 'godmall' }), '/catalog?seller=godmall');
    // ここも '/catalog' だった（どちらも渡さなかった）
    check('ブランド＋カテゴリ', href({ brand: 'NIKE', cat: 'SNEAKERS' }),
      '/catalog?brand=NIKE&cat=SNEAKERS');
    check('セラー＋カテゴリ', href({ seller: 'godmall', cat: 'BAGS' }),
      '/catalog?seller=godmall&cat=BAGS');

    // 3つ重ねる。空白を含むブランド名にするのは、encodeURIComponent と
    // URLSearchParams の往復まで見るため（%20 が戻らないと 0 件になる）
    const three = href({ brand: 'Louis Vuitton', seller: 'godmall', cat: 'BAGS' });
    check('3つとも渡す',
      three, '/catalog?brand=Louis%20Vuitton&seller=godmall&cat=BAGS');

    // 「全カタログを見る」の a が本当にこれを使っているか。
    // catalogHref() が正しくても、呼ぶのをやめたら同じことになる
    check('scrollEndBlock がある', typeof T.scrollEndBlock, 'function');
    {
      const d = T.scrollEndBlock(144, 1000);
      const a = d.children[d.children.length - 1];
      check('  上限の下に出すリンクが catalogHref を使っている', a.href, three);
      check('  文言はそのまま', /全カタログを見る/.test(a.textContent), 'true');
    }
  }

  // 往復の後半。上で作ったリンクを受け取る側に食わせる。
  console.log('  ── 往復：作ったリンクを /catalog が受け取れるか');
  {
    const { dom, T } = loadPage(
      'catalog.html', '?brand=Louis%20Vuitton&seller=godmall&cat=BAGS');
    await T.init();
    check('ブランドが戻る（%20 がほどける）', [...T.selBrands][0], 'Louis Vuitton');
    check('セラーも戻る', [...T.selSellers][0], 'godmall');
    check('カテゴリも戻る', [...T.selCats][0], 'BAGS');
    const want = T.dropDeadListings(raw).filter(
      (p) => p.seller === 'godmall' && p.brand === 'Louis Vuitton'
          && p.type === 'BAGS' && p.yupoo).length;
    check('3つとも効いている', T.getFiltered().length, want);
    check('  全件のままではない', T.getFiltered().length < BASELINE['条件なし'], 'true');
    check('  0 件でもない（検査が死んでいない証拠）', want > 0, 'true');
    check('select に反映される',
      /value="Louis Vuitton" selected/.test(dom.els.br.innerHTML), 'true');
  }

  // ── 4. 操作の配線 ──────────────────────────
  console.log('\n=== 操作の配線（クリック・選択・リセット） ===');
  {
    const { dom, T } = loadPage('catalog.html', '');
    await T.init();
    // 配線そのものを測るので、母集合を絞らない cospa に寄せる。
    // 既定の品質優先だと財布が9件しかなく、数が配線の検査にならない
    T.forceMode('cospa');
    T.buildChips(); T.buildBrandSel(); T.buildSellerSel(); T.applyFilters();
    const all = T.getFiltered().length;

    // chips のクリック（本物は closest('.chip') で拾う）
    const chip = dom.mk('chip'); chip.dataset.c = 'WALLETS';
    dom.els.chips._h.click({ target: { closest: () => chip },
      preventDefault() {}, stopPropagation() {} });
    check('chips で財布を選ぶ', [...T.selCats][0], 'WALLETS');
    check('財布の件数', T.getFiltered().length, BASELINE['カテゴリ WALLETS']);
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
    // リセットはモードも既定に戻すので、戻り先は uufinds の件数
    check('リセットでモードも既定に戻る', T.getMode(), 'quality');
    check('リセット後の件数', T.getFiltered().length,
      T.dropDeadListings(raw).filter(p => p.yupoo).length);
    T.forceMode('cospa');
    check('コスパにすれば全件に戻る', T.getFiltered().length, all);
  }

  // ── 4b. 絞り込みが重なるか ──────────────────
  // 2026-12-09、利用者の指摘:「絞り込みをしたまま別の絞り込みを行うと、
  // 最初の絞り込みがリセットされてしまう」。chips のクリックが
  // selBrands と selSellers を、ブランドの変更が selSellers を clear()
  // していた。カテゴリ・ブランド・仕入先は重ねられるものなので、
  // 片方を選び直してももう片方は残す。clear() を足し直すとここが落ちる。
  console.log('\n=== 絞り込みが重なるか（片方を選んでも他方が残る） ===');
  {
    const { dom, T } = loadPage('catalog.html', '');
    await T.init();
    const fresh = () => { T.resetFilters(); T.forceMode('cospa'); T.refreshFacets(); };
    fresh();

    const ALLP = T.getALL();
    // 商品が一番多いブランドと、そのブランドが実際に持つカテゴリで試す
    const bc = {};
    ALLP.forEach((p) => { if (p.brand) bc[p.brand] = (bc[p.brand] || 0) + 1; });
    const B = Object.keys(bc).sort((a, b) => bc[b] - bc[a])[0];
    const tc = {};
    ALLP.forEach((p) => {
      if (p.brand === B && p.type) tc[p.type] = (tc[p.type] || 0) + 1;
    });
    const C = Object.keys(tc).sort((a, b) => tc[b] - tc[a])[0];
    const both = ALLP.filter((p) => p.brand === B && p.type === C).length;
    check('試す組み合わせ ' + B + '×' + C, both > 0, 'true');

    const clickChip = (c) => {
      const chip = dom.mk('chip'); chip.dataset.c = c;
      dom.els.chips._h.click({ target: { closest: () => chip },
        preventDefault() {}, stopPropagation() {} });
    };
    const pickSel = (id, v) => {
      dom.els[id].value = v;
      dom.els[id]._h.change({ target: dom.els[id] });
    };
    // chips の中の1個を切り出す（属性が増えても拾えるように正規表現を使わない）
    const chipOf = (c) => {
      const h = dom.els.chips.innerHTML;
      const i = h.indexOf('data-c="' + c + '"');
      return i < 0 ? '' : h.slice(h.lastIndexOf('<button', i), h.indexOf('</button>', i));
    };

    // ブランド → カテゴリ の順
    pickSel('br', B);
    check('ブランドを選ぶ', [...T.selBrands][0], B);
    clickChip(C);
    check('そのままカテゴリを押してもブランドが残る', [...T.selBrands][0], B);
    check('  カテゴリも効いている', [...T.selCats][0], C);
    check('  件数が両方の積になる', T.getFiltered().length, both);

    // カテゴリ → ブランド の順
    fresh();
    clickChip(C);
    pickSel('br', B);
    check('カテゴリの後にブランドを選んでもカテゴリが残る', [...T.selCats][0], C);
    check('  件数は同じ', T.getFiltered().length, both);

    // 仕入先を足しても前の2つが残る
    const sc = {};
    ALLP.filter((p) => p.brand === B && p.type === C)
      .forEach((p) => { if (p.seller) sc[p.seller] = (sc[p.seller] || 0) + 1; });
    const S = Object.keys(sc).sort((a, b) => sc[b] - sc[a])[0];
    check('その組み合わせに仕入先がある', !!S, 'true');
    pickSel('se', S);
    check('仕入先を足しても前の2つが残る',
      [...T.selCats][0] + '/' + [...T.selBrands][0], C + '/' + B);
    check('  3つの積になる', T.getFiltered().length, sc[S]);

    // カードのバッジから絞るときも残す（pickBrand / pickCat）
    fresh(); clickChip(C); T.pickBrand(B);
    check('バッジのブランドでもカテゴリが残る', [...T.selCats][0], C);
    check('  件数は積のまま', T.getFiltered().length, both);
    fresh(); pickSel('br', B); T.pickCat(C);
    check('バッジのカテゴリでもブランドが残る', [...T.selBrands][0], B);

    // 選択肢の件数は「自分以外」を掛けた残りから数える（件数が嘘をつかない）
    fresh();
    pickSel('br', B);
    check('chips の件数がブランドに追従する',
      Number((chipOf(C).match(/ (\d+)$/) || [])[1]), both);
    check('  ブランド欄の件数はカテゴリに追従する',
      T.facetPool('brand').length, T.modePool().length);
    clickChip(C);
    check('  カテゴリを選ぶとブランド欄が減る',
      T.facetPool('brand').length, ALLP.filter((p) => p.type === C).length);
    /* 仕入先でも減ること。カテゴリだけで測っていると、ブランド欄が
       仕入先を見ていない実装（2026-12-09 以前）でも通ってしまう。 */
    fresh();
    pickSel('se', S);
    check('  仕入先を選ぶとブランド欄が減る',
      T.facetPool('brand').length, ALLP.filter((p) => p.seller === S).length);
    const bset = new Set(ALLP.filter((p) => p.seller === S)
      .map((p) => p.brand).filter(Boolean));
    const oset = new Set([...dom.els.br.innerHTML.matchAll(/<option value="([^"]+)"/g)]
      .map((m) => m[1]));
    check('    欄に出るブランドの数もその仕入先のぶんだけ', oset.size, bset.size);

    // 0件のカテゴリは押せない。押せるものを選んで0件になる道を作らない
    fresh();
    pickSel('br', B);
    const dead = T.getCats().find((c) => !tc[c]);
    check('そのブランドに無いカテゴリが実際にある', !!dead, 'true');
    check('  そのカテゴリは押せない', /disabled/.test(chipOf(dead)), 'true');
    check('  「すべて」は押せる', /disabled/.test(chipOf('')), 'false');
    let deadClickable = 0, ex = '';
    for (const c of T.getCats()) {
      if (/disabled/.test(chipOf(c))) continue;
      T.selCats.clear(); T.selCats.add(c);
      if (!T.getFiltered().length) { deadClickable++; ex = ex || c; }
    }
    check('押せる chips はすべて1件以上ある', deadClickable + (ex ? ' 例:' + ex : ''), 0);

    // 0件でも、選択中のカテゴリは無効に見せない（現に効いている絞り込み）
    T.selCats.clear(); T.selCats.add(dead); T.buildChips();
    check('0件でも選択中のカテゴリは押せる', /disabled/.test(chipOf(dead)), 'false');
    check('  その chip は on', /class="chip on"/.test(chipOf(dead)), 'true');

    // 0件になったブランドも欄に残す。消すと「すべてのブランド」と出るのに
    // 実際はそのブランドで絞られている状態になる
    T.buildBrandSel();
    const bh = dom.els.br.innerHTML;
    const bi = bh.indexOf('value="' + B + '" selected');
    check('0件になっても選択中のブランドが欄に残る', bi >= 0, 'true');
    check('  （0）と出る', bh.slice(bi, bi + 200).includes('（0）'), 'true');
    fresh();
  }

  // ── 5. モード（品質優先 / コスパ） ──
  // 品質優先は「もとから追加してあった Yupoo セラーの商品」だけを
  // ランダムに出す。セラーを選んだ時点で品質は見てあるので、
  // 商品ごとの優劣はつけない。ランダムでも並びが飛ばないことが要点。
  console.log(NL + '=== モード（品質優先 / コスパ） ===');
  {
    const { dom, T } = loadPage('catalog.html', '');
    await T.init();
    const qc = p => Number(p.qc_photos) || 0;
    const yen = p => Number(p.price_jpy) || 0;
    const all = BASELINE['条件なし'];
    const ypAll = T.dropDeadListings(raw).filter(p => p.yupoo).length;

    check('モードは2つ', Object.keys(T.MODES).join('/'), 'quality/cospa');
    check('既定は品質優先', T.DEFAULT_MODE, 'quality');
    check('初期は品質優先', T.getMode(), 'quality');
    check('ボタンが2つ描かれる',
      (dom.els.modes.innerHTML.match(/class="mode/g) || []).length, 2);
    check('説明文が常に出る', dom.els['mode-hint'].textContent.length > 10, 'true');

    const q = T.getFiltered();
    check('品質優先は Yupoo の件数', q.length, ypAll);
    check('品質優先は全件 Yupoo 由来', q.every(p => p.yupoo), 'true');
    check('品質優先に uufinds が混ざらない',
      q.every(p => p.source !== 'uufinds'), 'true');

    // ランダムだが安定していること。ここが崩れると絞り込みを変える
    // たびに並びが飛んで「さっき見た商品が消えた」ように見える
    const q2 = T.getFiltered();
    check('同じ条件なら同じ順', q.slice(0, 30).every((p, i) => p === q2[i]), 'true');
    T.selCats.clear(); T.selCats.add('SNEAKERS');
    const sub = T.getFiltered();
    const pos = new Map(q.map((p, i) => [p, i]));
    let mono = true;
    for (let i = 1; i < sub.length; i++) {
      if (pos.get(sub[i - 1]) > pos.get(sub[i])) { mono = false; break; }
    }
    check('絞り込んでも相対順が変わらない', mono, 'true');
    T.selCats.clear();
    // _r が無いと全部 0 になって並べ替えが効かない
    // 出品の消えた商品は order に渡していないので _r を持たない（当然）
    check('_r が全件に入っている',
      T.dropDeadListings(raw).every(p => typeof p._r === 'number'), 'true');
    // 価格順でもQC順でもないこと（ランダムである最低限の確認）
    const byPrice = q.every((p, i) => i === 0 || yen(q[i - 1]) >= yen(p));
    check('価格順になっていない', byPrice, 'false');
    // QC写真の枚数は Yupoo 商品には無いので、ここでは並びの手がかりにならない
    check('Yupoo 商品に QC写真の枚数は無い', q.every(p => !p.qc_photos), 'true');

    T.setMode('cospa');
    const c = T.getFiltered();
    const score = p => (qc(p) && yen(p)) ? qc(p) / yen(p) : 0;
    check('コスパは全件', c.length, all);
    check('コスパに uufinds も含む',
      c.some(p => p.source === 'uufinds'), 'true');
    // 2026-12-13、点の順そのままをやめた。点が高いほど前に出やすい抽選に
    // している（u^(1/w) の大きい順）。以前は「先頭が最高点」「降順」を
    // 見ていたが、それは毎回同じ24枚しか出ない状態そのものだった。
    // いまは「上位が前に来ること」と「毎回ちがうこと」を見る。
    const ranked = [...c].sort((a, b) => score(b) - score(a));
    const rankOf = new Map(ranked.map((p, i) => [p, i + 1]));
    const ranks24 = c.slice(0, 24).map(p => rankOf.get(p)).sort((a, b) => a - b);
    const med = ranks24[12];
    check('コスパの先頤24枚は点の上位から来る（中央値 ' + med + '位 < 400）',
      med < 400, 'true');
    check('  点が無い商品が、点のある商品より前に出ない',
      c.slice(0, 24).every(p => score(p) > 0), 'true');
    // 2回並べ替えて、顔ぶれが変わること
    const c2 = T.getFiltered();
    const a1 = new Set(c.slice(0, 24)), same = c2.slice(0, 24).filter(p => a1.has(p)).length;
    check('  読み込み直すと顔ぶれが変わる（24枚中 ' + same + '枚しか重ならない）',
      same < 20, 'true');

    // 「並び」はモードと併用できる（モードは母集合、並びは順番）
    T.setMode('quality');
    dom.els.so.value = 'pa';
    dom.els.so._h.change({ target: dom.els.so });
    check('並びを触ってもモードは残る', T.getMode(), 'quality');
    const asc = T.getFiltered();
    check('並びが効いている（価格の安い順）', yen(asc[0]) <= yen(asc[10]), 'true');
    check('並びを変えても母集合は品質優先のまま', asc.length, ypAll);
    dom.els.so.value = 'default';

    // chips とセレクトの件数がモードに追従する（出る数と食い違わせない）
    T.setMode('quality');
    check('modePool が Yupoo だけ', T.modePool().length, ypAll);
    T.buildBrandSel();
    const nQ = (dom.els.br.innerHTML.match(/<option/g) || []).length;
    T.setMode('cospa');
    T.buildBrandSel();
    const nC = (dom.els.br.innerHTML.match(/<option/g) || []).length;
    check('品質優先のブランド数は少ない', nQ < nC, 'true');

    // ── ブランド欄が選びやすくなっているか
    T.setMode('cospa');
    T.buildBrandSel();
    const bh = dom.els.br.innerHTML;
    check('optgroup が2つ', (bh.match(/<optgroup/g) || []).length, 2);
    check('先頭は「すべてのブランド」', /^<option value="">すべてのブランド/.test(bh), 'true');
    const g1 = bh.slice(bh.indexOf('<optgroup'), bh.indexOf('</optgroup>'));
    const topNames = [...g1.matchAll(/<option value="([^"]*)"/g)].map(m => m[1]);
    check('上位グループは12件', topNames.length, 12);
    const cnt = {};
    T.dropDeadListings(raw)
      .forEach(p => { if (p.brand) cnt[p.brand] = (cnt[p.brand] || 0) + 1; });
    const expectTop = Object.keys(cnt).sort((a, b) => cnt[b] - cnt[a]).slice(0, 12);
    check('上位グループが件数の多い順', topNames.join(','), expectTop.join(','));
    // 選択中のブランドが上位に無くても上に出す（迷子にしない）
    T.selBrands.clear(); T.selBrands.add('Chanel');
    T.buildBrandSel();
    const g1b = dom.els.br.innerHTML;
    const head = g1b.slice(g1b.indexOf('<optgroup'), g1b.indexOf('</optgroup>'));
    check('選択中が上位グループに出る', head.includes('value="Chanel"'), 'true');
    check('選択中に selected が付く', /value="Chanel" selected/.test(g1b), 'true');
    T.selBrands.clear();

    // Yupoo 商品を持たないブランドは品質優先で0件。行き止まりにしない
    const ypBrands = new Set(raw.filter(p => p.yupoo).map(p => p.brand));
    const emptyBrand = [...new Set(raw.map(p => p.brand).filter(Boolean))]
      .find(b => !ypBrands.has(b));
    check('Yupoo 商品が無いブランドが実際にある', !!emptyBrand, 'true');
    T.setMode('quality');
    T.selBrands.clear(); T.selBrands.add(emptyBrand);
    T.applyFilters();
    check('そのブランドは品質優先で0件', T.getFiltered().length, 0);
    check('0件でもコスパへの案内が出る',
      dom.els.grid.innerHTML.includes("setMode('cospa')"), 'true');
    check('案内に件数が入る',
      /切り替えると [\d,]+ 件/.test(dom.els.grid.innerHTML), 'true');
    T.selBrands.clear();

    T.setMode('cospa');
    T.resetFilters();
    check('リセットで品質優先に戻る', T.getMode(), 'quality');
    check('リセット後の件数', T.getFiltered().length, ypAll);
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
    const { dom, T } = loadPage('catalog.html', '', { pdra_mode: 'std' });
    await T.init();
    check("消した 'std' が残っていても品質優先に落とす", T.getMode(), 'quality');
  }
  {
    const { dom, T } = loadPage('catalog.html', '', { pdra_mode: 'nonsense' });
    await T.init();
    check('知らない値は品質優先に落とす', T.getMode(), 'quality');
  }

  // ── 6. 先頭固定（旧「新着商品」セクション） ──
  // 2026-12-08、トップの「新着商品」セクションを畳んで、出していた12件を
  // 一覧の先頭へ移した。後ろの商品は下へ押しのけられる。
  //
  // 壊れ方が3通りあって、どれも件数だけでは見つからない:
  //   1. ALL は buildPageOrder() で並べ替えられた後の配列なので、
  //      .reverse() では最新が取れない（実際にやって、無関係な Yupoo 商品12件を
  //      「新着」として先頭に出した）。_i の降順で取ること
  //   2. 固定分はモードの絞り込みより後ろで足すので、重複除去を忘れると
  //      コスパで同じ商品が2回出る
  //   3. 絞っている間も固定してしまうと、検索語と無関係な12件が居座る
  //   4. 品質優先に混ぜてしまう。新着は全部 uufinds 側なので、
  //      「品質優先 = 選んだ Yupoo セラーの商品だけ」が崩れる（2026-12-11）
  console.log(NL + '=== 先頭固定（旧「新着商品」） ===');
  {
    const { dom, T } = loadPage('index.html', '');
    await T.init();
    const ALL = T.getALL();
    const pins = T.pinnedFirst(ALL);

    check('固定するのは12件', pins.length, 12);
    check('画像があるものだけ',
      pins.every(p => p.image && p.image !== 'null' && p.image.length > 4), 'true');
    // 新着は全部 uufinds 側。ここが false になったら _i の降順で取れていない
    check('products.json の新しい方から取っている',
      pins.every(p => !p.yupoo), 'true');
    check('  並べ替え後の配列でも最新が取れる',
      pins[0]._i === Math.max(...ALL.filter(
        p => p.image && p.image !== 'null' && p.image.length > 4).map(p => p._i || 0)),
      'true');

    // 2026-12-11、利用者の指示で「新着はすべてコスパモードの商品」に寄せた。
    // それまでは品質優先でも固定分を出していた（トップの「新着商品」
    // セクションだった頃の名残）。いまは品質優先には混ぜない。
    check('既定は品質優先', T.getMode(), 'quality');
    let r = T.getFiltered();
    check('品質優先に新着は出ない',
      r.some(p => pins.includes(p)), 'false');
    check('全部 Yupoo（モードが効いている）', r.every(p => p.yupoo), 'true');
    check('件数は Yupoo件数ちょうど',
      r.length, ALL.filter(p => p.yupoo).length);

    // コスパは母集合に新着が元から居るので、重複除去が効いていないと増える
    T.forceMode('cospa');
    r = T.getFiltered();
    check('コスパでも先頭12件が固定の12件',
      r.slice(0, 12).every((p, i) => p === pins[i]), 'true');
    check('コスパで重複しない（件数 = 全件）', r.length, ALL.length);
    check('  同じ商品が2回出ていない', new Set(r).size, r.length);

    // 絞っている間・並びを明示した間は固定しない
    // 固定が効いているかは「先頭に固定の12件がそのまま並んでいるか」で見る。
    // catalog-ui.js の pinFirst は pins.concat(残り) を返すか items をその
    // まま返すかの**二択**なので、これで確定的に分かる。
    //
    // 2026-12-17 まではここが
    //     q.slice(0, 12).some(p => pins.includes(p))   → false を期待
    // だった。**これは約8%の確率で誤って落ちる。** 並びの鍵 _r は読み込み
    // ごとに Math.random() で振られ、getFiltered() はその順に並べるので、
    // 固定が正しく切れていても固定分の商品が偶然そこに入る。実際に25回中
    // 2回落ちた。誤検知で落ちる検査は、本物の退行を「もう一度走らせたら
    // 通った」で見逃させるので、確定的な判定に替えた。
    //
    // 絞った結果が12件に満たないときは、そもそも固定されていない
    // （固定されていれば pins.concat(...) で必ず12件以上になる）。
    const noPin = (label, set) => {
      set();
      const q = T.getFiltered();
      const head = q.slice(0, pins.length);
      const pinnedAtHead = head.length === pins.length
        && head.every((p, i) => p === pins[i]);
      check(label, pinnedAtHead, 'false');
    };
    noPin('検索中は固定しない', () => { dom.els.search.value = 'nike'; });
    // QC枚数と価格で絞る条件は 2026-12-08 に消した。残った絞り込みで見る。
    noPin('仕入先で絞っている間は固定しない', () => {
      dom.els.search.value = ''; dom.els.ch.value = 'w';
    });
    noPin('カテゴリで絞っている間は固定しない', () => {
      dom.els.ch.value = ''; T.selCats.add(ALL.find(p => p.type).type);
    });
    noPin('並びを明示したら固定しない', () => {
      T.selCats.clear(); dom.els.so.value = 'pa';
    });
    dom.els.so.value = 'default';
    check('条件を戻すと固定が復活する', T.getFiltered()[0] === pins[0], 'true');

    // セクションの残骸が無いこと
    const html = fs.readFileSync(path.join(ROOT, 'index.html'), 'utf8');
    check('new-arrivals の残骸が無い', /new-arrivals/.test(html), 'false');
    // 語そのものは経緯の説明コメントに出てくるので、定義と呼び出しだけ見る
    check('renderNewArrivals の定義が無い',
      /function\s+renderNewArrivals/.test(html), 'false');
    check('renderNewArrivals の呼び出しが無い',
      /^\s*renderNewArrivals\(/m.test(html), 'false');
  }

  // ── 6b. モデル（シリーズ）別の帯 ──
  // 2026-05-18 に作り、2026-12-07 に利用者の指示で削除し、
  // 2026-12-11 に利用者の指示で復元した。
  //
  // 消されたときの理由2つが、復元後に再発していないかを測る:
  //   1. 「列の途中に横長の帯が挟まって並びが断ち切られる」
  //      → カード/帯 のトグルがあり、flat にすれば帯が1本も出ないこと
  //   2. 「件数表示とタイルの数が合わない（19,264 対 17,434）」
  //      → 件数は商品の実数のままで、タイルの数にすり替わっていないこと。
  //        食い違いの説明を #band-note に出していること
  //
  // 帯が出るのはスニーカーだけ（model を持つ 1,861件のうち 1,782件）。
  // それが復元の理由そのものなので、スニーカーで必ず帯が出ることも見る。
  console.log(NL + '=== モデル別の帯（カード / 帯 の切り替え） ===');
  {
    const { dom, T } = loadPage('catalog.html', '');
    await T.init();
    const views = () => dom.document.getElementById('views');
    check('既定は帯', T.getView(), 'groups');
    T.forceMode('cospa');            // 母集合を全件にして数を安定させる
    T.applyFilters();
    const items = T.getFiltered();
    check('全商品が母集合', items.length, BASELINE['条件なし']);

    /* 2026-12-12 の利用者の指示
       「帯は絞り込みをしていない状態で表示しないでください」。
       絞り込む前は1本も畳まない。 */
    check('絞り込む前は「絞り込みなし」', T.hasFilter(), 'false');
    check('  帯は出ない', T.bandsOn(), 'false');
    check('  タイル数 = 商品数', T.getGroups().length, items.length);
    check('  畳んだ内訳も出ない', dom.els['band-note'].textContent, '');
    check('  カード/帯 のトグルを隠している', views().hidden, 'true');

    /* スニーカーに絞ると帯が出る（復元の理由そのもの）。
       SNEAKERS は 3,059件。2件以上のシリーズは9本で 1,778件を畳む。 */
    T.selCats.add('SNEAKERS');
    T.applyFilters();
    check('絞り込むと「絞り込みあり」', T.hasFilter(), 'true');
    check('  帯が出る', T.bandsOn(), 'true');
    check('  トグルを出す', views().hidden, 'false');
    const sitems = T.getFiltered(), groups = T.getGroups();
    check('  スニーカーの件数', sitems.length, 2979);
    check('  タイルは商品より少ない（帯が畳んでいる）',
      groups.length < sitems.length, 'true');
    const b = T.bandSummary(groups);
    check('  帯になるシリーズ数', b.series, 9);
    check('  帯が畳んだ商品数', b.folded, 1775);
    /* 2026-12-12 からシリーズの付いていない商品は「未分類」1本にまとまる。
       「シリーズ」は2件以上そろった model だけ。SNEAKERS の model は
       13種あるが、2件以上は9種。残り4種（1件ずつ）と model を持たない
       1,277件、合わせて 1,281件が「未分類」へ入る。 */
    check('  タイル数 = シリーズ9 + 未分類1本', groups.length, 10);
    check('  いちばん下が「未分類」', groups[groups.length - 1].name, '未分類');
    check('  未分類が畳む商品数（1件だけの model 4件を含む）', b.rest, 1204);
    check('  どの商品もどれか1つのタイルに入る',
      groups.reduce((n, g) => n + (g.items ? g.items.length : 1), 0), sitems.length);

    // 消された理由2。件数はタイルの数ではなく商品の実数
    check('  件数表示は商品の実数', dom.els.count.textContent, (2979).toLocaleString());
    check('  タイル数にすり替わっていない',
      dom.els.count.textContent === groups.length.toLocaleString(), 'false');
    check('  畳んだ内訳を併記している',
      /1,775 件を 9 シリーズ/.test(dom.els['band-note'].textContent), 'true');
    check('  未分類の分も併記している',
      /1,204 件を「未分類」/.test(dom.els['band-note'].textContent), 'true');

    // 消された理由1。flat にすれば畳まれない
    T.setView('flat');
    check('すべてに切り替わる', T.getView(), 'flat');
    check('  絞り込んでいても帯は出ない', T.bandsOn(), 'false');
    check('  タイル数 = 商品数', T.getGroups().length, sitems.length);
    check('  件数は変わらない', dom.els.count.textContent, (2979).toLocaleString());
    check('  併記は消える', dom.els['band-note'].textContent, '');
    check('  トグルは出たまま（帯に戻せる）', views().hidden, 'false');
    check('  選んだ並べ方が保存される', global.localStorage.getItem('pdra_view'), 'flat');

    // 絞り込みを外したらトグルも引っ込む
    T.setView('groups');
    T.selCats.clear();
    T.applyFilters();
    check('絞り込みを外すとトグルが引っ込む', views().hidden, 'true');
    check('  帯も引っ込む', T.getGroups().length, items.length);
  }
  {
    // トップページ。ここが「絞り込まずに眺める」面なので、
    // 列の途中に帯が挟まっていたのは主にこのページ
    const { dom, T } = loadPage('index.html', '');
    await T.init();
    check('トップ: 絞り込みなしで始まる', T.hasFilter(), 'false');
    check('  帯は出ない', T.bandsOn(), 'false');
    check('  帯の要素が1本も無い',
      dom.els.grid.children.filter(c => c.className === 'model-group').length, 0);
    check('  トグルを隠している', dom.document.getElementById('views').hidden, 'true');
    T.pickCat('SNEAKERS');
    check('  スニーカーに絞ると帯が出る', T.bandsOn(), 'true');
    check('  トグルも出る', dom.document.getElementById('views').hidden, 'false');
  }
  {
    /* 描画そのものは作った母集合で測る。実データだと「1ページ目に帯が来るか」が
       並び順に左右されて測れない（コスパ順では QC写真を持たない帯の商品が
       後ろへ回るので、1ページ目に1本も来ない）。並び順に依存する検査は
       空振りするか、たまに落ちる。 */
    const { dom, T } = loadPage('catalog.html', '');
    await T.init();
    T.forceMode('cospa');
    T.setALL([
      { title: 'AF1 白', type: 'SNEAKERS', brand: 'Nike', model: 'AF1',
        seller: 'その店', batch: 'LJR Batch', image: 'https://e/1.jpg', price_jpy: 1000, _i: 1 },
      { title: 'AF1 黒', type: 'SNEAKERS', brand: 'Nike', model: 'AF1',
        seller: 'その店', batch: 'PK Batch', image: 'https://e/2.jpg', price_jpy: 1100, _i: 2 },
      { title: '財布', type: 'WALLETS', brand: 'LV',
        seller: 'その店', image: 'https://e/3.jpg', price_jpy: 900, _i: 3 },
    ]);
    /* 帯が出るのは絞り込んでいるときだけ（2026-12-12）。3件を残したまま
       絞るために、全部に同じ仕入先を持たせて仕入先で絞る
       （カテゴリで絞ると財布が落ちる） */
    T.selSellers.add('その店');

    T.forceView('groups');
    T.applyFilters();
    check('帯モード: タイルは 帯1本 + 未分類1本', T.getGroups().length, 2);
    let kinds = dom.els.grid.children.map(c => c.className);
    check('  帯の要素が2本', kinds.filter(k => k.startsWith('model-group')).length, 2);
    check('  ふつうのカードは出ない（未分類にまとまる）',
      kinds.filter(k => k === 'card').length, 0);
    check('  いちばん下が未分類', kinds[kinds.length - 1], 'model-group model-group-rest');
    check('  件数は商品の実数(3)のまま', dom.els.count.textContent, '3');
    check('  併記は「2 件を 1 シリーズ」と「1 件を「未分類」」',
      /2 件を 1 シリーズ.*1 件を「未分類」/.test(dom.els['band-note'].textContent), 'true');
    /* 中のカードは開いたときに作る。スニーカーの帯表示は 1,290タイル →
       14タイルになったので、全部先に作ると最初の描画で 709〜1,277枚の
       カードを組むことになる（実測 45.5ms / 709枚） */
    const band = dom.els.grid.children[0];
    const inBand = band.children[1].children[1];
    check('  中のカードは開くまで作らない', inBand.children.length, 0);
    band.children[0]._h.click();
    // 2件は別々のバッチ（LJR / PK）なので、開いて出るのは最初のバッチの1枚
    check('  開くと最初のバッチの分が作られる', inBand.children.length, 1);
    check('  未分類にも中身が入る（開くと1枚）', (() => {
      const r = dom.els.grid.children[1];
      r.children[0]._h.click();
      return r.children[1].children[1].children.length;
    })(), 1);

    T.setView('flat');
    check('すべてモード: タイル3枚', T.getGroups().length, 3);
    kinds = dom.els.grid.children.map(c => c.className);
    check('  帯は1本も出ない', kinds.filter(k => k.startsWith('model-group')).length, 0);
    check('  全部ふつうのカード', kinds.filter(k => k === 'card').length, 3);
    check('  件数は変わらない', dom.els.count.textContent, '3');
  }
  {
    /* シリーズが1本も無いときは「未分類」を作らない。
       model を持つのは 21,284件のうち 1,861件（ほぼ SNEAKERS）だけなので、
       バッグや財布に絞ると全部がシリーズ無しになる。それを1本に畳むと
       帯が1本あるだけで商品が1つも見えなくなる。 */
    const { dom, T } = loadPage('catalog.html', '');
    await T.init();
    T.forceMode('cospa');
    T.setALL([
      { title: '財布A', type: 'WALLETS', brand: 'LV', seller: 'その店',
        image: 'https://e/1.jpg', price_jpy: 900, _i: 1 },
      { title: '財布B', type: 'WALLETS', brand: 'LV', seller: 'その店',
        image: 'https://e/2.jpg', price_jpy: 950, _i: 2 },
    ]);
    T.selSellers.add('その店');
    T.forceView('groups');
    T.applyFilters();
    check('シリーズが無ければ未分類も作らない', T.getGroups().length, 2);
    check('  全部ふつうのカード',
      dom.els.grid.children.filter(c => c.className === 'card').length, 2);
    check('  併記も出ない', dom.els['band-note'].textContent, '');
  }
  {
    /* シリーズに入る商品の方が少なければ、そもそも畳まない。
       Tシャツは 2,985件のうちシリーズ（2件以上の model）に入るのが
       6件しかない。畳むと「帯1本 + 未分類2,979件」になって商品が
       1つも見えなくなる。 */
    const { dom, T } = loadPage('catalog.html', '');
    await T.init();
    T.forceMode('cospa');
    T.selCats.add('T-SHIRTS');
    T.applyFilters();
    const items = T.getFiltered();
    check('Tシャツ: 件数', items.length, 2346);
    check('  シリーズが少数なので畳まない', T.getGroups().length, items.length);
    check('  未分類も作らない', T.getGroups().filter(g => g.rest).length, 0);
    check('  併記も出ない', dom.els['band-note'].textContent, '');
  }
  {
    /* 畳むかどうかの境目。シリーズに入る数 >= 入らない数 のとき畳む。 */
    const mk = (i, model) => ({
      title: 'x' + i, type: 'SNEAKERS', brand: 'Nike', model: model,
      seller: 'その店', image: 'https://e/' + i + '.jpg', price_jpy: 1000 + i, _i: i,
    });
    const run = (all) => {
      const { T } = loadPage('catalog.html', '');
      return T.init().then(() => {
        T.forceMode('cospa');
        T.setALL(all);
        T.selSellers.add('その店');
        T.forceView('groups');
        T.applyFilters();
        return T.getGroups();
      });
    };
    // シリーズ2件 + シリーズ無し2件 → 2 >= 2 なので畳む（帯1 + 未分類1）
    let g = await run([mk(1, 'AF1'), mk(2, 'AF1'), mk(3), mk(4)]);
    check('境目: シリーズ2 対 その他2 なら畳む', g.length, 2);
    check('  うち1本が未分類', g.filter(x => x.rest).length, 1);
    // シリーズ2件 + シリーズ無し3件 → 2 < 3 なので畳まない
    g = await run([mk(1, 'AF1'), mk(2, 'AF1'), mk(3), mk(4), mk(5)]);
    check('境目: シリーズ2 対 その他3 なら畳まない', g.length, 5);
    check('  帯は1本も無い', g.filter(x => x.type === 'group').length, 0);
    // 1件しかない model はシリーズではない → 未分類へ
    g = await run([mk(1, 'AF1'), mk(2, 'AF1'), mk(3, 'NB530'), mk(4)]);
    check('1件だけの model はシリーズに数えない', g.length, 2);
    check('  未分類に2件（NB530 と model 無し）',
      g[g.length - 1].items.length, 2);
  }
  {
    // 保存した並べ方が復元されるか
    const { T } = loadPage('catalog.html', '', { pdra_view: 'flat' });
    await T.init();
    check('保存した「すべて」が復元される', T.getView(), 'flat');
  }
  {
    // 復元の理由そのもの: スニーカーに絞ったら帯が出る
    const { T } = loadPage('catalog.html', '?cat=SNEAKERS');
    await T.init();
    T.forceMode('cospa');
    T.applyFilters();
    const b = T.bandSummary(T.getGroups());
    check('スニーカーで帯が出る', b.series > 0, 'true');
    check('  スニーカーの帯が畳む商品数は1,700件超', b.folded > 1700, 'true');
  }

  // ── 6c. スマホの絞り込み引き出し ──
  // 2026-12-11。headless Chrome で 390x844 を実測したら catalog.html の
  // <header> が 422.5px（画面の 51%）で、header 全体が sticky なので
  // どこまでスクロールしても半分覆われ、同時に見えるカードは3〜4枚だった。
  // 選択4つとリセットを下から出るシートへ移して 165px（20%）にした。
  // 寸法は node measure_ui.mjs が測る。ここで見るのは状態の移り方。
  {
    const { dom, T } = loadPage('catalog.html', '');
    await T.init();
    const get = id => dom.document.getElementById(id);
    const btn = get('filt-btn'), rest = get('bar-rest'),
          ov = get('sheet-ov'), n = get('filt-n'), badge = get('filt-badge');

    check('はじめは閉じている', rest.classList.contains('open'), 'false');
    // モックは HTML を解析しないので、初期値はファイルで見る
    check('  markup の初期値が aria-expanded="false"',
      fs.readFileSync('catalog.html', 'utf8')
        .includes('aria-expanded="false"'), 'true');
    // 件数（.cnt）はスマホの1行目に入らないので隠してある。その代わりに
    // ボタンへ商品の実数を出す。ここが空だと件数がどこにも出なくなる。
    check('  ボタンに件数が入る', n.textContent,
      '· ' + T.getFiltered().length.toLocaleString());
    check('  絞り込み0件ならバッジは空', badge.textContent, '');
    check('  絞り込み0件なら has-filter が付かない',
      btn.classList.contains('has-filter'), 'false');

    T.toggleFilterSheet();
    check('押すと開く', rest.classList.contains('open'), 'true');
    check('  覆いも出る', ov.classList.contains('open'), 'true');
    check('  aria-expanded が true', btn.getAttribute('aria-expanded'), 'true');

    T.toggleFilterSheet();
    check('もう一度押すと閉じる', rest.classList.contains('open'), 'false');
    check('  覆いも消える', ov.classList.contains('open'), 'false');

    T.toggleFilterSheet(true);
    T.toggleFilterSheet(false);
    check('false を渡すと必ず閉じる', rest.classList.contains('open'), 'false');

    // Esc で閉じる（wireUI が document に付けた handler を直に呼ぶ）
    T.toggleFilterSheet(true);
    dom.document.fire('keydown', { key: 'Escape' });
    check('Esc で閉じる', rest.classList.contains('open'), 'false');
    T.toggleFilterSheet(true);
    dom.document.fire('keydown', { key: 'a' });
    check('  Esc 以外では閉じない', rest.classList.contains('open'), 'true');
    T.toggleFilterSheet(false);

    // 数えるのは「引き出しの中にあって、閉じていると見えない条件」だけ。
    // 検索語はヘッダーに出たままなので数えない。ここを取り違えると
    // 「絞り込んでいないのにバッジが出る」ことになる。
    check('はじめの絞り込み数は0', T.sheetFilterCount(), 0);
    dom.els.ch.value = 'w';
    T.applyFilters();
    check('仕入先を選ぶと1', T.sheetFilterCount(), 1);
    check('  バッジに 1 が出る', badge.textContent, '1');
    check('  has-filter が付く', btn.classList.contains('has-filter'), 'true');
    check('  件数も減る', Number(n.textContent.replace(/[^0-9]/g, ''))
      < T.getALL().length, 'true');
    dom.els.so.value = 'pa';
    T.applyFilters();
    check('並びも数える', T.sheetFilterCount(), 2);
    dom.els.so.value = 'default';
    dom.els.ch.value = '';
    T.applyFilters();
    check('戻すと0', T.sheetFilterCount(), 0);
    check('  バッジも空に戻る', badge.textContent, '');

    // カテゴリは 2026-12-15 から**引き出しの中**にある。syncMobileFilters()
    // が .tabrow ごとシートへ運ぶので、閉じると見えない。だから数える。
    //
    // 2026-12-19 まで数えていなかった（この行は「カテゴリは数えない」と
    // 書いて、間違った側を固定していた）。390px で実測すると、カテゴリだけ
    // 選んでシートを閉じたとき 19,779件 → 4,983件 に減っているのに
    // バッジが空のまま。**なぜ件数が少ないのかが画面のどこにも出ない。**
    T.pickCat('SNEAKERS');
    check('カテゴリを数える（引き出しの中にある）', T.sheetFilterCount(), 1);
    check('  バッジに 1 が出る', badge.textContent, '1');
    check('  has-filter が付く', btn.classList.contains('has-filter'), 'true');
    check('  件数も減る', T.getFiltered().length < T.getALL().length, 'true');
    dom.els.ch.value = 'w';
    T.applyFilters();
    check('  仕入先と足し合わせる', T.sheetFilterCount(), 2);
    check('  バッジは 2', badge.textContent, '2');
    dom.els.ch.value = '';
    T.selCats.clear();
    T.applyFilters();
    check('  どちらも外すと0に戻る', T.sheetFilterCount(), 0);
    check('  バッジも空に戻る', badge.textContent, '');
    // ブランドとセラーは前から数えている。カテゴリを足して壊していない証拠
    T.selBrands.add('Dior');
    T.selSellers.add('godmall');
    T.pickCat('BAGS');
    check('  3つ重ねると3', T.sheetFilterCount(), 3);
    T.selBrands.clear(); T.selSellers.clear(); T.selCats.clear();
    T.applyFilters();

    // リセットは引き出しを閉じる（開いたまま条件が消えると何が起きたか
    // 分からない）
    T.toggleFilterSheet(true);
    T.resetFilters();
    check('リセットで引き出しが閉じる', rest.classList.contains('open'), 'false');
  }

  // ── 6d. index.html では何もしない ──
  // catalog-ui.js は index.html にも読まれる。あちらは .drawer の別実装で
  // #filt-btn を持たないので、上の3つは「何もしない」のが正しい。
  // 門番を外すと index.html の一覧が丸ごと落ちる（init が wireUI で止まる）。
  {
    const { dom, T } = loadPage('index.html', '');
    await T.init();
    // モックは getElementById で必ず要素を作ってしまうため、ここでは
    // 「本物の index.html に id が無い」ことをファイルで見る。
    const idx = fs.readFileSync('index.html', 'utf8');
    check('index.html に絞り込みボタンは無い',
      idx.includes('id="filt-btn"'), 'false');
    check('  引き出しも無い', idx.includes('id="bar-rest"'), 'false');
    // それでも一覧は出ている（init が落ちていない証拠）
    check('  それでも一覧は出る', T.getALL().length > 0, 'true');
    check('  件数も入る', dom.els.count.textContent.length > 0, 'true');
  }

  // ── 7. 配色の切り替え（明/暗） ──
  // CSS と head の script が噛み合っているかを、ファイルの中身で見る。
  // 実際の見た目は見られないので、崩れる条件を構造で押さえる。
  console.log(NL + '=== 配色の切り替え（明/暗） ===');
  {
    const VARS = ['--bg', '--s1', '--s2', '--s3', '--border', '--border2',
                  '--text', '--muted', '--muted2', '--accent', '--accent2',
                  '--accent-dark', '--accent-soft', '--qc', '--on-accent'];
    for (const f of ['index.html', 'catalog.html', 'search.html']) {
      const s = fs.readFileSync(path.join(ROOT, f), 'utf8').replace(/\r\n/g, '\n');
      const root = (s.match(/:root\{([^}]*)\}/) || [])[1] || '';
      const dark = (s.match(/html\[data-theme=dark\]\{([^}]*)\}/) || [])[1] || '';
      // 明色で定義した変数は、暗色でも全部上書きしないと色が混ざる
      const miss = VARS.filter(v => root.includes(v + ':') && !dark.includes(v + ':'));
      check(f + ' 暗色が明色の変数を網羅', miss.join(',') || 'なし', 'なし');
      check(f + ' color-scheme を両方に',
        /:root\{[^}]*color-scheme:light/.test(s)
        && /html\[data-theme=dark\]\{color-scheme:dark/.test(s), 'true');
      // 描画前に効かせたいので、script は <style> より前に要る
      const iJs = s.indexOf("localStorage.getItem('pdra_theme')");
      const iCss = s.indexOf('<style>');
      check(f + ' 配色の script が CSS より前', iJs >= 0 && iJs < iCss, 'true');
      // ボタンは nav の中（flex の子）に入っていないと並びが崩れる
      const nav = (s.match(/<nav[\s\S]*?<\/nav>/) || [''])[0];
      check(f + ' ボタンが nav の中', nav.includes('id="theme-btn"'), 'true');
      check(f + ' ボタンは button 要素', /<button[^>]*id="theme-btn"/.test(s), 'true');
      // 暗色では accent を明るくするので、白文字のままだと読めない
      const bad = [...s.matchAll(/\{[^{}]*\}/g)].filter(m =>
        /background(-color)?:\s*var\(--(accent|accent2|accent-dark)\)/.test(m[0])
        && /color:\s*#fff(fff)?\b/.test(m[0]));
      check(f + ' accent 背景に白文字が残っていない', bad.length, 0);
    }
  }

  // 配色の script を実際に動かす。構造だけ見ても、保存や OS 設定の
  // 読み分けが合っているかは分からない
  console.log('  ── 配色の script の動き');
  {
    const html = fs.readFileSync(path.join(ROOT, 'catalog.html'), 'utf8')
      .replace(/\r\n/g, '\n');
    // head の配色 script（init() を持たない方）を取り出す
    let js = null;
    for (const c of html.matchAll(/<script>\n([\s\S]*?)\n<\/script>/g)) {
      if (c[1].includes("pdra_theme")) { js = c[1]; break; }
    }
    check('配色の script を取り出せた', !!js, 'true');

    const run = (saved, osDark) => {
      const el = { id: 'theme-btn', textContent: '', title: '', _a: {},
        setAttribute(k, v) { this._a[k] = v; } };
      const store = {};
      if (saved !== null) store.pdra_theme = saved;
      const ctx = {
        document: {
          documentElement: { dataset: {} },
          getElementById: id => (id === 'theme-btn' ? el : null),
          addEventListener: () => {},
        },
        localStorage: {
          getItem: k => (k in store ? store[k] : null),
          setItem: (k, v) => { store[k] = v; },
        },
        matchMedia: () => ({ matches: osDark }),
        window: null,
      };
      ctx.window = ctx;
      const f = new Function('document', 'localStorage', 'matchMedia', 'window',
        js + '\nreturn {theme:document.documentElement.dataset.theme,' +
        'btn:arguments[0].getElementById("theme-btn"),store:localStorage,' +
        'toggle:window.toggleTheme};');
      const r = f(ctx.document, ctx.localStorage, ctx.matchMedia, ctx);
      return { r, el, store, d: ctx.document.documentElement };
    };

    // 保存が無いときは OS の設定に従う
    let t = run(null, true);
    check('保存なし + OS が暗 → 暗', t.d.dataset.theme, 'dark');
    check('  ボタンが太陽になる', t.el.textContent, '\u2600\ufe0f');
    check('  aria-pressed が true', t.el._a['aria-pressed'], 'true');
    t = run(null, false);
    check('保存なし + OS が明 → 明', t.d.dataset.theme, 'light');
    check('  ボタンが月になる', t.el.textContent, '\ud83c\udf19');

    // 保存があれば OS より優先する
    t = run('light', true);
    check('保存 light は OS の暗より優先', t.d.dataset.theme, 'light');
    t = run('dark', false);
    check('保存 dark は OS の明より優先', t.d.dataset.theme, 'dark');

    // 知らない値は OS の設定に落ちる
    t = run('nonsense', true);
    check('知らない値は OS に落ちる', t.d.dataset.theme, 'dark');

    // 切り替えが効いて、保存されること
    t = run('light', false);
    t.r.toggle();
    check('切り替えで暗になる', t.d.dataset.theme, 'dark');
    check('  保存される', t.store.pdra_theme, 'dark');
    check('  ボタンも変わる', t.el.textContent, '\u2600\ufe0f');
    t.r.toggle();
    check('もう一度押すと明に戻る', t.d.dataset.theme, 'light');
    check('  保存も戻る', t.store.pdra_theme, 'light');
  }

  // ── 購入ボタンの行き先 ────────────────────────────
  // index.html は products.json を**そのまま**読む。oopbuy も c も無い形。
  // data/cat/*.json を前提にした試験しか無かったので、トップページの
  // 購入ボタンが Kakobuy のままだったことに気づけなかった。
  // ここでは prepData を通さない生の形で測る。
  {
    const { T } = loadPage('index.html', '');
    const bare = JSON.parse(fs.readFileSync(path.join(ROOT, 'products.json'), 'utf8')).products;
    // 仕入先として変換できるはずのホスト。ここが残ったら変換の取りこぼし。
    const SHOP = /(^|\.)(weidian\.com|youshop\d*\.com|taobao\.com|tmall\.com|tmall\.hk|1688\.com)$/;
    const tally = () => {
      const r = { kako: 0, oop: 0, none: 0, short: 0, junk: 0, shop: 0, sample: '', junkEx: [] };
      for (const p of bare) {
        const u = T.buyLinkOf({          // oopbuy と c を持たない形に揃える
          title: p.title, purchase: p.purchase, kakobuy: p.kakobuy, yupoo: p.yupoo,
        });
        if (/kakobuy\.com/.test(u)) { r.kako++; if (!r.sample) r.sample = u; continue; }
        if (u.startsWith('https://oopbuy.com/')) { r.oop++; continue; }
        if (u === '#') { r.none++; continue; }
        // Oopbuy でも '#' でもない＝代行業者を通らず、そのURLへ直行する
        let host = '';
        try { host = new URL(u).hostname.toLowerCase(); } catch (e) { host = ''; }
        // 仕入先のホストで、かつ商品IDらしい数字を持っているのに Oopbuy に
        // ならなかったものだけを「取りこぼし」と数える。出品者の管理画面
        // （d.weidian.com/weidian-pc/...）のように商品IDが無いものは、
        // 元から商品URLではないのでごみに入れる。
        if (/youshop/.test(host)) r.short++;        // 展開できていない短縮リンク
        else if (SHOP.test(host) && /\d{8,}/.test(u)) r.shop++;
        else { r.junk++; if (r.junkEx.length < 3) r.junkEx.push(u.slice(0, 40)); }
      }
      return r;
    };

    const before = tally();              // 展開表を入れない状態
    check('products.json だけで作っても Kakobuy は出ない',
      before.kako + (before.sample ? ' 例:' + before.sample.slice(0, 60) : ''), 0);
    check('  行き先が無いのは 100 件未満', before.none < 100, true);

    // 短縮リンク（k.youshop10.com/xxxx）は商品IDを持たない。展開表を渡すまでは
    // Oopbuy を組めず、出品者の店へ飛ぶ。これが 2026-12-09 に見つかった 479 件。
    check('展開表が無いと短縮リンクが出品者の店へ落ちる', before.short > 0, true);

    const sl = JSON.parse(fs.readFileSync(path.join(ROOT, 'shortlinks.json'), 'utf8'));
    T.oopbuyUseShortlinks(sl);
    const after = tally();
    check('展開表を入れると出品者の店へ飛ぶものは 0 件', after.short, 0);
    check('  Oopbuy が ' + before.short + ' 件増える', after.oop - before.oop, before.short);
    check('  行き先が無い件数は増えない', after.none <= before.none, true);
    check('  Oopbuy になるのは 99.5% 以上',
      after.oop > bare.length * 0.995, true);
    // 残るのは商品URLですらないごみ（Discord 招待・TikTok・「下架」など）だけ。
    // 仕入先のホストが残っていたら変換の取りこぼしなので、そこは 0 を要求する。
    check('  変換の取りこぼし（仕入先URLのまま）は 0 件', after.shop, 0);
    check('  残りは商品URLでないごみ ' + after.junk + ' 件 例:' + after.junkEx.join(' / '),
      after.junk < 60, true);

    // 古い data/cat をキャッシュで掴んでいる状態（kakobuy だけがある形）。
    const stale = { kakobuy: bare.find(p => p.kakobuy && /url=/.test(p.kakobuy)).kakobuy };
    check('古いキャッシュの形でも Oopbuy に直る',
      T.buyLinkOf(stale).startsWith('https://oopbuy.com/'), true);
  }

  // 購入ボタンの文字とマーク（2026-12-09）。
  // 行き先が Oopbuy のときだけ「Oopbuy」とマークを出す。そうでないボタンに
  // 出すと行き先を偽ることになるので、そこは「購入」のまま。
  {
    const { T } = loadPage('index.html', '');
    const sl = JSON.parse(fs.readFileSync(path.join(ROOT, 'shortlinks.json'), 'utf8'));
    T.oopbuyUseShortlinks(sl);
    const htmlOf = (p) => T.makeCard(p, 0).innerHTML;
    const btn = (p) => (htmlOf(p).match(/<a class="(btn-buy[^"]*)"[^>]*>([^<]*)</) || []).slice(1);

    const oop = btn({ title: 'x', oopbuy: 'https://oopbuy.com/product/WEIDIAN/1?&a=b' });
    check('行き先が Oopbuy ならボタンは「Oopbuy」', oop[1], 'Oopbuy');
    check('  マークを出す class が付く', oop[0], 'btn-buy oop');

    const raw = btn({ title: 'x', purchase: 'https://discord.gg/abc' });
    check('行き先が Oopbuy でなければ「購入」のまま', raw[1], '購入');
    check('  マークの class は付かない', raw[0], 'btn-buy');

    const none = btn({ title: 'x' });
    check('行き先が無いときも「購入」のまま', none[1] + ' / ' + none[0], '購入 / btn-buy');

    // 本番のデータ全件で、マーク付きのボタンの行き先が必ず Oopbuy か。
    const bare = JSON.parse(fs.readFileSync(path.join(ROOT, 'products.json'), 'utf8')).products;
    let lying = 0, marked = 0, ex = '';
    for (const p of bare) {
      const h = htmlOf(p);
      const m = h.match(/<a class="(btn-buy[^"]*)" href="([^"]*)"/);
      if (!m) continue;
      if (!/\boop\b/.test(m[1])) continue;
      marked++;
      if (!m[2].startsWith('https://oopbuy.com/')) { lying++; if (!ex) ex = m[2].slice(0, 50); }
    }
    check('マーク付きのボタンが Oopbuy 以外へ行くことは無い', lying + (ex ? ' 例:' + ex : ''), 0);
    check('  マークが付くのは ' + marked + ' 件', marked > bare.length * 0.99, true);
  }

  // 日本語で引けること（2026-12-13）。
  // それまで検索は素の includes で、データはブランドもモデルも Latin なので
  //   ナイキ 0 / NIKE 1,789   ジョーダン 0   シュプリーム 0
  //   ダンク 0 / DUNK 144     エアフォース 0   黒 0 / black 486
  // だった。日本語のサイトで日本語のブランド名が1件も引けない状態。
  {
    const { dom, T } = loadPage('catalog.html', '');
    await T.init();
    T.forceMode('cospa');          // 全件を母集合にする（品質優先は yupoo のみ）
    T.buildChips(); T.buildBrandSel(); T.buildSellerSel();

    check('ひらがなはカタカナに寄せる', T.normQuery('ないき'), 'ナイキ');
    check('  全角英字は半角小文字に', T.normQuery('ＮＩＫＥ'), 'nike');
    check('  前後の空白は落とす', T.normQuery('  NIKE  '), 'nike');
    check('カナから Latin の別名が出る', T.searchTerms('ナイキ').includes('nike'), true);
    check('  打っている途中（前方一致）でも出る', T.searchTerms('ナイ').includes('nike'), true);
    check('  ひらがなで打っても出る', T.searchTerms('ないき').includes('nike'), true);
    check('  打った言葉そのものは必ず残る', T.searchTerms('NIKE')[0], 'nike');
    check('  1文字の別名は完全一致だけ',
      T.searchTerms('黒').includes('black') && !T.searchTerms('黒い').includes('black'), true);
    check('  灰のように綴りが2つあるものは両方',
      T.searchTerms('灰').includes('grey') && T.searchTerms('灰').includes('gray'), true);
    check('  空なら何も探さない', T.searchTerms('  ').length, 0);

    T.getFiltered();               // els.search を作らせる（遅延生成）
    const n = (q) => { dom.els.search.value = q; return T.getFiltered().length; };
    const was0 = ['ナイキ', 'ジョーダン', 'シュプリーム', 'ダンク', 'エアフォース',
                  '黒', 'エッセンシャルズ', 'ルイヴィトン', 'クロムハーツ', 'イージー'];
    const zero = was0.filter(q => n(q) === 0);
    check('前は0件だった言葉がすべて当たる', zero.join(',') || 'なし', 'なし');
    check('  ナイキ = NIKE', n('ナイキ'), n('NIKE'));
    check('  ないき = NIKE', n('ないき'), n('NIKE'));
    check('  ヴィトン = ルイヴィトン', n('ヴィトン'), n('ルイヴィトン'));

    // model を探すようにしたぶん増える
    check('model も探す: AF1 は 300件超', n('AF1') > 300, true);
    check('  ダンクは DUNK と同じ', n('ダンク'), n('DUNK'));
    // 日本語のカテゴリ名も探す
    check('日本語のカテゴリ名で引ける: スニーカー', n('スニーカー') > 2900, true);
    check('  バッグ', n('バッグ') > 4500, true);
    // Latin で打つ人を壊していない
    check('Latin はそのまま効く: supreme', n('supreme'), n('Supreme'));

    // 死んだ別名を作らない。表の綴りが実データのどこにも無ければ無意味
    const bare = JSON.parse(fs.readFileSync(path.join(ROOT, 'products.json'), 'utf8')).products;
    const hay = bare.map(p => (T.cleanTitle(p.title) + ' ' + p.type + ' ' +
      (p.model || '') + ' ' + (p.brand || '') + ' ' + (p.seller || '')).toLowerCase());
    const dead = [];
    for (const k of Object.keys(T.JA_ALIAS)) {
      for (const v of T.JA_ALIAS[k].split('|')) {
        if (!hay.some(h => h.includes(v))) dead.push(k + '→' + v);
      }
    }
    check('どの別名も実データに当たる', dead.join(' ') || 'なし', 'なし');
    check('  別名は ' + Object.keys(T.JA_ALIAS).length + ' 語',
      Object.keys(T.JA_ALIAS).length >= 100, true);
  }

  // 一覧のカードから商品ページへ行けること（2026-12-13）。
  // それまで /catalog と / のカードは <div> で、中のリンクは Oopbuy（外部）と
  // QC（外部）の2本だけだった。19,217枚ある商品ページがサイトの導線から
  // 一度も参照されておらず、カードを押しても何も起きなかった。
  // 生成ページ（/category/ など）のカードは最初からリンクだったので、
  // 同じ見た目のカードが場所によって押せたり押せなかったりしていた。
  {
    const { T } = loadPage('catalog.html', '');
    const mk = (y, pid) => ({ title: 'テスト品', brand: 'NIKE', type: 'SNEAKERS',
      yupoo: y || '', pid: pid || undefined, image: 'https://x/y.jpg' });

    check('album_id を yupoo の URL から読む',
      T.productUid(mk('https://a.x.yupoo.com/albums/123456?uid=1')), '123456');
    check('  yupoo が無ければ pid', T.productUid(mk('', 'uu-9')), 'uu-9');
    check('  どちらも無ければ空', T.productUid(mk('', '')), '');

    // ページの一覧を読む前はリンクにしない（404 を作らない）
    T.setPageIds(null);
    check('一覧が届く前はリンクにしない',
      T.productUrl(mk('https://a.x.yupoo.com/albums/123456')), '');

    T.setPageIds(new Set(['123456']));
    check('ページがある商品はリンクになる',
      T.productUrl(mk('https://a.x.yupoo.com/albums/123456')), '/products/123456');
    check('  ページが無い商品はリンクにしない',
      T.productUrl(mk('https://a.x.yupoo.com/albums/999999')), '');

    const html = T.makeCard(mk('https://a.x.yupoo.com/albums/123456'), 0).innerHTML;
    check('  写真が <a class="card-ph"> になる',
      /<a class="card-ph" href="\/products\/123456">/.test(html), true);
    check('  題名もリンクになる',
      /<div class="card-title"><a href="\/products\/123456">/.test(html), true);
    check('  写真のリンクは閉じている', (html.match(/<\/a>/g) || []).length >= 3, true);
    check('  購入ボタンは外部のまま',
      /<a class="btn-buy[^"]*" href="[^"]*" target="_blank"/.test(html), true);

    const html2 = T.makeCard(mk('https://a.x.yupoo.com/albums/999999'), 0).innerHTML;
    check('ページが無ければ今までどおり <div class="card-ph">',
      /<div class="card-ph">/.test(html2) && !/<a class="card-ph"/.test(html2), true);
    check('  題名も素のまま', /<div class="card-title">テスト品<\/div>/.test(html2), true);

    // バッジが「押しても遷移しない」ことはここでは見られない。最小DOMの
    // querySelector が null を返すので makeCard の配線自体が走らない。
    // 本物のブラウザで measure_ui.mjs が見る（「バッジを押しても移らない」）。

    // 実データ。既定の表示（品質優先＝yupoo のみ）でリンクが付く割合
    const ids = new Set(JSON.parse(fs.readFileSync(
      path.join(ROOT, 'data', 'product-pages.json'), 'utf8')).ids.split(','));
    T.setPageIds(ids);
    const bare = JSON.parse(fs.readFileSync(path.join(ROOT, 'products.json'), 'utf8')).products;
    const yup = bare.filter(p => /\/albums\/\d+/.test(p.yupoo || ''));
    const linked = yup.filter(p => T.productUrl(p)).length;
    check('実データ: yupoo 商品の 9割以上にページがある',
      linked > yup.length * 0.9, true);
    check('  リンクが付くのは ' + linked.toLocaleString() + ' / ' + yup.length.toLocaleString(),
      linked > 17000, true);
    // 嘘のリンクを作らないこと
    const liars = bare.filter(p => {
      const u = T.productUrl(p);
      return u && !ids.has(u.replace('/products/', ''));
    }).length;
    check('一覧に無い商品へリンクしない', liars, 0);
  }

  // 購入リンクを組むページは、短縮リンクの展開表も必ず読むこと。
  // 読まないページが 1 枚あると、そのページだけ 479 件が出品者の店へ飛ぶ。
  // ファイル名は直書きせず、/oopbuy-link.js を読む HTML を全部拾う。
  {
    const pages = fs.readdirSync(ROOT)
      .filter(f => f.endsWith('.html'))
      .filter(f => fs.readFileSync(path.join(ROOT, f), 'utf8').includes('src="/oopbuy-link.js"'));
    check('/oopbuy-link.js を読むページが見つかる', pages.length >= 4, true);
    const miss = pages.filter(
      f => !fs.readFileSync(path.join(ROOT, f), 'utf8').includes('oopbuyLoadShortlinks('));
    check('そのすべてが oopbuyLoadShortlinks() を呼ぶ', miss.join(' '), '');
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
