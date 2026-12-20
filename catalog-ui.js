// PANDORA Reps — カタログの絞り込みUI（トップと /catalog で共有）
//
// このファイルが存在する理由:
//   トップページと /catalog は同じ絞り込みUIを持つ。以前は両方の <script> に
//   同じ内容を写していた。2026-12-06、同じ規則の3重コピーのうち1つだけを
//   直したせいで題名から日本語が消え、「財布」1,766件が検索0件になった。
//   一本化のときにも、件数は同じなので検査で落ちない食い違いが3件見つかった
//   （isShopLink が見る URL 形式、既定の並び、0件カテゴリの表示）。
//   同じものを2箇所に置かない。
//
// 読み込み方（defer を付けない。直後のインライン <script> より先に実行させる）:
//   <script src="/catalog-ui.js"></script>
//   <script> ... init() ... </script>
//
// ページ側が用意するもの:
//   markup   #chips #p1 #p2 #qc #br #ch #se #so #count #grid #search .rst
//   関数     init()                     データを読み、ALL に入れてから
//                                       buildChips/buildBrandSel/buildSellerSel/
//                                       wireUI/applyFilters を呼ぶ
//            resetPageExtras()          任意。リセット時にページ固有の後片付け
//            scrollEndBlock(出した数, 該当する全体の数)
//                                       任意。無限スクロールの上限に達したとき
//                                       一覧の下に出す要素を返す
//   変数     window.SCROLL_LIMIT        任意。無限スクロールの上限（件）。
//                                       置かなければ上限なし
//
// 検査: python check_site.py （中で node test_ui.js も走る）


/* ── 定数 ── */
const CAT_ORDER=["HOODIES","T-SHIRTS","SHORTS","PANTS","JACKETS","SWEATERS","TOPS","SHIRTS","SNEAKERS","BAGS","ACCESSORIES"];
const CAT_JA={"Other":"その他","SNEAKERS":"スニーカー","HOODIES":"パーカー","T-SHIRTS":"Tシャツ","JACKETS":"ジャケット","JEANS":"ジーンズ","PANTS":"パンツ","SHORTS":"ショーツ","SWEATERS":"スウェット","TOPS":"トップス","SHIRTS":"シャツ","BAGS":"バッグ","ACCESSORIES":"アクセサリー","HATS":"ハット","SOCKS":"ソックス","OTHER":"その他","WALLETS":"財布","CARDHOLDERS":"カードホルダー","BELTS":"ベルト","JEWELRY":"ジュエリー","SCARVES":"スカーフ","SUNGLASSES":"サングラス"};
const CAT_SLUG={};CAT_ORDER.forEach(t=>{CAT_SLUG[t]=t.toLowerCase().replace(/-/g,'_').replace(/ /g,'_');});
const CHN={w:'Weidian',t:'Taobao',m:'Tmall',a:'1688'};
const PAGE_SIZE=48;
const NEW_LIMIT=120;

/* ── 状態 ──
   ALL は画面に出す母集合。トップは全件、/catalog は ?cat= のとき
   そのカテゴリだけ。以前トップには ALL と ALL_PRODUCTS の2本があったが、
   init が同じ配列を両方に入れていただけなので1本にした。 */
let ALL=[],allCats=[],pageItems=[],pageGroups=[],renderedCount=0;
let selCats=new Set(),selBrands=new Set(),selSellers=new Set();
let selGender='all';           // 画面からは外したが getFiltered の互換のため残す
/* 並べ方。groups = 同じ model（シリーズ）の商品を「帯」に畳む / flat = 全部カード。
   2026-05-18 に作り、2026-12-07 に利用者の指示で削除し、2026-12-11 に
   利用者の指示で復元した。復元の理由は利用者の言葉で「帯があるのは
   スニーカーのみだから、スニーカーに絞り込みを行った際に帯で表示しなければ
   非常に使いにくい」。既定を groups にしてよいのも同じ理由で、model を
   持つのは 21,284件のうち 1,861件（うち 1,782件が SNEAKERS）だけなので、
   他のカテゴリでは flat と見た目が変わらない。
   利用者が選んだら localStorage pdra_view に残す。 */
let viewMode='groups';
let uiMode='quality';          // quality | cospa（下の MODES / DEFAULT_MODE を見る）
let loadedFull=false,NEW_MODE=false,scrollObs=null;
const _chCache=new WeakMap();  // channelOf の結果を覚える

/* ── モード ──
   「どの商品を出すか」と「並びが『モードの順』のときの順番」を決める。
   「並び」を明示したときはそちらが優先する。

   品質優先（既定）
     Yupoo セラーから、もとから追加してあった商品だけ。
     `yupoo` を持つ 19,264件がそれ。セラーを選んだ時点で品質は
     見てあるので、商品ごとに優劣をつけず**ランダムに並べる**。
     ただし毎回混ぜ直すと絞り込みを変えるたびに並びが飛ぶので、
     読み込み時に決めた `_r` で並べて同じ順を保つ。

   コスパ
     全 21,284件が対象。QC写真1枚あたりの価格が安い順。
     QC写真を持つのは uufinds 由来の 2,020件だけなので、
     実質「実績のある商品を安い順に」という並びになる。 */
const MODES={
  quality:{label:'品質優先', yupooOnly:true, randomOrder:true,
       hint:'選んだセラーからもとから掲載している商品だけを出します。どれも仕入先を確認済みなので、順番は毎回ランダムです'},
  cospa:{label:'コスパ',
       hint:'全商品から、QC写真1枚あたりの価格が安いものほど前に出します。順番は毎回変わるので、開くたびに違う商品が見つかります'},
};
const DEFAULT_MODE='quality';
/* 並べ方（カード / 帯）。モード（品質優先 / コスパ）とは別の軸。
   モードは「どの商品を出すか」、これは「どう並べるか」。 */
const VIEWS={
  groups:{label:'帯', hint:'同じシリーズ（AF1・AJ1・DUNK など）を1本の帯にまとめます。シリーズを持つのはスニーカーだけです'},
  flat:{label:'すべて', hint:'まとめずに、商品を全部カードで出します'},
};
const DEFAULT_VIEW='groups';
/* シリーズの付いていない商品をまとめる帯の名前（2026-12-12 の利用者の指示） */
const REST_BAND='未分類';
const BRAND_TOP=12;             // ブランド欄の「商品が多いブランド」に出す数

/* ── 題名・価格・リンクの整形 ── */
function cleanTitle(r){
  let s=String(r).trim();
  s=s.replace(/^[+\s]*[¥￥]?\s*\d[\d,.]*\s*[¥￥]?\s*(?:cny|rmb|usd|yuan|元)?\s*/i,'');
  s=s.replace(/^(?:ON SALE\s*)?[¥￥][\d,.\s]+(?:cny|usd)?\s*/i,'');
  /* 題名の末尾の管理番号。build_static.py clean_title と同じ3本。
     # +6桁以上 3,866件 / 3桁以上+# 76件 / 裸の8桁 3,175件。
     裸の6〜7桁は品番と区別が付かないので残す。
     stripped ではなく s に掛ける —— 消して2文字以下になる題名が
     下の length>2 で落ちると、番号付きの fallback が返るため。 */
  s=s.replace(/\s*#\s*\d{6,}\s*$/,'');
  s=s.replace(/\s*\d{3,}\s*#\s*$/,'');
  s=s.replace(/\s+\d{8}\s*$/,'');
  const stripped=s
    .replace(/[（【\[][^）\]】]*[）\]】]/g,'')
    .replace(/[¥￥][\d,]+|[\d,]+[¥￥]/g,'')
    .replace(/\s*[｜|]\s*/g,' ')
    .replace(/\s{2,}/g,' ').replace(/^[-\s+]+|[-\s+]+$/g,'').trim();
  if(stripped.length>2)return stripped;
  const fallback=s.replace(/\s{2,}/g,' ').trim();
  return fallback||r.slice(0,50);
}
function extractJPY(p){const j=p.price_jpy;if(j&&!['undefined','null',''].includes(String(j).trim())){const n=parseInt(String(j).replace(/[^0-9]/g,''));if(!isNaN(n))return'¥'+n.toLocaleString()}const m=String(p.title||'').match(/[¥￥]([\d,]+)\s*cny/i);if(m)return'¥'+Math.round(parseInt(m[1].replace(',',''))*21).toLocaleString();return''}
function extractCNY(p){const c=p.price_cny;if(c&&!['undefined','null',''].includes(String(c).trim())){const n=parseFloat(String(c));if(!isNaN(n)&&n>0)return Math.round(n)+'元'}return''}
function esc(s){return String(s??'').replace(/&/g,'&amp;').replace(/"/g,'&quot;').replace(/</g,'&lt;').replace(/>/g,'&gt;')}
/* 貼り付けられた商品URLを Oopbuy のリンクに直す toOopbuyLink() は
   /oopbuy-link.js にある。この変換を要るページが4枚（index / catalog /
   search / converter）あり、Kakobuy 時代はそれぞれに写しがあったのを 1 枚に集めた。
   このファイルを読むページは /oopbuy-link.js も先に読む必要がある
   （check_site.py がそれを見ている）。 */
/* URL 形式は index.html 側の広い版を採る（catalog 側は2形式しか見ていなかった） */
function isShopLink(s){return/(weidian\.com|taobao\.com|1688\.com|jd\.com|shop\d+\.v\.weidian)/i.test(s)||/^https?:\/\/(weidian|item\.taobao|detail\.1688|shop\d+\.v\.weidian)/i.test(s)}

/* ── 並び替えの土台 ── */
function shuffle(arr){const a=[...arr];for(let i=a.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[a[i],a[j]]=[a[j],a[i]]}return a}
function brandInterleave(items){const byBrand={};items.forEach(p=>{const b=p.brand||'__';if(!byBrand[b])byBrand[b]=[];byBrand[b].push(p);});const brands=shuffle(Object.keys(byBrand));const result=[];let more=true;while(more){more=false;for(const b of brands){if(byBrand[b].length){result.push(byBrand[b].shift());more=true;}}}return result;}
/* 価格ありを前に、同じブランドが連続しないよう混ぜる。
   以前は トップだけが読み込み時にこれを通していた */
/* ── 出品が消えた商品を外す（2026-12-13）──
   Taobao の購入リンクがあるのに価格が取れていない商品は、出品が消えている。
   build_static.py の main() は同じ条件で 1,505件 を除いてから生成ページ
   （/category/ /brand/ /popular/ /luxury/ と商品ページ）を作っているのに、
   /catalog と / は products.json をそのまま読んでいたので、
   **生成ページには載っていない商品がカタログには出ていた**。

   外すと3つ直る。
     ・ヒーローの「19,779 アイテム掲載中」とフッターの全件数が一致する
       （21,284 と 19,779 の食い違いはこれだった）
     ・商品ページが無いカードが 1,471 → 0。欠けていたのは全部これだった
     ・価格の出ないカードが 1,920 → 415

   条件は build_static.py の _is_taobao と同じにする（ホスト名に taobao.com を
   含む）。ずれると件数が食い違うので check_site.py が両方を見ている。
   正規表現を使っていないのは、ここを書き換える編集スクリプトで
   バックスラッシュが潰れる事故が続いたため。
   data/cat/*.json は除いた後の products から作ってあるので元から入っていない。 */
function isDeadListing(p){
  if(p.price_jpy)return false;
  const u=String(p.purchase||'');
  const i=u.indexOf('://');
  if(i<0)return false;
  const rest=u.slice(i+3);
  let end=rest.length;
  for(const c of ['/','?','#']){const k=rest.indexOf(c);if(k>=0&&k<end)end=k;}
  return rest.slice(0,end).toLowerCase().includes('taobao.com');
}
function dropDeadListings(all){
  return all.filter(p=>!isDeadListing(p));
}

function buildPageOrder(all){
  /* 品質優先のランダム順に使う鍵。読み込み時に一度だけ決める。
     applyFilters のたびに混ぜ直すと、絞り込みを変えるだけで並びが
     飛んで「さっき見た商品が消えた」ように見えるため。 */
  all.forEach(p=>{if(p._r===undefined)p._r=Math.random();});
  const restPriced=brandInterleave(all.filter(p=>p.price_jpy));
  const restNone=brandInterleave(all.filter(p=>!p.price_jpy));
  return[...restPriced,...restNone];
}

/* ── 仕入先（データに項目が無いので purchase の URL から引く） ── */
/* numVal(id) はここにあった。価格の絞り込み（#p1 / #p2）専用の読み取りで、
   2026-12-08 に価格と QC枚数の絞り込みを消したとき使う側が無くなった。 */
/* 仕入先はビルド時に 1 文字（p.c）へ畳んである。2026-12-08 まではここで
   p.kakobuy の ?url= を開いて元URLのホストを見ていたが、Oopbuy のリンクは
   元URLを含まないので見えなくなった（/product/WEIDIAN/<ID> しか無い）。
   Tmall を Taobao と分けて数えるにも元URLのホストが必要なので、
   build_static.py の split_products_json が c を書き込んでいる。
   p.c が落ちると仕入先の絞り込みが黙って全部ゼロ件になる。 */
function channelOf(p){
  if(_chCache.has(p))return _chCache.get(p);
  /* 古い data/cat/*.json を掴んでいる間、および products.json を直接
     読む場合（test_ui.js）の保険。判定そのものは /oopbuy-link.js が持つ。 */
  const c=String(p.c||'')
    ||oopbuyChannelLetter(p.oopbuy||'')
    ||oopbuyChannelLetter(p.purchase||'')
    ||oopbuyChannelLetter(p.kakobuy||'');
  _chCache.set(p,c);
  return c;
}

/* 購入ボタンの行き先を1本に決める。**p.kakobuy をそのまま返してはいけない。**

   p.oopbuy が入っているのは data/cat/*.json だけ。index.html と
   catalog.html の一部は products.json をそのまま読み、そこには oopbuy が
   無く kakobuy が 21,241 件ある。素直に p.kakobuy へ落ちる作りだったため、
   **トップページの購入ボタンは Kakobuy のままだった**。古い data/cat を
   キャッシュで掴んでいる間も同じことが起きる。
   Kakobuy の URL は元URLを ?url= に包んだだけなので、ここで読み直せる。

   makeCard から切り出してあるのは、products.json をそのまま読む経路を
   test_ui.js から直接測るため（それをしていなかったので見逃した）。 */
function buyLinkOf(p){
  return p.oopbuy
    ||toOopbuyLink(p.purchase||p.kakobuy||'')
    ||p.purchase||oopbuyInnerUrl(p.kakobuy||'')||'#';
}

/* ── 商品ページへのリンク ──
   2026-12-13。一覧のカードは <div> で、中のリンクは Oopbuy（外部）と
   QC（外部）の2本だけだった。つまり 19,217枚ある商品ページは
   サイトの導線から一度も参照されておらず、カードを押しても何も起きない。
   生成ページ（/category/ /brand/ /popular/ /luxury/）のカードは
   最初から <a class="card-ph" href="/products/..."> を持っていたので、
   同じ見た目のカードが場所によって押せたり押せなかったりしていた。

   どの商品にページがあるかは JS では計算できない。
   build_static.py の select_product_pages() が --product-page-limit
   （既定 19,800。Cloudflare Pages 無料枠はファイル 20,000 まで）で
   対象を選ぶため。実データでは yupoo の album_id 18,668 のうち
   1,471 にページが無い。当て推量でリンクすると 8% が 404 になる。
   そこで build_product_index() が products/ の実ファイルから
   data/product-pages.json を書き、ここではその一覧に載っているものだけを
   リンクにする。 */
let PAGE_IDS=null;
function productUid(p){
  const m=/\/albums\/(\d+)/.exec(p.yupoo||'');
  if(m)return m[1];
  return p.pid?String(p.pid):'';
}
function productUrl(p){
  const u=productUid(p);
  return (u&&PAGE_IDS&&PAGE_IDS.has(u))?'/products/'+u:'';
}
/* products.json は 16.3MB（転送 1.36MB）あり、この一覧は 197KB（転送 69KB）。
   先に届くことが多いが、保証は無いので届いた時点で描き直す。 */
function loadProductPages(){
  return fetch('/data/product-pages.json')
    .then(r=>r.ok?r.json():null)
    .then(d=>{
      if(!d)return;
      PAGE_IDS=new Set(String(d.ids||'').split(',').filter(Boolean));
      if(renderedCount)applyFilters();
    })
    .catch(()=>{});
}

/* ── カード ── */
function makeCard(p,i){
  const title=cleanTitle(p.title),price=extractJPY(p),cny=extractCNY(p);
  const buyLink=buyLinkOf(p);
  /* 行き先が Oopbuy のときだけ「Oopbuy」とマークを出す（make_card_html と同じ規則）。
     そうでないボタン（元URLしか無い・行き先が無い）に出すと行き先を偽ることになる。 */
  const isOop=buyLink.startsWith('https://oopbuy.com/');
  const buyCls=isOop?'btn-buy oop':'btn-buy',buyTxt=isOop?'Oopbuy':'購入';
  const qcLink=p.yupoo||p.qc||'#';
  /* 商品ページがある商品だけリンクにする。生成ページのカードと同じ形 */
  const purl=productUrl(p);
  const brand=p.brand||'',type=p.type||'',qcn=Number(p.qc_photos)||0;
  const card=document.createElement('div');card.className='card';card.style.animationDelay=Math.min(i,24)*.018+'s';
  const imgHtml=p.image&&p.image!=='null'&&p.image.length>4
    ?`<img class="card-img" src="${esc(p.image)}" alt="${esc(title)}" loading="lazy" referrerpolicy="no-referrer" onerror="this.outerHTML='<div class=card-noimag><span>NO IMAGE</span></div>'">`
    :`<div class="card-noimag"><span>NO IMAGE</span></div>`;
  /* 価格は uufinds の .price に合わせる。通貨記号だけ 400/14px、数字が 700/18px
     （実測 .price span:first-child{font-weight:400;font-size:14px}）。
     元値（CNY）は .card-num の右側へ。uufinds の .num は space-between */
  const sym=/^[¥￥$]/.test(price)?price[0]:'', num=sym?price.slice(1):price;
  /* 価格が取れていない商品は、2026-12-13 まで価格の行ごと出していなかった。
     行が消えるとボタンが上に詰まって、カードだけ高さが違ううえ、
     「0円」なのか「取れていない」のか画面から分からなかった。
     出品の消えた1,505件を外したあとも 415件 残る（別の理由で取れていない）。
     場所は空けたまま、取れていないことを書く。 */
  const priceHtml=price
    ?`<div class="card-num"><div class="card-price">${sym?`<span>${sym}</span>`:''}${num}</div>`
     +`${cny?`<div class="card-price-cny">${cny}</div>`:''}</div>`
    :`<div class="card-num"><div class="card-price card-price-na">価格未取得</div></div>`;
  /* QC枚数は uufinds と同じく details の中に文字で出す（.fromType .QcFrom）。
     画像の上のバッジ（旧 .qcb）は廃止した */
  const qcHtml=qcn?`<div class="card-qc">QC写真 ${qcn.toLocaleString()}枚</div>`:'';
  const phA=purl?`<a class="card-ph" href="${esc(purl)}">`:'<div class="card-ph">';
  const phZ=purl?'</a>':'</div>';
  const titleHtml=purl?`<a href="${esc(purl)}">${esc(title)}</a>`:esc(title);
  card.innerHTML=`${phA}${imgHtml}${brand?`<div class="brb" style="cursor:pointer" title="${esc(brand)}で絞り込む">${esc(brand)}</div>`:''}${type?`<div class="chb" style="cursor:pointer" title="${esc(CAT_JA[type]||type)}で絞り込む">${esc(CAT_JA[type]||type)}</div>`:''}${phZ}<div class="card-body"><div class="card-title">${titleHtml}</div>${priceHtml}${qcHtml}<div class="card-actions"><a class="${buyCls}" href="${esc(buyLink)}" target="_blank" rel="noopener">${buyTxt}</a><a class="btn-qc" href="${esc(qcLink)}" target="_blank" rel="noopener" title="QC写真を見る" aria-label="QC写真を見る"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><circle cx="6.5" cy="6.5" r="4.5"/><line x1="10" y1="10" x2="14" y2="14"/></svg>QC</a></div></div>`;
  if(brand){const bt=card.querySelector('.brb');if(bt){bt.style.cursor='pointer';bt.title=brand+'で絞り込む';bt.addEventListener('click',e=>{e.preventDefault();e.stopPropagation();pickBrand(brand);});}}
  if(type){const tt=card.querySelector('.chb');if(tt){tt.style.cursor='pointer';tt.title=(CAT_JA[type]||type)+'で絞り込む';tt.addEventListener('click',e=>{e.preventDefault();e.stopPropagation();pickCat(type);});}}
  return card;
}

/* ── モデル（シリーズ）別の「帯」 ──
   同じ model の商品を1枚に畳む。押すと開いて、バッチの切り替えと
   小さなグリッドを持つ。帯になるのは実データで 12 シリーズだけ
   （AF1 / AJ1 / DUNK / Air Max / AJ4 / AJ3 / AJ5 / NOCTA / Yeezy Slide …）で、
   そのほぼ全部が SNEAKERS。CSS の正本は build_static.py の band_css()。

   isRest=true は「未分類」の帯（シリーズの付いていない商品のまとめ）。
   サムネイルもブランドタグもバッチの切り替えも出さない。
   ・サムネイル … 寄せ集めなので1枚選ぶと「その商品の帯」に見える
   ・ブランドタグ … 同じ理由。先頭の商品のブランドを名乗ってしまう
   ・バッチ … シリーズ分けされていないスニーカーのバッチは実データで
              24種あり（うち 1,058件が無記名）、並べても選ぶ意味が無い

   中のカードは**開いたときに作る**。2026-12-12 に「未分類」を足して、
   スニーカーの帯表示が 1,290タイル → 14タイルになった。48件ずつの
   無限スクロールが効かなくなるので、全部先に作ると最初の描画で
   786〜1,277枚のカードを組むことになる。 */
function makeModelGroupCard(modelName,items,isRest){
  const rep=items[0],brand=isRest?'':(rep.brand||'');
  const batches=new Map();
  if(isRest){
    batches.set('__none__',items);
  }else{
    items.forEach(p=>{const k=p.batch||'__none__';if(!batches.has(k))batches.set(k,[]);batches.get(k).push(p);});
  }
  const hasBatches=!isRest&&(batches.size>1||(batches.size===1&&!batches.has('__none__')));
  const wrap=document.createElement('div');wrap.className='model-group'+(isRest?' model-group-rest':'');
  const header=document.createElement('div');header.className='model-band-header';
  /* サムネイルは createElement で作る。innerHTML に混ぜると読み込みに失敗した
     ときの差し替えが効かない（2026 の既知のつまずき） */
  if(!isRest&&rep.image&&rep.image!=='null'&&rep.image.length>4){
    const img=document.createElement('img');img.className='model-band-thumb';img.src=rep.image;img.alt='';
    img.addEventListener('error',()=>{img.style.display='none';});
    header.appendChild(img);
  }
  /* ブランド・モデル名・バッジは .model-band-text でひとまとめにする。
     PC では今までと同じ1行（header の gap も同じ）。スマホでは
     .model-band-text が折り返して、1段目をブランドとモデル名に
     明け渡す。2026-12-12、390px の実測でモデル名に渡っていた幅が
     20.4px しか無く、利用者から「どのモデルか判別できません」と
     指摘された（「XLシリーズ+その他」が「X…」になっていた）。 */
  header.insertAdjacentHTML('beforeend',
    '<div class="model-band-text">'
    +(brand?'<span class="tag tag-brand">'+esc(brand)+'</span>':'')
    +'<span class="model-band-name">'+esc(modelName)+'</span>'
    +'<div class="model-band-meta">'
    +(hasBatches?'<span class="model-band-badge bb-batch">'+batches.size+' バッチ</span>':'')
    +'<span class="model-band-badge bb-count">'+items.length.toLocaleString()+'件</span>'
    +'<span class="model-band-arrow">\u25be</span></div></div>');
  const body=document.createElement('div');body.className='model-band-body';
  const batchBar=document.createElement('div');batchBar.className='model-batch-bar';
  const gridWrap=document.createElement('div');gridWrap.className='grid';
  /* 開いたときに中身を作る。shown はいま出すべき商品、filled は作ったか */
  let shown=batches.values().next().value,filled=false;
  const fill=()=>{
    gridWrap.innerHTML='';
    shown.forEach((p,i)=>gridWrap.appendChild(makeCard(p,i)));
    filled=true;
  };
  let firstBatch=true;
  batches.forEach((bItems,bk)=>{
    if(isRest)return;                       // 未分類はバッチで分けない
    const btn=document.createElement('button');btn.type='button';
    btn.className='model-batch-btn'+(firstBatch?' active':'');
    btn.textContent=(bk==='__none__'?'すべて':bk)+' '+bItems.length+'件';
    btn.addEventListener('click',e=>{
      e.stopPropagation();
      batchBar.querySelectorAll('.model-batch-btn').forEach(b=>b.classList.remove('active'));
      btn.classList.add('active');
      shown=bItems;fill();
    });
    firstBatch=false;
    batchBar.appendChild(btn);
  });
  body.appendChild(batchBar);body.appendChild(gridWrap);
  header.addEventListener('click',()=>{
    const open=wrap.classList.toggle('open');
    if(open&&!filled)fill();
  });
  wrap.appendChild(header);wrap.appendChild(body);return wrap;
}

/* ── 並べて出す（無限スクロール） ──
   pageGroups は「帯」と「ふつうの商品」が混ざった並び。flat のときは
   全部 {type:'item'} になる。無限スクロールは pageGroups を数えるので、
   件数表示（商品の実数 = pageItems.length）とは一致しない。
   それは正しい。帯が商品を畳んでいる分だけタイルが少ないので、
   帯モードでは #band-note に「うち N 件を M シリーズにまとめています」と出す。 */
function buildPageGroups(items){
  const modelMap=new Map();
  items.forEach(p=>{if(p.model){if(!modelMap.has(p.model))modelMap.set(p.model,[]);modelMap.get(p.model).push(p);}});
  /* 「シリーズ」は2件以上そろった model だけ。1件しかない model は
     シリーズではないので「未分類」へ入れる（「NB530 1件」という帯を
     押させるのは無駄）。 */
  let folded=0;
  modelMap.forEach(v=>{if(v.length>1)folded+=v.length;});
  /* シリーズに入っている商品の方が少なければ、そもそも畳まない。
     model を持つのは 21,284件のうち 1,861件で、ほぼ SNEAKERS。
     Tシャツは 2,985件のうちシリーズに入るのが6件しかないので、畳むと
     「帯1本 + 未分類2,979件」になって商品が1つも見えなくなる。
     畳む値打ちがあるのは実データでは SNEAKERS だけ（1,778 対 1,281）。
     ここを通らなければ 帯 と すべて は同じ見た目になる。それは
     2026-05-18 に帯を作ったときからの決まり。 */
  if(folded<items.length-folded)
    return items.map(p=>({type:'item',product:p}));

  const seenModels=new Set();const groups=[];const rest=[];
  items.forEach(p=>{
    const g=p.model?modelMap.get(p.model):null;
    if(g&&g.length>1){
      if(!seenModels.has(p.model)){seenModels.add(p.model);groups.push({type:'group',name:p.model,items:g});}
    }else{rest.push(p);}
  });
  /* シリーズの付いていない商品は「未分類」の帯にまとめて一番下へ置く。
     2026-12-12 の利用者の指示「シリーズ分けされていないスニーカーは
     帯表示に切り替えた際に浮いてしまいます。新たに未分類という帯を
     作成し、一番下に表示してください」。 */
  if(rest.length)
    groups.push({type:'group',name:REST_BAND,items:rest,rest:true});
  return groups;
}
/* 帯が畳んでいる商品の数とシリーズの数。件数表示の併記に使う。
   1件しかない model は帯にしても畳んでいないので数えない。
   「未分類」はシリーズではないので series には数えず、rest で別に返す。 */
function bandSummary(groups){
  let series=0,folded=0,rest=0;
  groups.forEach(g=>{
    if(g.type!=='group')return;
    if(g.rest){rest+=g.items.length;return;}
    if(g.items.length>1){series++;folded+=g.items.length;}
  });
  return {series:series,folded:folded,rest:rest};
}
function appendPage(grid){
  const batch=pageGroups.slice(renderedCount,renderedCount+PAGE_SIZE);
  if(!batch.length)return;
  batch.forEach((g,i)=>{
    if(g.type==='group')grid.appendChild(makeModelGroupCard(g.name,g.items,g.rest));
    else grid.appendChild(makeCard(g.product,renderedCount+i));
  });
  renderedCount+=batch.length;
  syncLoadMoreBtn();
}
/* 継ぎ足しの番兵を置き直す。上限に達していたら番兵の代わりに
   ページの scrollEndBlock() を出して、そこで止める。
   上限を置くのはトップだけ。/catalog は全件を見る場所なので置かない。
   **終わりの札も id は load-more-wrap のまま。** index.html のスマホの
   メディアクエリが #grid と一緒にこの id を畳んでいる（一覧はスマホでは
   出さず、レールと注目商品を出す）。別の id にすると、スマホのホームの
   真ん中に「全カタログを見る」が1枚だけ出てしまう。
   上限は PAGE_SIZE の倍数にすること。半端だと最後の継ぎ足しで行き過ぎる。 */
function syncLoadMoreBtn(){
  if(scrollObs){scrollObs.disconnect();scrollObs=null;}
  const w=document.getElementById('load-more-wrap');if(w)w.remove();
  if(renderedCount>=pageGroups.length)return;
  const lim=window.SCROLL_LIMIT;
  if(typeof lim==='number'&&renderedCount>=lim){
    if(typeof scrollEndBlock==='function'){
      const end=scrollEndBlock(renderedCount,pageGroups.length);
      if(end){end.id='load-more-wrap';
        document.getElementById('grid').insertAdjacentElement('afterend',end);}
    }
    return;
  }
  const sentinel=document.createElement('div');sentinel.id='load-more-wrap';
  sentinel.style.cssText='height:80px;display:flex;align-items:center;justify-content:center';
  sentinel.innerHTML='<div class="spinner"></div>';
  document.getElementById('grid').insertAdjacentElement('afterend',sentinel);
  scrollObs=new IntersectionObserver(entries=>{if(entries[0].isIntersecting)loadMoreItems();},{rootMargin:'300px'});
  scrollObs.observe(sentinel);
}
function loadMoreItems(){appendPage(document.getElementById('grid'));}

/* ── 絞り込みUIの組み立て ── */
/* 0件のカテゴリに「 0」と出さない（index.html 側の版） */
/* いまモードが商品を絞っているか。
   2026-12-11、利用者の指示で「新着はすべてコスパモードの商品」に寄せた。
   それまでは ?new=1 のときだけモードの絞りを迂回していた（新着120件は全部
   uufinds 側なので、品質優先のまま絞ると必ず0件になるため）。迂回はやめ、
   代わりに新着で開いたらコスパから始める（restoreMode を見る）。
   迂回を戻すと「品質優先なのに Yupoo でない商品が出る」に戻る。 */
function modeFilters(){
  return !!MODES[uiMode].yupooOnly;
}
/* モードで絞った母集合。chips やセレクトに出す件数が、実際に並ぶ数と
   食い違わないようにこれを使う（品質優先だと財布は 1,766 ではなく 1,757 件） */
function modePool(){
  return modeFilters()?ALL.filter(p=>p.yupoo):ALL;
}
/* \u3042\u308b\u7d5e\u308a\u8fbc\u307f\u306e\u300c\u9078\u629e\u80a2\u300d\u3092\u6570\u3048\u308b\u3068\u304d\u306e\u6bcd\u96c6\u5408\u3002
   \u81ea\u5206\u4ee5\u5916\u306e\u7d5e\u308a\u8fbc\u307f\u3092\u639b\u3051\u305f\u6b8b\u308a\u3092\u6570\u3048\u308b\uff08faceted search\uff09\u3002

   3\u3064\uff08\u30ab\u30c6\u30b4\u30ea\u30fb\u30d6\u30e9\u30f3\u30c9\u30fb\u4ed5\u5165\u5148\uff09\u306f\u91cd\u306d\u3089\u308c\u308b\u3002\u91cd\u306d\u3089\u308c\u308b\u306a\u3089\u3001
   \u4e26\u3093\u3067\u3044\u308b\u9078\u629e\u80a2\u3092\u9078\u3093\u3060\u5148\u304c0\u4ef6\u3067\u3042\u3063\u3066\u306f\u3044\u3051\u306a\u3044\u3002\u81ea\u5206\u4ee5\u5916\u3092\u639b\u3051\u305f
   \u6b8b\u308a\u304b\u3089\u6570\u3048\u3066\u304a\u3051\u3070\u30011\u4ef6\u4ee5\u4e0a\u3068\u66f8\u3044\u3066\u3042\u308b\u3082\u306e\u3092\u9078\u3093\u3060\u7d50\u679c\u306f\u5fc5\u305a1\u4ef6\u4ee5\u4e0a
   \u3042\u308b\u30020\u4ef6\u306e\u3082\u306e\u306f\u62bc\u305b\u306a\u304f\u3059\u308b\uff08buildChips\uff09\u304b\u3001\u6b04\u306b\u51fa\u3055\u306a\u3044\uff08select\uff09\u3002

   #ch\uff08\u4ed5\u5165\u5148\u306e\u7a2e\u985e\uff09\u3068\u691c\u7d22\u8a9e\u306f\u3053\u3053\u306b\u5165\u308c\u3066\u3044\u306a\u3044\u3002\u3053\u306e2\u3064\u306f\u9078\u629e\u80a2\u3092
   \u5916\u3055\u306a\u3044\u306e\u3067\u3001\u5165\u308c\u308b\u3068\u300c\u8ca1\u5e03 1,766\u300d\u304c\u691c\u7d22\u8a9e\u3092\u6253\u3064\u305f\u3073\u306b\u52d5\u3044\u3066\u843d\u3061\u7740\u304b\u306a\u3044\u3002 */
function facetPool(except){
  return modePool().filter(p=>
    (except==='cat'   ||!selCats.size   ||selCats.has(p.type))&&
    (except==='brand' ||!selBrands.size ||selBrands.has(p.brand||''))&&
    (except==='seller'||!selSellers.size||selSellers.has(p.seller||'')));
}
/* \u9078\u629e\u80a2\u306f\u304a\u4e92\u3044\u306b\u4f9d\u5b58\u3059\u308b\uff08\u30ab\u30c6\u30b4\u30ea\u306e\u4ef6\u6570\u306f\u30d6\u30e9\u30f3\u30c9\u3068\u4ed5\u5165\u5148\u3067\u5909\u308f\u308a\u3001
   \u30d6\u30e9\u30f3\u30c9\u306e\u4ef6\u6570\u306f\u30ab\u30c6\u30b4\u30ea\u3068\u4ed5\u5165\u5148\u3067\u5909\u308f\u308b\uff09\u3002\u3069\u308c\u3092\u5909\u3048\u3066\u30823\u3064\u7d44\u307f\u76f4\u3059\u3002 */
function refreshFacets(){
  buildChips();buildBrandSel();buildSellerSel();applyFilters();
}
function buildChips(){
  const el=document.getElementById('chips');
  const POOL=facetPool('cat');
  const cur=selCats.size?[...selCats][0]:'';
  const counts={};
  POOL.forEach(p=>{if(p.type)counts[p.type]=(counts[p.type]||0)+1;});
  el.innerHTML='<button type="button" class="chip'+(cur?'':' on')+'" data-c="">\u3059\u3079\u3066</button>'
    +allCats.map(c=>{
      const n=counts[c]||0,on=c===cur;
      /* \u3044\u307e\u306e\u7d44\u307f\u5408\u308f\u305b\u306b\u7121\u3044\u30ab\u30c6\u30b4\u30ea\u306f\u62bc\u305b\u306a\u304f\u3059\u308b\u3002\u62bc\u305b\u308b\u3068\u884c\u304d\u5148\u304c
         \u300c0\u4ef6\u300d\u304b\u30012026-12-09 \u307e\u3067\u306e\u3088\u3046\u306b\u300c\u30d6\u30e9\u30f3\u30c9\u304c\u9ed9\u3063\u3066\u5916\u308c\u308b\u300d\u304b\u306e
         \u3069\u3061\u3089\u304b\u306b\u306a\u308b\u3002\u9078\u629e\u4e2d\u306e\u3082\u306e\u306f0\u4ef6\u3067\u3082\u62bc\u305b\u308b\u898b\u305f\u76ee\u306e\u307e\u307e\u306b\u3059\u308b
         \uff08\u3044\u307e\u73fe\u306b\u52b9\u3044\u3066\u3044\u308b\u7d5e\u308a\u8fbc\u307f\u306a\u306e\u3067\u3001\u7121\u52b9\u306b\u898b\u305b\u308b\u3068\u5618\u306b\u306a\u308b\uff09\u3002 */
      const dead=!n&&!on;
      return '<button type="button" class="chip'+(on?' on':'')+'" data-c="'+esc(c)+'"'
        +(dead?' disabled title="\u3053\u306e\u7d44\u307f\u5408\u308f\u305b\u3067\u306f 0 \u4ef6" style="opacity:.38;cursor:not-allowed"':'')
        +'>'+esc(CAT_JA[c]||c)+(n?' '+n:'')+'</button>';
    }).join('');
  markScrollers();
}

/* 横に送れる列の端を薄くする（2026-12-13）。
   .chips は overflow-x:auto だが scrollbar-width:none でつまみを消して
   あるので、続きがあることが画面から分からなかった。1440px の PC で
   カテゴリ20本のうち7本（759px 分）が外に居て、その中に 財布1,757件・
   ジーンズ764件・ソックス626件 があった。送れる側にだけ付ける。 */
function markScrollers(){
  document.querySelectorAll('.chips').forEach(el=>{
    if(!el.classList)return;
    const x=Math.round(el.scrollLeft||0);
    const max=(el.scrollWidth||0)-(el.clientWidth||0);
    el.classList.toggle('sc-left',x>4);
    el.classList.toggle('sc-right',max-x>4);
  });
}
function buildBrandSel(){
  const src=facetPool('brand');
  const n={};src.forEach(p=>{const b=p.brand||'';if(b)n[b]=(n[b]||0)+1;});
  const cur=selBrands.size?[...selBrands][0]:'';
  const el=document.getElementById('br');
  /* いま効いているブランドが、この組み合わせでは0件になることがある
     （品質優先に切り替えた直後など）。欄から消すと「すべてのブランド」と
     表示されるのに実際はそのブランドで絞られている状態になるので、
     0件でも（0）付きで残す。 */
  if(cur&&n[cur]===undefined)n[cur]=0;
  /* 116\u30d6\u30e9\u30f3\u30c9\u3092\u540d\u524d\u9806\u306b\u4e26\u3079\u308b\u3060\u3051\u3060\u3068\u63a2\u3057\u306b\u304f\u3044\uff08Louis Vuitton 4,146\u4ef6\u3068
     Chanel 1\u4ef6\u304c\u540c\u3058\u91cd\u3055\u3067\u4e26\u3076\uff09\u3002\u4ef6\u6570\u306e\u591a\u3044\u9806\u306b\u4e0a\u4f4d\u3092\u5206\u3051\u3066\u5148\u306b\u51fa\u3059\u3002
     \u9078\u629e\u4e2d\u306e\u3082\u306e\u306f\u3001\u4e0b\u306e\u4e00\u89a7\u306b\u3057\u304b\u306a\u304f\u3066\u3082\u5fc5\u305a\u4e0a\u306b\u3082\u51fa\u3057\u3066\u8ff7\u5b50\u306b\u3057\u306a\u3044\u3002 */
  const names=Object.keys(n);
  const top=names.slice().sort((a,b)=>n[b]-n[a]).slice(0,BRAND_TOP);
  if(cur&&names.includes(cur)&&!top.includes(cur))top.push(cur);
  const opt=b=>'<option value="'+esc(b)+'"'+(b===cur?' selected':'')
    +'>'+esc(b)+'\uff08'+n[b].toLocaleString()+'\uff09</option>';
  let h='<option value="">\u3059\u3079\u3066\u306e\u30d6\u30e9\u30f3\u30c9\uff08'
    +src.length.toLocaleString()+'\uff09</option>';
  if(top.length){
    h+='<optgroup label="\u5546\u54c1\u304c\u591a\u3044\u30d6\u30e9\u30f3\u30c9">'
      +top.sort((a,b)=>n[b]-n[a]).map(opt).join('')+'</optgroup>';
  }
  h+='<optgroup label="\u3059\u3079\u3066\uff08\u540d\u524d\u9806 '+names.length+'\u4ef6\uff09">'
    +names.sort((a,b)=>a.localeCompare(b,'en')).map(opt).join('')+'</optgroup>';
  el.innerHTML=h;
}
function buildSellerSel(){
  const src=facetPool('seller');
  const n={};src.forEach(p=>{const s=p.seller||'';if(s)n[s]=(n[s]||0)+1;});
  const cur=selSellers.size?[...selSellers][0]:'';
  const el=document.getElementById('se');
  if(!el)return;  /* セラー欄はページから外せる。?seller= と絞り込み自体は残る */
  // ブランド欄と同じ理由で、0件になった選択中の仕入先も残す
  if(cur&&n[cur]===undefined)n[cur]=0;
  el.innerHTML='<option value="">\u3059\u3079\u3066</option>'
    +Object.keys(n).sort((a,b)=>n[b]-n[a]).map(s=>'<option value="'+esc(s)+'"'+(s===cur?' selected':'')
      +'>'+esc(s)+'\uff08'+n[s]+'\uff09</option>').join('');
}

/* ── 日本語で引けるようにする（2026-12-13）──
   それまで検索は cleanTitle(title)+type+brand+seller の素の includes だった。
   データはブランドもモデルも Latin なので、日本語のサイトなのに

     ナイキ 0件 / NIKE 1,789件      ジョーダン 0件
     シュプリーム 0件 / Supreme 271件   ダンク 0件 / DUNK 144件
     エアフォース 0件               黒 0件 / black 486件

   という状態だった。商品タイトルの42%（8,992件）は日本語を1文字も含まない。
   0件のときの案内が「検索語を短くしてください」なので、短くしても当たらない。

   直し方は3つ重ねている。
     (1) 探す場所に CAT_JA[type]（日本語のカテゴリ名）と model を足す
         → 「スニーカー」で SNEAKERS 3,059件、「AF1」で model が AF1 の 321件
     (2) カナ→Latin の別名表。ブランドは116種しか無いので表で足りる
     (3) 全角→半角・ひらがな→カタカナに正規化してから引く
   別名は前方一致でも効かせる。IME で打っている途中（「ナイ」）でも
   件数が近づいていき、確定した瞬間に 0 から跳ねない。 */
const JA_ALIAS={
  /* ブランド。値は実データの brand の綴り。| で複数 */
  'ルイヴィトン':'louis vuitton','ヴィトン':'louis vuitton','ルイビトン':'louis vuitton',
  'ディオール':'dior','ナイキ':'nike','ステューシー':'stussy','ステューシ':'stussy',
  'プラダ':'prada','アディダス':'adidas','エルメス':'hermes',
  'クロムハーツ':'chrome hearts','ベイプ':'bape','エイプ':'bape',
  'アークテリクス':"arc'teryx",'バレンシアガ':'balenciaga','コルテイズ':'corteiz',
  'シュプリーム':'supreme','アミリ':'amiri','パープルブランド':'purple brand',
  'シナワールド':'syna world','ラルフローレン':'ralph lauren','ラルフ':'ralph lauren',
  'エッセンシャルズ':'essentials','スパイダー':'sp5der','リプレゼント':'represent',
  'ヘルスター':'hellstar','ラコステ':'lacoste','ブロークンプラネット':'broken planet',
  'モンクレール':'moncler','クスビ':'kusubi','オフホワイト':'off-white',
  'ジョーダン':'jordan','フィアオブゴッド':'fear of god','フィアーオブゴッド':'fear of god',
  'バーバリー':'burberry','ニューバランス':'new balance','カルバンクライン':'calvin klein',
  'ギャラリーデプト':'gallery dept','リックオウエンス':'rick owens','リックオーエンス':'rick owens',
  'トラップスター':'trapstar','グッチ':'gucci','デニムティアーズ':'denim tears',
  'カサブランカ':'casablanca','エリックエマニュエル':'eric emanuel','シャネル':'chanel',
  'アクネ':'acne studios','アクネストゥディオズ':'acne studios','ヴァンクリーフ':'van cleef',
  'ディースクエアード':'dsquared2','マルジェラ':'maison margiela','メゾンマルジェラ':'maison margiela',
  'アミパリス':'ami paris','ルード':'rhude','アグ':'ugg','アシックス':'asics',
  'カナダグース':'canada goose','イージー':'yeezy','ロレックス':'rolex','ランバン':'lanvin',
  'ゴルフワン':'golf wang','ヴェトモン':'vetements','アローヨガ':'alo yoga','ノクタ':'nocta',
  'ノースフェイス':'the north face','アーダーエラー':'ader error','パームエンジェルス':'palm angels',
  'パラジャンパーズ':'parajumpers','ヘロンプレストン':'heron preston','カシオ':'casio',
  'コムデギャルソン':'comme des','サンローラン':'saint laurent','ストーンアイランド':'stone island',
  'カルティエ':'cartier','ヒューマンメイド':'human made','トラヴィススコット':'travis scott',
  'トラビススコット':'travis scott','ヴィーロン':'vlone','ジャックムス':'jacquemus',
  'ルルレモン':'lululemon','クロックス':'crocs','カーハート':'carhartt',
  'ボッテガ':'bottega veneta','パレス':'palace','マスターマインド':'mastermind',
  'チャンピオン':'champion','ロロピアーナ':'loro piana','ヴェルサーチ':'versace',
  'バンズ':'vans','ニードルス':'needles','サロモン':'salomon','セリーヌ':'celine',
  'リーボック':'reebok','コンバース':'converse','プーマ':'puma','アンブッシュ':'ambush',
  'ロエベ':'loewe','キャピタル':'kapital',
  /* モデル */
  'ダンク':'dunk','エアフォース':'af1','エアフォースワン':'af1','エアマックス':'air max',
  'エアジョーダン':'jordan','イージースライド':'yeezy slide',
  /* 色。データは英語で書いてある */
  '黒':'black','白':'white','赤':'red','青':'blue','緑':'green','黄':'yellow',
  '茶':'brown','灰':'grey|gray','桃':'pink','紫':'purple','金':'gold','銀':'silver','橙':'orange',
};
/* 全角英数→半角、ひらがな→カタカナ、小文字化。
   「ないき」でも「ＮＩＫＥ」でも同じところに着く */
function normQuery(s){
  return String(s||'')
    .replace(/[Ａ-Ｚａ-ｚ０-９]/g,
             c=>String.fromCharCode(c.charCodeAt(0)-0xFEE0))
    .replace(/[ぁ-ゖ]/g,c=>String.fromCharCode(c.charCodeAt(0)+0x60))
    .toLowerCase().trim();
}
/* 打たれた言葉から、実際に探す言葉の一覧を作る。
   打った言葉そのものは必ず残す（Latin で打つ人を壊さない） */
function searchTerms(q){
  const n=normQuery(q);
  if(!n)return [];
  const out=[n];
  const key=n.replace(/[・\s]/g,'');
  for(const k in JA_ALIAS){
    const kk=k.toLowerCase();
    /* 2文字以上なら前方一致。1文字の別名（色）は完全一致だけ */
    if(kk===key||(key.length>=2&&kk.startsWith(key)))
      JA_ALIAS[k].split('|').forEach(v=>out.push(v));
  }
  return [...new Set(out)];
}

/* ── 絞り込みの実行 ── */
function getFiltered(){
  /* 打たれた言葉から、実際に探す言葉の一覧を作る（カナ→Latin の別名表）。
     ここで1回だけ作る。商品ごとに作ると 21,284 回走る */
  const terms=searchTerms(document.getElementById('search').value);
  const ch=document.getElementById('ch').value;
  let items=ALL.filter(p=>{
    // 品質優先は Yupoo セラーの商品だけ（もとから追加してあったもの）。
    // ただし ?new=1（新着120件）には効かせない。新しく入ったのは uufinds 側
    // なので、絞ると新着が必ず0件になる
    if(modeFilters()&&!p.yupoo)return false;
    if(selCats.size&&!selCats.has(p.type))return false;
    if(selBrands.size&&!selBrands.has(p.brand||''))return false;
    if(selSellers.size&&!selSellers.has(p.seller||''))return false;
    if(ch&&channelOf(p)!==ch)return false;
    /* 価格（#p1 / #p2）と QC写真の枚数（#qc）の絞り込みはここにあった。
       2026-12-08 に利用者の指示で消した。価格は「並び」の『価格が安い順』
       『価格が高い順』で、QC枚数は『QC写真が多い順』で代わりになる。
       price_jpy と qc_photos はデータにも card にも残っている。 */
    /* 探す場所に CAT_JA[type]（日本語のカテゴリ名）と model を足してある。
       「スニーカー」で SNEAKERS が、「AF1」で model が AF1 の 321件が出る */
    if(terms.length){
      /* 1商品につき1回だけ組んで持っておく。1打ごとに 21,284 回
         組み直すと 43ms かかっていた（実測）。持たせると 10ms 台 */
      const hay=p._hay||(p._hay=(cleanTitle(p.title)+' '+p.type+' '
        +(CAT_JA[p.type]||'')+' '+(p.model||'')+' '+(p.brand||'')+' '
        +(p.seller||'')).toLowerCase());
      if(!terms.some(t=>hay.includes(t)))return false;
    }
    return true;
  });
  /* 並び。「並び」を明示したらそれが優先し、
     『モードの順』のときはモードごとの順番にする。 */
  const so=document.getElementById('so').value;
  if(so==='qc')return [...items].sort((a,b)=>(Number(b.qc_photos)||0)-(Number(a.qc_photos)||0));
  if(so==='pa')return [...items].sort((a,b)=>(Number(a.price_jpy)||1e12)-(Number(b.price_jpy)||1e12));
  if(so==='pd')return [...items].sort((a,b)=>(Number(b.price_jpy)||0)-(Number(a.price_jpy)||0));
  if(so==='nw')return [...items].sort((a,b)=>(b._i||0)-(a._i||0));
  if(so==='rd')return shuffle(items);
  // 以降は「モードの順」。ページが先頭固定を持っていればここで差し込む。
  // 並びを明示したとき（上の5つ）には効かせない
  if(NEW_MODE)return pinFirst(items);
  if(MODES[uiMode].randomOrder){
    // ランダム。ただし _r は読み込み時に固定した鍵なので、
    // 絞り込みを変えても残った商品の相対順は変わらない
    return pinFirst([...items].sort((a,b)=>(a._r||0)-(b._r||0)));
  }
  /* ── コスパの並び（2026-12-13 に作り直した）──
     それまでは点（QC写真1枚あたりの価格）の高い順にそのまま並べていた。
     点は上位が突出していて（1位 37.0 / 24位 9.26 / 101位 1.71）、
     しかも読み込みのたびに同じ順になるので、**8回開いても出てくる商品が
     23種類しかなく、うち22種類は毎回出ていた**（実測）。
     モードは localStorage に覚えるので、一度コスパを選んだ人は
     以後ずっと同じ24枚を見続けることになっていた。

     いまは「点が高いほど前に出やすい抽選」にする。
     u^(1/w) が大きい順（重み付き抽出。w が大きいほど前に出やすい）。
     実測では先頭24枚が 8回で 110種類、表示された順位の中央値は 41位。
     上位がちゃんと前に来たうえで、毎回ちがう顔ぶれになる。

     点が付くのは 2,020件（QC枚数と価格の両方がある商品）だけ。
     残り 17,759件 は点が無いので後ろに回し、その中では
     「安いほど前に出やすい」抽選にする（それまでは価格の昇順で固定だった）。

     並びを明示したとき（安い順・高い順・新着・ランダム・QC枚数）は
     ここへ来ない。モードの順のときだけ。 */
  const sc=p=>{
    const q=Number(p.qc_photos)||0,y=Number(p.price_jpy)||0;
    return (q&&y)?q/y:0;
  };
  const pick=(list,w)=>list
    .map(p=>[Math.pow(Math.random(),1/Math.max(w(p),1e-6)),p])
    .sort((a,b)=>b[0]-a[0])
    .map(x=>x[1]);
  const scored=[],rest=[];
  for(const p of items)(sc(p)?scored:rest).push(p);
  return pinFirst([
    ...pick(scored,sc),
    /* 点が無いほうは「安いほど前」。1000円を重み1の目安にする */
    ...pick(rest,p=>1000/Math.max(Number(p.price_jpy)||1e9,1)),
  ]);
}

/* ── 先頭に固定する商品 ──
   ページ側が pinnedFirst(ALL) を定義していたら、その商品を一覧の先頭へ置き、
   後ろの商品を下へ押しのける。トップページの「新着商品」セクションを
   2026-12-08 に畳んで、出していた12件をここに移した。

   2026-12-11、利用者の指示で「新着はすべてコスパモードの商品」に寄せた。
   新着は全部 uufinds 側なので、品質優先（Yupoo のセラーだけ）に混ぜると
   モードの意味が崩れる。品質優先では固定しない＝出さない。
   それまではモードの絞り込みより後ろで足して、モードに関係なく
   出し続けていた（トップの「新着商品」セクションだった頃の名残）。

   何かで絞っているときは効かせない。検索語を入れたのに無関係な新着が
   先頭に居座ると邪魔になるだけ。
   重複は参照の同一性で落とす（items は ALL から filter/sort で作られるので
   同じオブジェクトが入っている）。_i での照合は _i が無い商品で崩れる。 */
function pinFirst(items){
  if(typeof pinnedFirst!=='function')return items;
  if(modeFilters())return items;   // 品質優先には新着を混ぜない
  if(hasFilter())return items;     // 何かで絞っているときは混ぜない
  const pins=pinnedFirst(ALL)||[];
  if(!pins.length)return items;
  const seen=new Set(pins);
  return pins.concat(items.filter(p=>!seen.has(p)));
}
/* ── 絞り込みをしているか ──
   「利用者が母集合を狭めたか」。狭める手は5つ（カテゴリ chips・
   ブランド・仕入先・検索語・セラー）で、?cat= / ?brand= で開いたときも
   init が selCats / selBrands に入れるのでここが true になる。

   並び（#so）は数えない。並べ替えても出る商品は変わらないので
   「絞り込み」ではない。モード（品質優先 / コスパ）も数えない。
   既定が品質優先なので、数えると「何も触っていないのに絞り込み済み」に
   なってしまう。 */
function hasFilter(){
  if(selCats.size||selBrands.size||selSellers.size)return true;
  const s=document.getElementById('search');
  if(s&&(s.value||'').trim())return true;
  const ch=document.getElementById('ch');
  if(ch&&ch.value)return true;
  return false;
}
/* 帯（モデル別のまとめ）に畳むか。
   2026-12-12 の利用者の指示「帯は絞り込みをしていない状態で表示しないで
   ください」。帯が要るのは「スニーカーに絞ったとき」で、全商品を
   眺めている最中に横長の帯が列に挟まると並びが断ち切られる。それは
   2026-12-07 に帯ごと消されたときの理由1そのものだった。
   カード/帯 のトグルで「カード」を選んでいれば、絞り込んでいても畳まない。 */
function bandsOn(){
  return viewMode==='groups'&&hasFilter();
}
function applyFilters(){
  pageItems=getFiltered();
  /* 帯に畳むのは bandsOn() のときだけ（帯を選んでいて、かつ絞り込んで
     いるとき）。それ以外は全部 {type:'item'} にして同じ描画経路を通す
     （経路を2本にすると片方だけ直す事故が起きる） */
  pageGroups=bandsOn()?buildPageGroups(pageItems)
                      :pageItems.map(p=>({type:'item',product:p}));
  syncViewBar();
  renderedCount=0;
  const old=document.getElementById('load-more-wrap');if(old)old.remove();
  /* 件数は「商品の実数」。タイルの数ではない。帯が畳んだ分だけタイルは
     少なくなるので、2026-12-07 に「件数 19,264 なのにタイル 17,434」と
     食い違って見えて帯ごと消された。件数の方は正しかったので、
     畳んだ内訳を併記して食い違いの説明にする。 */
  document.getElementById('count').textContent=pageItems.length.toLocaleString();
  const note=document.getElementById('band-note');
  if(note){
    const b=bandSummary(pageGroups);
    note.textContent=b.series
      ?'（うち '+b.folded.toLocaleString()+' 件を '+b.series+' シリーズの帯に'
        +(b.rest?'、'+b.rest.toLocaleString()+' 件を「'+REST_BAND+'」の帯に':'')
        +'まとめています）'
      :'';
  }
  const grid=document.getElementById('grid');grid.innerHTML='';
  if(!pageItems.length){
    // \u54c1\u8cea\u512a\u5148\u306f Yupoo \u30bb\u30e9\u30fc\u306e\u5546\u54c1\u3060\u3051\u306a\u306e\u3067\u3001\u30d6\u30e9\u30f3\u30c9\u306b\u3088\u3063\u3066\u306f
    // 0\u4ef6\u306b\u306a\u308b\uff08116\u30d6\u30e9\u30f3\u30c9\u306e\u3046\u306120\u30d6\u30e9\u30f3\u30c9\u3002Jordan / Yeezy /
    // Rolex / Fear of God \u306a\u3069\uff09\u3002\u884c\u304d\u6b62\u307e\u308a\u306b\u305b\u305a\u30b3\u30b9\u30d1\u3078\u8a98\u5c0e\u3059\u308b
    let sub='<p class="sub">\u691c\u7d22\u8a9e\u3092\u77ed\u304f\u3059\u308b\u304b\u3001\u6761\u4ef6\u3092\u7de9\u3081\u3066\u307f\u3066\u304f\u3060\u3055\u3044</p>';
    let btn='';
    if(modeFilters()){
      const save=uiMode;uiMode='cospa';
      const n=getFiltered().length;uiMode=save;
      if(n){
        sub='<p class="sub">\u3053\u306e\u6761\u4ef6\u306b\u306f\u3001\u3082\u3068\u304b\u3089\u63b2\u8f09\u3057\u3066\u3044\u308b\u5546\u54c1\u304c\u3042\u308a\u307e\u305b\u3093\u3002'
          +'\u300c\u30b3\u30b9\u30d1\u300d\u306b\u5207\u308a\u66ff\u3048\u308b\u3068 '+n.toLocaleString()+' \u4ef6\u3042\u308a\u307e\u3059</p>';
        btn='<button onclick="setMode(\'cospa\')" style="margin-right:8px">\u30b3\u30b9\u30d1\u3067\u898b\u308b</button>';
      }
    }
    grid.innerHTML='<div class="none"><p class="big">\ud83d\udd0d</p>'
      +'<p class="ttl">\u6761\u4ef6\u306b\u4e00\u81f4\u3059\u308b\u5546\u54c1\u304c\u898b\u3064\u304b\u308a\u307e\u305b\u3093\u3067\u3057\u305f</p>'
      +sub+btn
      +'<button onclick="resetFilters()">\u6761\u4ef6\u3092\u30ea\u30bb\u30c3\u30c8</button></div>';
    syncFilterBtn();
    return;
  }
  appendPage(grid);
  syncFilterBtn();
}

/* リセット。ページ固有の後片付けは resetPageExtras() に任せる */
function resetFilters(){
  selCats.clear();selBrands.clear();selSellers.clear();
  document.getElementById('search').value='';
  document.getElementById('ch').value='';
  document.getElementById('so').value='default';
  uiMode=DEFAULT_MODE;
  try{localStorage.setItem('pdra_mode',DEFAULT_MODE);}catch(e){}
  if(typeof resetPageExtras==='function')resetPageExtras();
  toggleFilterSheet(false);
  buildModeBar();
  refreshFacets();
}


/* ── スマホの絞り込み引き出し ──────────────────────────
   2026-12-11。390×844 の実測で catalog.html の <header> が画面の 51%
   （422.5px）を占め、header 全体が sticky なのでスクロールしても半分
   覆われたままだった（同時に見えるカードは3〜4枚）。選択4つとリセットを
   下から出るシートへ移し、貼り付くのを 1〜3行目だけにした。

   PC では #filt-btn が display:none なので、以下はどれも何もしない。
   index.html は別実装（.drawer / .mobile-filter-btn）で #filt-btn を
   持たないので、同じ catalog-ui.js を読んでも影響しない。 */

/* 引き出しの中にあって、閉じていると見えない条件の数。

   **カテゴリ（chips）も数える。** 2026-12-15 に syncMobileFilters() が
   .tabrow ごとシートの中へ移したので、スマホでは chips もシートの中にある
   （`.tabrow{display:none}` ＋ `.bar-rest.open .tabrow{display:flex}`）。
   それなのにここが selCats を見ていなかったので、カテゴリだけ選んで
   シートを閉じると、19,779件が 4,983件に減っているのにバッジが空のまま
   だった（2026-12-19 に 390px で実測）。**なぜ件数が少ないのかが画面の
   どこにも出ない。** この関数がそれを出す唯一の場所。

   検索語は数えない。こちらはヘッダーに出たままで、閉じても見えている。
   並べ方（モード）も数えない。既定があるので「条件」ではなく、数えると
   バッジが常に1以上になる。 */
function sheetFilterCount(){
  let n=0;
  if(typeof selCats!=='undefined'&&selCats)n+=selCats.size;
  if(typeof selBrands!=='undefined'&&selBrands)n+=selBrands.size;
  if(typeof selSellers!=='undefined'&&selSellers)n+=selSellers.size;
  const ch=document.getElementById('ch');if(ch&&ch.value)n++;
  const so=document.getElementById('so');if(so&&so.value&&so.value!=='default')n++;
  return n;
}

/* ボタンの見た目を今の状態に合わせる。
   件数（.cnt）はスマホの1行目に入らないので隠してある。その代わりを
   ここが担うので、#filt-n には必ず商品の実数を入れる。 */
function syncFilterBtn(){
  const b=document.getElementById('filt-btn');
  if(!b)return;
  const n=sheetFilterCount();
  const badge=document.getElementById('filt-badge');
  if(badge)badge.textContent=n?String(n):'';
  const slot=document.getElementById('filt-n');
  if(slot)slot.textContent='· '+pageItems.length.toLocaleString();
  b.classList.toggle('has-filter',n>0);
  /* スマホではヘッダーの絞り込みボタンを出していない（2026-12-15）。
     開く口は下タブバーの中央の丸なので、効いている条件の数はそちらに出す。
     ここを落とすと「なぜ件数が少ないのか」が画面のどこにも出なくなる。 */
  const fab=document.getElementById('tabbar-fab');
  if(fab){
    let fb=fab.querySelector('.fab-badge');
    if(!fb){fb=document.createElement('span');fb.className='fab-badge';fab.appendChild(fb);}
    fb.textContent=n?String(n):'';
    fab.classList.toggle('has-filter',n>0);
  }
  b.setAttribute('aria-label',n
    ?'絞り込み '+n+' 件の条件・該当 '+pageItems.length.toLocaleString()+' 件'
    :'絞り込み・該当 '+pageItems.length.toLocaleString()+' 件');
}

/* 開閉。引数なしで呼ぶと裏返す。false で閉じる。 */
function toggleFilterSheet(open){
  const rest=document.getElementById('bar-rest');
  if(!rest)return;
  /* 開く前に、スマホならカテゴリとモードをシートの中へ移しておく。
     幅が変わった直後に押されても中身が揃うようにここでも呼ぶ。 */
  syncMobileFilters();
  const next=(open===undefined)?!rest.classList.contains('open'):!!open;
  rest.classList.toggle('open',next);
  const ov=document.getElementById('sheet-ov');
  if(ov)ov.classList.toggle('open',next);
  /* 開いている間は裏を動かさない。シートの中を送ると裏の一覧まで
     一緒に流れるのを止める。
     style の有無を見るのは、test_ui.js の DOM には documentElement.style が
     無く、素で触ると TypeError でテストごと落ちるから（実際に落ちた）。 */
  const de=document.documentElement;
  if(de&&de.style)de.style.overflow=next?'hidden':'';
  const b=document.getElementById('filt-btn');
  if(b)b.setAttribute('aria-expanded',next?'true':'false');
  const fab=document.getElementById('tabbar-fab');
  if(fab)fab.setAttribute('aria-expanded',next?'true':'false');
}

/* ── スマホでは絞り込みをヘッダーから出し、シートの中へ入れる ──────────
   2026-12-15。uufinds の一覧を 390x844 で描画して測ると、画面に貼り付くのは
   ヘッダー64px と下タブバー50px だけで、カテゴリも並べ方も上には無い。
   PANDORA は .top 70 + .tabrow 50 + .bar 44 = 165px が貼り付いていた。

   CSS だけでは「別の親の中へ入れる」ができないので DOM を動かす。
   動かすのはスマホ幅のときだけで、PC へ戻せば元の位置に戻す。
   appendChild は要素そのものを運ぶので、付けてある listener は切れない
   （chips の click は #chips 自身に付いている）。 */
let _mobFiltMoved=false;
function syncMobileFilters(){
  const rest=document.getElementById('bar-rest');
  const tabrow=document.querySelector('.tabrow');
  const prim=document.querySelector('.bar-primary');
  if(!rest||!tabrow||!prim)return;
  const hint=document.getElementById('mode-hint');
  const mob=(typeof matchMedia==='function')
    &&matchMedia('(max-width:767.98px)').matches;
  if(mob===_mobFiltMoved)return;
  if(mob){
    /* 置き場所を覚えておく。戻すときに元の兄弟の前へ入れ直す。 */
    _mobHome={t:tabrow.parentNode,tn:tabrow.nextSibling,
              p:prim.parentNode,pn:prim.nextSibling,
              h:hint?hint.parentNode:null,hn:hint?hint.nextSibling:null};
    const head=rest.querySelector('.sheet-head');
    const at=head?head.nextSibling:rest.firstChild;
    rest.insertBefore(tabrow,at);
    rest.insertBefore(prim,at);
    if(hint)rest.insertBefore(hint,at);
    _mobFiltMoved=true;
  }else if(_mobHome){
    _mobHome.t.insertBefore(tabrow,_mobHome.tn);
    _mobHome.p.insertBefore(prim,_mobHome.pn);
    if(hint&&_mobHome.h)_mobHome.h.insertBefore(hint,_mobHome.hn);
    _mobFiltMoved=false;
  }
}
let _mobHome=null;

/* ── 操作の配線 ── */
/* ── 並べ方のモード ── */
function buildModeBar(){
  const el=document.getElementById('modes');
  if(!el)return;
  el.innerHTML=Object.keys(MODES).map(m=>
    '<button type="button" class="mode'+(m===uiMode?' on':'')+'" data-m="'+m+'"'
    +' title="'+esc(MODES[m].hint)+'"'
    +' aria-pressed="'+(m===uiMode?'true':'false')+'">'
    +esc(MODES[m].label)+'</button>').join('');
  const h=document.getElementById('mode-hint');
  if(h)h.textContent=MODES[uiMode].hint;
}
/* ── 並べ方（カード / 帯）の切り替え ── */
function buildViewBar(){
  const el=document.getElementById('views');
  if(!el)return;
  el.innerHTML=Object.keys(VIEWS).map(v=>
    '<button type="button" class="view'+(v===viewMode?' on':'')+'" data-v="'+v+'"'
    +' title="'+esc(VIEWS[v].hint)+'"'
    +' aria-pressed="'+(v===viewMode?'true':'false')+'">'
    +esc(VIEWS[v].label)+'</button>').join('');
  syncViewBar();
}
/* 絞り込んでいないときは帯そのものを出さない（bandsOn）。そのとき
   カード/帯 のトグルは押しても何も変わらないので、出さない。
   display を直に触らず hidden 属性にする。
   .views[hidden]{display:none} は band_css() の正本にある
   （hidden だけでは .views の display:inline-flex に負ける）。 */
function syncViewBar(){
  const el=document.getElementById('views');
  if(el)el.hidden=!hasFilter();
}
function setView(v){
  if(!VIEWS[v]||v===viewMode)return;
  viewMode=v;
  try{localStorage.setItem('pdra_view',v);}catch(e){}
  buildViewBar();
  applyFilters();
}
function restoreView(){
  let v=DEFAULT_VIEW;
  try{v=localStorage.getItem('pdra_view')||DEFAULT_VIEW;}catch(e){}
  viewMode=VIEWS[v]?v:DEFAULT_VIEW;
  buildViewBar();
}
function setMode(m){
  if(!MODES[m]||m===uiMode)return;
  uiMode=m;
  try{localStorage.setItem('pdra_mode',m);}catch(e){}
  // 品質優先は出す商品を絞るので、chips やセレクトの中身も変わる
  buildModeBar();refreshFacets();
}
function restoreMode(){
  let m=DEFAULT_MODE;
  try{m=localStorage.getItem('pdra_mode')||DEFAULT_MODE;}catch(e){}
  // 以前の 'std' が残っていても既定に落とす
  uiMode=MODES[m]?m:DEFAULT_MODE;
  /* 新着は全部 uufinds 側＝コスパ側の商品なので、新着で開いたときは
     コスパから始める。localStorage には書かない（他のページで選んでいた
     既定を、新着を1回見ただけで書き換えないため） */
  if(NEW_MODE)uiMode='cospa';
  buildModeBar();
}

function wireUI(){
  const mb=document.getElementById('modes');
  if(mb)mb.addEventListener('click',e=>{
    const el=e.target.closest('.mode');
    if(el)setMode(el.dataset.m);
  });
  /* 絞り込みは重ねられる。片方を選び直しても、もう片方は残す。
     2026-12-09 まではここで他の絞り込みを clear() していたので、
       ブランドを選んでからカテゴリを押す → ブランドが黙って外れる
       カテゴリを選んでからブランドを選ぶ → 仕入先が黙って外れる
     という作りだった（利用者の指摘）。選択肢の件数は facetPool で
     「自分以外」を掛けた残りから数えているので、並んでいるものを選んで
     0件になることは無い。clear() を足し直さないこと。 */
  /* 送っている最中・画面幅が変わったときに端の薄さを付け替える */
  const ch=document.getElementById('chips');
  if(ch&&ch.addEventListener)ch.addEventListener('scroll',markScrollers);
  if(typeof addEventListener==='function'){
    addEventListener('resize',markScrollers);
    addEventListener('resize',syncMobileFilters);
  }
  syncMobileFilters();
  document.getElementById('chips').addEventListener('click',e=>{
    const el=e.target.closest('.chip');if(!el)return;
    const c=el.dataset.c;
    selCats.clear();if(c)selCats.add(c);
    refreshFacets();
  });
  document.getElementById('br').addEventListener('change',e=>{
    selBrands.clear();if(e.target.value)selBrands.add(e.target.value);
    refreshFacets();
  });
  const seEl=document.getElementById('se');
  if(seEl)seEl.addEventListener('change',e=>{
    selSellers.clear();if(e.target.value)selSellers.add(e.target.value);
    refreshFacets();
  });
  ['ch','so'].forEach(id=>
    document.getElementById(id).addEventListener('change',applyFilters));
  const vb=document.getElementById('views');
  if(vb)vb.addEventListener('click',e=>{
    const el=e.target.closest('.view');
    if(el)setView(el.dataset.v);
  });
  /* Esc で引き出しを閉じる。覆いを押しても閉じる（onclick は HTML 側）。 */
  document.addEventListener('keydown',e=>{
    if(e.key==='Escape')toggleFilterSheet(false);
  });
  restoreMode();
  restoreView();
}

/* バッジから絞り込む。絞り込みバーがある位置まで戻す */
function focusBrowse(){
  const b=document.querySelector('.browse');
  if(b)b.scrollIntoView({behavior:'smooth'});
  else scrollTo({top:0,behavior:'smooth'});
}
/* バッジから絞るときも、いまの絞り込みは残す。
   バッジは「いま並んでいるカード」の上にしかなく、絞っている間に並ぶのは
   条件を満たした商品だけなので、残しても必ず1件以上（そのカード自身）残る。 */
function pickBrand(brand){
  selBrands.clear();selBrands.add(brand);
  refreshFacets();focusBrowse();
}
function pickCat(type){
  selCats.clear();selCats.add(type);
  refreshFacets();focusBrowse();
}

/* 商品ページの一覧はここで取り始める。products.json よりずっと軽いので、
   ふつうはカードが描かれる前に届く。遅れたときは届いた時点で描き直す */
loadProductPages();
