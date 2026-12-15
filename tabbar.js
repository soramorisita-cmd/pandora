/* 下タブバーと「先頭へ」。全ページ共通で、正本はこの1本。

   2026-12-15。uufinds のスマホを 390x844・iPhone の UA・touch 有効で描画して
   測ったところ、画面に貼り付くのは上のヘッダー 64px と下のタブバー 50px の
   2つだけで、絞り込みの類は一切上に置いていない。最初の商品は y=64 に出る。
   同条件の PANDORA /catalog は 165px が貼り付き、最初の商品は y=217 だった。

   実測した寸法（view.nut-tabbar）:
     高さ 50px / position:fixed / z-index 888 / justify-content:space-around
     アイコン 20x20 / ラベル 10px / 中央だけ 44x44 の丸・左右 15px
   見た目の正本は build_static.py の _BASE_CSS_RAW（.tabbar / .backtop）。

   HTML を各ページに焼かずにここで組み立てるのは、商品ページが 19,217枚
   あるから。markup と script を直接入れると 1枚あたり 4,345 バイト増えて
   商品ページの合計が 95MB -> 178MB になった（実測）。この1本なら
   <script src> の 44 バイトで済む。 */
(function () {
  if (document.getElementById('tabbar')) return;   // 二重に入れない

  var SVG = 'http://www.w3.org/2000/svg';
  function icon(d, cls, w) {
    var s = document.createElementNS(SVG, 'svg');
    s.setAttribute('viewBox', '0 0 24 24');
    s.setAttribute('fill', 'none');
    s.setAttribute('stroke', 'currentColor');
    s.setAttribute('stroke-width', w || '1.8');
    s.setAttribute('stroke-linecap', 'round');
    s.setAttribute('stroke-linejoin', 'round');
    s.setAttribute('aria-hidden', 'true');
    if (cls) s.setAttribute('class', cls);
    d.split('|').forEach(function (p) {
      var e = document.createElementNS(SVG, 'path');
      e.setAttribute('d', p);
      s.appendChild(e);
    });
    return s;
  }

  var HOME  = 'M3 10.5 12 3l9 7.5|M5.5 9.5V20h13V9.5';
  var ALL   = 'M4.5 4.5h5v5h-5z|M14.5 4.5h5v5h-5z|M4.5 14.5h5v5h-5z|M14.5 14.5h5v5h-5z';
  var FIRE  = 'M8.5 14.5A2.5 2.5 0 0 0 11 12c0-1.38-.5-2-1-3-1.07-2.14-.22-4.05 2-6'
            + ' .5 2.5 2 4.9 4 6.5 2 1.6 3 3.5 3 5.5a7 7 0 1 1-14 0c0-1.15.43-2.29 1-3'
            + 'a2.5 2.5 0 0 0 2.5 2.5z';
  var TOOL  = 'M21 3.5a5 5 0 0 1-6.6 6.6L5.2 19.3a2 2 0 0 1-2.8-2.8l9.2-9.2A5 5 0 0 1 18.2 1z';
  var FILT  = 'M3 5h18l-7 8.2V20l-4 1.6V13.2z';
  var FIND  = 'M11 5a6 6 0 1 1 0 12 6 6 0 0 1 0-12z|M20 20l-4-4';
  var UP    = 'M12 19V6|M6 11.5 12 5.5l6 6';

  var ITEMS = [
    { href: '/',         tb: '/',         label: 'ホーム', d: HOME },
    { href: '/catalog',  tb: '/catalog',  label: '全商品', d: ALL },
    null,                                              /* ← 中央の丸 */
    { href: '/popular/', tb: '/popular/', label: '人気',   d: FIRE },
    { href: '/tools',    tb: '/tools',    label: 'ツール', d: TOOL }
  ];

  var bar = document.createElement('nav');
  bar.className = 'tabbar';
  bar.id = 'tabbar';
  bar.setAttribute('aria-label', '主な導線');

  var fab = document.createElement('button');
  fab.className = 'tabbar-fab';
  fab.id = 'tabbar-fab';
  fab.type = 'button';

  ITEMS.forEach(function (it) {
    if (!it) { bar.appendChild(fab); return; }
    var a = document.createElement('a');
    a.className = 'tabbar-item';
    a.href = it.href;
    a.setAttribute('data-tb', it.tb);
    a.appendChild(icon(it.d, 'tabbar-ico'));
    var s = document.createElement('span');
    s.className = 'tabbar-lb';
    s.textContent = it.label;
    a.appendChild(s);
    bar.appendChild(a);
  });

  /* いまいる場所。いちばん長く一致したものを選ぶ（/ は完全一致のときだけ）。 */
  var p = location.pathname.replace(/index\.html$/, '');
  var best = null, bl = -1;
  var list = bar.querySelectorAll('[data-tb]');
  for (var i = 0; i < list.length; i++) {
    var t = list[i].getAttribute('data-tb');
    if ((p === t || (t !== '/' && p.indexOf(t) === 0)) && t.length > bl) {
      best = list[i]; bl = t.length;
    }
  }
  if (best) { best.classList.add('on'); best.setAttribute('aria-current', 'page'); }

  /* 中央の丸は「このページの主な操作」。
       絞り込みシートがある  -> 開く（/catalog）
       .browse がある        -> そこまで送る（トップ）
       どちらも無い          -> 商品検索へ */
  if (document.getElementById('bar-rest')) {
    fab.setAttribute('aria-label', '絞り込み');
    fab.setAttribute('aria-expanded', 'false');
    fab.appendChild(icon(FILT, null, '2'));
    fab.addEventListener('click', function () {
      if (typeof toggleFilterSheet === 'function') toggleFilterSheet();
    });
  } else if (document.querySelector('.browse')) {
    fab.setAttribute('aria-label', '絞り込みへ移動');
    fab.appendChild(icon(FILT, null, '2'));
    fab.addEventListener('click', function () {
      var b = document.querySelector('.browse');
      if (b) b.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
  } else {
    fab.setAttribute('aria-label', '商品を検索');
    fab.appendChild(icon(FIND, null, '2'));
    fab.addEventListener('click', function () { location.href = '/search'; });
  }

  /* 右下に浮く「先頭へ」。uufinds の .floating-backtop__item は
     44x44 / 角丸10px / rgba(0,0,0,.45) / 親の bottom:100px。 */
  var bt = document.createElement('button');
  bt.className = 'backtop';
  bt.id = 'backtop';
  bt.type = 'button';
  bt.setAttribute('aria-label', '先頭へ戻る');
  bt.appendChild(icon(UP, null, '2'));
  bt.addEventListener('click', function () {
    try { scrollTo({ top: 0, behavior: 'smooth' }); } catch (e) { scrollTo(0, 0); }
  });

  document.body.appendChild(bar);
  document.body.appendChild(bt);

  var tick = function () {
    if (scrollY > 600) bt.classList.add('on'); else bt.classList.remove('on');
  };
  addEventListener('scroll', tick, { passive: true });
  tick();
})();
