// 絞り込みUIの振る舞いを実データで検査する。壊れていたら終了コード1。
//
//     node test_ui.js
//     python check_site.py   （こちらからも呼ばれる）
//
// なぜこれが必要か:
//   index.html と catalog.html は絞り込みの JS がほぼ同じ内容の別コピー。
//   2026-12-06、同じ規則の3重コピーのうち一部だけを直したせいで
//   「財布」1,766件が検索0件になる不具合を出した。
//   ここでは両ページを実データで走らせ、
//     (1) 日本語で検索できること
//     (2) 2ページが同じ答えを返すこと
//   を確かめる。食い違ったらコピーがずれた合図。
//
// ブラウザは使わない。最小限の DOM を用意して <script> をそのまま eval する。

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
function loadPage(file) {
  // git の改行変換で CRLF になっているファイルがある（Python は読むとき
  // 自動で揃えるので気付かない）。ここで揃えておく
  const html = fs.readFileSync(path.join(ROOT, file), 'utf8').replace(/\r\n/g, '\n');
  const m = html.match(/<script>\n([\s\S]*?)\n<\/script>/);
  if (!m) throw new Error(file + ' に <script> が無い');

  const dom = makeDom();
  global.document = dom.document;
  global.window = { open() {} };
  global.location = { search: '' };
  global.history = { replaceState() {} };
  global.localStorage = {
    _d: {}, getItem(k) { return this._d[k] || null; },
    setItem(k, v) { this._d[k] = v; },
  };
  global.IntersectionObserver = class { observe() {} disconnect() {} };
  global.scrollTo = () => {};
  global.fetch = async (p) => {
    const f = path.join(ROOT, p.replace(/^\.\//, ''));
    if (!fs.existsSync(f)) return { ok: false };
    return { ok: true, json: async () => JSON.parse(fs.readFileSync(f, 'utf8')) };
  };

  // eval の中の const/let は外から見えないので、中から渡してもらう
  const EXPORT = `
globalThis.__T = {
  cleanTitle, getFiltered, buildChips, buildBrandSel, buildSellerSel, applyFilters,
  selCats, selBrands, selSellers,
  setALL: v => { ALL = v; if (typeof ALL_PRODUCTS !== 'undefined') ALL_PRODUCTS = v; },
  setCats: v => { allCats = v; },
  order: typeof buildPageOrder === 'function' ? buildPageOrder : (a => a),
  CAT_ORDER,
};`;
  // init() の自動実行は外す（こちらでデータを入れる）
  eval(m[1].replace(/\ninit\(\);\s*$/, '\n') + EXPORT);
  return { dom, T: globalThis.__T };
}

// ── 検査 ──────────────────────────────────────
const pad = (s, n) => String(s) + ' '.repeat(Math.max(0, n - [...String(s)].length));
let fails = [];
function check(name, got, want) {
  const okk = String(got) === String(want);
  if (!okk) fails.push(name + '（' + got + ' / 期待 ' + want + '）');
  console.log('  ' + (okk ? 'OK  ' : '★NG ') + pad(name, 40) + got);
}

const DATA = path.join(ROOT, 'products.json');
if (!fs.existsSync(DATA)) {
  console.log('products.json が無いので飛ばす');
  process.exit(0);
}
const raw = JSON.parse(fs.readFileSync(DATA, 'utf8')).products;
raw.forEach((p, i) => { p._i = i; });

// 題名の整形が日本語を保つか（3実装のうち JS 側2つ）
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

const results = {};
for (const file of ['catalog.html', 'index.html']) {
  console.log('\n=== ' + file + ' ===');
  const { dom, T } = loadPage(file);
  T.setALL(T.order(raw));
  const types = new Set(raw.map(p => p.type).filter(Boolean));
  T.setCats([...T.CAT_ORDER.filter(c => types.has(c)),
             ...[...types].filter(c => !T.CAT_ORDER.includes(c)).sort()]);

  // 題名の整形
  const kept = JA_WORDS.filter(w => T.cleanTitle('Louis Vuitton ' + w + ' M13901-1').includes(w));
  check('題名の整形が日本語を保つ', kept.length, JA_WORDS.length);

  // 絞り込み
  const r = {};
  for (const [name, o] of CASES) {
    T.selCats.clear(); T.selBrands.clear(); T.selSellers.clear();
    const d = { search: '', p1: '', p2: '', qc: '0', ch: '', so: 'default' };
    Object.assign(d, o);
    for (const k in d) dom.document.getElementById(k).value = d[k];
    r[name] = T.getFiltered().length;
  }
  results[file] = r;

  // 実データに対する下限（0件になったら退行）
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

  // UI の組み立て
  T.selCats.clear(); T.selBrands.clear(); T.selSellers.clear();
  for (const k of ['search', 'p1', 'p2', 'ch']) dom.document.getElementById(k).value = '';
  dom.document.getElementById('qc').value = '0';
  dom.document.getElementById('so').value = 'default';
  T.buildChips(); T.buildBrandSel(); T.buildSellerSel();
  const nChip = (dom.els.chips.innerHTML.match(/class="chip/g) || []).length;
  const nBr = (dom.els.br.innerHTML.match(/<option/g) || []).length;
  const nSe = (dom.els.se.innerHTML.match(/<option/g) || []).length;
  check('chips が十分ある', nChip > 10, 'true');
  check('ブランドが十分ある', nBr > 50, 'true');
  check('セラーが十分ある', nSe > 10, 'true');

  T.applyFilters();
  check('グリッドに描画された', dom.els.grid.children.length > 0, 'true');
  check('件数を表示した', dom.els.count.textContent.length > 0, 'true');
}

// ── 2ページが同じ答えを返すか（コピーのずれ検出） ────────
console.log('\n=== 2ページの一致（コピーがずれていないか） ===');
const a = results['catalog.html'], b = results['index.html'];
for (const [name] of CASES) {
  const same = a[name] === b[name];
  if (!same) fails.push('2ページで件数が違う: ' + name + '（catalog ' + a[name] + ' / top ' + b[name] + '）');
  console.log('  ' + (same ? 'OK  ' : '★NG ') + pad(name, 24)
    + String(a[name]).padStart(8) + String(b[name]).padStart(10));
}

console.log('\n' + '='.repeat(58));
if (fails.length) {
  console.log('★ ' + fails.length + ' 件が壊れている');
  fails.forEach(f => console.log('   - ' + f));
  process.exit(1);
}
console.log('すべて通った');
