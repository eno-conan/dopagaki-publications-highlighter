"""資料の詳細を確認するページ（#143）。「よむ」のタイトルから開き、要約を読んで、分からないところは質問して確かめる。

`web_pages.py` が、PAGES["/chat"] と CSS に足す（共通の枠・部品・JS は web_pages のものを使う）。
やり取りは、ブラウザ（localStorage）に保存し、聞くたびに、これまでのやり取りを送る（サーバーは持たない）。
納得したら、やり取りを Claude が短いメモの下書きにし、人が確かめて・直してから、サマリー Issue にコメントする。
"""

# ruff: noqa: E501  （埋め込みの HTML / CSS / JS は、行が長くなる）

from __future__ import annotations

from ui import related_page

# 余白・字の大きさ・色は、web_pages の :root の変数だけを使う（crap-design-principles）
CSS = """
.bhead .cissue{flex:none;min-height:var(--control)}  /* 「よむ」のカードのサマリー Issue。下の段では、タイトルの文字の左端にそろえる（.bttl .src と同じ） */
@media (max-width:767px){.bhead .bttl:has(~.cissue){flex-basis:100%} .bhead .bttl~.cissue{margin-left:calc(var(--s4) + var(--s1))}}  /* 狭い幅では、タイトルに幅いっぱいを使わせ、リンクは下の段に */
.crumb{margin-bottom:var(--s2)}
.crumb a{display:inline-flex;align-items:center;gap:var(--s1)}
.chead{margin-bottom:var(--s4)}  /* 見出しは資料名（読み込めるまでは「詳細を確認」） */
.chead h1{font-size:24px;line-height:1.5;overflow-wrap:anywhere}
.ctitle{display:flex;flex-direction:column;align-items:flex-start;gap:var(--s2);margin-top:var(--s1)}  /* 1段目は出どころ（分類）、2段目はサマリー Issue の操作 */
.cissuerow:empty{display:none}
.chead h1 .cnum{margin-left:var(--s2);color:var(--text-2);font-size:16px;font-weight:400;white-space:nowrap;text-decoration:underline}  /* 番号は、見出しより控えめに。下線で、押せると分かる */
.ctitle:empty{display:none}
#cimsg:empty{display:none}.clead{margin-top:var(--s3);white-space:pre-line}  /* このページで何ができるかを、ひとことで */
.clead[hidden]{display:none}
.cref>h2,.copt>h2{font-size:16px}
.copt{margin-top:var(--s5)}  /* 主役は「要約」。任意の2つは「さらに理解する」にまとめ、閉じて置く */
.cref>.ccard,.copt>.ccard{margin-top:var(--s3)}
.ccard.cgroup{padding-top:0;padding-bottom:0}  /* 3つの行は、1枚のカードにまとめて、ひとまとまりに見せる */
.cfold+.cfold{border-top:1px solid var(--border-subtle)}
#csum,#crefs{min-width:0}
#csum .md>p:first-child{font-weight:700}  /* 先頭の1文（結論）を目立たせる */
#csum .spoints li::marker{color:var(--link);font-weight:700}
#crefs{margin-top:var(--s3);padding-top:var(--s3);border-top:1px solid var(--border-subtle)}  /* 参考文献は要約の一部: 同じカードの中。狭い幅では下に */
#crefs[hidden]{display:none}
@media (min-width:1024px){  /* 広い幅では、要約の右の空きに置く。要約の1行の長さ（42em）は変えない */
  .csplit.two{display:grid;grid-template-columns:minmax(0,42em) minmax(0,1fr);gap:var(--s5)}
  .csplit.two #crefs{margin:0;padding:0 0 0 var(--s4);border-top:0;border-left:1px solid var(--border-subtle)}
}
.cfold[open]{padding-bottom:var(--s4)}
.cfold[hidden]{display:none}
.cfold>summary{display:flex;align-items:center;gap:var(--s3);padding:var(--s3) 0;cursor:pointer;list-style:none}
.cfold>summary::-webkit-details-marker{display:none}
.cfold>summary h3{font-size:14px}
.cicon{display:flex;flex:none;align-items:center;justify-content:center;width:var(--control);height:var(--control);border-radius:var(--r-base);background:var(--accent-bg);color:var(--link)}
.cft{display:flex;flex-direction:column;min-width:0}
.cref .sitem:first-child{border-top:0;padding-top:0}
.cref .sitem:last-child{padding-bottom:0}
#crefs .dfiles{margin-top:0}
#crefs .sitem:first-child{margin-top:0}
#crefs .slist{margin-top:var(--s3)}
.clhead{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:var(--s2);margin-top:var(--s5)}
.clhead[hidden]{display:none}
.clhead h4{font-size:14px}
.clog{display:flex;flex-direction:column;gap:var(--s3);margin-top:var(--s3);padding:var(--s3);position:relative;
  max-height:min(60vh,640px);overflow-y:auto;overscroll-behavior:contain;  /* 長くなっても、やり取りの欄の中だけでスクロールし、入力欄は近くに残す */
  border:1px solid var(--border-subtle);border-radius:var(--r-card);background:var(--subtle)}
.clog:empty{display:none}
.cdone{display:flex;align-items:center;gap:var(--s2);font-size:12px;font-weight:700;color:var(--link)}
.cdone span{padding:var(--s1) var(--s3);border:2px solid var(--link);border-radius:var(--r-card)}
.cdone::before,.cdone::after{content:"";flex:1;border-top:2px solid var(--link)}
.cmsg{max-width:42em;padding:var(--s3);border-radius:var(--r-card);line-height:1.7;overflow-wrap:anywhere}
.cmsg.user{border-bottom-right-radius:var(--r-base);align-self:flex-end;background:var(--accent-bg);white-space:pre-wrap}  /* 自分の質問は右、Claude の答えは左（チャットの決まった形） */
.cmsg.assistant{border-bottom-left-radius:var(--r-base);align-self:flex-start;background:var(--surface);box-shadow:var(--shadow-card)}
.cmsg .md p{margin:0 0 var(--s2)}
.cmsg .md>:last-child{margin-bottom:0}
.cwho{display:block;font-size:12px;font-weight:700;color:var(--text-2);margin-bottom:var(--s1)}
.cwait{display:flex;align-items:center;gap:var(--s2);margin-top:var(--s3);color:var(--text-2)}
.cwait[hidden]{display:none}
.cwait.card{display:block;max-width:42em;padding:var(--s3);border-radius:var(--r-card);background:var(--surface);box-shadow:var(--shadow-card)}
.cpoint{margin:0 0 var(--s2);color:var(--text-2);line-height:1.7;overflow-wrap:anywhere}
.cpoint .mk{background:linear-gradient(var(--marker),var(--marker)) no-repeat 0 85%/100% 40%;animation:cmark 3s ease-out}  /* 動きを減らす設定では、引き終わった形 */
@keyframes cmark{from{background-size:0 40%}}
.cfoot{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:var(--s2)}
.cmarks{display:flex;flex-direction:column;gap:var(--s2);max-width:260px;margin:var(--s3) 0}
.cmarks i{height:8px;border-radius:4px;background:var(--section);overflow:hidden}
.cmarks i::after{content:"";display:block;width:92%;height:100%;background:var(--marker);animation:csweep 4.5s ease-in-out infinite}
.cmarks i:nth-child(2)::after{width:64%;animation-delay:.9s}
.cmarks i:nth-child(3)::after{width:80%;animation-delay:1.8s}
@keyframes csweep{0%{width:0}90%{opacity:1}100%{opacity:0}}
.cstop .row{justify-content:center}
.ccard{background:var(--surface);border-radius:var(--r-card);box-shadow:var(--shadow-card);padding:var(--s4);margin-top:var(--s4)}
#cfiles .deliver{margin:0;padding:0;border:0}  /* 成果物は、1枚のカードそのもの */
#cuse{margin-top:var(--s4)}
.ccard[hidden],.ccard .row[hidden]{display:none}  /* .row の display:flex が hidden を打ち消さないように */
.cpost{margin-top:var(--s4);padding-top:var(--s3);border-top:1px solid var(--border-subtle)}
.cpost[hidden],.cpost .row[hidden]{display:none}
.cpost>p{margin-top:var(--s1)}
.cphead{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:var(--s2)}  /* 左に見出し、右にボタン */
.cphead .row{margin-top:0}
#cpost-h{font-size:14px}
.ccard>p{margin-top:var(--s1)}
.ccard textarea{min-height:8em}
.cactions{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:var(--s2);margin-top:var(--s2)}  /* 左に画像の添付、右に「聞く」 */
.cactions #cask{margin-left:auto}
.cattach[hidden],#chint[hidden]{display:none}
.cthumbs{display:flex;flex-wrap:wrap;gap:var(--s3);margin:var(--s2) 0 0;padding:0;list-style:none}
.cthumbs:empty{display:none}
.cthumbs li{display:flex;align-items:flex-start;gap:var(--s1)}
.cthumbs img{max-width:160px;max-height:96px;border:1px solid var(--border);border-radius:var(--r-base)}
.cimgs{display:flex;flex-wrap:wrap;gap:var(--s2);margin-top:var(--s2)}
.cimgs img{max-width:100%;max-height:240px;border-radius:var(--r-base)}
.cpick{margin:var(--s3) 0 0;padding:0;border:0}
.cpick[hidden]{display:none}
.cpick legend{padding:0;font-weight:700}
.cpick label{display:flex;align-items:flex-start;gap:var(--s2);cursor:pointer}
#cdtext{min-height:14em;margin-top:0}
.ctabs{display:flex;gap:var(--s1);margin-top:var(--s3);border-bottom:1px solid var(--border)}  /* GitHub のコメント欄と同じ、Markdown とプレビューの切り替え */
.ctab{height:var(--control);padding:0 var(--s3);border:0;border-bottom:2px solid transparent;background:none;color:var(--text-2);font:inherit;font-weight:700;cursor:pointer}
.ctab[aria-selected=true]{color:var(--text);border-bottom-color:var(--link)}
.ctab:hover{color:var(--text)}
.cpane{margin-top:var(--s2)}
.cpane[hidden]{display:none}
.cprev{min-height:14em;padding:var(--s3);border:1px solid var(--border-subtle);border-radius:var(--r-base);overflow-wrap:anywhere;line-height:1.7}
.cprev .md p{margin:0 0 var(--s2)}
.vlen{border:0;padding:0;margin:var(--s3) 0 0;display:flex;flex-wrap:wrap;gap:var(--s3)}
.vlen legend{font-weight:700;margin-bottom:var(--s1)}
.vlen label{display:flex;align-items:center;gap:var(--s1);min-height:var(--control)}
.vscene{border:1px solid var(--border-subtle);border-radius:var(--r-card);padding:var(--s3);margin-top:var(--s3);background:var(--subtle)}
.vscene h5{font-size:14px;display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:var(--s2)}
.vscene .vfig{color:var(--text-2);margin-top:var(--s1);overflow-wrap:anywhere}
.vbub{display:flex;flex-wrap:wrap;align-items:center;gap:var(--s2);margin-top:var(--s2)}
.vbub input[type=text]{flex:1 1 16em;margin-top:0}
.vbub label{display:flex;align-items:center;gap:var(--s1);min-height:var(--control)}
.vmark{display:inline-block;font-size:12px;font-weight:700;padding:0 var(--s2);border-radius:var(--r-base);background:var(--accent-bg)}
.vtotal{margin-top:var(--s3);font-weight:700}
.vwarn{margin-top:var(--s2)}
#vvideo{display:block;width:100%;max-width:960px;margin-top:var(--s3);background:var(--text)}
"""

BODY = """
<p class="crumb"><a href="/library"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12H5M11 6l-6 6 6 6"/></svg>よむに戻る</a></p>
<div class="chead"><h1 id="ch1">詳細を確認</h1><div id="ctitle" class="ctitle"></div><p id="cimsg" class="msg" role="status"></p><p id="clead" class="clead" hidden></p></div>
<div id="cstate"><p class="empty loading" role="status"><span class="spin" aria-hidden="true"></span> 読み込み中…</p></div>
<div id="cmain" hidden>
<div id="cfiles" class="ccard" hidden></div>
<section class="cref" aria-labelledby="cref-h"><h2 id="cref-h">要約</h2><div id="csplit" class="ccard csplit"><div id="csum"></div><div id="crefs" hidden></div></div></section>
<section class="copt" aria-labelledby="copt-h"><h2 id="copt-h">さらに理解する</h2>
<div class="ccard cgroup">
<details id="cqa" class="cfold"><summary><svg class="i chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 5.5l7 6.5-7 6.5"/></svg><span class="cicon"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M21 12a8 8 0 0 1-11.5 7.2L4 20.5l1.4-4.8A8 8 0 1 1 21 12z"/><path d="M8.5 12h.01M12.5 12h.01M16.5 12h.01"/></svg></span><span class="cft"><h3>質問して確かめる</h3><span class="hint">分からないところを、会話で解消する</span></span></summary>
<div id="clhead" class="clhead" hidden><h4>やり取り</h4><button id="creset" class="btn small danger" type="button">やり取りを消す</button></div>
<div id="clog" class="clog" role="log" aria-label="Claude とのやり取り" tabindex="0"></div>
<div id="cwait" class="cwait" role="status" hidden></div>
<form id="cform" novalidate>
<label class="sr-only" for="cq">聞きたいこと</label>
<textarea id="cq" maxlength="4000" aria-describedby="cmsg"></textarea>
<ul id="cthumbs" class="cthumbs" aria-label="送る画像"></ul>
<div class="cactions"><div id="cattach" class="cattach" hidden><button id="cadd" class="btn small" type="button" aria-describedby="chint">画像を添付</button><input id="cfile" type="file" accept="image/png,image/jpeg,image/webp" multiple hidden></div><button id="cask" class="btn primary" type="submit">聞く</button></div>
<p id="chint" class="hint" hidden>貼り付け（Ctrl+V）もできます。PNG・JPEG・WebP を3枚まで。</p>
<p id="cmsg" class="msg" role="status"></p>
</form>
<section id="cpost" class="cpost" aria-labelledby="cpost-h" hidden>
<div class="cphead"><h4 id="cpost-h">納得したら、サマリー Issue に残す</h4>
<div id="cpost-go" class="row"><button id="cdraft" class="btn" type="button">コメントの下書きを作る</button></div></div>
<p id="cpost-d" class="hint"></p>
<p id="cdwait" class="cwait" role="status" tabindex="-1" hidden></p>
<div id="cdbox" hidden>
<div class="ctabs" role="tablist" aria-label="コメントの下書き"><button id="ctab-w" class="ctab" type="button" role="tab" aria-selected="true" aria-controls="cpane-w">Markdown</button><button id="ctab-p" class="ctab" type="button" role="tab" aria-selected="false" aria-controls="cpane-p" tabindex="-1">Preview</button></div>
<div id="cpane-w" class="cpane" role="tabpanel" aria-labelledby="ctab-w"><label class="sr-only" for="cdtext">コメントの下書き（Markdown）</label><textarea id="cdtext" maxlength="20000" aria-describedby="cdtext-h"></textarea></div>
<div id="cpane-p" class="cpane" role="tabpanel" aria-labelledby="ctab-p" tabindex="0" hidden><div id="cprev" class="cprev"></div></div>
<p id="cdtext-h" class="hint">Claude がまとめた下書きです。直してかまいません。「Issueにコメントする」を押すまで、Issue には何も書きません。「コメントをやめる」と、下書きは消えます（やり取りは残ります）。</p>
<fieldset id="cpick" class="cpick" aria-describedby="cpick-h" hidden><legend>Issue に残す画像</legend>
<p id="cpick-h" class="hint">選んだ画像だけを、コメントの下に付けます（3枚まで）。選ばない画像は送りません。</p>
<ul id="cpicks" class="cthumbs"></ul>
<p id="cpick-w" class="hint" role="status"></p>
</fieldset>
<div class="row"><button id="cpostbtn" class="btn" type="button">Issueにコメントする</button><button id="cdcancel" class="btn quiet" type="button">コメントをやめる</button></div>
</div>
<p id="cpmsg" class="msg" role="status"></p>
</section>
</details>
<details id="vsec" class="cfold" hidden><summary><svg class="i chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 5.5l7 6.5-7 6.5"/></svg><span class="cicon"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M10 9l5 3-5 3z"/></svg></span><span class="cft"><h3>動画で広げる</h3><span class="hint">要約をもとに短い動画を作る</span></span></summary>
<p class="hint">この資料の要約をもとに、理解を広げる短い動画（音声なし）を作ります。Claude が台本を作り、確かめて直してから、動画に書き出します。資料に無い内容には「資料の外の説明」の印が付くので、事実を確かめてください。</p>
<fieldset id="vlen" class="vlen"><legend>長さ</legend></fieldset>
<label for="vdir">広げたい方向（省略できます）</label>
<input id="vdir" type="text" maxlength="200" autocomplete="off" aria-describedby="vdir-h">
<p id="vdir-h" class="hint">例: 身近な具体例で／似たものとの使い分けで</p>
<div class="row"><button id="vmake" class="btn" type="button">台本を作る</button></div>
<p id="vwait" class="cwait" role="status" hidden></p>
<div id="vscript" hidden>
<h4 class="vtotal" id="vtotal"></h4>
<p id="vwarn" class="msg err vwarn" hidden></p>
<div id="vscenes"></div>
<p class="hint">図の中身を変えたいときは、台本を作り直してください（直せるのは、見出しと吹き出しです）。</p>
<div class="row"><button id="vsave" class="btn" type="button">台本を保存</button><button id="vrender" class="btn" type="button">保存して動画に書き出す</button></div>
</div>
<p id="vprog" class="cwait" role="status" tabindex="-1" hidden></p>
<div id="vout" hidden>
<video id="vvideo" controls preload="metadata" aria-label="書き出した動画"></video>
<p class="row"><a id="vdl" class="btn" href="#" download>動画をダウンロード</a></p>
<p id="vstale" class="hint" hidden>台本を直したので、この動画は古いままです。書き出し直してください。</p>
</div>
<p id="vmsg" class="msg" role="status"></p>
</details>
<details id="crel" class="cfold"><summary><svg class="i chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 5.5l7 6.5-7 6.5"/></svg><span class="cicon"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M10 14a4.5 4.5 0 0 0 6.4 0l3-3a4.5 4.5 0 0 0-6.4-6.4l-1 1"/><path d="M14 10a4.5 4.5 0 0 0-6.4 0l-3 3a4.5 4.5 0 0 0 6.4 6.4l1-1"/></svg></span><span class="cft"><h3>過去の資料とつなげる</h3><span class="hint">前に集めた Issue や会話から、近い話題を探す</span></span></summary>
<p class="hint">これまでの Issue（クローズ済みを含む。PC で動かす版では Claude Code の会話も）から、この資料と話題が近いものを、Claude が選びます（少し時間がかかります）。</p>
<div class="row"><button id="crfind" class="btn" type="button">過去の資料を探す</button></div>
<p id="crwait" class="cwait" role="status" tabindex="-1" hidden></p>
<div id="crbody" tabindex="-1"></div>
</details>
</div>
</section>
<div id="cuse" hidden></div>
</div>"""

SCRIPT = (
    related_page.LIST_JS
    + """
const NAME=new URLSearchParams(location.search).get('name')||'', SKEY='chat:'+NAME;
let S={messages:[],draft:''}, INFO=null, BUSY=false, DRAFTING=false;  // S: やり取り（ブラウザに保存。開き直しても消えない）
try{const v=JSON.parse(localStorage.getItem(SKEY)||'null'); if(v&&Array.isArray(v.messages)) S={messages:v.messages.filter(m=>m&&(m.role==='user'||m.role==='assistant')&&typeof m.text==='string'),draft:typeof v.draft==='string'?v.draft:'',picked:Array.isArray(v.picked)?v.picked:[],done:v.done|0,draftUpto:v.draftUpto|0};}catch(e){}
const save=()=>{try{localStorage.setItem(SKEY,JSON.stringify(S));}catch(e){}};
// 画像は大きいので、やり取り（localStorage）には番号だけを残し、中身は IndexedDB に置く。使えないブラウザでは、開いている間だけ持つ
const MAXIMG=3, MAXEDGE=1568, MAXBYTES=3*1024*1024, IMG={};
let PENDING=[], DB=null;  // PENDING: 次の質問に添える画像の番号
const within=(p,ms=3000)=>Promise.race([p,new Promise((_,no)=>setTimeout(()=>no(new Error('timeout')),ms))]);
const done=req=>new Promise((ok,no)=>{req.onsuccess=()=>ok(req.result); req.onerror=()=>no(req.error);});
async function openImages(){
  try{
    const r=indexedDB.open('dopagaki-chat',1); r.onupgradeneeded=()=>r.result.createObjectStore('img');
    DB=await within(done(r));
    for(const id of S.messages.flatMap(m=>m.imgs||[])){const v=await within(done(DB.transaction('img').objectStore('img').get(id))); if(v) IMG[id]=v;}
  }catch(e){}  // 読めなくても、ページは開く（画像の場所には「残っていません」と出る）
}
const store=(ids,drop)=>{if(!DB) return; try{const t=DB.transaction('img','readwrite').objectStore('img'); for(const id of ids) drop?t.delete(id):t.put(IMG[id],id);}catch(e){}};
async function shrink(file){  // 長辺を MAXEDGE まで縮める。描き直すので、撮影場所などの付随情報も落ちる
  const bmp=await createImageBitmap(file), k=Math.min(1,MAXEDGE/Math.max(bmp.width,bmp.height));
  const c=document.createElement('canvas'); c.width=Math.max(1,Math.round(bmp.width*k)); c.height=Math.max(1,Math.round(bmp.height*k));
  const g=c.getContext('2d'); g.drawImage(bmp,0,0,c.width,c.height); bmp.close();
  const bytes=u=>(u.length-u.indexOf(',')-1)*3/4;
  let url=c.toDataURL(file.type==='image/jpeg'?'image/jpeg':'image/png',0.85);
  if(bytes(url)>MAXBYTES){g.globalCompositeOperation='destination-over'; g.fillStyle='white'; g.fillRect(0,0,c.width,c.height); url=c.toDataURL('image/jpeg',0.8);}
  if(bytes(url)>MAXBYTES) throw new Error('big');
  return url;
}
function drawThumbs(){
  $('#cthumbs').innerHTML=PENDING.map((id,i)=>`<li><img src="${IMG[id]}" alt="送る画像${i+1}"><button class="iconbtn" type="button" data-i="${i}" aria-label="画像${i+1}を取り消す" title="取り消す">${ICON_X}</button></li>`).join('');
}
async function addImages(files){
  const m=$('#cmsg'), bad=[]; let over=false;
  say(m,'','');
  for(const f of files){
    if(!/^image[/](png|jpeg|webp)$/.test(f.type)){bad.push(`${f.name}（PNG・JPEG・WebP ではありません）`); continue;}
    let url; try{url=await shrink(f);}catch(e){bad.push(`${f.name}（読み込めないか、大きすぎます）`); continue;}
    if(PENDING.length>=MAXIMG){over=true; break;}
    const id=NAME+':'+Date.now().toString(36)+Math.random().toString(36).slice(2,8);
    IMG[id]=url; PENDING.push(id); drawThumbs();
  }
  const why_=[...bad.map(x=>'添付できませんでした: '+x),...(over?[`画像は${MAXIMG}枚までです。残りは添付していません。`]:[])];
  if(why_.length) say(m,'err',why_.join('\\n'));
}
$('#cadd').onclick=()=>$('#cfile').click();
$('#cfile').onchange=e=>{const files=[...e.target.files]; e.target.value=''; addImages(files);};
$('#cq').addEventListener('paste',e=>{
  const files=[...(e.clipboardData?e.clipboardData.files:[])].filter(f=>f.type.startsWith('image/'));
  if(!files.length||$('#cattach').hidden) return;  // 文字の貼り付けは、そのまま
  e.preventDefault(); addImages(files);
});
$('#cthumbs').addEventListener('click',e=>{
  const b=e.target.closest('button'); if(!b) return;
  const [id]=PENDING.splice(Number(b.dataset.i),1); delete IMG[id]; drawThumbs(); $('#cadd').focus();
});
function payload(msgs){  // 画像は、直近の MAXIMG 枚だけを添える（続きの質問で、前の図のことを聞けるように）
  let left=MAXIMG; const out=plain(msgs);
  for(let i=msgs.length-1;i>=0&&left>0;i--){
    const got=(msgs[i].imgs||[]).map(id=>IMG[id]).filter(Boolean).slice(-left);
    if(got.length){out[i].images=got; left-=got.length;}
  }
  return out;
}
const pictures=ids=>ids&&ids.length?`<div class="cimgs">${ids.map((id,i)=>IMG[id]?`<img src="${IMG[id]}" alt="添付した画像${i+1}">`:'<span class="hint">（添付した画像は、このブラウザに残っていません）</span>').join('')}</div>`:'';
const answered=()=>S.messages.some(m=>m.role==='assistant');
function bubble(m){  // 答えの html は、サーバーが Markdown から作った（HTML は通さず、文字にしてある）
  return m.role==='user'?`<div class="cmsg user"><span class="cwho">あなた</span>${esc(m.text)}${pictures(m.imgs)}</div>`
    :`<div class="cmsg assistant"><span class="cwho">Claude</span><div class="md">${m.html||esc(m.text)}</div></div>`;
}
const picked=()=>(S.picked||[]).filter(id=>IMG[id]&&S.messages.some(m=>(m.imgs||[]).includes(id)));
function drawPicks(){  // 下書きに残せる画像（やり取りに添えたもの）。はじめは、どれも選ばない
  const ids=INFO&&INFO.images?S.messages.flatMap(m=>m.imgs||[]).filter(id=>IMG[id]):[], box=$('#cpicks');
  $('#cpick').hidden=!ids.length;
  if(box.dataset.ids!==ids.join()){  // 並びが同じなら作り直さない（フォーカスを保つ）
    box.dataset.ids=ids.join();
    box.innerHTML=ids.map((id,i)=>`<li><label><input type="checkbox" value="${esc(id)}"><img src="${IMG[id]}" alt="画像${i+1}"></label></li>`).join('');
  }
  const on=picked(); box.querySelectorAll('input').forEach(c=>{c.checked=on.includes(c.value);});
  const warn=on.length?`${on.length}枚を残します。投稿した画像は Git の履歴に残り、あとでファイルを消してもコメントには表示され続けます。`:'';
  if($('#cpick-w').textContent!==warn) $('#cpick-w').textContent=warn;
}
$('#cpicks').addEventListener('change',e=>{
  const c=e.target, rest=picked().filter(id=>id!==c.value);
  if(c.checked&&rest.length>=MAXIMG){c.checked=false; $('#cpick-w').textContent=`残せる画像は${MAXIMG}枚までです。ほかの画像の選択を外してから選んでください。`; return;}
  S.picked=c.checked?[...rest,c.value]:rest; save(); drawPicks();
});
function drawDone(){  // どこまでサマリー Issue にコメントしたかの区切り。位置が変わらなければ触らない（読み上げを繰り返さない）
  const log=$('#clog'), old=log.querySelector('.cdone'), last=S.done?log.querySelectorAll('.cmsg')[S.done-1]:null;
  if(old&&old.previousElementSibling===last) return;
  if(old) old.remove();
  if(last) last.insertAdjacentHTML('afterend','<div class="cdone"><span>ここまで、サマリー Issue にコメント済み</span></div>');
}
function drawLog(){
  const log=$('#clog'), n=log.querySelectorAll('.cmsg').length;  // 読み上げ（role=log）が全部を読み直さないよう、増えた分だけ足す
  if(n<=S.messages.length) log.insertAdjacentHTML('beforeend',S.messages.slice(n).map(bubble).join(''));
  else log.innerHTML=S.messages.map(bubble).join('');
  drawDone();
  $('#clhead').hidden=!S.messages.length;
  // 残す欄は、答えが1つ以上あるときだけ。サマリー Issue が無い資料は、理由を書いて、ボタンは出さない
  const can=!!(INFO&&INFO.digest_url);
  $('#cpost').hidden=!answered();
  $('#cpost-d').textContent=can?'やり取りを Claude が短いメモにまとめます。下書きを確かめて、必要なら直してから、コメントします。'
    :'この資料にはサマリー Issue が無いため、コメントには残せません（やり取りは、このブラウザに残ります）。';
  // 下書きを作っている間は、作るボタンを隠して、進み具合だけを出す。できたら、ボタンの代わりに下書きの欄
  $('#cpost-go').hidden=!can||!!S.draft||DRAFTING; $('#cdbox').hidden=!can||!S.draft;
  if(can&&S.draft&&$('#cdtext').value!==S.draft) $('#cdtext').value=S.draft;
  drawPicks();
}
const SMOOTH=()=>matchMedia('(prefers-reduced-motion:reduce)').matches?'auto':'smooth';
function scrollLog(el,instant){  // やり取りの欄の中だけをスクロールする（ページは動かさない）。el があれば、その頭に合わせる。無ければ、いちばん下
  const log=$('#clog');
  log.scrollTo({top:el?el.offsetTop-parseFloat(getComputedStyle(log).paddingTop):log.scrollHeight,behavior:instant?'auto':SMOOTH()});
}
function lock(on,btn,label){  // 待っている間は、ほかの送信をさせない（disabled でなく aria-disabled: フォーカスを失わせない）
  BUSY=on; ['#cask','#cdraft','#cpostbtn','#creset','#cdcancel'].forEach(s=>$(s).setAttribute('aria-disabled',on));
  if(btn){if(on){btn.dataset.label=btn.textContent; btn.textContent=label;} else if(btn.dataset.label) btn.textContent=btn.dataset.label;}
}
let WAIT;
const POINT_SECONDS=10;  // 答えを待つ間の要点を、切り替える間隔
function waiting(on,what,where='#cwait'){  // 1秒を超える待ちなので、動いていることを出す（経過の秒数は読み上げない）
  const w=$(where); clearInterval(WAIT);
  if(!on){
    if(w.contains(document.activeElement)) $('#cask').focus();  // 消える欄にいたフォーカスは、「聞く」へ戻す
    w.hidden=true; w.textContent=''; w.classList.remove('card'); return;}
  w.hidden=false;
  const t0=Date.now(), long='30秒〜2分ほどかかることがあります', sec='<span class="hint csec" aria-hidden="true"></span>';  // 経過の秒数は、下書きを作る間だけ出す
  let tick=()=>{};
  if(where!=='#cwait'){
    w.innerHTML=`<span class="spin" aria-hidden="true"></span><span>${esc(what)}（${long}）</span>${sec}`;
  }else tick=review(w,what,long);
  WAIT=setInterval(()=>{const s=Math.round((Date.now()-t0)/1000); const c=w.querySelector('.csec'); if(c) c.textContent=s+'秒'; tick();},1000);
}
function review(w,what,long){  // 質問の答えを待つ間は、資料の要点を1つずつ出す（要点が無ければ、本文に蛍光ペンを引く絵）。返すのは、1秒ごとの処理
  const points=((INFO&&INFO.summaries)||[]).flatMap(x=>x.points_html);
  w.classList.add('card');
  const turns=points.length>1&&!matchMedia('(prefers-reduced-motion:reduce)').matches;  // 動きを減らす設定では、切り替えない
  w.innerHTML=(points.length
    ?`<span class="sr-only">${esc(what)}。その間に、この資料のおさらい</span><p class="cpoint" aria-live="off"></p>`
    :'<span class="sr-only">Claude が読み返しています</span><span class="cmarks" aria-hidden="true"><i></i><i></i><i></i></span>')
    +`<span class="cfoot"><span>${long}</span>${turns?'<button type="button" class="btn small">切り替えを止める</button>':''}</span>`;
  let n=0, left=POINT_SECONDS, stopped=false;
  const show=()=>{if(points.length) w.querySelector('.cpoint').innerHTML=`<span class="mk">${points[n]}</span>`;};
  show();
  const b=w.querySelector('button');
  if(b) b.onclick=()=>{stopped=!stopped; left=POINT_SECONDS; b.textContent=stopped?'切り替えを再開':'切り替えを止める';};
  return ()=>{if(!turns||stopped||--left) return; left=POINT_SECONDS; n=(n+1)%points.length; show();};
}
const plain=ms=>ms.map(({role,text})=>({role,text}));
const fail=j=>Object.assign(new Error(j.error||'うまくいきませんでした'),{fatal:j.retry===false});
async function ask(){
  if(BUSY) return;
  const ta=$('#cq'), q=ta.value.trim(), m=$('#cmsg');
  if(!q){ta.setAttribute('aria-invalid','true'); say(m,'err','聞きたいことを入力してください'); ta.focus(); return;}
  ta.removeAttribute('aria-invalid'); say(m,'','');
  const sent=PENDING; PENDING=[]; drawThumbs(); store(sent);
  const msgs=[...S.messages,sent.length?{role:'user',text:q,imgs:sent}:{role:'user',text:q}];
  S.messages=msgs; save(); drawLog(); ta.value=''; scrollLog();  // 送った質問は、すぐやり取りに出す（失敗したら、入力欄に戻す）
  lock(true,$('#cask'),'聞いています…'); waiting(true,'Claude が考えています');
  try{
    const j=await post('/api/chat-ask',{name:NAME,messages:payload(msgs)},240000);
    if(!j.ok) throw fail(j);
    S.messages=[...msgs,{role:'assistant',text:j.text,html:j.html}]; save(); drawLog();
    scrollLog($('#clog').lastElementChild);  // 長い答えも、頭から読めるように
  }catch(e){
    S.messages=msgs.slice(0,-1); save(); drawLog();
    if(!ta.value) ta.value=q;
    store(sent,true); PENDING=[...sent,...PENDING].slice(0,MAXIMG); drawThumbs();  // 画像も、送る欄に戻す
    say(m,'err',`答えをもらえませんでした（${why(e)}）。聞きたいこと${sent.length?'と画像':''}は入力欄に戻しました。${e.fatal?'「よむ」から開き直してください。':'もう一度「聞く」を押してください。'}`);
  }finally{lock(false,$('#cask')); waiting(false);}
}
$('#cform').onsubmit=e=>{e.preventDefault(); ask();};
$('#cq').addEventListener('keydown',e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault(); ask();}});
$('#cdraft').onclick=async()=>{
  if(BUSY) return;
  const m=$('#cpmsg'); say(m,'','');
  DRAFTING=true; lock(true); drawLog(); waiting(true,'Claude がやり取りをまとめています','#cdwait'); $('#cdwait').focus();  // 押したボタンは隠れるので、フォーカスは進み具合へ
  let ok=false;
  try{
    const j=await post('/api/chat-draft',{name:NAME,messages:plain(S.messages)},240000);
    if(!j.ok) throw fail(j);
    S.draft=j.draft; S.draftUpto=S.messages.length; save(); ok=true;  // コメントに入るのは、ここまでのやり取り
    say(m,'info','下書きができました。確かめて、必要なら直してから「Issueにコメントする」を押してください。');
  }catch(e){
    console.warn(e);  // 原因は、人には出さず、調べられるように残す
    say(m,'err',e.fatal?`下書きを作れませんでした（${why(e)}）。`:'下書きを作れませんでした。数分時間をおいて、「コメントの下書きを作る」を押してください。');
  }
  finally{DRAFTING=false; lock(false); waiting(false,'','#cdwait'); drawLog(); showTab('w');}
  $(ok?'#cdtext':'#cdraft').focus();
};
$('#cdtext').addEventListener('input',()=>{S.draft=$('#cdtext').value; save(); $('#cdtext').removeAttribute('aria-invalid');});
// Markdown とプレビューの切り替え（GitHub のコメント欄と同じ）。タブは、左右の矢印・Home・End でも移れる
let PREVN=0;
async function showTab(k){
  const w=k==='w';
  $('#ctab-w').setAttribute('aria-selected',w); $('#ctab-p').setAttribute('aria-selected',!w);
  $('#ctab-w').tabIndex=w?0:-1; $('#ctab-p').tabIndex=w?-1:0;
  $('#cpane-w').hidden=!w; $('#cpane-p').hidden=w;
  if(w) return;
  const box=$('#cprev'), body=$('#cdtext').value.trim(), n=++PREVN;  // 押し直したら、古い応答は捨てる
  if(!body){box.innerHTML='<p class="hint">プレビューするものがありません。「Markdown」で書いてください。</p>'; return;}
  box.innerHTML='<p class="hint" role="status"><span class="spin" aria-hidden="true"></span> プレビューを作っています…</p>';
  try{
    const j=await post('/api/chat-preview',{body},20000);
    if(!j.ok) throw fail(j);
    if(n===PREVN) box.innerHTML=`<div class="md">${j.html}</div>${pictures(picked())}`;  // サーバーが Markdown から作った（HTML は通さない）
  }catch(e){if(n===PREVN) box.innerHTML=`<p class="msg err" role="alert">${esc(`プレビューを作れませんでした（${why(e)}）。もう一度「Preview」を押してください。`)}</p>`;}
}
$('#ctab-w').onclick=()=>showTab('w'); $('#ctab-p').onclick=()=>showTab('p');
$('.ctabs').addEventListener('keydown',e=>{
  const to={ArrowLeft:'w',Home:'w',ArrowRight:'p',End:'p'}[e.key]; if(!to) return;
  e.preventDefault(); showTab(to); $('#ctab-'+to).focus();
});
// やめると、直した下書きも消えるので、2回押しで確かめる（やり取りは消えない）
let CARM;
const cdcancelLabel='コメントをやめる';
$('#cdcancel').onclick=()=>{
  const b=$('#cdcancel'); if(BUSY) return;
  if(!b.classList.contains('armed')){b.classList.add('armed'); b.textContent='もう一度押すと、下書きを消します'; CARM=setTimeout(()=>{b.classList.remove('armed'); b.textContent=cdcancelLabel;},CONFIRM_MS); return;}
  clearTimeout(CARM); b.classList.remove('armed'); b.textContent=cdcancelLabel;
  const kept=S.draft, keptPicks=picked(); S.draft=''; S.picked=[]; save(); $('#cdtext').value=''; showTab('w'); drawLog();
  const m=$('#cpmsg'); say(m,'info','コメントをやめて、下書きを消しました。Issue には何も書いていません。やり取りは残っています。');
  m.insertAdjacentHTML('beforeend',' <button id="cdundo" class="btn small" type="button">下書きを元に戻す</button>');  // 押し間違いでも、直した下書きを失わない
  $('#cdundo').onclick=()=>{if(BUSY) return; S.draft=kept; S.picked=keptPicks; save(); drawLog(); say(m,'info','下書きを元に戻しました。'); $('#cdtext').focus();};
  $('#cdundo').focus();
};
$('#cpostbtn').onclick=async()=>{
  if(BUSY) return;
  const ta=$('#cdtext'), body=ta.value.trim(), m=$('#cpmsg');
  if(!body){ta.setAttribute('aria-invalid','true'); say(m,'err','コメントが空です。下書きを書いてから押してください'); ta.focus(); return;}
  lock(true,$('#cpostbtn'),'コメントしています…');
  try{
    const images=INFO.images?picked().map(id=>IMG[id]):[];
    const j=await post('/api/chat-comment',images.length?{name:NAME,body,images}:{name:NAME,body},images.length?240000:90000);
    if(!j.ok) throw fail(j);
    S.done=S.draftUpto||S.messages.length; S.draft=''; S.picked=[]; save(); $('#cdtext').value=''; showTab('w'); drawLog(); scrollLog();  // 同じものを2回送らないよう、下書きは消す
    say(m,'','');  // 前の知らせ（下書きができました）を消す。成功は、右下のお知らせ（回答の確定と同じ形）に出す
    toast(j.message||'サマリー Issue にコメントしました',[],[],j.url?{url:j.url,text:'コメントを開く',label:'コメントを開く（新しいタブ）'}:null);
    $('#cdraft').focus();
  }catch(e){say(m,'err',`コメントできませんでした（${why(e)}）。下書きと画像の選択は残してあります。もう一度押してください。`);}
  finally{lock(false,$('#cpostbtn'));}
};
let ARM, UNDO=null;  // UNDO: 消す前のやり取り（「元に戻す」用。このページを開いている間だけ）
const RESET_LABEL='やり取りを消す';
$('#creset').onclick=()=>{  // 消すと戻せない（ブラウザにしか無い）ので、赤にし、2回押しで確かめる。押し間違いには「元に戻す」
  const b=$('#creset'); if(BUSY) return;
  if(!b.classList.contains('armed')){b.classList.add('armed'); b.textContent='もう一度押すと、やり取りをすべて消します'; ARM=setTimeout(()=>{b.classList.remove('armed'); b.textContent=RESET_LABEL;},CONFIRM_MS); return;}
  clearTimeout(ARM); b.classList.remove('armed'); b.textContent=RESET_LABEL;
  store(S.messages.flatMap(x=>x.imgs||[]),true);  // 画像も消す（「元に戻す」で戻せるよう、開いている間は手元に持つ）
  UNDO=S; S={messages:[],draft:''}; save(); $('#clog').innerHTML=''; drawLog(); say($('#cpmsg'),'','');
  const m=$('#cmsg'); say(m,'info','やり取りを消しました。');
  m.insertAdjacentHTML('beforeend',' <button id="cundo" class="btn small" type="button">元に戻す</button>');
  $('#cundo').onclick=()=>{if(!UNDO||BUSY) return; S=UNDO; UNDO=null; save(); store(S.messages.flatMap(x=>x.imgs||[]).filter(id=>IMG[id])); drawLog(); scrollLog(); say(m,'info','やり取りを元に戻しました。'); $('#cq').focus();};
  $('#cundo').focus();  // 押したボタンは隠れるので、フォーカスは「元に戻す」へ
};
$('#cq').addEventListener('input',()=>{if(UNDO){UNDO=null; if($('#cundo')) say($('#cmsg'),'','');}});  // 新しく書き始めたら、元に戻せなくする（混ざらないように）
function issueButton(){  // サマリー Issue のリンクの横に、閉じる・再オープンのボタン。状態はボタンの色・印・文言で分かる
  const box=$('.cissuerow'); if(!box) return;
  box.querySelectorAll('.ctoggleissue').forEach(x=>x.remove());
  const shut=INFO.issue_state==='closed';
  box.insertAdjacentHTML('beforeend',`<button class="btn ${shut?'toopen':'toclose'} ctoggleissue" type="button">${shut?ICON_TOOPEN+'Issue を再オープン':ICON_TOCLOSE+'Issue を閉じる'}</button>`);
  const b=box.querySelector('.ctoggleissue');
  b.onclick=async()=>{
    if(b.getAttribute('aria-disabled')==='true') return;
    b.setAttribute('aria-disabled','true');
    const to=shut?'open':'closed';
    const j=await setIssueState([NAME],to,$('#cimsg'),async done=>{
      if(!done.length) return;
      INFO.issue_state=to;
      issueButton();
    },()=>$('.ctoggleissue'));
    if(!j||!j.done.length) b.setAttribute('aria-disabled','false');
  };
}
// 「よむ」から来たときは、「よむに戻る」を、そのときの検索の条件が付いた URL にする
const BACK=(()=>{try{const r=new URL(document.referrer); return r.origin===location.origin&&r.pathname==='/library'?r.pathname+r.search:'/library';}catch(e){return '/library';}})();
document.querySelector('.crumb a').href=BACK;
async function loadInfo(){
  const st=$('#cstate');
  const stop=(text,retry)=>{
    st.innerHTML=`<div class="empty cstop"><p>${esc(text)}</p><p class="row">${retry?'<button id="cretry" class="btn" type="button">もう一度読み込む</button>':''}<a href="${esc(BACK)}">よむに戻る</a></p></div>`;
    if(retry) $('#cretry').onclick=()=>{st.innerHTML='<p class="empty loading" role="status"><span class="spin" aria-hidden="true"></span> 読み込み中…</p>'; loadInfo();};
  };
  if(!NAME){stop('どの資料のことか分かりません。「よむ」で、資料のタイトルを押して開いてください。',false); return;}
  let j;
  try{j=await getJSON('/api/chat?name='+encodeURIComponent(NAME)); if(!j.ok) throw fail(j);}
  catch(e){stop(`資料を読み込めませんでした（${why(e)}）。`,!e.fatal); return;}
  INFO=j; document.title=`詳細を確認: ${j.title} - ${document.title.split(' - ').pop()}`;
  $('#ch1').textContent=j.title;  // 読み込めたら、見出しを資料名にする（読み込めないときは「詳細を確認」のまま）
  if(j.digest_url){  // サマリー Issue は、GitHub と同じく、見出しのうしろの番号から開く
    const no=j.digest_url.split('/').pop();
    $('#ch1').insertAdjacentHTML('beforeend',` <a class="extlink cnum" href="${esc(j.digest_url)}" target="_blank" rel="noopener noreferrer" aria-label="サマリー Issue #${esc(no)}（新しいタブ）">#${esc(no)}${ICON_OPEN}</a>`);
  }
  $('#ctitle').innerHTML=`<span class="src src-${SRCKIND[j.source]||'other'}">${esc(j.source)}</span>${j.digest_url?'<div class="cissuerow"></div>':''}`;
  if(j.issue_state) issueButton();
  const done={...j,label:'完了',latest:true};  // 成果物と利用費の目安は、「よむ」のカードと同じ部品（ファイル一覧は開いて出す）
  const got=files(done), use=usageLine(done);
  $('#cfiles').innerHTML=got; $('#cfiles').hidden=!got; $('#cuse').innerHTML=use; $('#cuse').hidden=!use;
  $('#csum').innerHTML=j.summaries.length?`<ul class="slist">${j.summaries.map(x=>`<li class="sitem"><h3 class="stitle">${esc(x.title)}</h3><div class="md">${x.html}</div>${x.points_html.length?`<ul class="spoints">${x.points_html.map(t=>`<li>${t}</li>`).join('')}</ul>`:''}</li>`).join('')}</ul>`
    :'<p class="hint">この資料には、要約がありません。Claude は、本文の重要箇所をもとに答えます。</p>';
  FOPEN[key(NAME)+'-rf']=matchMedia('(min-width:1024px)').matches;  // 右の列に置ける幅では開き、狭い幅では閉じて出す
  const refs=references({name:NAME,references:j.references},'h3');  // 「よむ」のカードと同じ開閉。無い資料では、欄ごと出さない
  $('#crefs').innerHTML=refs; $('#crefs').hidden=!refs; $('#csplit').classList.toggle('two',!!refs);
  // 章が1つで、要約と同じ題なら、参考文献の側ではくり返さない
  if(refs&&j.summaries.length===1&&j.references.length===1&&j.references[0].title===j.summaries[0].title) $('#crefs .stitle').remove();
  $('#cattach').hidden=!j.images; $('#chint').hidden=!j.images;
  // 冒頭のひとこと（ページの中身の見取り図）。この資料・この環境に無いものは、書かない
  const more=`「さらに理解する」では、質問${j.explainer?'、動画づくり':''}、過去の資料探しができます。`;
  $('#clead').textContent=(j.summaries.length?`「要約」で内容の要点${refs?'と参考文献':''}を確かめられます。\n`:'')+more;
  $('#clead').hidden=false;
  await openImages();
  $('#cqa').open=!!(S.messages.length||S.draft);  // やり取りや下書きがあれば、開いて続きを見せる
  vinit(j);
  st.hidden=true; st.innerHTML=''; $('#cmain').hidden=false; drawLog(); scrollLog(null,true);  // 続きから読めるよう、最後のやり取りを見せる（開いたときは、動かさずに）
}
loadInfo();

// --- 動画で広げる（#139。ローカル版だけ） ---
let V={script:null,status:null,dirty:false}, VPOLL;
const VKIND={cover:'表紙',boxes:'箱と矢印',steps:'段階',table:'表',compare:'比較',summary:'まとめ'};
const vrunning=()=>!!V.status&&V.status.state==='running';
function vsync(){  // 通信中はすべて、書き出し中は保存と書き出しを押せなくする（書き出し中の理由は、進み具合の文）
  $('#vmake').setAttribute('aria-disabled',!!V.busy);
  ['#vsave','#vrender'].forEach(s=>{const b=$(s); b.setAttribute('aria-disabled',!!V.busy||vrunning()); if(vrunning()) b.setAttribute('aria-describedby','vprog'); else b.removeAttribute('aria-describedby');});
}
function vlock(on){V.busy=on; vsync();}
function vfig(s){
  if(s.type==='boxes') return s.items.map(n=>n.name||n).join(' → ');
  if(s.type==='steps') return s.items.join(' / ');
  if(s.type==='table') return s.head.join(' | ')+'（'+s.rows.length+'行）';
  if(s.type==='compare') return s.columns.map(c=>c.name).join(' と ');
  if(s.type==='summary') return s.points.join(' / ');
  return s.sub||'';
}
function vdraw(){
  const sc=V.script; $('#vscript').hidden=!sc; if(!sc) return;
  $('#vtotal').textContent=V.dirty?'直した内容は、保存すると長さに反映されます':`約${Math.round(sc.total)}秒（${sc.scenes.length}場面）${V.unsaved?'・まだ保存していません':''}`;
  const w=$('#vwarn'); w.hidden=V.dirty||!sc.warnings||!sc.warnings.length; w.textContent=(sc.warnings||[]).join(' ');
  $('#vscenes').innerHTML=sc.scenes.map((s,i)=>`<div class="vscene" data-i="${i}"><h5><span>場面${i+1}: ${esc(VKIND[s.type]||s.type)}${s.outside?' <span class="vmark">資料の外の説明</span>':''}</span>${s.type==='cover'?'':`<button class="btn small danger vdelscene" type="button" aria-label="場面${i+1}を消す">場面${i+1}を消す</button>`}</h5>
<label class="sr-only" for="vt${i}">場面${i+1}の見出し</label><input id="vt${i}" class="vtitle" type="text" maxlength="40" value="${esc(s.title)}">
<p class="vfig">${esc(vfig(s))}</p>
${(s.bubbles||[]).map((b,j)=>`<div class="vbub" data-j="${j}"><label class="sr-only" for="vb${i}-${j}">場面${i+1}の吹き出し${j+1}</label><input id="vb${i}-${j}" class="vtext" type="text" maxlength="40" value="${esc(b.text)}"><label><input type="checkbox" class="vout"${b.outside?' checked':''}> 資料の外の説明</label><button class="btn small danger vdelb" type="button" aria-label="場面${i+1}の吹き出し${j+1}を消す">吹き出し${j+1}を消す</button></div>`).join('')}</div>`).join('');
}
function vread(){  // 画面の入力を、台本に写す
  document.querySelectorAll('#vscenes .vscene').forEach(el=>{
    const s=V.script.scenes[+el.dataset.i]; s.title=el.querySelector('.vtitle').value;
    el.querySelectorAll('.vbub').forEach(b=>{const x=s.bubbles[+b.dataset.j]; x.text=b.querySelector('.vtext').value; x.outside=b.querySelector('.vout').checked;});
  });
}
$('#vscenes').addEventListener('input',()=>{V.dirty=V.unsaved=true; $('#vtotal').textContent='直した内容は、保存すると長さに反映されます'; $('#vwarn').hidden=true;});
$('#vscenes').addEventListener('click',e=>{
  const sc=e.target.closest('.vscene'); if(!sc||V.busy) return;
  const i=+sc.dataset.i;
  if(e.target.closest('.vdelb')){vread(); V.script.scenes[i].bubbles.splice(+e.target.closest('.vbub').dataset.j,1); V.dirty=V.unsaved=true; vdraw(); $('#vscenes').querySelector(`[data-i="${i}"] input`).focus();}
  else if(e.target.closest('.vdelscene')){vread(); V.script.scenes.splice(i,1); V.dirty=V.unsaved=true; vdraw(); $('#vsave').focus();}
});
function vvideo(){
  const st=V.status||{}; $('#vout').hidden=!st.video;
  if(st.video){
    const src='/explainer/'+encodeURIComponent(NAME)+'/video.mp4', v=$('#vvideo');
    if(!v.dataset.src||st.state==='done'&&v.dataset.done!==String(st.version||'')){v.src=src+'?t='+Date.now(); v.dataset.src=src; v.dataset.done=String(st.version||'');}
    $('#vdl').href=src+'?download=1'; $('#vstale').hidden=!(st.stale||V.unsaved);
  }
}
function vstatus(){
  const st=V.status||{}, p=$('#vprog');
  p.hidden=st.state!=='running';
  if(st.state==='running'){p.innerHTML='<span class="spin" aria-hidden="true"></span><span>動画を書き出しています（1分〜数分かかります。この画面は閉じてもかまいません）</span>';}
  if(st.state==='error') say($('#vmsg'),'err',`動画を書き出せませんでした（${st.message||'原因が分かりません'}）。もう一度「保存して動画に書き出す」を押してください。`);
  vsync(); vvideo();
}
async function vpoll(first){
  clearTimeout(VPOLL);
  try{
    const j=await getJSON('/api/explainer?name='+encodeURIComponent(NAME)); if(!j.ok) throw fail(j);
    const was=V.status&&V.status.state; V.status=j.status; if(!V.dirty&&first) V.script=j.script;
    vstatus(); if(first) vdraw();
    if(was==='running'&&j.status.state==='done'){say($('#vmsg'),'info','動画ができました。'); $('#vout').scrollIntoView({block:'nearest'});}
    if(j.status.state==='running') VPOLL=setTimeout(()=>vpoll(false),3000);
  }catch(e){if(first) say($('#vmsg'),'err',`動画の状況を読み込めませんでした（${why(e)}）。`); else VPOLL=setTimeout(()=>vpoll(false),10000);}
}
async function vinit(info){
  $('#vsec').hidden=!info.explainer; if(!info.explainer) return;
  try{
    const j=await getJSON('/api/explainer?name='+encodeURIComponent(NAME)); if(!j.ok) throw fail(j);
    $('#vlen').insertAdjacentHTML('beforeend',Object.entries(j.lengths).map(([k,v])=>`<label><input type="radio" name="vlen" value="${esc(k)}"${k===j.default_length?' checked':''}> ${esc(v.label)}（${esc(v.hint)}）</label>`).join(''));
    V.script=j.script; V.status=j.status; vdraw(); vstatus();
    if(j.script||j.status.video||j.status.state==='running'||j.status.state==='error') $('#vsec').open=true;  // 作りかけや作った動画があれば、開いて出す
    if(j.status.state==='running') VPOLL=setTimeout(()=>vpoll(false),3000);
  }catch(e){$('#vsec').hidden=true;}
}
$('#vmake').onclick=async()=>{
  if(V.busy) return;
  const m=$('#vmsg'); say(m,'','');
  const length=(document.querySelector('input[name=vlen]:checked')||{}).value;
  vlock(true); waiting(true,'Claude が台本を作っています','#vwait');
  try{
    const j=await post('/api/explainer-make',{name:NAME,length,direction:$('#vdir').value},240000);
    if(!j.ok) throw fail(j);
    V.script=j.script; V.dirty=false; V.unsaved=true; vdraw();
    say(m,'info','台本ができました（保存するまでは、前に保存した台本が残っています）。確かめて、直してから「保存して動画に書き出す」を押してください。「資料の外の説明」の印のところは、事実を確かめてください。');
    $('#vscript').scrollIntoView({block:'nearest'});
  }catch(e){say(m,'err',`台本を作れませんでした（${why(e)}）。もう一度「台本を作る」を押してください。`);}
  finally{vlock(false); waiting(false,'','#vwait');}
};
async function vsave(){
  vread(); const j=await post('/api/explainer-save',{name:NAME,script:V.script},30000);
  if(!j.ok) throw fail(j);
  V.script=j.script; V.status=j.status; V.dirty=V.unsaved=false; vdraw(); vvideo();
}
$('#vsave').onclick=async()=>{
  if(V.busy||vrunning()) return; const m=$('#vmsg'); vlock(true);
  try{await vsave(); say(m,'info','台本を保存しました。');}
  catch(e){say(m,'err',`台本を保存できませんでした（${why(e)}）。直してから、もう一度押してください。`);}
  finally{vlock(false);}
};
$('#vrender').onclick=async()=>{
  if(V.busy||vrunning()) return; const m=$('#vmsg'); say(m,'',''); vlock(true);
  try{
    await vsave();
    if(V.script.warnings&&V.script.warnings.length&&V.script.total>180) throw new Error(V.script.warnings[0]);
    const j=await post('/api/explainer-render',{name:NAME},30000); if(!j.ok) throw fail(j);
    V.status=j.status; vstatus(); $('#vprog').focus(); VPOLL=setTimeout(()=>vpoll(false),3000);
  }catch(e){say(m,'err',`動画の書き出しを始められませんでした（${why(e)}）。`);}
  finally{vlock(false);}
};

// 過去の資料とつなげる（#173）。Claude を呼ぶので、開いただけでは探さず、ボタンを押したときに探す。失敗したら、同じボタンでやり直せる
let RELBUSY=false, RELTIMER;
function relWaiting(on){
  const w=$('#crwait'); clearInterval(RELTIMER); w.hidden=!on; if(!on){w.textContent=''; return;}
  const t0=Date.now();
  w.innerHTML='<span class="spin" aria-hidden="true"></span><span>過去の資料から探しています</span><span class="hint" aria-hidden="true"></span>';
  RELTIMER=setInterval(()=>{w.lastChild.textContent=Math.round((Date.now()-t0)/1000)+'秒';},1000);
}
async function loadRelated(){
  if(RELBUSY) return;
  const b=$('#crfind'), w=$('#crwait');
  RELBUSY=true; $('#crbody').innerHTML=''; b.parentElement.hidden=true; relWaiting(true); w.focus();  // 押したボタンは隠れるので、フォーカスは進み具合へ
  let next=b;
  try{
    const j=await post('/api/related',{name:NAME},240000);
    if(!j.ok) throw fail(j);
    $('#crbody').innerHTML=relList(j,false); next=$('#crbody');
  }catch(e){
    $('#crbody').innerHTML=`<p class="msg err" role="alert">探せませんでした（${esc(why(e))}）。${e.fatal?'「よむ」から開き直してください。':''}</p>`;
    b.textContent='もう一度探す'; b.parentElement.hidden=!!e.fatal; if(e.fatal) next=$('#crbody');
  }finally{
    const held=document.activeElement===w; RELBUSY=false; relWaiting(false); if(held) next.focus();
  }
}
$('#crfind').onclick=loadRelated;
"""
)


PAGE = ("詳細を確認", BODY, SCRIPT)
