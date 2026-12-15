"""過去の Issue を探す画面（#173）。`/find`（言葉で探す）と、詳細を確認するページの「過去の資料とつなげる」。

`web_pages.py` が、PAGES["/find"] と CSS に足す。`chat_page.py` は、`LIST_JS`（結果の描き方）を共有する。
結果は、画面に出すだけで、Issue には何も書かない。役に立ったものは、人が「質問して確かめる」などで残す。
"""

# ruff: noqa: E501  （埋め込みの HTML / CSS / JS は、行が長くなる）

from __future__ import annotations

# 会話に触れる文言。クラウド版は Issue だけを探すので、取り除くか言い換える（without_sessions）
_SESSION_WORDS = (
    ("PC で動かす版では、Claude Code の会話も対象です。", ""),
    ("（クローズ済みを含む。PC で動かす版では Claude Code の会話も）", "（クローズ済みを含む）"),
    ("前に集めた Issue や会話から", "前に集めた Issue から"),
)


def without_sessions(body: str) -> str:
    for old, new in _SESSION_WORDS:
        body = body.replace(old, new)
    return body


# 余白・字の大きさ・色は、web_pages の :root の変数だけを使う（crap-design-principles）
CSS = """
.rnote{margin-top:var(--s3)}
.rnote:empty{display:none}
.rlist{list-style:none;margin:var(--s3) 0 0;padding:0}
.ritem{padding:var(--s3) 0;border-top:1px solid var(--border-subtle)}
.ritem:first-child{border-top:0;padding-top:0}
.ritem:last-child{padding-bottom:0}
.rhead{display:flex;flex-wrap:wrap;align-items:center;gap:var(--s2)}
.rhead .rtitle{font-weight:700;overflow-wrap:anywhere}
.rtag{display:inline-flex;align-items:center;min-height:20px;padding:0 var(--s2);border:1px solid var(--border);border-radius:999px;color:var(--text-2);font-size:12px;white-space:nowrap}
.rtag.strong{border-color:var(--link);color:var(--link);font-weight:700}
.rreason{margin-top:var(--s2);max-width:42em}
.rpass{margin:var(--s2) 0 0;padding:var(--s1) var(--s3);border-left:3px solid var(--border);color:var(--text-2);overflow-wrap:anywhere;max-width:42em}
.rpass .hint{display:block;margin-top:var(--s1)}
.rcount{margin-top:var(--s3)}
.rcount:empty{display:none}
#fres[hidden]{display:none}
.frow{display:flex;gap:var(--s2);align-items:stretch}
.frow .sbar{flex:1;min-width:0;min-height:var(--control);border-radius:var(--r-base)}
.frow .sbar input[type=search]{padding-block:var(--s1)}  /* 欄の高さを、ボタン（--control）にそろえる */
#fgo{flex:none}
.fform{margin-bottom:var(--s3)}
.fform .msg{margin-top:var(--s2)}
.rempty{margin-top:var(--s3);color:var(--text-2)}
"""

# 結果の描き方。relList(j, search) は HTML を返す。search が真なら「言葉で探した」ときの案内、偽なら「資料から探した」ときの案内
LIST_JS = """
const RELLEVEL={high:'関連が強い',medium:'一部が役に立つ'};
function relList(j,search){
  const rows=j.results||[];
  if(!rows.length){
    return `<p class="rempty">${j.total===0?'読める Issue がまだありません。資料を取り込んで、サマリー Issue ができると、ここから探せます。'
      :`関連しそうなものは見つかりませんでした（${j.total}件を調べました）。${search?'言葉を変えるか、短くして、もう一度探してみてください。':'この資料と近い話題は、まだ集めていないようです。'}`}</p>`;
  }
  const note=j.judged?'':'<p class="msg info rnote" role="status">Claude に選んでもらえなかったので、言葉が一致した順に出しています（理由は付いていません）。</p>';
  return note+`<ul class="rlist">${rows.map(r=>{
    const s=r.kind==='session';
    const head=s?`<span class="rtitle">${esc(r.title)}</span> <span class="rtag">Claude Code の会話</span>`
      :`<a class="rtitle extlink" href="${esc(r.url)}" target="_blank" rel="noopener noreferrer" aria-label="${esc('#'+r.number+' '+r.title)}（新しいタブ）">#${esc(r.number)} ${esc(r.title)}${ICON_OPEN}</a>
<span class="rtag">${r.state==='closed'?'クローズ済み':'オープン'}</span>`;
    return `<li class="ritem"><div class="rhead">${head}${RELLEVEL[r.relevance]?`<span class="rtag${r.relevance==='high'?' strong':''}">${RELLEVEL[r.relevance]}</span>`:''}</div>
${r.reason?`<p class="rreason">${esc(r.reason)}</p>`:''}
${r.passage?`<blockquote class="rpass">${esc(r.passage)}<span class="hint">${esc(r.where)}より${r.updated?'（'+esc(r.updated)+' 更新）':''}</span></blockquote>`:''}
${s?`<p class="hint">この会話の続きは、ターミナルで <code>claude --resume ${esc(r.session)}</code></p>`:''}</li>`;}).join('')}</ul>`;
}
"""

BODY = """
<p class="crumb"><a href="/library"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12H5M11 6l-6 6 6 6"/></svg>よむに戻る</a></p>
<div class="phead"><h1>過去の資料から探す</h1><p>これまでの Issue（クローズ済みを含む）から、Claude が探します。PC で動かす版では、Claude Code の会話も対象です。少し時間がかかります。</p></div>
<form id="ffm" class="search fform" role="search" aria-label="過去の資料から探す" novalidate>
<div class="frow"><div class="sbar"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5L20 20"/></svg><label class="sr-only" for="fq">探したい言葉</label><input id="fq" type="search" maxlength="200" placeholder="探したい言葉" autocomplete="off" aria-describedby="fmsg"></div><button id="fgo" class="btn primary" type="submit">探す</button></div>
<p id="fmsg" class="msg" role="status"></p>
</form>
<p id="fwait" class="cwait" role="status" hidden></p>
<section id="fres" aria-labelledby="fres-h">
<h2 id="fres-h" class="sr-only">探した結果</h2>
<p id="fcount" class="rcount hint" role="status"></p>
<div id="flist"></div>
</section>
"""

SCRIPT = (
    LIST_JS
    + """
let BUSY=false, WAITER;
const fail=j=>Object.assign(new Error(j.error||'うまくいきませんでした'),{fatal:j.retry===false});
function waiting(on){  // 1秒を超える待ちなので、動いていることと、経過の秒数を出す（秒数は読み上げない）
  const w=$('#fwait'); clearInterval(WAITER); w.hidden=!on; if(!on){w.textContent=''; return;}
  const t0=Date.now();
  w.innerHTML='<span class="spin" aria-hidden="true"></span><span>過去の資料から探しています</span><span class="hint" aria-hidden="true"></span>';
  WAITER=setInterval(()=>{w.lastChild.textContent=Math.round((Date.now()-t0)/1000)+'秒';},1000);
}
async function go(){
  if(BUSY) return;
  const q=$('#fq'), m=$('#fmsg'), text=q.value.trim();
  if(!text){q.setAttribute('aria-invalid','true'); say(m,'err','探したい言葉を入力してください'); q.focus(); return;}
  q.removeAttribute('aria-invalid'); say(m,'','');
  BUSY=true; $('#fgo').setAttribute('aria-disabled','true'); $('#fgo').textContent='探しています…'; waiting(true);
  try{
    const j=await post('/api/find',{query:text},420000);
    if(!j.ok) throw fail(j);
    $('#flist').innerHTML=relList(j,true);
    $('#fcount').textContent=j.results.length?`「${text}」に近い過去の資料: ${j.results.length}件（${j.total}件の中から探しました）`:'';
  }catch(e){  // 入力と、前の結果は残す
    say(m,'err',`探せませんでした（${why(e)}）。${e.fatal?'画面を開き直してください。':'もう一度「探す」を押してください。'}`);
  }finally{BUSY=false; $('#fgo').setAttribute('aria-disabled','false'); $('#fgo').textContent='探す'; waiting(false);}
}
$('#ffm').onsubmit=e=>{e.preventDefault(); go();};
$('#fq').focus();
"""
)

PAGE = ("過去の資料から探す", BODY, SCRIPT)
