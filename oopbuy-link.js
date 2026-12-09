/* oopbuy-link.js — 購入リンクの組み立て（ブラウザ側）。oopbuy.py の写しに当たる。
   2026-12-08、購入リンクを Kakobuy から Oopbuy へ総入れ替えしたときに作った。

   なぜ別ファイルにしてあるか。
     この変換を要るページが4枚ある（index / catalog / search / converter）。
     以前 Kakobuy 版は catalog-ui.js・search.html・converter.html に3つ写しがあり、
     招待コードを直すたびに取りこぼす形だった。1枚に集めて全ページから読む。
     招待コードとクエリ文字列は oopbuy.py と一字も違ってはいけない
     （check_site.py が両方を読んで突き合わせている）。

   なぜ「包む」のではなく「組み立てる」のか。
     Kakobuy は ?url=<元URL> を包むだけだったので元URLの形を問わなかった。
     Oopbuy は /product/<プラットフォーム>/<商品ID> の形で商品IDを要求する。
     oopbuy.com の配信JSのルーター実測:
         {path:"product", children:[{path:":channel/:spuNo"}]}
         E = {0:"1688",1:"TAOBAO",2:"WEIDIAN",3:"JD"}
         channel = E[params.channel] || params.channel
     数字でも名前でも同じページに着く。名前の方を使っている。
     商品IDが読めないときは '' を返す。推測でIDを作らない。 */

var OOPBUY_QUERY = '&inviteCode=LAWWFQBZ7&goodsInviteCode=LAWWFQBZ7&sourceChannel=41&idp=1';
var OOPBUY_HOME  = 'https://oopbuy.com/?' + OOPBUY_QUERY;

/* products.json に実在する壊れ方を直す。oopbuy.py の normalize と同じ。
   `https://https://weidian.com/item.html?itemID=...` のようにスキームが
   2 重になったものが 2 件あり、そのままでは URL がホストを "https" と
   読むので商品IDが取れず、リンクとしてもブラウザで開けない。 */
function oopbuyNormalize(url){
  var u = String(url || '');
  for (var i = 0; i < 3; i++){
    var m = u.match(/^(https?:\/\/)(https?:\/\/)/);
    if (!m) break;
    u = u.slice(m[1].length);
  }
  return u;
}

/* 短縮リンク（k.youshop10.com/xxxx）→ 実URL の対応表。oopbuy.py の
   shortlinks() に当たる。resolve_shortlinks.py が shortlinks.json を作る。

   なぜブラウザ側にも要るか（2026-12-09）。
     短縮リンクには商品IDが入っていない。oopbuy.py は表を読めるので
     data/cat/*.json の oopbuy は正しく入っていた。ところが index.html と
     catalog.html は products.json を**そのまま**読む。表が無いので
     商品IDが取れず、購入ボタンが 479 件 k.youshop10.com（出品者の店）へ
     飛んでいた。代行業者を通らないので買えず、報酬も付かない。
     表はページが /shortlinks.json を取って oopbuyUseShortlinks() へ渡す。
     渡されなければ空のまま＝今までどおり元URLに落ちる（壊れはしない）。 */
var OOPBUY_SHORTLINKS = {};
function oopbuyUseShortlinks(map){
  if (map && typeof map === 'object') OOPBUY_SHORTLINKS = map;
  return Object.keys(OOPBUY_SHORTLINKS).length;
}

/* /shortlinks.json を取り込む。失敗しても何も壊さない。
   **カードを組む前に必ず済ませること。** 17MB の products.json と
   並べて取れば待ち時間は増えない（index.html / catalog.html がそうしている）。 */
function oopbuyLoadShortlinks(){
  if (typeof fetch !== 'function') return Promise.resolve(0);
  return fetch('/shortlinks.json')
    .then(function(r){ return r && r.ok ? r.json() : null; })
    .then(function(j){ return oopbuyUseShortlinks(j); })
    .catch(function(){ return 0; });
}

/* 元URL（Weidian/Taobao/Tmall/1688）から [channel, 商品ID] を取る。読めなければ null */
function oopbuyParse(raw){
  var u = String(raw || '').trim();
  if (!u) return null;
  if (!/^https?:\/\//i.test(u)) u = 'https://' + u;
  u = oopbuyNormalize(u);
  /* 短縮リンクなら展開してから見る。oopbuy.py の source_of と同じ位置。
     ここより後ろへ動かすと youshop を「IDの無い Weidian」と読んで諦める。 */
  if (OOPBUY_SHORTLINKS[u]) u = oopbuyNormalize(OOPBUY_SHORTLINKS[u]);
  var host, path, q;
  try { var x = new URL(u); host = x.hostname.toLowerCase(); path = x.pathname; q = x.searchParams; }
  catch (e) { return null; }

  function param(){
    for (var i = 0; i < arguments.length; i++){
      var v = q.get(arguments[i]);
      if (v && v.trim()) return v.trim();
    }
    return '';
  }

  var ch = '', id = '';
  if (/weidian\.com|youshop/.test(host)){
    ch = 'WEIDIAN';
    id = param('itemID', 'itemId', 'ItemID');
    if (!id){ var m = path.match(/\/item\/(\d+)/); id = m ? m[1] : ''; }
  } else if (/tmall\.com|tmall\.hk|taobao\.com/.test(host)){
    ch = 'TAOBAO';
    id = param('id');
  } else if (/1688\.com/.test(host)){
    ch = '1688';
    var o = path.match(/\/offer\/(\d+)/);
    id = o ? o[1] : param('offerId', 'id');
  } else if (/mulebuy\.com/.test(host)){
    /* 他社エージェントのリンクが元URLとして入っていることがある */
    var plat = param('platform').toUpperCase();
    if (plat === 'WEIDIAN' || plat === 'TAOBAO' || plat === '1688'){ ch = plat; id = param('id'); }
  } else if (/oopbuy\.com/.test(host)){
    /* 既に Oopbuy のリンク。そのまま読み返せるようにしておく */
    var p = path.match(/\/(?:product|foundry)\/([^/]+)\/(\d+)/);
    if (p){ ch = decodeURIComponent(p[1]).toUpperCase(); id = p[2]; }
  } else if (/kakobuy\.com/.test(host)){
    /* 古い Kakobuy リンクを貼られたとき。?url= の中身をもう一度見る */
    var inner = param('url');
    if (inner){ try { return oopbuyParse(decodeURIComponent(inner)); } catch (e) { return null; } }
  }
  if (!ch || !/^\d+$/.test(id)) return null;
  return [ch, id];
}

/* 仕入先の絞り込み用の1文字。oopbuy.py の channel_letter と同じ値を返す。
   w=Weidian / t=Taobao / m=Tmall / a=1688。読めなければ ''。
   Tmall は Oopbuy では TAOBAO に畳まれる（oopbuyParse も TAOBAO を返す）が、
   絞り込みの選択肢には Tmall が別にあるので、ここはホストで見分ける。 */
function oopbuyChannelLetter(raw){
  var u = String(raw || '').trim();
  if (!u) return '';
  if (!/^https?:\/\//i.test(u)) u = 'https://' + u;
  u = oopbuyNormalize(u);
  var host = '';
  try { host = new URL(u).hostname.toLowerCase(); } catch (e) { return ''; }
  /* 古い Kakobuy リンクは ?url= の中を見る */
  if (/kakobuy\.com/.test(host)){
    try {
      var inner = new URL(u).searchParams.get('url');
      if (inner) return oopbuyChannelLetter(decodeURIComponent(inner));
    } catch (e) {}
    return '';
  }
  var got = oopbuyParse(u);
  if (!got) return '';
  if (/tmall\.com|tmall\.hk/.test(host)) return 'm';
  if (got[0] === 'WEIDIAN') return 'w';
  if (got[0] === 'TAOBAO')  return 't';
  if (got[0] === '1688')    return 'a';
  return '';
}

/* 元URL → Oopbuy の購入リンク。変換できなければ '' */
function toOopbuyLink(raw){
  var got = oopbuyParse(raw);
  return got ? ('https://oopbuy.com/product/' + got[0] + '/' + got[1] + '?' + OOPBUY_QUERY) : '';
}

/* 古い Kakobuy リンクから、包まれている元の商品URLを取り出す。
   Kakobuy でなければそのまま返す。読めなければ ''。

   なぜ要るか: 商品IDが読めない形（youshop の短縮リンクなど）では
   toOopbuyLink が '' を返す。そのとき **Kakobuy の URL をそのまま
   購入ボタンに入れてはいけない**。元URLに落とす。 */
function oopbuyInnerUrl(raw){
  var u = oopbuyNormalize(raw);
  if (!u) return '';
  if (!/kakobuy\.com/.test(u)) return u;
  var m = u.match(/[?&]url=([^&]+)/);
  if (!m) return '';
  try { return oopbuyNormalize(decodeURIComponent(m[1])); } catch (e) { return ''; }
}

/* Oopbuy のリンク → 元の商品URL。他社エージェント（Superbuy など）のリンクを
   組むのに ?url= 用の元URLが必要なため。読めなければ '' */
function oopbuySourceUrl(raw){
  var got = oopbuyParse(raw);
  if (!got) return '';
  if (got[0] === 'WEIDIAN') return 'https://weidian.com/item.html?itemID=' + got[1];
  if (got[0] === 'TAOBAO')  return 'https://item.taobao.com/item.htm?id=' + got[1];
  if (got[0] === '1688')    return 'https://detail.1688.com/offer/' + got[1] + '.html';
  return '';
}
