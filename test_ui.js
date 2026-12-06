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
  setMode, buildModeBar, MODES, DEFAULT_MODE, modePool, getMode: () => uiMode,
  forceMode: m => { uiMode = m; },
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
      setBarAll(dom, T, o);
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
    // 既定のモードは品質優先なので、最初に出るのは uufinds の 2,020件。
    // ALL（読み込んだ母集合）は全件のままであることは上で見ている
    check('件数表示（既定=品質優先）', dom.els.count.textContent,
      raw.filter(p => p.source === 'uufinds').length.toLocaleString());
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
    const nikeUU = raw.filter(p => p.brand === 'NIKE' && p.source === 'uufinds').length;
    check('絞られている（既定=品質優先）', T.getFiltered().length, nikeUU);
    T.setMode('cospa');
    check('絞られている（コスパ=全件）', T.getFiltered().length, BASELINE['検索「nike」']);
    T.setMode('quality');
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
    // リセットはモードも既定に戻すので、戻り先は uufinds の件数
    check('リセットでモードも既定に戻る', T.getMode(), 'quality');
    check('リセット後の件数', T.getFiltered().length,
      raw.filter(p => p.source === 'uufinds').length);
    T.forceMode('cospa');
    check('コスパにすれば全件に戻る', T.getFiltered().length, all);
  }

  // ── 5. モード（品質優先 / コスパ） ──
  // 品質優先は uufinds から取った商品だけを出す。QC写真の枚数を持つのは
  // その 2,020件だけなので、「枚数の多い順」が意味を持つのもここだけ。
  // コスパは全 21,284件が母集合。
  console.log(NL + '=== モード（品質優先 / コスパ） ===');
  {
    const { dom, T } = loadPage('catalog.html', '');
    await T.init();
    const qc = p => Number(p.qc_photos) || 0;
    const yen = p => Number(p.price_jpy) || 0;
    const all = BASELINE['条件なし'];
    const uuAll = raw.filter(p => p.source === 'uufinds').length;

    check('モードは2つ', Object.keys(T.MODES).join('/'), 'quality/cospa');
    check('既定は品質優先', T.DEFAULT_MODE, 'quality');
    check('初期は品質優先', T.getMode(), 'quality');
    check('ボタンが2つ描かれる',
      (dom.els.modes.innerHTML.match(/class="mode/g) || []).length, 2);
    check('説明文が常に出る', dom.els['mode-hint'].textContent.length > 10, 'true');

    const q = T.getFiltered();
    check('品質優先は uufinds の件数', q.length, uuAll);
    check('品質優先は全件 uufinds 由来',
      q.every(p => p.source === 'uufinds'), 'true');
    check('品質優先に QC枚数0 が無い', q.every(p => qc(p) > 0), 'true');
    check('先頭が最多のQC枚数', qc(q[0]), Math.max(...q.map(qc)));
    check('QC枚数が降順', qc(q[0]) >= qc(q[1]) && qc(q[1]) >= qc(q[2]), 'true');
    check('説明文が品質優先の内容',
      dom.els['mode-hint'].textContent.includes('枚数の多い順'), 'true');

    T.setMode('cospa');
    const c = T.getFiltered();
    const score = p => (qc(p) && yen(p)) ? qc(p) / yen(p) : 0;
    check('コスパは全件', c.length, all);
    check('コスパは uufinds 以外も含む',
      c.some(p => p.source !== 'uufinds'), 'true');
    check('先頭が最高の枚数/円', score(c[0]).toFixed(3),
      Math.max(...c.map(score)).toFixed(3));
    check('枚数/円が降順',
      score(c[0]) >= score(c[1]) && score(c[1]) >= score(c[2]), 'true');
    check('品質優先とコスパで先頭が違う',
      q[0] === c[0] ? 'same' : 'differ', 'differ');

    // 「並び」はモードと併用できる（モードは母集合、並びは順番）
    T.setMode('quality');
    dom.els.so.value = 'pa';
    dom.els.so._h.change({ target: dom.els.so });
    check('並びを触ってもモードは残る', T.getMode(), 'quality');
    const asc = T.getFiltered();
    check('並びが効いている（価格の安い順）', yen(asc[0]) <= yen(asc[10]), 'true');
    check('並びを変えても母集合は品質優先のまま', asc.length, uuAll);
    dom.els.so.value = 'default';

    // chips とセレクトの件数がモードに追従する（出る数と食い違わせない）
    T.setMode('quality');
    check('modePool が uufinds だけ', T.modePool().length, uuAll);
    T.buildBrandSel();
    const nQ = (dom.els.br.innerHTML.match(/<option/g) || []).length;
    T.setMode('cospa');
    T.buildBrandSel();
    const nC = (dom.els.br.innerHTML.match(/<option/g) || []).length;
    check('品質優先のブランド数は少ない', nQ < nC, 'true');
    check('コスパのブランド数は全ブランド',
      nC - 1, new Set(raw.map(p => p.brand).filter(Boolean)).size);

    // uufinds 商品を持たないブランドは品質優先で0件になる。
    // 行き止まりにせず「コスパで見る」を出すこと
    const uuBrands = new Set(raw.filter(p => p.source === 'uufinds').map(p => p.brand));
    const emptyBrand = [...new Set(raw.map(p => p.brand).filter(Boolean))]
      .find(b => !uuBrands.has(b));
    check('uufinds 商品が無いブランドが実際にある', !!emptyBrand, 'true');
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
    check('リセット後の件数', T.getFiltered().length, uuAll);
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
    // 知らない値（消した 'std' が残っている場合を含む）は既定に落とす
    const { dom, T } = loadPage('catalog.html', '', { pdra_mode: 'std' });
    await T.init();
    check("消した 'std' が残っていても品質優先に落とす", T.getMode(), 'quality');
  }
  {
    const { dom, T } = loadPage('catalog.html', '', { pdra_mode: 'nonsense' });
    await T.init();
    check('知らない値は品質優先に落とす', T.getMode(), 'quality');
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
