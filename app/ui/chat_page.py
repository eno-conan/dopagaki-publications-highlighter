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
.cstick{position:sticky;top:57px;z-index:9;background:var(--canvas);margin-bottom:var(--s4);padding-top:var(--s2);box-shadow:0 calc(-100vmax) 0 100vmax var(--canvas),0 calc(1px - 100vmax) 0 100vmax var(--border)}  /* 背景と下の細い線を、画面の幅いっぱいに広げる（上と左右に影を伸ばし、下は枠のぴったり下の1pxだけ線にする。枠の幅だけだと、後ろを通るカードの影が両端にはみ出して、縦線に見える）。「よむに戻る」〜冒頭のひとことは、スクロールしても、上のナビの下に残す（ナビの高さ 56px + 罫線 1px） */
.cstick .chead{margin-bottom:var(--s2)}
@media (max-height:600px){.cstick{position:static}}  /* 画面が低いと、固定した枠が本文を隠すので、固定しない */
.crumb{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:var(--s1) var(--s3);margin-bottom:var(--s2)}  /* 左は「よむに戻る」、右端はアクセス回数（ピン止めのボタンの右端とそろう） */
.cvisits{font-size:14px;color:var(--text-2)}
.cvisits[hidden]{display:none}
.crumb a{display:inline-flex;align-items:center;gap:var(--s1)}
.chead{margin-bottom:var(--s4)}  /* 見出しは資料名（読み込めるまでは「詳細を確認」） */
.chead h1{font-size:24px;line-height:1.5;overflow-wrap:anywhere}
.chtop{display:flex;flex-wrap:wrap;align-items:flex-start;justify-content:space-between;gap:var(--s2) var(--s3)}  /* ピン止めのボタンは、タイトルの右（狭い幅では下の段） */
.chtop h1{flex:1 1 20ch;min-width:0;margin:0}
.cpinbtn[hidden]{display:none}
.cpinbtn.on{background:var(--accent-bg);border-color:var(--primary)}
.cpinbtn.on svg.i{fill:currentColor}
#cpinmsg:empty{display:none}
.ctitle{display:flex;flex-direction:column;align-items:flex-start;gap:var(--s3);margin-top:var(--s3)}  /* 1段目は出どころ（分類）、2段目はサマリー Issue の操作 */
.cissuerow{display:flex;flex-wrap:wrap;align-items:center;gap:var(--s2)}  /* 「Close」と「SubIssue」は、横に並べる */
.cissuerow:empty{display:none}
.csrcrow{display:flex;align-items:flex-start;gap:var(--s2);flex-wrap:wrap}  /* 出どころのバッジの右に、共有した URL（1件はドメインだけ、複数は見出しと一覧） */
.csrc{display:flex;flex-direction:column;gap:var(--s1);min-width:0;font-size:14px}
.csrc .csrchead,.csrc .csrmore{margin:0;font-size:12px;color:var(--text-2)}
.csrlist{margin:0;padding:0;list-style:none;display:grid;gap:var(--s1);overflow-wrap:anywhere}
.csrlist small{color:var(--text-2)}
.csrc a{display:inline-flex;align-items:center;gap:var(--s1)}
.chead h1 .cnum{margin-left:var(--s2);color:var(--text-2);font-size:16px;font-weight:400;white-space:nowrap;text-decoration:underline}  /* 番号は、見出しより控えめに。下線で、押せると分かる */
.ctitle:empty{display:none}
#cimsg:empty{display:none}.clead{margin-top:var(--s3);white-space:pre-line}  /* このページで何ができるかを、ひとことで */
.clead[hidden]{display:none}
.cref>h2,.cfam>h2{font-size:16px}
.cfam[hidden]{display:none}
.cfam .cflab{margin:0 0 var(--s1);font-size:12px;color:var(--text-2)}  /* 続きの元／続き */
.cfam .cflist{margin:0 0 var(--s3);padding:0;list-style:none;display:grid;gap:var(--s1);overflow-wrap:anywhere}
.cfam .cflist:last-child,.cfam .cfmsg:last-child{margin-bottom:0}
.cfam a{display:inline-flex;align-items:center;gap:var(--s1)}
.cref>.ccard,.cfam>.ccard{margin-top:var(--s3)}
.cfam:not([hidden])+.cref{margin-top:var(--s5)}  /* 見出しの上（前のまとまりとの間）は、下（自分のカードとの間）より広く */
#csum,#cfull,#crefs{min-width:0}
#csum .md>p:first-child{font-weight:700}  /* 先頭の1文（結論）を目立たせる */
#csum .spoints li::marker{color:var(--link);font-weight:700}
#crefs{margin-top:var(--s3);padding-top:var(--s3);border-top:1px solid var(--border-subtle)}  /* 参考文献は要約の一部: 同じカードの中。狭い幅では下に */
#crefs[hidden]{display:none}
@media (min-width:1024px){  /* 広い幅では、要約の右の空きに置く。要約の1行の長さ（42em）は変えない */
  .csplit.two{display:grid;grid-template-columns:minmax(0,42em) minmax(0,1fr);gap:var(--s5)}
  .csplit.two #crefs{margin:0;padding:0 0 0 var(--s4);border-top:0;border-left:1px solid var(--border-subtle)}
}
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
.cparts{margin-top:var(--s3);padding-top:var(--s3);border-top:1px solid var(--border-subtle)}  /* 答えの下の、コメントの部品の候補 */
.cparts ul{list-style:none;margin:var(--s1) 0 0;padding:0;display:flex;flex-direction:column;gap:var(--s2)}
.cpart{padding:var(--s2) var(--s3);border-radius:var(--r-base);background:var(--subtle)}
.cpart .cwho{margin-bottom:0}
.cpart p{margin:var(--s1) 0 var(--s2);overflow-wrap:anywhere}
.cpart.evidence p{padding-left:var(--s3);border-left:2px solid var(--border)}  /* 引用は、本文と見分けがつくよう、左に線 */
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
/* 「さらに理解する」（質問・動画・過去の資料）は、画面の右下に固定し、中をタブで切り替える（モーダルにしない: 開いたまま、要約や全文を読んで写せる）。閉じているときは summary がボタン、開くとパネルの見出しになる。上のナビ（z-index 10）の設定のメニューより下に置く */
.cdock{--dock-h:50dvh;position:fixed;right:var(--s3);bottom:var(--s3);z-index:9}
.cdock>summary{display:flex;align-items:center;gap:var(--s2);height:var(--s6);padding:0 var(--s3);cursor:pointer;list-style:none;font-weight:700}
.cdock>summary::-webkit-details-marker{display:none}
.cdock:not([open])>summary{border:1px solid transparent;border-radius:var(--r-card);background:var(--primary);color:var(--on-primary);box-shadow:var(--shadow-float)}
.cdock:not([open])>summary:hover{background:var(--primary-pressed)}
.cdock:not([open]) #cdtitle,.cdock:not([open]) .cdx,.cdock[open] #cdopen{display:none}
#cdtitle{font-size:14px}
.cdx{margin-left:auto}
.cdock[open]{width:max(360px,calc(100vw / 3));height:var(--dock-h);box-sizing:border-box;border:1px solid var(--border);border-radius:var(--r-card);background:var(--surface);box-shadow:var(--shadow-float)}  /* 答えの Markdown を読むので、画面の幅の3分の1・高さの半分（人の指示）。1024px 以上の幅で、要約（42em）に重ならない */
.cdock[open].wide{--dock-h:75dvh;width:max(540px,50vw)}  /* 幅も高さも、ふだんの1.5倍（人の指示）。540px は、ふだんの下限 360px の1.5倍 */
.cdock[open]>summary{border-bottom:1px solid var(--border-subtle)}
#cwide{position:absolute;top:calc((var(--s6) - var(--s4)) / 2);right:var(--s6)}  /* 見出し（押すと閉じる）の中には、ボタンを入れ子にできないので、上に重ねる */
.cdock[open],.cdock[open] :is(.btn,#cdtitle,h4,h5,.md h6){font-size:12px}  /* パネルの中は、ページより1段階小さい字（人の指示）。閉じたときのボタンは、そのまま */
.cdock[open] :is(.stitle,.md h3){font-size:14px}
.cdock .cdtabs{margin:0;padding:0 var(--s2)}
.cdtabs .ctab[hidden],.cnew[hidden],.cdpane[hidden],.cdpane .row[hidden]{display:none}
.cnew{margin-left:var(--s1);font-size:12px;color:var(--link)}
.cdpane{box-sizing:border-box;border-radius:0 0 var(--r-card) var(--r-card);height:calc(var(--dock-h) - var(--s6) - var(--control) - 4px);overflow-y:auto;overscroll-behavior:contain;padding:var(--s3)}
.cdpane .clhead{margin-top:0}
.cdpane .clog{max-height:none;overscroll-behavior:auto}  /* やり取りは、パネル全体を使って読む（スクロールするのは .cdpane。二重にしない） */
.cdpane #cq{min-height:8em;height:8em}
#cform{position:sticky;bottom:calc(-1 * var(--s3));z-index:1;margin:0 calc(-1 * var(--s3));padding:var(--s2) var(--s3);background:var(--surface)}  /* 長い答えを読んでいても、入力欄は下に残す */
.cdpane .clog:not(:empty)~#cform #chint{display:none}  /* 貼り付けの説明は、はじめだけ。やり取りが始まったら、読む場所を広げる */
.cdpane .clog:not(:empty)~#cform{border-top:1px solid var(--border-subtle);margin-top:var(--s3)}
body:has(.cdock) footer{padding-bottom:calc(var(--s6) + var(--s5))}  /* ページの最後の行が、ボタンの下に隠れたままにならないように */
body:has(.cdock:not([open])) .toasts{bottom:calc(var(--s3) + var(--s6) + var(--s2))}  /* お知らせは、ボタンの上に */
body:has(.cdock[open]) .toasts{top:calc(56px + var(--s2));bottom:auto}  /* 開いているときは、パネルを隠さないよう、上のナビの下に */
@media (max-width:767px){  /* 狭い幅では、下から出る。幅は画面いっぱい、高さは同じく半分 */
  .cdock[open],.cdock[open].wide{--dock-h:50dvh;left:0;right:0;bottom:0;width:auto;border-width:1px 0 0;border-radius:var(--r-card) var(--r-card) 0 0}
  .cdpane{border-radius:0}
  #cwide{display:none}
  body:has(.cdock[open]) .cstick{position:static}  /* 見出しの枠も固定したままだと、要約を読む場所が残らない */
  body:has(.cdock[open]){padding-bottom:50dvh}  /* 要約の最後まで、パネルの上に送れるように */
}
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
.rtabs{display:flex;gap:var(--s1);border-bottom:1px solid var(--border)}  /* 「要約」と「全文」。見た目は、下書きのタブ（.ctabs）と同じ */
.rtabs[hidden],.cfull[hidden]{display:none}
#cfiles:not([hidden])~.cref .rtabs{margin-top:var(--s4)}
.cfull>.hint{margin:0 0 var(--s3)}
.rtabs .ctab{font-size:16px}  /* 「要約」の見出しの代わりなので、ほかの見出しと同じ大きさ */
.cfull .md h3,.cfull .md h4{margin:var(--s4) 0 var(--s2);font-size:16px}
.cfull .md>:first-child{margin-top:0}
.ctabs{display:flex;gap:var(--s1);margin-top:var(--s3);border-bottom:1px solid var(--border)}  /* GitHub のコメント欄と同じ、Markdown とプレビューの切り替え */
.ctab{height:var(--control);padding:0 var(--s3);border:0;border-bottom:2px solid transparent;background:none;color:var(--text-2);font:inherit;font-weight:700;cursor:pointer}
.ctab[aria-selected=true]{color:var(--text);border-bottom-color:var(--link)}
.ctab:hover{color:var(--text)}
.cdbar{display:flex;align-items:center;justify-content:space-between;gap:var(--s2);margin-top:var(--s3);border-bottom:1px solid var(--border)}  /* 左にタブ、右に、下書きそのものを直す操作 */
.cdbar .ctabs{margin-top:0;border-bottom:0}
#cdbox .cdact{justify-content:space-between;gap:var(--s4)}  /* 取り消しは左端、主の操作は右端（上の「聞く」と同じ軸）。押し間違えないよう離す */
.cpane{margin-top:var(--s2)}
.cpane[hidden]{display:none}
.cprev{min-height:14em;padding:var(--s3);border:1px solid var(--border-subtle);border-radius:var(--r-base);overflow-wrap:anywhere;line-height:1.7}
.cprev .md p{margin:0 0 var(--s2)}
.vlen{border:0;padding:0;margin:var(--s3) 0 0;display:flex;flex-direction:column;align-items:flex-start;gap:var(--s1)}  /* 長さの3つは、縦に詰めて並べる（人の指示） */
.vlen legend{font-weight:700;margin-bottom:var(--s1)}
#vlen+label{display:block;margin-top:var(--s3)}  /* 次の欄は、長さの3つとは別のまとまり（近接） */
.vlen label{display:flex;align-items:center;gap:var(--s1);min-height:var(--s4)}  /* 押せる高さは 24px（WCAG 2.5.8）を下回らせない */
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
<div class="cstick">
<p class="crumb"><a href="/library"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12H5M11 6l-6 6 6 6"/></svg>よむに戻る</a><span id="cvisits" class="cvisits" hidden></span></p>
<div class="chead"><div class="chtop"><h1 id="ch1">詳細を確認</h1><button id="cpin" class="btn quiet cpinbtn" type="button" hidden></button></div><p id="cpinmsg" class="msg" role="status"></p><div id="ctitle" class="ctitle"></div><p id="cimsg" class="msg" role="status"></p><p id="clead" class="clead" hidden></p></div>
</div>
<div id="cstate"><p class="empty loading" role="status"><span class="spin" aria-hidden="true"></span> 読み込み中…</p></div>
<div id="cmain" hidden>
<div id="cfiles" class="ccard" hidden></div>
<section id="cfamily" class="cfam" aria-labelledby="cfam-h" hidden><h2 id="cfam-h">つながり</h2><div id="cfambody" class="ccard"></div></section>
<section class="cref" aria-labelledby="cref-h"><h2 id="cref-h">要約</h2><div id="rtabs" class="rtabs" role="tablist" aria-label="要約と全文" hidden><button id="rtab-s" class="ctab" type="button" role="tab" aria-selected="true" aria-controls="csum">要約</button><button id="rtab-f" class="ctab" type="button" role="tab" aria-selected="false" aria-controls="cfull" tabindex="-1">全文</button></div><div id="csplit" class="ccard csplit"><div id="csum"></div><div id="cfull" class="cfull" role="tabpanel" aria-labelledby="rtab-f" tabindex="0" hidden></div><div id="crefs" hidden></div></div></section>
<div id="cuse" hidden></div>
<details id="cqa" class="cdock"><summary><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M21 12a8 8 0 0 1-11.5 7.2L4 20.5l1.4-4.8A8 8 0 1 1 21 12z"/><path d="M8.5 12h.01M12.5 12h.01M16.5 12h.01"/></svg><span id="cdopen">さらに理解する</span><h2 id="cdtitle">さらに理解する</h2><svg class="i cdx" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg></summary>
<button id="cwide" class="btn small" type="button">広げる</button>
<div id="cdtabs" class="ctabs cdtabs" role="tablist" aria-label="さらに理解する"><button id="dtab-q" class="ctab" type="button" role="tab" aria-selected="true" aria-controls="dpane-q">質問<span class="cnew" hidden>新着</span></button><button id="dtab-v" class="ctab" type="button" role="tab" aria-selected="false" aria-controls="vsec" tabindex="-1" hidden>動画<span class="cnew" hidden>新着</span></button><button id="dtab-r" class="ctab" type="button" role="tab" aria-selected="false" aria-controls="crel" tabindex="-1">過去の資料<span class="cnew" hidden>新着</span></button></div>
<div id="dpane-q" class="cdpane" role="tabpanel" aria-labelledby="dtab-q"><h3 class="sr-only">質問して確かめる</h3>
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
<div class="cdbar"><div class="ctabs" role="tablist" aria-label="コメントの下書き"><button id="ctab-w" class="ctab" type="button" role="tab" aria-selected="true" aria-controls="cpane-w">Markdown</button><button id="ctab-p" class="ctab" type="button" role="tab" aria-selected="false" aria-controls="cpane-p" tabindex="-1">Preview</button></div><button id="credraft" class="btn small" type="button">まとめ直す</button></div>
<div id="cpane-w" class="cpane" role="tabpanel" aria-labelledby="ctab-w"><label class="sr-only" for="cdtext">コメントの下書き（Markdown）</label><textarea id="cdtext" maxlength="20000"></textarea></div>
<div id="cpane-p" class="cpane" role="tabpanel" aria-labelledby="ctab-p" tabindex="0" hidden><div id="cprev" class="cprev"></div></div>
<fieldset id="cpick" class="cpick" aria-describedby="cpick-h" hidden><legend>Issue に残す画像</legend>
<p id="cpick-h" class="hint">選んだ画像だけを、コメントの下に付けます（3枚まで）。選ばない画像は送りません。</p>
<ul id="cpicks" class="cthumbs"></ul>
<p id="cpick-w" class="hint" role="status"></p>
</fieldset>
<div class="row cdact"><button id="cdcancel" class="btn danger" type="button">コメントしない</button><button id="cpostbtn" class="btn" type="button">Issueにコメントする</button></div>
</div>
<p id="cpmsg" class="msg" role="status"></p>
</section>
</div>
<div id="vsec" class="cdpane" role="tabpanel" aria-labelledby="dtab-v" hidden><h3 class="sr-only">動画で広げる</h3>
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
</div>
<div id="crel" class="cdpane" role="tabpanel" aria-labelledby="dtab-r" hidden><h3 class="sr-only">過去の資料とつなげる</h3>
<p class="hint">これまでの Issue（クローズ済みを含む。PC で動かす版では Claude Code の会話も）から、この資料と話題が近いものを、Claude が選びます（少し時間がかかります）。</p>
<div class="row"><button id="crfind" class="btn" type="button">過去の資料を探す</button></div>
<p id="crwait" class="cwait" role="status" tabindex="-1" hidden></p>
<div id="crbody" tabindex="-1"></div>
</div>
</details>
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
// コメントの部品（結論・根拠・具体例）。足すと、下書きの末尾にこの形で入る。外すときは、同じ形が下書きに残っているものだけを消す
const PKIND={conclusion:'結論',evidence:'根拠',example:'具体例'};
const oneLine=t=>String(t).replace(/\\s*\\n\\s*/g,' ');  // 下書きの中で、1つの部品が空行で割れないように
function partSource(p){return p.source==='summary'?'要約':p.page!=null?`資料 p.${p.page}`:'資料';}
function partBlock(p){
  const t=oneLine(p.text);
  return p.kind==='evidence'?`> ${t}\\n> （${partSource(p)}）`:p.kind==='example'?`例（Claude が作った例）: ${t}`:t;
}
function blockAt(d,b){  // 下書きの中で、前後が空行（か端）になっている b の位置。無ければ -1
  for(let i=d.indexOf(b);i>=0;i=d.indexOf(b,i+1)){
    if((i===0||d.slice(i-2,i)==='\\n\\n')&&(i+b.length===d.length||d.slice(i+b.length,i+b.length+2)==='\\n\\n')) return i;
  }
  return -1;
}
const partAdded=p=>!!S.draft&&blockAt(S.draft,partBlock(p))>=0;
const partName=p=>{const t=oneLine(p.text); return `${PKIND[p.kind]}（${t.length>14?t.slice(0,14)+'…':t}）`;};
function partsHtml(m,i){  // サマリー Issue があるときだけ。答えの下に、候補を並べる
  if(!(INFO&&INFO.digest_url)||!(m.parts||[]).length) return '';
  const items=m.parts.map((p,j)=>`<li class="cpart ${esc(p.kind)}"><span class="cwho">${esc(PKIND[p.kind])}${p.kind==='evidence'?'（'+esc(partSource(p))+'）':p.kind==='example'?'（Claude が作った例）':''}</span><p>${esc(p.text)}</p><button type="button" class="btn small cpbtn" data-i="${i}" data-j="${j}"></button></li>`).join('');
  return `<div class="cparts"><span class="cwho">コメントの部品の候補（足したものが、下書きに入ります）</span><ul>${items}</ul></div>`;
}
function refreshParts(){  // 足している・いないを、下書きから読み直す（押したボタンは作り直さず、フォーカスを保つ）
  $('#clog').querySelectorAll('.cpbtn').forEach(b=>{
    const p=(S.messages[b.dataset.i]||{}).parts; if(!p||!p[b.dataset.j]) return;
    const q=p[b.dataset.j], on=partAdded(q), label=on?'下書きから外す':'下書きに足す';
    if(b.textContent!==label) b.textContent=label;
    b.setAttribute('aria-label',`${partName(q)}を${label}`);
    b.classList.toggle('danger',on);  // 外すは、取り消しの操作（赤）
  });
}
$('#clog').addEventListener('click',e=>{
  const b=e.target.closest('.cpbtn'); if(!b) return;
  const m=$('#cpmsg'), p=S.messages[b.dataset.i].parts[b.dataset.j], block=partBlock(p), name=partName(p);
  if(BUSY){say(m,'err','Claude の処理が終わってから押してください'); return;}
  const at=S.draft?blockAt(S.draft,block):-1;
  if(at<0){
    if(!S.draft) S.draftUpto=S.messages.length;  // この下書きに入るのは、ここまでのやり取り
    S.draft=S.draft?S.draft.replace(/\\s+$/,'')+'\\n\\n'+block:block;
    say(m,'info',`${name}を下書きに足しました。`);
  }else{
    const before=S.draft.slice(0,at).replace(/\\n+$/,''), after=S.draft.slice(at+block.length).replace(/^\\n+/,'');
    S.draft=before&&after?before+'\\n\\n'+after:before+after;
    say(m,'info',`${name}を下書きから外しました。`);
  }
  save(); drawLog(); b.focus();
});
function bubble(m,i){  // 答えの html は、サーバーが Markdown から作った（HTML は通さず、文字にしてある）
  return m.role==='user'?`<div class="cmsg user"><span class="cwho">あなた</span>${esc(m.text)}${pictures(m.imgs)}</div>`
    :`<div class="cmsg assistant"><span class="cwho">Claude</span><div class="md">${m.html||esc(m.text)}</div>${partsHtml(m,i)}</div>`;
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
  if(n<=S.messages.length) log.insertAdjacentHTML('beforeend',S.messages.slice(n).map((m,k)=>bubble(m,n+k)).join(''));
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
  const drafted=!$('#cdbox').hidden;  // 主ボタンは1つ。下書きがある間は「Issueにコメントする」、ほかは「聞く」が主
  $('#cask').classList.toggle('primary',!drafted); $('#cpostbtn').classList.toggle('primary',drafted);
  if(can&&S.draft&&$('#cdtext').value!==S.draft) $('#cdtext').value=S.draft;
  drawPicks(); refreshParts();
}
const SMOOTH=()=>matchMedia('(prefers-reduced-motion:reduce)').matches?'auto':'smooth';
function scrollLog(el,instant){  // パネルの中だけをスクロールする（ページは動かさない）。el があれば、その頭に合わせる。無ければ、いちばん下
  const pane=$('#dpane-q'), box=pane.getBoundingClientRect(), pad=parseFloat(getComputedStyle(pane).paddingTop);
  const by=el?el.getBoundingClientRect().top-box.top-pad:$('#clog').getBoundingClientRect().bottom+pad-(box.bottom-$('#cform').offsetHeight);
  pane.scrollTo({top:Math.max(0,pane.scrollTop+by),behavior:instant?'auto':SMOOTH()});
}
// 右下のパネル。閉じている間に答えや失敗が届いたら、ボタンの文言で知らせる
const DOCK=$('#cqa'), DHEAD=DOCK.querySelector('summary');
const PANES={q:'#dpane-q',v:'#vsec',r:'#crel'}, NEWS={q:false,v:false,r:false};  // NEWS: 見ていない間に、結果（失敗も）が届いたもの
let PANE='q', UNSEEN=true, OPENED=null;  // UNSEEN: まだ最後のやり取りを見せていない（隠れている間は、スクロールの位置を決められない）
function dockLabel(){
  const t=BUSY||V.busy||vrunning()||RELBUSY?'作業中…':NEWS.q?'返事を確かめる':NEWS.v||NEWS.r?'結果を確かめる':'さらに理解する';
  if($('#cdopen').textContent!==t) $('#cdopen').textContent=t;
  for(const k in NEWS) $('#dtab-'+k+' .cnew').hidden=!NEWS[k];
}
function arrived(k){if(!DOCK.open||PANE!==k) NEWS[k]=true; dockLabel();}
function seeLog(){if(DOCK.open&&PANE==='q'&&UNSEEN){scrollLog(null,true); UNSEEN=false;}}
function showPane(k){
  PANE=k; if(NEWS[k]){NEWS[k]=false; if(k==='q') UNSEEN=true;}
  for(const x in PANES){const on=x===k, t=$('#dtab-'+x); t.setAttribute('aria-selected',on); t.tabIndex=on?0:-1; $(PANES[x]).hidden=!on;}
  dockLabel(); seeLog();
}
for(const k in PANES) $('#dtab-'+k).onclick=()=>showPane(k);
$('#cdtabs').addEventListener('keydown',e=>{
  const ks=Object.keys(PANES).filter(k=>!$('#dtab-'+k).hidden), n=ks.length, i=ks.indexOf(PANE);
  const to={ArrowLeft:(i+n-1)%n,ArrowRight:(i+1)%n,Home:0,End:n-1}[e.key]; if(to===undefined) return;
  e.preventDefault(); showPane(ks[to]); $('#dtab-'+ks[to]).focus();
});
DHEAD.addEventListener('click',()=>{  // 結果が届いていたら、そのタブを開く
  if(DOCK.open) return;
  const k=Object.keys(NEWS).find(x=>NEWS[x]); OPENED={news:!!k}; showPane(k||PANE);
});
DOCK.addEventListener('toggle',()=>{
  const by=OPENED; OPENED=null; if(!DOCK.open) return;
  seeLog();
  // 人が開いたときだけ、すぐ書けるようにする。届いた返事を読むとき・スマホ（キーボードが要約を隠す）では、動かさない
  if(by&&!by.news&&PANE==='q'&&matchMedia('(min-width:768px)').matches) $('#cq').focus({preventScroll:true});
});
DOCK.addEventListener('keydown',e=>{  // 書きかけも下書きも残るので、確かめずに閉じる。日本語の変換をやめる Esc では閉じない
  if(e.key!=='Escape'||e.isComposing||!DOCK.open) return;
  DOCK.open=false; DHEAD.focus();
});
$('#cwide').onclick=()=>{$('#cwide').textContent=DOCK.classList.toggle('wide')?'縮める':'広げる';};
function lock(on,btn,label){  // 待っている間は、ほかの送信をさせない（disabled でなく aria-disabled: フォーカスを失わせない）
  BUSY=on; if(on) dockLabel(); else arrived('q');
  ['#cask','#cdraft','#credraft','#cpostbtn','#creset','#cdcancel'].forEach(s=>$(s).setAttribute('aria-disabled',on));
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
    S.messages=[...msgs,{role:'assistant',text:j.text,html:j.html,parts:j.parts||[]}]; save(); drawLog();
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
  DRAFTING=true; lock(true); drawLog(); waiting(true,'やり取りをまとめています','#cdwait'); $('#cdwait').focus();  // 押したボタンは隠れるので、フォーカスは進み具合へ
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
$('#credraft').onclick=async()=>{  // 積んだ下書きを、Claude が1つのコメントに整える。失敗しても、積んだ下書きは消さない
  if(BUSY||!S.draft) return;
  const m=$('#cpmsg'), kept=S.draft, ta=$('#cdtext'); say(m,'','');
  lock(true); ta.readOnly=true; waiting(true,'下書きをまとめ直しています','#cdwait'); $('#cdwait').focus();
  let ok=false;
  try{
    const j=await post('/api/chat-draft',{name:NAME,messages:plain(S.messages),draft:kept},240000);
    if(!j.ok) throw fail(j);
    S.draft=j.draft; save(); ok=true;
  }catch(e){
    console.warn(e);
    say(m,'err',`まとめ直せませんでした（${why(e)}）。積んだ下書きは、そのまま残してあります。${e.fatal?'':'もう一度押してください。'}`);
  }
  finally{lock(false); ta.readOnly=false; waiting(false,'','#cdwait'); drawLog(); showTab('w');}
  if(ok){
    say(m,'info','まとめ直しました。確かめて、必要なら直してから「Issueにコメントする」を押してください。');
    m.insertAdjacentHTML('beforeend',' <button id="credo" class="btn small" type="button">まとめ直す前に戻す</button>');  // 気に入らなければ、積んだ下書きに戻せる
    $('#credo').onclick=()=>{if(BUSY) return; S.draft=kept; save(); drawLog(); say(m,'info','まとめ直す前の下書きに戻しました。'); $('#credraft').focus();};
  }
  $('#credraft').focus();
};
$('#cdtext').addEventListener('input',()=>{S.draft=$('#cdtext').value; save(); $('#cdtext').removeAttribute('aria-invalid'); refreshParts(); if($('#credo')) say($('#cpmsg'),'','');});  // 直し始めたら、「まとめ直す前に戻す」は消す（直した分を巻き戻さない）  // 直した部分の部品は、「足す」に戻る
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
$('#cdbox .ctabs').addEventListener('keydown',e=>{
  const to={ArrowLeft:'w',Home:'w',ArrowRight:'p',End:'p'}[e.key]; if(!to) return;
  e.preventDefault(); showTab(to); $('#ctab-'+to).focus();
});
// 確かめずに消す（人の指示）。押し間違いは「下書きを元に戻す」で戻せる。やり取りは消えない
$('#cdcancel').onclick=()=>{
  if(BUSY) return;
  const kept=S.draft, keptPicks=picked(); S.draft=''; S.picked=[]; save(); $('#cdtext').value=''; showTab('w'); drawLog();
  const m=$('#cpmsg'); say(m,'info','下書きを消しました。やり取りは残っています。');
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
const SHOW_URLS=3;  // 共有した URL は3件まで出し、残りは Issue で見てもらう
function srcHost(u){try{const h=new URL(u).hostname; return h.startsWith('www.')?h.slice(4):h;}catch(e){return u;}}
function srcTail(u){try{const t=new URL(u).pathname.split('/').filter(Boolean).pop()||''; return t?'/'+(t.length>28?t.slice(0,27)+'…':t):'';}catch(e){return '';}}
function srcLink(u,tail){return `<a href="${esc(u)}" title="${esc(u)}" target="_blank" rel="noopener noreferrer">${esc(srcHost(u))}${tail&&srcTail(u)?` <small>${esc(srcTail(u))}</small>`:''}${ICON_OPEN}<span class="sr-only">（新しいタブ）</span></a>`;}
function srcUrls(j){  // 出どころのバッジの右。1件はドメインだけ。複数は、見出しと一覧（3件まで）と、残りの件数
  const us=j.urls||[]; if(!us.length) return '';
  if(us.length===1) return `<div class="csrc">${srcLink(us[0],false)}</div>`;
  const rest=us.length-SHOW_URLS, no=j.digest_url?j.digest_url.split('/').pop():'';
  const more=rest>0?`<p class="csrmore">${j.digest_url?`<a href="${esc(j.digest_url)}" target="_blank" rel="noopener noreferrer">他${rest}件は Issue #${esc(no)} で確認${ICON_OPEN}<span class="sr-only">（新しいタブ）</span></a>`:`他${rest}件`}</p>`:'';
  return `<div class="csrc"><p class="csrchead">元の記事（${us.length}件）</p><ul class="csrlist">${us.slice(0,SHOW_URLS).map(u=>`<li>${srcLink(u,true)}</li>`).join('')}</ul>${more}</div>`;
}
function continueButton(){  // 「Close」「Reopen」の右に、SubIssue のボタン（サマリー Issue があるときだけ。閉じていても出す）
  const box=$('.cissuerow'); if(!box) return;
  box.querySelectorAll('.ccontinue').forEach(x=>x.remove());
  box.insertAdjacentHTML('beforeend',`<a class="btn ccontinue" href="/new?parent=${esc(encodeURIComponent(NAME))}" aria-label="SubIssueを作成">${ICON_SUB}SubIssue</a>`);
}
function famLink(x){  // よむに資料があれば詳細へ、無ければ GitHub へ（新しいタブ）
  return x.name?`<a href="/chat?name=${esc(encodeURIComponent(x.name))}">${esc(x.title)}</a>`
    :`<a class="extlink" href="${esc(x.url)}" target="_blank" rel="noopener noreferrer" aria-label="${esc(x.title)}（新しいタブ）">${esc(x.title)}${ICON_OPEN}</a>`;
}
function drawFamily(f){  // 「つながり」: 続きの元（1件）と続き（N件）。無ければ欄ごと出さない。取れなかったときは、理由と再試行
  const box=$('#cfamily'), body=$('#cfambody');
  if(f&&f.error){
    box.hidden=false; body.innerHTML='<p class="msg err cfmsg" role="alert">つながりを読み込めませんでした。</p><div class="row"><button id="cfretry" class="btn small" type="button">もう一度読み込む</button></div>';
    $('#cfretry').onclick=async()=>{
      try{const j=await getJSON('/api/chat?name='+encodeURIComponent(NAME)); if(!j.ok) throw fail(j); drawFamily(j.family);}
      catch(e){drawFamily({error:true});}
    };
    return;
  }
  const up=f&&f.parent, kids=(f&&f.children)||[];
  box.hidden=!up&&!kids.length; if(box.hidden) return;
  body.innerHTML=(up?`<p class="cflab">続きの元</p><ul class="cflist"><li>${famLink(up)}</li></ul>`:'')
    +(kids.length?`<p class="cflab" id="cfkids">続き（${kids.length}件）</p><ul class="cflist" aria-labelledby="cfkids">${kids.map(x=>`<li>${famLink(x)}</li>`).join('')}</ul>`:'');
}
function issueButton(){  // サマリー Issue のリンクの横に、閉じる・再オープンのボタン。状態はボタンの色・印・文言で分かる
  const box=$('.cissuerow'); if(!box) return;
  box.querySelectorAll('.ctoggleissue').forEach(x=>x.remove());
  const shut=INFO.issue_state==='closed';
  box.insertAdjacentHTML('afterbegin',`<button class="btn ${shut?'toopen':'toclose'} ctoggleissue" type="button">${shut?ICON_TOOPEN+'Reopen':ICON_TOCLOSE+'Close'}</button>`);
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
let PINLIST=[], PINWAIT=false;
function drawPin(list){  // 押すと起きること（「Pin」／「Unpin」）を出す。文言が変わるので、aria-pressed は付けない。ピン中は .on（塗ったピン）
  PINLIST=list; const b=$('#cpin'), on=list.includes(NAME);
  b.hidden=false; b.classList.toggle('on',on); b.innerHTML=ICON_PIN+(on?'Unpin':'Pin');
}
$('#cpin').onclick=async()=>{
  if(PINWAIT) return;
  const m=$('#cpinmsg'), to=!PINLIST.includes(NAME), before=PINLIST;
  if(to&&PINLIST.length>=MAXPIN){say(m,'err','ピンは'+MAXPIN+'件まで（ほかを外してください）'); return;}  // 5件のときは、押しても付けない
  PINWAIT=true; say(m,'',''); drawPin(to?[...PINLIST,NAME]:PINLIST.filter(n=>n!==NAME));  // 押した直後に見た目を変える
  try{
    const j=await post('/api/pin',{name:NAME,pinned:to},15000);
    if(!j.ok) throw new Error(j.error||'ピンを保存できませんでした');
    drawPin(j.pins); say(m,'info',to?'ピン止めしました。「よむ」の一番上に出ます':'ピンを外しました');
  }catch(e){drawPin(before); say(m,'err',(to?'ピン止めできませんでした（':'ピンを外せませんでした（')+why(e)+'）。元の状態に戻しました');}
  PINWAIT=false;
};
function drawVisits(n){const v=$('#cvisits'); v.textContent='アクセス：'+n+'回'; v.hidden=false;}
async function countVisit(before){
  drawVisits(before);
  try{const j=await post('/api/visit',{name:NAME},15000); if(j.ok) drawVisits(j.visits);}catch(e){}  // 数えられなくても、ページの邪魔をしない
}
// 「要約」と「全文」（全文の和訳）の切り替え。和訳の無い資料では、タブを出さず、見出し「要約」のまま
function showFull(on){
  $('#rtab-s').setAttribute('aria-selected',!on); $('#rtab-f').setAttribute('aria-selected',on);
  $('#rtab-s').tabIndex=on?-1:0; $('#rtab-f').tabIndex=on?0:-1;
  $('#csum').hidden=on; $('#cfull').hidden=!on;
}
function drawFull(list){
  if(!list.length) return;
  $('#cfull').innerHTML='<p class="hint">Claude が訳した全文です。正確な表現は、原文で確かめてください。</p>'
    +`<ul class="slist">${list.map(x=>`<li class="sitem"><h3 class="stitle">${esc(x.title)}</h3><div class="md">${x.html}</div></li>`).join('')}</ul>`;
  $('#cref-h').className='sr-only'; $('#cref-h').textContent='要約と全文'; $('#rtabs').hidden=false;
  const s=$('#csum'); s.setAttribute('role','tabpanel'); s.setAttribute('aria-labelledby','rtab-s'); s.tabIndex=0;
  $('#rtab-s').onclick=()=>showFull(false); $('#rtab-f').onclick=()=>showFull(true);
  $('#rtabs').onkeydown=e=>{
    const on={ArrowLeft:false,Home:false,ArrowRight:true,End:true}[e.key]; if(on===undefined) return;
    e.preventDefault(); showFull(on); $(on?'#rtab-f':'#rtab-s').focus();
  };
}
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
  $('#ctitle').innerHTML=`<div class="csrcrow"><span class="src src-${SRCKIND[j.source]||'other'}">${esc(j.source)}</span>${srcUrls(j)}</div>${j.digest_url?'<div class="cissuerow"></div>':''}`;
  if(j.issue_state) issueButton();
  if(j.digest_url) continueButton();
  drawFamily(j.family);
  drawPin(j.pins||[]);
  countVisit(j.visits||0);  // このページを開いた回数（1回ぶん増やして表示。増やせなかったときは、いままでの回数）
  const done={...j,label:'完了',latest:true};  // 成果物と利用費の目安は、「よむ」のカードと同じ部品（ファイル一覧は開いて出す）
  const got=files(done), use=usageLine(done);
  $('#cfiles').innerHTML=got; $('#cfiles').hidden=!got; $('#cuse').innerHTML=use; $('#cuse').hidden=!use;
  $('#csum').innerHTML=j.summaries.length?`<ul class="slist">${j.summaries.map(x=>`<li class="sitem"><h3 class="stitle">${esc(x.title)}</h3><div class="md">${x.html}</div>${x.points_html.length?`<ul class="spoints">${x.points_html.map(t=>`<li>${t}</li>`).join('')}</ul>`:''}</li>`).join('')}</ul>`
    :'<p class="hint">この資料には、要約がありません。Claude は、本文の重要箇所をもとに答えます。</p>';
  drawFull(j.translations||[]);
  FOPEN[key(NAME)+'-rf']=matchMedia('(min-width:1024px)').matches;  // 右の列に置ける幅では開き、狭い幅では閉じて出す
  const refs=references({name:NAME,references:j.references},'h3');  // 「よむ」のカードと同じ開閉。無い資料では、欄ごと出さない
  $('#crefs').innerHTML=refs; $('#crefs').hidden=!refs; $('#csplit').classList.toggle('two',!!refs);
  // 章が1つで、要約と同じ題なら、参考文献の側ではくり返さない
  if(refs&&j.summaries.length===1&&j.references.length===1&&j.references[0].title===j.summaries[0].title) $('#crefs .stitle').remove();
  $('#cattach').hidden=!j.images; $('#chint').hidden=!j.images;
  // 冒頭のひとこと（ページの中身の見取り図）。この資料・この環境に無いものは、書かない
  const more=`右下の「さらに理解する」で、質問${j.explainer?'、動画づくり':''}、過去の資料探しができます。`;
  $('#clead').textContent=(j.summaries.length?`「要約」で内容の要点${refs?'と参考文献':''}を確かめられます。\n`:'')+((j.translations||[]).length?`「全文」で、原文をすべて訳したものを読めます。\n`:'')+more;
  $('#clead').hidden=false;
  await openImages();
  DOCK.open=!!(S.messages.length||S.draft)&&matchMedia('(min-width:1024px)').matches;  // やり取りや下書きがあれば、開いて続きを見せる。要約に重なる幅では、閉じたまま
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
  dockLabel();
}
function vlock(on){V.busy=on; vsync(); if(!on) arrived('v');}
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
    if(was==='running'&&!vrunning()) arrived('v');
    if(was==='running'&&j.status.state==='done'){say($('#vmsg'),'info','動画ができました。'); $('#vout').scrollIntoView({block:'nearest'});}
    if(j.status.state==='running') VPOLL=setTimeout(()=>vpoll(false),3000);
  }catch(e){if(first) say($('#vmsg'),'err',`動画の状況を読み込めませんでした（${why(e)}）。`); else VPOLL=setTimeout(()=>vpoll(false),10000);}
}
async function vinit(info){
  $('#dtab-v').hidden=!info.explainer; if(!info.explainer) return;
  try{
    const j=await getJSON('/api/explainer?name='+encodeURIComponent(NAME)); if(!j.ok) throw fail(j);
    $('#vlen').insertAdjacentHTML('beforeend',Object.entries(j.lengths).map(([k,v])=>`<label><input type="radio" name="vlen" value="${esc(k)}"${k===j.default_length?' checked':''}> ${esc(v.label)}（${esc(v.hint)}）</label>`).join(''));
    V.script=j.script; V.status=j.status; vdraw(); vstatus();
    // 作りかけや作った動画があれば、開いて出す（質問のやり取りがあれば、そちらが先。要約に重なる幅では、閉じたまま）
    if((j.script||j.status.video||j.status.state==='running'||j.status.state==='error')&&!DOCK.open&&matchMedia('(min-width:1024px)').matches){showPane('v'); DOCK.open=true;}
    if(j.status.state==='running') VPOLL=setTimeout(()=>vpoll(false),3000);
  }catch(e){$('#dtab-v').hidden=true; if(PANE==='v') showPane('q');}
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
  RELBUSY=true; dockLabel(); $('#crbody').innerHTML=''; b.parentElement.hidden=true; relWaiting(true); w.focus();  // 押したボタンは隠れるので、フォーカスは進み具合へ
  let next=b;
  try{
    const j=await post('/api/related',{name:NAME},240000);
    if(!j.ok) throw fail(j);
    $('#crbody').innerHTML=relList(j,false); next=$('#crbody');
  }catch(e){
    $('#crbody').innerHTML=`<p class="msg err" role="alert">探せませんでした（${esc(why(e))}）。${e.fatal?'「よむ」から開き直してください。':''}</p>`;
    b.textContent='もう一度探す'; b.parentElement.hidden=!!e.fatal; if(e.fatal) next=$('#crbody');
  }finally{
    const held=document.activeElement===w; RELBUSY=false; arrived('r'); relWaiting(false); if(held) next.focus();
  }
}
$('#crfind').onclick=loadRelated;
"""
)


PAGE = ("詳細を確認", BODY, SCRIPT)
