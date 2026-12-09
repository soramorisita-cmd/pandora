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
let ALL=[],allCats=[],pageItems=[],renderedCount=0;
let selCats=new Set(),selBrands=new Set(),selSellers=new Set();
let selGender='all';           // 画面からは外したが getFiltered の互換のため残す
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
       hint:'全商品から、QC写真1枚あたりの価格が安い順に出します。注文の実績があって、なおかつ安いものが上に来ます'},
};
const DEFAULT_MODE='quality';
const BRAND_TOP=12;             // ブランド欄の「商品が多いブランド」に出す数

/* ── 題名・価格・リンクの整形 ── */
function cleanTitle(r){
  let s=String(r).trim();
  s=s.replace(/^[+\s]*[¥￥]?\s*\d[\d,.]*\s*[¥￥]?\s*(?:cny|rmb|usd|yuan|元)?\s*/i,'');
  s=s.replace(/^(?:ON SALE\s*)?[¥￥][\d,.\s]+(?:cny|usd)?\s*/i,'');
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

/* ── カード ── */
function makeCard(p,i){
  const title=cleanTitle(p.title),price=extractJPY(p),cny=extractCNY(p);
  const buyLink=buyLinkOf(p);
  /* 行き先が Oopbuy のときだけ「Oopbuy」とマークを出す（make_card_html と同じ規則）。
     そうでないボタン（元URLしか無い・行き先が無い）に出すと行き先を偽ることになる。 */
  const isOop=buyLink.startsWith('https://oopbuy.com/');
  const buyCls=isOop?'btn-buy oop':'btn-buy',buyTxt=isOop?'Oopbuy':'購入';
  const qcLink=p.yupoo||p.qc||'#';
  const brand=p.brand||'',type=p.type||'',qcn=Number(p.qc_photos)||0;
  const card=document.createElement('div');card.className='card';card.style.animationDelay=Math.min(i,24)*.018+'s';
  const imgHtml=p.image&&p.image!=='null'&&p.image.length>4
    ?`<img class="card-img" src="${esc(p.image)}" alt="${esc(title)}" loading="lazy" referrerpolicy="no-referrer" onerror="this.outerHTML='<div class=card-noimag><span>NO IMAGE</span></div>'">`
    :`<div class="card-noimag"><span>NO IMAGE</span></div>`;
  /* 価格は uufinds の .price に合わせる。通貨記号だけ 400/14px、数字が 700/18px
     （実測 .price span:first-child{font-weight:400;font-size:14px}）。
     元値（CNY）は .card-num の右側へ。uufinds の .num は space-between */
  const sym=/^[¥￥$]/.test(price)?price[0]:'', num=sym?price.slice(1):price;
  const priceHtml=price
    ?`<div class="card-num"><div class="card-price">${sym?`<span>${sym}</span>`:''}${num}</div>`
     +`${cny?`<div class="card-price-cny">${cny}</div>`:''}</div>`
    :'';
  /* QC枚数は uufinds と同じく details の中に文字で出す（.fromType .QcFrom）。
     画像の上のバッジ（旧 .qcb）は廃止した */
  const qcHtml=qcn?`<div class="card-qc">QC写真 ${qcn.toLocaleString()}枚</div>`:'';
  card.innerHTML=`<div class="card-ph">${imgHtml}${brand?`<div class="brb" style="cursor:pointer" title="${esc(brand)}で絞り込む">${esc(brand)}</div>`:''}${type?`<div class="chb" style="cursor:pointer" title="${esc(CAT_JA[type]||type)}で絞り込む">${esc(CAT_JA[type]||type)}</div>`:''}</div><div class="card-body"><div class="card-title">${esc(title)}</div>${priceHtml}${qcHtml}<div class="card-actions"><a class="${buyCls}" href="${esc(buyLink)}" target="_blank" rel="noopener">${buyTxt}</a><a class="btn-qc" href="${esc(qcLink)}" target="_blank" rel="noopener" title="QC写真を見る" aria-label="QC写真を見る"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><circle cx="6.5" cy="6.5" r="4.5"/><line x1="10" y1="10" x2="14" y2="14"/></svg>QC</a></div></div>`;
  if(brand){const bt=card.querySelector('.brb');if(bt){bt.style.cursor='pointer';bt.title=brand+'で絞り込む';bt.addEventListener('click',e=>{e.preventDefault();e.stopPropagation();pickBrand(brand);});}}
  if(type){const tt=card.querySelector('.chb');if(tt){tt.style.cursor='pointer';tt.title=(CAT_JA[type]||type)+'で絞り込む';tt.addEventListener('click',e=>{e.preventDefault();e.stopPropagation();pickCat(type);});}}
  return card;
}

/* ── 並べて出す（無限スクロール） ──
   以前は同じ model の商品を「帯」(.model-band-header) に畳んで
   1枚にしていた。商品の列の途中に横長の帯が挟まって並びが途切れ、
   しかも件数表示（商品の数）とタイルの数が合わなくなっていたので外した。 */
function appendPage(grid){
  const batch=pageItems.slice(renderedCount,renderedCount+PAGE_SIZE);
  if(!batch.length)return;
  batch.forEach((p,i)=>grid.appendChild(makeCard(p,renderedCount+i)));
  renderedCount+=batch.length;
  syncLoadMoreBtn();
}
function syncLoadMoreBtn(){
  if(scrollObs){scrollObs.disconnect();scrollObs=null;}
  const w=document.getElementById('load-more-wrap');if(w)w.remove();
  if(renderedCount>=pageItems.length)return;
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
/* いまモードが商品を絞っているか。?new=1 のときは絞らない
   （新着120件は全部 uufinds 側なので、絞ると必ず0件になる） */
function modeFilters(){
  return !!MODES[uiMode].yupooOnly&&!NEW_MODE;
}
/* モードで絞った母集合。chips やセレクトに出す件数が、実際に並ぶ数と
   食い違わないようにこれを使う（品質優先だと財布は 1,766 ではなく 1,757 件） */
function modePool(){
  return modeFilters()?ALL.filter(p=>p.yupoo):ALL;
}
function buildChips(){
  const el=document.getElementById('chips');
  const POOL=modePool();
  const cur=selCats.size?[...selCats][0]:'';
  const counts={};
  POOL.forEach(p=>{if(p.type)counts[p.type]=(counts[p.type]||0)+1;});
  el.innerHTML='<button type="button" class="chip'+(cur?'':' on')+'" data-c="">\u3059\u3079\u3066</button>'
    +allCats.map(c=>'<button type="button" class="chip'+(c===cur?' on':'')+'" data-c="'+esc(c)+'">'
      +esc(CAT_JA[c]||c)+(counts[c]?' '+counts[c]:'')+'</button>').join('');
}
function buildBrandSel(){
  const POOL=modePool();
  const src=selCats.size?POOL.filter(p=>selCats.has(p.type)):POOL;
  const n={};src.forEach(p=>{const b=p.brand||'';if(b)n[b]=(n[b]||0)+1;});
  const cur=selBrands.size?[...selBrands][0]:'';
  const el=document.getElementById('br');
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
  const POOL=modePool();
  let src=selCats.size?POOL.filter(p=>selCats.has(p.type)):POOL;
  if(selBrands.size)src=src.filter(p=>selBrands.has(p.brand||''));
  const n={};src.forEach(p=>{const s=p.seller||'';if(s)n[s]=(n[s]||0)+1;});
  const cur=selSellers.size?[...selSellers][0]:'';
  const el=document.getElementById('se');
  el.innerHTML='<option value="">\u3059\u3079\u3066</option>'
    +Object.keys(n).sort((a,b)=>n[b]-n[a]).map(s=>'<option value="'+esc(s)+'"'+(s===cur?' selected':'')
      +'>'+esc(s)+'\uff08'+n[s]+'\uff09</option>').join('');
}

/* ── 絞り込みの実行 ── */
function getFiltered(){
  const q=(document.getElementById('search').value||'').toLowerCase();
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
    if(q&&!(cleanTitle(p.title)+' '+p.type+' '+(p.brand||'')+' '+(p.seller||'')).toLowerCase().includes(q))return false;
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
  // コスパ: QC写真1枚あたりの価格が安い順。枚数か価格が分からないものは
  // 0点にして後ろへ回し、その中では安い順にする
  const sc=p=>{
    const q=Number(p.qc_photos)||0,y=Number(p.price_jpy)||0;
    return (q&&y)?q/y:0;
  };
  return pinFirst([...items].sort((a,b)=>{
    const sa=sc(a),sb=sc(b);
    if(sa!==sb)return sb-sa;
    return (Number(a.price_jpy)||1e12)-(Number(b.price_jpy)||1e12);
  }));
}

/* ── 先頭に固定する商品 ──
   ページ側が pinnedFirst(ALL) を定義していたら、その商品を一覧の先頭へ置き、
   後ろの商品を下へ押しのける。トップページの「新着商品」セクションを
   2026-12-08 に畳んで、出していた12件をここに移した。

   モードの絞り込みより後ろで足しているのは意図的。新着は全部 uufinds 側で、
   既定の「品質優先」は Yupoo の商品だけなので、絞りに任せると消える。
   セクションだった頃もモードのバーより上にあって常に出ていたので、
   「そのまま移す」とはモードに関係なく出し続けることを指す。

   何かで絞っているときは効かせない。検索語を入れたのに無関係な新着が
   先頭に居座ると邪魔になるだけ。
   重複は参照の同一性で落とす（items は ALL から filter/sort で作られるので
   同じオブジェクトが入っている）。_i での照合は _i が無い商品で崩れる。 */
function pinFirst(items){
  if(typeof pinnedFirst!=='function')return items;
  if(selCats.size||selBrands.size||selSellers.size)return items;
  if((document.getElementById('search').value||'').trim())return items;
  if(document.getElementById('ch').value)return items;
  const pins=pinnedFirst(ALL)||[];
  if(!pins.length)return items;
  const seen=new Set(pins);
  return pins.concat(items.filter(p=>!seen.has(p)));
}
function applyFilters(){
  pageItems=getFiltered();
  renderedCount=0;
  const old=document.getElementById('load-more-wrap');if(old)old.remove();
  document.getElementById('count').textContent=pageItems.length.toLocaleString();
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
    return;
  }
  appendPage(grid);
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
  buildModeBar();
  buildChips();buildBrandSel();buildSellerSel();applyFilters();
}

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
function setMode(m){
  if(!MODES[m]||m===uiMode)return;
  uiMode=m;
  try{localStorage.setItem('pdra_mode',m);}catch(e){}
  // 品質優先は出す商品を絞るので、chips やセレクトの中身も変わる
  buildModeBar();buildChips();buildBrandSel();buildSellerSel();applyFilters();
}
function restoreMode(){
  let m=DEFAULT_MODE;
  try{m=localStorage.getItem('pdra_mode')||DEFAULT_MODE;}catch(e){}
  // 以前の 'std' が残っていても既定に落とす
  uiMode=MODES[m]?m:DEFAULT_MODE;
  buildModeBar();
}

function wireUI(){
  const mb=document.getElementById('modes');
  if(mb)mb.addEventListener('click',e=>{
    const el=e.target.closest('.mode');
    if(el)setMode(el.dataset.m);
  });
  document.getElementById('chips').addEventListener('click',e=>{
    const el=e.target.closest('.chip');if(!el)return;
    const c=el.dataset.c;
    selCats.clear();if(c)selCats.add(c);
    selBrands.clear();selSellers.clear();
    buildChips();buildBrandSel();buildSellerSel();applyFilters();
  });
  document.getElementById('br').addEventListener('change',e=>{
    selBrands.clear();if(e.target.value)selBrands.add(e.target.value);
    selSellers.clear();buildSellerSel();applyFilters();
  });
  document.getElementById('se').addEventListener('change',e=>{
    selSellers.clear();if(e.target.value)selSellers.add(e.target.value);
    applyFilters();
  });
  ['ch','so'].forEach(id=>
    document.getElementById(id).addEventListener('change',applyFilters));
  restoreMode();
}

/* バッジから絞り込む。絞り込みバーがある位置まで戻す */
function focusBrowse(){
  const b=document.querySelector('.browse');
  if(b)b.scrollIntoView({behavior:'smooth'});
  else scrollTo({top:0,behavior:'smooth'});
}
function pickBrand(brand){
  selCats.clear();selSellers.clear();
  selBrands.clear();selBrands.add(brand);
  buildChips();buildBrandSel();buildSellerSel();applyFilters();focusBrowse();
}
function pickCat(type){
  selCats.clear();selCats.add(type);
  selBrands.clear();selSellers.clear();
  buildChips();buildBrandSel();buildSellerSel();applyFilters();focusBrowse();
}
