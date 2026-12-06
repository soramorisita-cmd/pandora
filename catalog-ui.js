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
let ALL=[],allCats=[],pageItems=[],pageGroups=[],renderedCount=0;
let selCats=new Set(),selBrands=new Set(),selSellers=new Set();
let selGender='all';           // 画面からは外したが getFiltered の互換のため残す
let viewMode='groups';         // groups = モデル別にまとめる
let uiMode='std';              // std | quality | cospa（MODES を見る）
let loadedFull=false,NEW_MODE=false,scrollObs=null;
const _chCache=new WeakMap();  // channelOf の結果を覚える

/* ── 並べ方のモード ──
   QC写真の枚数は、代行業者が実際に発注して検品したときに生まれる。
   つまり枚数が多い＝それだけ注文が入り、現物が確認された商品。
   このサイトで手に入る唯一の品質の手がかりがこれ。

   ただし枚数が分かるのは 2,020件（全体の 9.5%）しかない。
   そのため**絞り込みではなく並べ替えにだけ使う**。
   枚数が分からない商品も消さず、後ろに回すだけにしてある
   （絞り込みでいいなら「QC写真」の欄を使えばよい）。 */
const MODES={
  std:{label:'標準',
       hint:'価格が分かるものを前に、同じブランドが続かないよう並べます'},
  quality:{label:'品質優先',
       hint:'QC写真が多い順。枚数は代行業者が実際に発注・検品した回数なので、多いほど注文が入って現物が確認された商品です'},
  cospa:{label:'コスパ',
       hint:'QC写真1枚あたりの価格が安い順。注文の実績があって、なおかつ安いものが上に来ます'},
};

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
function toKakobuyLink(raw){let u=raw.trim();if(!/^https?:\/\//i.test(u))u='https://'+u;return'https://www.kakobuy.com/item/details?url='+encodeURIComponent(u)+'&affcode=a235412'}
/* URL 形式は index.html 側の広い版を採る（catalog 側は2形式しか見ていなかった） */
function isShopLink(s){return/(weidian\.com|taobao\.com|1688\.com|jd\.com|shop\d+\.v\.weidian)/i.test(s)||/^https?:\/\/(weidian|item\.taobao|detail\.1688|shop\d+\.v\.weidian)/i.test(s)}

/* ── 並び替えの土台 ── */
function shuffle(arr){const a=[...arr];for(let i=a.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[a[i],a[j]]=[a[j],a[i]]}return a}
function brandInterleave(items){const byBrand={};items.forEach(p=>{const b=p.brand||'__';if(!byBrand[b])byBrand[b]=[];byBrand[b].push(p);});const brands=shuffle(Object.keys(byBrand));const result=[];let more=true;while(more){more=false;for(const b of brands){if(byBrand[b].length){result.push(byBrand[b].shift());more=true;}}}return result;}
/* 価格ありを前に、同じブランドが連続しないよう混ぜる。
   以前は トップだけが読み込み時にこれを通していた */
function buildPageOrder(all){
  const restPriced=brandInterleave(all.filter(p=>p.price_jpy));
  const restNone=brandInterleave(all.filter(p=>!p.price_jpy));
  return[...restPriced,...restNone];
}

/* ── 仕入先（データに項目が無いので purchase の URL から引く） ── */
function numVal(id){const v=document.getElementById(id).value;return v===''?null:Number(v);}
function channelOf(p){
  if(_chCache.has(p))return _chCache.get(p);
  let u=String(p.purchase||'');
  if(!/^https?:/i.test(u)){
    const m=String(p.kakobuy||'').match(/[?&]url=([^&]+)/);
    if(m){try{u=decodeURIComponent(m[1]);}catch(e){}}
  }
  let c='';
  if(/weidian\.com|youshop\d*\.com/i.test(u))c='w';
  else if(/tmall\.com/i.test(u))c='m';
  else if(/taobao\.com/i.test(u))c='t';
  else if(/1688\.com/i.test(u))c='a';
  _chCache.set(p,c);
  return c;
}

/* ── カード ── */
function makeCard(p,i){
  const title=cleanTitle(p.title),price=extractJPY(p),cny=extractCNY(p);
  const buyLink=p.kakobuy||p.purchase||'#',qcLink=p.yupoo||p.qc||'#';
  const brand=p.brand||'',type=p.type||'',qcn=Number(p.qc_photos)||0;
  const card=document.createElement('div');card.className='card';card.style.animationDelay=Math.min(i,24)*.018+'s';
  const imgHtml=p.image&&p.image!=='null'&&p.image.length>4
    ?`<img class="card-img" src="${esc(p.image)}" alt="${esc(title)}" loading="lazy" referrerpolicy="no-referrer" onerror="this.outerHTML='<div class=card-noimag><span>NO IMAGE</span></div>'">`
    :`<div class="card-noimag"><span>NO IMAGE</span></div>`;
  card.innerHTML=`<div class="card-ph">${imgHtml}${brand?`<div class="brb" style="cursor:pointer" title="${esc(brand)}で絞り込む">${esc(brand)}</div>`:''}${type?`<div class="chb" style="cursor:pointer" title="${esc(CAT_JA[type]||type)}で絞り込む">${esc(CAT_JA[type]||type)}</div>`:''}${qcn?`<div class="qcb">QC ${qcn.toLocaleString()}枚</div>`:''}</div><div class="card-body"><div class="card-title">${esc(title)}</div>${price?`<div class="card-price">${price}${cny?`<span class="card-price-cny">/ ${cny}</span>`:''}</div>`:''}<div class="card-actions"><a class="btn-buy" href="${esc(buyLink)}" target="_blank" rel="noopener">購入</a><a class="btn-qc" href="${esc(qcLink)}" target="_blank" rel="noopener"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="6.5" cy="6.5" r="4.5"/><line x1="10" y1="10" x2="14" y2="14"/></svg>QC写真</a></div></div>`;
  if(brand){const bt=card.querySelector('.brb');if(bt){bt.style.cursor='pointer';bt.title=brand+'で絞り込む';bt.addEventListener('click',e=>{e.preventDefault();e.stopPropagation();pickBrand(brand);});}}
  if(type){const tt=card.querySelector('.chb');if(tt){tt.style.cursor='pointer';tt.title=(CAT_JA[type]||type)+'で絞り込む';tt.addEventListener('click',e=>{e.preventDefault();e.stopPropagation();pickCat(type);});}}
  return card;
}
function makeModelGroupCard(modelName,items){
  const rep=items[0],brand=rep.brand||'';
  const batches=new Map();
  items.forEach(p=>{const k=p.batch||'__none__';if(!batches.has(k))batches.set(k,[]);batches.get(k).push(p);});
  const hasBatches=batches.size>1||(batches.size===1&&!batches.has('__none__'));
  const wrap=document.createElement('div');wrap.className='model-group';
  const header=document.createElement('div');header.className='model-band-header';
  if(rep.image&&rep.image!=='null'&&rep.image.length>4){
    const img=document.createElement('img');img.className='model-band-thumb';img.src=rep.image;img.alt='';
    img.addEventListener('error',()=>{img.style.display='none';});
    header.appendChild(img);
  }
  header.insertAdjacentHTML('beforeend',`${brand?`<span class="tag tag-brand" style="cursor:pointer">${esc(brand)}</span>`:''}<span class="model-band-name">${esc(modelName)}</span><div class="model-band-meta">${hasBatches?`<span class="model-band-badge" style="background:rgba(79,57,217,.08);color:var(--accent-dark);border:1px solid rgba(79,57,217,.2)">${batches.size} バッチ</span>`:''}<span class="model-band-badge" style="background:var(--s2);color:var(--muted2);border:1px solid var(--border)">${items.length}件</span><span class="model-band-arrow">▾</span></div>`);
  const body=document.createElement('div');body.className='model-band-body';
  const batchBar=document.createElement('div');batchBar.className='model-batch-bar';
  const gridWrap=document.createElement('div');gridWrap.className='grid';
  let firstBatch=true;
  batches.forEach((bItems,bk)=>{
    const btn=document.createElement('button');btn.className='model-batch-btn'+(firstBatch?' active':'');
    btn.textContent=(bk==='__none__'?'すべて':bk)+' '+bItems.length+'件';
    btn.addEventListener('click',e=>{
      e.stopPropagation();
      batchBar.querySelectorAll('.model-batch-btn').forEach(b=>b.classList.remove('active'));
      btn.classList.add('active');
      gridWrap.innerHTML='';
      bItems.forEach((p,i)=>gridWrap.appendChild(makeCard(p,i)));
    });
    if(firstBatch){bItems.forEach((p,i)=>gridWrap.appendChild(makeCard(p,i)));firstBatch=false;}
    batchBar.appendChild(btn);
  });
  body.appendChild(batchBar);body.appendChild(gridWrap);
  header.addEventListener('click',()=>wrap.classList.toggle('open'));
  wrap.appendChild(header);wrap.appendChild(body);return wrap;
}

/* ── 並べて出す（無限スクロール） ── */
function buildPageGroups(items){
  const modelMap=new Map();
  items.forEach(p=>{if(p.model){if(!modelMap.has(p.model))modelMap.set(p.model,[]);modelMap.get(p.model).push(p);}});
  const seenModels=new Set();const groups=[];
  items.forEach(p=>{
    if(p.model){if(!seenModels.has(p.model)){seenModels.add(p.model);groups.push({type:'group',name:p.model,items:modelMap.get(p.model)});}}
    else{groups.push({type:'item',product:p});}
  });
  return groups;
}
function appendPage(grid){
  const batch=pageGroups.slice(renderedCount,renderedCount+PAGE_SIZE);
  if(!batch.length)return;
  batch.forEach((g,i)=>{
    if(g.type==='group')grid.appendChild(makeModelGroupCard(g.name,g.items));
    else grid.appendChild(makeCard(g.product,renderedCount+i));
  });
  renderedCount+=batch.length;
  syncLoadMoreBtn();
}
function syncLoadMoreBtn(){
  if(scrollObs){scrollObs.disconnect();scrollObs=null;}
  const w=document.getElementById('load-more-wrap');if(w)w.remove();
  if(renderedCount>=pageGroups.length)return;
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
function buildChips(){
  const el=document.getElementById('chips');
  const cur=selCats.size?[...selCats][0]:'';
  const counts={};
  ALL.forEach(p=>{if(p.type)counts[p.type]=(counts[p.type]||0)+1;});
  el.innerHTML='<button type="button" class="chip'+(cur?'':' on')+'" data-c="">\u3059\u3079\u3066</button>'
    +allCats.map(c=>'<button type="button" class="chip'+(c===cur?' on':'')+'" data-c="'+esc(c)+'">'
      +esc(CAT_JA[c]||c)+(counts[c]?' '+counts[c]:'')+'</button>').join('');
}
function buildBrandSel(){
  const src=selCats.size?ALL.filter(p=>selCats.has(p.type)):ALL;
  const n={};src.forEach(p=>{const b=p.brand||'';if(b)n[b]=(n[b]||0)+1;});
  const cur=selBrands.size?[...selBrands][0]:'';
  const el=document.getElementById('br');
  el.innerHTML='<option value="">\u3059\u3079\u3066</option>'
    +Object.keys(n).sort().map(b=>'<option value="'+esc(b)+'"'+(b===cur?' selected':'')
      +'>'+esc(b)+'\uff08'+n[b]+'\uff09</option>').join('');
}
function buildSellerSel(){
  let src=selCats.size?ALL.filter(p=>selCats.has(p.type)):ALL;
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
  const p1=numVal('p1'),p2=numVal('p2');
  const qcMin=Number(document.getElementById('qc').value)||0;
  const ch=document.getElementById('ch').value;
  let items=ALL.filter(p=>{
    if(selCats.size&&!selCats.has(p.type))return false;
    if(selBrands.size&&!selBrands.has(p.brand||''))return false;
    if(selSellers.size&&!selSellers.has(p.seller||''))return false;
    if(qcMin&&!((Number(p.qc_photos)||0)>=qcMin))return false;
    if(ch&&channelOf(p)!==ch)return false;
    const jpy=Number(p.price_jpy)||0;
    if(p1!==null&&!(jpy>=p1))return false;
    if(p2!==null&&!(jpy&&jpy<=p2))return false;
    if(q&&!(cleanTitle(p.title)+' '+p.type+' '+(p.brand||'')+' '+(p.seller||'')).toLowerCase().includes(q))return false;
    return true;
  });
  /* モードが選ばれているときは「並び」より優先する。
     どちらも効いていると何順なのか分からなくなるので、
     片方を触ったらもう片方は解除する（setMode と wireUI を見る）。 */
  if(uiMode==='quality'){
    // 枚数が同じなら高い方を前に。素材が良いものほど値が付く傾向
    return [...items].sort((a,b)=>{
      const qa=Number(a.qc_photos)||0,qb=Number(b.qc_photos)||0;
      if(qa!==qb)return qb-qa;
      return (Number(b.price_jpy)||0)-(Number(a.price_jpy)||0);
    });
  }
  if(uiMode==='cospa'){
    // QC写真1枚あたりの価格が安い順。枚数か価格が分からないものは
    // 0点にして後ろへ回し、その中では安い順にする
    const sc=p=>{
      const q=Number(p.qc_photos)||0,y=Number(p.price_jpy)||0;
      return (q&&y)?q/y:0;
    };
    return [...items].sort((a,b)=>{
      const sa=sc(a),sb=sc(b);
      if(sa!==sb)return sb-sa;
      return (Number(a.price_jpy)||1e12)-(Number(b.price_jpy)||1e12);
    });
  }
  const so=document.getElementById('so').value;
  if(so==='qc')items=[...items].sort((a,b)=>(Number(b.qc_photos)||0)-(Number(a.qc_photos)||0));
  else if(so==='pa')items=[...items].sort((a,b)=>(Number(a.price_jpy)||1e12)-(Number(b.price_jpy)||1e12));
  else if(so==='pd')items=[...items].sort((a,b)=>(Number(b.price_jpy)||0)-(Number(a.price_jpy)||0));
  else if(so==='nw')items=[...items].sort((a,b)=>(b._i||0)-(a._i||0));
  else if(so==='rd')items=shuffle(items);
  else if(!NEW_MODE)items=[...items].sort((a,b)=>(b.price_jpy?1:0)-(a.price_jpy?1:0));
  return items;
}
function applyFilters(){
  pageItems=getFiltered();
  pageGroups=viewMode==='groups'?buildPageGroups(pageItems):pageItems.map(p=>({type:'item',product:p}));
  renderedCount=0;
  const old=document.getElementById('load-more-wrap');if(old)old.remove();
  document.getElementById('count').textContent=pageItems.length.toLocaleString();
  const grid=document.getElementById('grid');grid.innerHTML='';
  if(!pageItems.length){
    grid.innerHTML='<div class="none"><p class="big">\ud83d\udd0d</p>'
      +'<p class="ttl">\u6761\u4ef6\u306b\u4e00\u81f4\u3059\u308b\u5546\u54c1\u304c\u898b\u3064\u304b\u308a\u307e\u305b\u3093\u3067\u3057\u305f</p>'
      +'<p class="sub">\u691c\u7d22\u8a9e\u3092\u77ed\u304f\u3059\u308b\u304b\u3001\u6761\u4ef6\u3092\u7de9\u3081\u3066\u307f\u3066\u304f\u3060\u3055\u3044</p>'
      +'<button onclick="resetFilters()">\u6761\u4ef6\u3092\u30ea\u30bb\u30c3\u30c8</button></div>';
    return;
  }
  appendPage(grid);
}

/* リセット。ページ固有の後片付けは resetPageExtras() に任せる */
function resetFilters(){
  selCats.clear();selBrands.clear();selSellers.clear();
  document.getElementById('search').value='';
  ['p1','p2'].forEach(i=>document.getElementById(i).value='');
  document.getElementById('qc').value='0';
  document.getElementById('ch').value='';
  document.getElementById('so').value='default';
  uiMode='std';
  try{localStorage.setItem('pdra_mode','std');}catch(e){}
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
  // 標準のときは説明を出さない（既定の挙動をわざわざ説明すると邪魔）
  const h=document.getElementById('mode-hint');
  if(h){
    h.textContent=uiMode==='std'?'':MODES[uiMode].hint;
    h.style.display=uiMode==='std'?'none':'block';
  }
}
function setMode(m){
  if(!MODES[m])return;
  uiMode=m;
  // モードと「並び」が同時に効いていると何順か分からなくなる
  const so=document.getElementById('so');
  if(so&&m!=='std')so.value='default';
  try{localStorage.setItem('pdra_mode',m);}catch(e){}
  buildModeBar();applyFilters();
}
function restoreMode(){
  let m='std';
  try{m=localStorage.getItem('pdra_mode')||'std';}catch(e){}
  uiMode=MODES[m]?m:'std';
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
  ['qc','ch','p1','p2'].forEach(id=>
    document.getElementById(id).addEventListener('change',applyFilters));
  // 「並び」を触ったらモードは解除する（上と同じ理由）
  document.getElementById('so').addEventListener('change',()=>{
    if(uiMode!=='std'){uiMode='std';
      try{localStorage.setItem('pdra_mode','std');}catch(e){}
      buildModeBar();}
    applyFilters();
  });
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
