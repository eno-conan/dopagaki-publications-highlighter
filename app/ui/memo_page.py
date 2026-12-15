"""画面の「メモ」のページ（`/memo`）。`web_pages.py` が、タブ・PAGES・CSS に足す。読み書きは `ui/memo.py`。"""

# ruff: noqa: E501  （埋め込みの HTML / CSS / JS は、行が長くなる）

from __future__ import annotations

NAV_ITEM = ("/memo", "メモ")
ICON = '<svg class="i navi" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 19h14M7 15l9.5-9.5 2 2L9 17H7z"/></svg>'

# 余白・字の大きさ・色は、web_pages の :root の変数だけを使う（crap-design-principles）
CSS = """
.mform label{display:block;font-weight:700;margin-bottom:var(--s1)}
.mform textarea{display:block;width:100%;min-height:64px;resize:vertical;font:inherit;color:var(--text);background:var(--surface);border:1px solid var(--input-line);border-radius:var(--r-base);padding:var(--s2)}
.mform textarea[aria-invalid=true]{border-color:var(--danger)}
.mrow{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:var(--s2);margin-top:var(--s2)}
.mrow .hint{margin:0}
.mlist{list-style:none;margin:0;padding:0}
.mlist li+li{margin-top:var(--s2)}
.mtext{white-space:pre-wrap;overflow-wrap:anywhere}
.mreply{white-space:pre-wrap;overflow-wrap:anywhere;background:var(--accent-bg);border-radius:var(--r-base);padding:var(--s2);margin-top:var(--s2)}
.mnote{margin-top:var(--s2);color:var(--text-2);font-size:12px}
.mlist .mrow .btn,.mform .mrow .btn{margin-left:auto}
.mundo:not(:empty){margin-bottom:var(--s2)}
.mhead{margin-top:var(--s5)}
.mhead .btn[aria-pressed=true]{background:var(--primary);border-color:var(--primary);color:var(--on-primary)}
.mhead .mbtns{display:flex;gap:var(--s2)}
"""

BODY = """
<div class="phead"><h1>メモ</h1><p>思いついたことや、気になる記事を残します。スマホの GitHub アプリで書いたものも、ここに出ます。</p></div>
<form id="memoform" class="cardbox mform" novalidate>
<label for="memotext">新しいメモ</label>
<textarea id="memotext" maxlength="4000" rows="2" aria-describedby="memohint memoerr"></textarea>
<p id="memoerr" class="msg" role="alert"></p>
<div class="mrow"><p id="memohint" class="hint">URL を入れると、サマリーにする価値を下見します。</p><button id="memoadd" class="btn primary" type="submit">メモを残す</button></div>
</form>
<div class="shead mhead"><h2 id="memocount" class="section-title">残っているメモ</h2><div class="mbtns"><button id="memoreload" class="btn" type="button">更新</button><button id="memoall" class="btn" type="button" aria-pressed="false">済みも見る</button></div></div>
<p id="memostale" class="msg" role="status"></p>
<div id="memoundo" class="mundo" role="status"></div>
<div id="memolist" aria-busy="true"><p class="empty loading" role="status"><span class="spin" aria-hidden="true"></span> 読み込み中…</p></div>
"""

SCRIPT = """
autoLoad(status,false);
(function(){
  const box=$('#memolist'), text=$('#memotext'), err=$('#memoerr'), DRAFT='memo-draft';
  let memos=null, showAll=false, last=null, retry=null, fails=0, drawn='';
  const draft=v=>{try{v?localStorage.setItem(DRAFT,v):localStorage.removeItem(DRAFT);}catch(e){}};
  try{text.value=localStorage.getItem(DRAFT)||'';}catch(e){}
  text.addEventListener('input',()=>draft(text.value));
  const linked=t=>esc(t).replace(/https?:\\/\\/[A-Za-z0-9\\-._~:\\/?#\\[\\]@!$&'()*+,;=%]+/g,u=>`<a href="${u}" target="_blank" rel="noopener noreferrer">${u}</a>`);
  const item=m=>`<li class="cardbox"><p class="mtext">${linked(m.text)}</p>${m.reply?`<p class="mreply">${esc(m.reply)}</p>`:''}${m.waiting&&!m.done?'<p class="mnote">下見の返信は、まだありません。数分かかります。「更新」で確かめてください。</p>':''}
<div class="mrow"><span class="hint">${esc(fmtTime(m.created))}${m.done?'・済み':''}</span><button class="btn" type="button" data-id="${esc(m.id)}" aria-label="${m.done?'戻す（残っているメモへ）':'済みにする'}">${m.done?'戻す':'<span aria-hidden="true">✓</span> 済み'}</button></div></li>`;
  function draw(){
    const left=memos.filter(m=>!m.done), shown=showAll?memos:left;
    const html=shown.length?`<ul class="mlist">${shown.map(item).join('')}</ul>`
      :`<p class="empty">${memos.length?'すべて済みました。済んだメモは、「済みも見る」で確かめられます。':'まだメモはありません。思いついたことを1行書いて、「メモを残す」を押してください。'}</p>`;
    $('#memocount').textContent=`残っているメモ（${left.length}件）`;
    if(html!==drawn) box.innerHTML=drawn=html;  // 変わらないときは書き換えない（フォーカスと読んでいる位置を保つ）
    box.removeAttribute('aria-busy');
  }
  async function load(){
    clearTimeout(retry);
    try{
      const j=await getJSON('/api/memos',{timeout:30000});
      if(!j.ok) throw Object.assign(new Error(j.error||'失敗しました'),{fatal:j.fatal||j.retry===false});
      memos=j.memos; fails=0; say($('#memostale'),'',''); draw(); return true;
    }catch(e){
      console.warn('メモの読み込み',e);
      const wait=e.fatal?0:Math.min(30000,5000*2**fails); fails++;
      const msg=`メモを読み込めませんでした（${why(e)}）。${wait?'自動でやり直します。':''}`;
      if(memos===null){box.removeAttribute('aria-busy'); box.innerHTML=drawn=`<p class="msg err" role="alert">${esc(msg)}</p>`;}
      else say($('#memostale'),'err',msg+'前に読み込んだ内容を出しています。');
      if(wait) retry=setTimeout(load,wait);
      return false;
    }
  }
  $('#memoform').addEventListener('submit',async e=>{
    e.preventDefault();
    const btn=$('#memoadd'), value=text.value;
    if(btn.getAttribute('aria-disabled')) return;
    say(err,'',''); text.removeAttribute('aria-invalid');
    btn.setAttribute('aria-disabled','true'); btn.textContent='残しています…';
    try{
      const j=await post('/api/memos',{text:value}); if(!j.ok) throw new Error(j.error||'失敗しました');
      if(text.value===value){text.value=''; draft('');}
      await load();
    }catch(x){
      say(err,'err',`残せませんでした（${why(x)}）。書いた内容は、そのままです。`); text.setAttribute('aria-invalid','true');
    }finally{btn.removeAttribute('aria-disabled'); btn.textContent='メモを残す'; text.focus();}
  });
  async function fold(id,done,btn){
    btn.setAttribute('aria-disabled','true');
    try{
      const j=await post('/api/memo-done',{id,done}); if(!j.ok) throw new Error(j.error||'失敗しました');
    }catch(x){
      btn.removeAttribute('aria-disabled'); say($('#memostale'),'err',`変えられませんでした（${why(x)}）。もう一度押してください。`); return;
    }
    memos.find(m=>m.id===id).done=done; last=done?id:null; say($('#memostale'),'','');
    $('#memoundo').innerHTML=done?'<div class="mrow"><span>済みにしました。消してはいません。</span><button id="memoback" class="btn" type="button">元に戻す</button></div>':'';
    draw();
    ($('#memoback')||box.querySelector('button')||$('#memoall')).focus({preventScroll:true});
  }
  document.addEventListener('click',e=>{
    const b=e.target.closest('button'); if(!b||b.getAttribute('aria-disabled')) return;
    if(b.dataset.id) fold(b.dataset.id,!memos.find(m=>m.id===b.dataset.id).done,b);
    else if(b.id==='memoback') fold(last,false,b);
    else if(b.id==='memoall'){showAll=!showAll; b.setAttribute('aria-pressed',showAll); if(memos) draw();}
    else if(b.id==='memoreload') load();
  });
  load();
})();
"""

PAGE = ("メモ", BODY, SCRIPT)
