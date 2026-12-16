/* トップページのスマホ表示。uufinds のホーム（/qcfinds）を 390x844 で描画して
   測り、同じ形に組み直したもの（2026-12-16）。寸法の出どころは BUILD.md の
   「2026-12-16 スマホのホームを uufinds に合わせた」。

   uufinds のホームは
     固定ヘッダー 64px
     hero  : h1 36/40 → 検索の丸 64px → 帯 320x178 → 近道の丸 4つ
     feed  : 「見出し ›」＋「すべて見る」＋ 横レール（154x222・間16・外側16）
             を 48px おきに積む
   という形で、**絞り込みが1つも無い**。PANDORA も同じにして、絞り込みは
   /catalog（下タブ中央の丸が開くシート）に任せる。

   CSS の正本は index.html の <style>（このファイルは1ページ専用なので
   _BASE_CSS_RAW には入れない）。レールは **近づいたときに中身を作る**。
   20本 x 20枚 = 400枚を最初に組むと、まだ下タブも描けていないうちに
   2,400 ノード積むことになる。 */
(function () {
  'use strict';
  var MQ = '(max-width:767.98px)';
  var PER = 20;           /* 1本に入れる枚数。uufinds も 20 */
  var MIN = 12;           /* これ未満のカテゴリはレールにしない */
  var MAXCAT = 11;        /* カテゴリのレールの本数。uufinds も 11本。
                             PANDORA の型は 22 あり、全部レールにすると
                             ホームが 11.7画面（uufinds は 6.1画面）に
                             なって、送っても終わりが見えなくなる。
                             残りは「すべて見る」と /catalog から辿れる。 */
  var built = false;

  function mobile() {
    return !!(window.matchMedia && matchMedia(MQ).matches);
  }
  function svg(d, w) {
    var s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    s.setAttribute('viewBox', '0 0 24 24');
    s.setAttribute('fill', 'none');
    s.setAttribute('stroke', 'currentColor');
    s.setAttribute('stroke-width', w || '2');
    s.setAttribute('stroke-linecap', 'round');
    s.setAttribute('stroke-linejoin', 'round');
    s.setAttribute('aria-hidden', 'true');
    var p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    p.setAttribute('d', d);
    s.appendChild(p);
    return s;
  }
  var ARROW = 'M9 18l6-6-6-6';
  /* 価格の右に出す「QC写真が何枚あるか」。uufinds は .qc-icon 16x16 */
  var CAM = 'M3 8.5A1.5 1.5 0 014.5 7h2L8 5h8l1.5 2h2A1.5 1.5 0 0121 8.5v9A1.5'
          + ' 1.5 0 0119.5 19h-15A1.5 1.5 0 013 17.5v-9zM12 16a3.5 3.5 0 100-7'
          + ' 3.5 3.5 0 000 7z';

  function hasImg(p) {
    return p && p.image && p.image !== 'null' && String(p.image).length > 4;
  }

  /* 1枚。uufinds の .mobile-explore-product（154x222）と同じ積み方。
       画像 154 → 8 → 題名 20 → 価格 20 → 下の行 20
     uufinds の下の行はセラー名。PANDORA は 2026-12-15 に「セラー名は
     買い手に意味を持たない」として絞り込みから畳んだので、代わりに
     ブランド（無ければカテゴリ）を出す。高さは同じ 20px。 */
  function railCard(p) {
    var a = document.createElement('a');
    a.className = 'rcard';
    var purl = (typeof productUrl === 'function') ? productUrl(p) : '';
    if (purl) {
      a.href = purl;
    } else {
      a.href = (typeof buyLinkOf === 'function') ? buyLinkOf(p) : '#';
      a.target = '_blank'; a.rel = 'noopener';
    }
    var title = (typeof cleanTitle === 'function') ? cleanTitle(p.title) : (p.title || '');
    a.setAttribute('aria-label', title);

    var ph = document.createElement('span');
    ph.className = 'rcard-ph';
    if (hasImg(p)) {
      var im = document.createElement('img');
      im.src = p.image; im.alt = ''; im.loading = 'lazy';
      im.referrerPolicy = 'no-referrer'; im.decoding = 'async';
      im.addEventListener('error', function () { ph.classList.add('rcard-ph-na'); im.remove(); });
      ph.appendChild(im);
    } else {
      ph.classList.add('rcard-ph-na');
    }
    a.appendChild(ph);

    var nm = document.createElement('span');
    nm.className = 'rcard-name'; nm.textContent = title;
    a.appendChild(nm);

    var pr = document.createElement('span');
    pr.className = 'rcard-price';
    var jpy = (typeof extractJPY === 'function') ? extractJPY(p) : '';
    var b = document.createElement('b');
    if (jpy) { b.textContent = jpy; } else { b.textContent = '価格未取得'; b.className = 'rcard-na'; }
    pr.appendChild(b);
    var qc = Number(p.qc_photos) || 0;
    if (qc) {
      var dot = document.createElement('i'); dot.textContent = '·'; pr.appendChild(dot);
      var ic = svg(CAM, '1.6'); ic.setAttribute('class', 'rcard-qcico'); pr.appendChild(ic);
      var cnt = document.createElement('span'); cnt.textContent = qc.toLocaleString();
      pr.appendChild(cnt);
    }
    a.appendChild(pr);

    var sub = document.createElement('span');
    sub.className = 'rcard-sub';
    var CJ = (typeof CAT_JA === 'object' && CAT_JA) ? CAT_JA : {};
    sub.textContent = p.brand || CJ[p.type] || '';
    a.appendChild(sub);
    return a;
  }

  /* ブランドの1枚。uufinds の .mobile-explore-seller（240x293・角丸32）。
     向こうは店の表紙＋アバター＋件数。PANDORA はブランドの代表画像に
     名前と件数を重ねる。行き先は /catalog?brand=…（ブランドページの
     slug をブラウザ側で組むと綴りを外したときに 404 になる）。 */
  function brandCard(name, items) {
    var a = document.createElement('a');
    a.className = 'bcard';
    a.href = '/catalog?brand=' + encodeURIComponent(name);
    a.setAttribute('aria-label', name);
    var cover = items.find(hasImg);
    if (cover) {
      var im = document.createElement('img');
      im.src = cover.image; im.alt = ''; im.loading = 'lazy';
      im.referrerPolicy = 'no-referrer'; im.decoding = 'async';
      a.appendChild(im);
    }
    var info = document.createElement('span');
    info.className = 'bcard-info';
    var nm = document.createElement('b'); nm.textContent = name;
    var ct = document.createElement('span');
    ct.textContent = items.length.toLocaleString() + ' 点';
    info.appendChild(nm); info.appendChild(ct);
    a.appendChild(info);
    return a;
  }

  /* 見出し＋「すべて見る」＋レール。中身はまだ入れない */
  function shell(title, href, cls) {
    var sec = document.createElement('section');
    sec.className = 'rail' + (cls ? ' ' + cls : '');
    var head = document.createElement('div');
    head.className = 'rail-head';
    var h2 = document.createElement('h2');
    h2.className = 'rail-h2';
    var ha = document.createElement('a');
    ha.href = href; ha.textContent = title;
    h2.appendChild(ha); h2.appendChild(svg(ARROW, '2'));
    var all = document.createElement('a');
    all.className = 'rail-all'; all.href = href;
    all.appendChild(document.createTextNode('すべて見る'));
    head.appendChild(h2); head.appendChild(all);
    var track = document.createElement('div');
    track.className = 'rail-track';
    sec.appendChild(head); sec.appendChild(track);
    return { sec: sec, track: track };
  }

  function fill(track, items, make) {
    if (track.dataset.done) return;
    track.dataset.done = '1';
    var f = document.createDocumentFragment();
    for (var i = 0; i < items.length; i++) f.appendChild(make(items[i]));
    track.appendChild(f);
  }

  function buildHomeRails(all) {
    var host = document.getElementById('home-rails');
    if (!host || built || !mobile() || !all || !all.length) return;
    built = true;
    host.textContent = '';

    var withImg = all.filter(hasImg);
    var CJ = (typeof CAT_JA === 'object' && CAT_JA) ? CAT_JA : {};
    var ORDER = (typeof CAT_ORDER !== 'undefined' && CAT_ORDER) ? CAT_ORDER : [];
    var jobs = [];

    /* 1本目は uufinds の「For You」。ブランドが固まらないように混ぜる */
    var feat = (typeof brandInterleave === 'function')
      ? brandInterleave(withImg).slice(0, PER)
      : withImg.slice(0, PER);
    var s0 = shell('おすすめ', '/catalog', '');
    host.appendChild(s0.sec);
    jobs.push([s0.track, feat, railCard]);

    /* 2本目は uufinds の「Trending Sellers」にあたるブランドの帯 */
    var byBrand = {};
    withImg.forEach(function (p) {
      var b = p.brand; if (!b) return;
      (byBrand[b] = byBrand[b] || []).push(p);
    });
    var brands = Object.keys(byBrand)
      .filter(function (b) { return byBrand[b].length >= MIN; })
      .sort(function (x, y) { return byBrand[y].length - byBrand[x].length; })
      .slice(0, 12);
    if (brands.length) {
      var s1 = shell('ブランド', '/luxury/', 'rail-b');
      host.appendChild(s1.sec);
      jobs.push([s1.track, brands, function (b) { return brandCard(b, byBrand[b]); }]);
    }

    /* 以降は uufinds と同じくカテゴリごとに1本ずつ */
    var byCat = {};
    withImg.forEach(function (p) {
      var t = p.type; if (!t) return;
      (byCat[t] = byCat[t] || []).push(p);
    });
    var cats = ORDER.filter(function (c) { return byCat[c] && byCat[c].length >= MIN; });
    Object.keys(byCat).forEach(function (c) {
      if (cats.indexOf(c) < 0 && byCat[c].length >= MIN) cats.push(c);
    });
    cats = cats.slice(0, MAXCAT);
    cats.forEach(function (c) {
      var s = shell(CJ[c] || c, '/catalog?cat=' + encodeURIComponent(c), '');
      host.appendChild(s.sec);
      jobs.push([s.track, byCat[c].slice(0, PER), railCard]);
    });

    /* 近づいたら中身を作る。IntersectionObserver が無い環境では全部作る */
    if (!('IntersectionObserver' in window)) {
      jobs.forEach(function (j) { fill(j[0], j[1], j[2]); });
      return;
    }
    var map = new Map();
    var io = new IntersectionObserver(function (es) {
      es.forEach(function (e) {
        if (!e.isIntersecting) return;
        var j = map.get(e.target);
        if (j) { fill(j[0], j[1], j[2]); io.unobserve(e.target); }
      });
    }, { rootMargin: '600px 0px' });
    jobs.forEach(function (j) { map.set(j[0], j); io.observe(j[0]); });
  }

  /* 検索の中の案内文。PC 用の長い文はスマホの丸に入りきらず途中で切れる。
     uufinds は "Search by keyword or link" の1行。属性は1つしか持てないので
     スマホのときだけ短い方に差し替える。 */
  function shortenPlaceholder() {
    var el = document.getElementById('hero-search');
    if (!el || !mobile()) return;
    el.placeholder = '商品名またはリンクを貼り付け';
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', shortenPlaceholder);
  } else { shortenPlaceholder(); }

  window.buildHomeRails = buildHomeRails;
})();
