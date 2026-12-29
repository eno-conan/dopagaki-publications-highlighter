"""ブラウザ画面の各ページ（メニュー・わたす・こたえる・よむ）と、共通の枠（ヘッダー・メニュー）。

`web.py` が配信する。状況の判定やアップロードは `web.py`、見た目は、ここ。

- 色は `design/tokens.json` のとおり（CSS の :root にまとめた）。役割は、ブランド・文字＝濃い緑、強調（リンク・フォーカス・選択・質問）＝明るめの緑、成功＝緑、注意＝琥珀、危険＝赤。トークンに無い「注意（あなたの番）」「停止」の色と、
  ダークモードの色は、ここで足した（どれも WCAG AA のコントラストを満たす値）
- 色以外（文字の大きさ・余白・角丸・影・部品の作り）は、freee のデザインシステム Vibes に合わせた
  （本文 14px・行の高さ 1.5、余白 4/8/16/24px、ボタンの高さ 36px・角丸 8px、カードの角丸 12px。参考: design/references.md）
"""

# ruff: noqa: E501  （埋め込みの HTML / CSS / JS は、行が長くなる）
from __future__ import annotations

import json
from html import escape

from apply_highlights import GROUPS
from core import repo_guard
from ui import chat_page, memo_page, related_page

PRODUCT = "dopagaki-publications-highlighter"  # プロダクト名（リポジトリ名）

DARK_VARS = """--canvas:#10201C;--surface:#1E3932;--section:#2B5148;--subtle:#173029;--inverse:#D4E9E2;--on-inverse:#1E3932;
--text:#F2F0EB;--text-2:#C2CFCB;--border:#3D635A;--border-subtle:#2B5148;
--primary:#D4E9E2;--primary-pressed:#B5D6CA;--on-primary:#1E3932;--accent-bg:#2B5148;--link:#9ED9C0;--ok:#7FD9AE;
--attn:#FFD08A;--attn-bg:#3D3016;--attn-line:#E0A740;--danger:#FFB4AB;--danger-bg:#4A221E;--input-line:#9DB3AD;
--k-pdf:#FFB8DA;--k-pdf-bg:#4A1F38;--k-url:#B4CFFF;--k-url-bg:#1E3358;--k-video:#DCC4FF;--k-video-bg:#35244F;--k-text:#DCE99C;--k-text-bg:#333A14;
--marker:#463A0A;
--btn-bg:#3D6B5E;--btn-hover:#467565;--btn-danger-bg:#74332C;--btn-danger-hover:#7D3A34;--hero-2:#2B5148;--hero-line:#B5D6CA;--shadow-card:0 0 0 1px #2B5148;--shadow-float:0 0 1.5rem rgba(0,0,0,.4);--ring-gap:#10201C;color-scheme:dark
"""

CSS = """
:root{
/* 色: design/tokens.json */
--canvas:#F2F0EB;--surface:#FFFFFF;--section:#EDEBE9;--subtle:#F4F4F4;--inverse:#1E3932;--on-inverse:#FFFFFF;
--text:#1E3932;--text-2:#5F5F5F;--border:#D8D8D8;--border-subtle:#E0E0E0;
--primary:#1E3932;--primary-pressed:#2B5148;--on-primary:#FFFFFF;--accent-bg:#D4E9E2;--link:#006241;--ok:#00754A;
/* 失敗・注意の色は design/tokens.json の status.error・status.warning。--input-line だけトークンに無い（AA を満たす値を足した） */
--attn:#8A5300;--attn-bg:#FCEFD9;--attn-line:#B87400;--danger:#B3261E;--danger-bg:#FBE9E7;--input-line:#767676;
/* 出どころのバッジの色分け。状況の色（成功・注意・危険）とは違う色相にする */
--k-pdf:#9D174D;--k-pdf-bg:#FCE7F3;--k-url:#1D4ED8;--k-url-bg:#E3EEFC;--k-video:#6B21A8;--k-video-bg:#F0E8FD;--k-text:#4D5B0B;--k-text-bg:#EEF2D8;
--marker:#FFF2B3;  /* 蛍光ペン（答えを待つ間の表示） */
/* 色以外: Vibes */
--s1:4px;--s2:8px;--s3:16px;--s4:24px;--s5:32px;--s6:48px;
--r-base:8px;--r-card:12px;--control:36px;
--icon-check:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M5 12.5l4.5 4.5L19 7.5'/%3E%3C/svg%3E");
--icon-alert:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M12 3.5l9.5 16.5h-19z'/%3E%3Cpath d='M12 10v4.5M12 17.5v.01'/%3E%3C/svg%3E");
--shadow-card:0 0 1rem rgba(0,0,0,.1),0 .125rem .25rem rgba(0,0,0,.2);
--shadow-float:0 0 1.5rem rgba(0,0,0,.1);
--btn-bg:#D4E9E2;--btn-hover:#BFDDD2;--btn-danger-bg:#FBE9E7;--btn-danger-hover:#F6D3CE;--ring-gap:#FFFFFF;--hero-2:#D4E9E2;--hero-line:#2B5148;
--font:"BIZ UDPGothic",-apple-system,BlinkMacSystemFont,"Helvetica Neue","Hiragino Kaku Gothic ProN","Noto Sans JP",Meiryo,"Yu Gothic UI",sans-serif;
color-scheme:light}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){
DARKVARS}}
:root[data-theme=dark]{
DARKVARS}

*,*::before,*::after{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--canvas);color:var(--text);font:14px/1.5 var(--font);font-variant-numeric:tabular-nums}
h1,h2,h3,h4,h5,p{margin:0}
a{color:var(--link)}
/* フォーカス: Vibes と同じ三重の輪（内側に白、色の輪、外側に白） */
:focus{outline:none}
:focus-visible{box-shadow:0 0 0 1px var(--ring-gap),0 0 0 3px var(--link),0 0 0 4px var(--ring-gap);border-radius:4px}
code{font-family:ui-monospace,"Cascadia Mono",Consolas,monospace;font-size:12px;background:var(--section);padding:1px 4px;border-radius:4px}
.sr-only{position:absolute!important;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap;border:0}
.skip{position:absolute;left:var(--s3);top:-60px;z-index:50;background:var(--surface);color:var(--link);padding:var(--s2) var(--s3);border-radius:var(--r-base);box-shadow:var(--shadow-float);font-weight:700}
.skip:focus{top:var(--s2)}
svg.i{width:20px;height:20px;flex:none;stroke:currentColor;fill:none;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}

/* ヘッダーとページのタブ */
.top{position:sticky;top:0;z-index:10;background:var(--surface);border-bottom:1px solid var(--border)}
.top-in{max-width:1120px;margin:0 auto;display:flex;align-items:stretch;gap:var(--s3);height:56px;padding:0 var(--s4)}
.brand{display:flex;align-items:center;min-width:0;font-weight:700;font-size:16px;color:var(--text);text-decoration:none;margin-right:auto}
.brand span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.iconbtn{align-self:center;display:inline-flex;align-items:center;justify-content:center;width:var(--control);height:var(--control);border-radius:var(--r-base);border:0;background:transparent;color:var(--text);cursor:pointer}
.iconbtn:hover{background:var(--section)}
.pager{display:flex;align-items:center;justify-content:center;gap:var(--s2);margin-bottom:var(--s3)}  /* 一覧の上に置く（ページを変えても、ボタンの位置が動かない） */
.pager[hidden]{display:none}
.pager .iconbtn[aria-disabled=true],.upd .iconbtn[aria-disabled=true]{opacity:.5;cursor:not-allowed;background:transparent}
.pnum{color:var(--text-2);text-align:center}
.theme{align-self:center;position:relative;display:inline-flex;align-items:center;gap:2px;height:var(--control);padding:3px;border-radius:999px;border:1px solid var(--border);background:var(--subtle);color:var(--text-2);cursor:pointer}
.theme .opt{display:inline-flex;align-items:center;justify-content:center;width:28px;height:28px;border-radius:50%}
.theme[aria-checked=false] .sun,.theme[aria-checked=true] .moon{background:var(--primary);color:var(--on-primary)}  /* 2択のスイッチ（ダークモード・通知）。左がオフ、右がオン */
.tabs{display:flex;align-items:stretch}
.tabs a{display:flex;align-items:center;padding:0 var(--s3);color:var(--text-2);text-decoration:none;font-weight:700;border-bottom:3px solid transparent;margin-bottom:-1px}
.tabs a:hover{color:var(--text);background:var(--subtle)}
.tabs a[aria-current=page]{color:var(--text);border-bottom-color:var(--link)}
.tabs a{position:relative;gap:var(--s1)}
.tabs .navi{display:none}
.badge{display:inline-flex;align-items:center;justify-content:center;min-width:20px;height:20px;padding:0 var(--s1);border-radius:999px;background:var(--primary);color:var(--on-primary);font-size:12px;font-weight:700;line-height:1}
.badge[hidden]{display:none}
.tabs .badge{position:absolute;top:6px;right:var(--s1)}  /* 文字でもアイコンでも、タブの右上の角に重ねる */
.tabs a:has(.badge:not([hidden])){padding-right:var(--s4)}  /* 文字のタブは、バッジの分だけ右を空ける（文字に重ならないように） */
@media (max-width:767px){
.top-in{padding:0 var(--s3);gap:var(--s1)}
.tabs a{min-width:44px;justify-content:center;padding:0 var(--s2)}
.tabs .navi{display:block}
.tabs a:has(.badge:not([hidden])){padding-right:var(--s2)}  /* アイコンは、バッジを重ねても中央のまま */
.tabs .navt{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}  /* 文字は、読み上げのために残す（アイコンだけが見える） */
}

/* ページの骨組み（Vibes: PageTitle 24px / SectionTitle 16px） */
main{display:block;max-width:1120px;margin:0 auto;padding:var(--s4) var(--s4) var(--s6)}
@media (max-width:767px){main{padding:var(--s3) var(--s3) var(--s5)}}
.phead{margin-bottom:var(--s4);display:grid;grid-template-columns:1fr auto;grid-template-areas:"h u" "p p";align-items:center;column-gap:var(--s3)}
.phead h1{grid-area:h} .phead p{grid-area:p} .phead .upd{grid-area:u;margin:0}
@media (max-width:767px){.phead{grid-template-columns:1fr;grid-template-areas:"h" "p" "u"} .phead .upd{margin-top:var(--s2)}}
.shead{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;column-gap:var(--s3);margin:var(--s5) 0 var(--s2)}
.shead .section-title,.shead .upd{margin:0}
@media (max-width:767px){.shead .upd{width:100%;margin-top:var(--s1)}}  /* 狭い幅では、ほかのページと同じく、時刻は左・ボタンは右端 */
.phead h1{font-size:24px;line-height:1.5}
.phead p{color:var(--text-2);margin-top:var(--s1)}
.section-title{font-size:16px;margin:var(--s5) 0 var(--s2)}
.cardbox{background:var(--surface);border-radius:var(--r-card);box-shadow:var(--shadow-card);padding:var(--s4)}
@media (max-width:767px){.cardbox,.book{padding:var(--s3)}}
.empty{color:var(--text-2);background:var(--surface);border-radius:var(--r-card);box-shadow:var(--shadow-card);padding:var(--s4);text-align:center}

/* ボタン（Vibes: 高さ 36px・角丸 8px・左右 16px） */
.btn{display:inline-flex;align-items:center;justify-content:center;gap:var(--s1);height:var(--control);padding:0 var(--s3);border-radius:var(--r-base);
font:inherit;font-weight:700;white-space:nowrap;cursor:pointer;text-decoration:none;background:var(--btn-bg);color:var(--text);border:1px solid var(--primary-pressed);transition:background-color .2s,border-color .2s,color .2s}
.btn:hover{background:var(--btn-hover)}
.btn.primary{background:var(--primary);color:var(--on-primary);border-color:var(--primary)}
.btn.primary:hover{background:var(--primary-pressed);border-color:var(--primary-pressed)}
.btn.danger{background:var(--btn-danger-bg);color:var(--danger);border-color:var(--danger)}
.btn.danger:hover{background:var(--btn-danger-hover)}
.btn.quiet{background:transparent;color:var(--text);border-color:var(--input-line)}  /* 止める・やめる系（戻せる）。緑の塗りは「進める操作」に見えるので、枠だけにする */
.btn.quiet:hover{background:var(--subtle)}
.btn.armed{background:var(--primary);color:var(--on-primary);border-color:var(--primary)}  /* 2回押しの確認の途中（戻せる操作は、赤にしない） */
.btn.danger.armed{background:var(--danger);color:var(--surface);border-color:var(--danger)}
/* Issue の閉じる（紫）と再オープン（緑）は、GitHub と同じ色分け。地ごと塗り、ひと目で違いが分かるようにする（色だけに頼らず、印の形と文言も違う） */
.btn.toclose{background:var(--k-video);color:var(--surface);border-color:var(--k-video)}
.btn.toopen{background:var(--ok);color:var(--surface);border-color:var(--ok)}
.btn.toclose:hover,.btn.toopen:hover{filter:brightness(1.15)}
/* まとめて操作の押せないボタンは、半透明にしない（文字が 4.5:1 を割る）。色の塗りをやめて点線の枠にし、色だけに頼らず見分ける */
.bulk .btn[aria-disabled=true]{opacity:1;filter:none;background:var(--section);color:var(--text-2);border:1px dashed var(--input-line)}
.btn.small{height:24px;padding:0 var(--s2);font-size:12px}
.btn.small svg.i{width:16px;height:16px}  /* 小さいボタンの中のアイコンは、高さ（24px）に収まる大きさに */
.btn.text{background:transparent;border-color:transparent;color:var(--link);padding-left:0;padding-right:0}  /* 文字だけのボタン（入力欄を増やすなど、補助の操作）。枠も背景も無く、左端は、上の入力欄の左端にそろえる */
.btn.text:hover{background:transparent;text-decoration:underline}
.btn:disabled,.btn[aria-disabled=true]{opacity:.5;cursor:not-allowed}
.row{display:flex;flex-wrap:wrap;gap:var(--s2);align-items:center;margin-top:var(--s3)}
.hint{color:var(--text-2);font-size:12px}
.upd{display:flex;align-items:center;flex-wrap:wrap;gap:var(--s1);margin:0 0 var(--s2)}
.upd .iconbtn{margin-left:auto}
.upd .iconbtn[aria-busy=true] svg{animation:spin .9s linear infinite}
.upd .pulse{width:8px;height:8px;border-radius:50%;background:var(--ok);flex:none}
.upd.bad .pulse{background:var(--danger)}
.upd.tick .pulse{animation:tick 1s ease-out}
@keyframes tick{0%{box-shadow:0 0 0 0 currentColor;transform:scale(1.6)}100%{box-shadow:0 0 0 8px transparent;transform:scale(1)}}
.lockmsg{font-size:14px;font-weight:700;color:var(--text)}
input:disabled{opacity:.5;cursor:not-allowed}
/* 検索は、箱（カード）にしない。丸い1本の検索バーと、その下に地の上の件数・種別を置き、資料のカードと形で見分ける */
.search{margin-bottom:var(--s2)}
.search[hidden]{display:none}
.sbar{display:flex;align-items:center;gap:var(--s2);min-height:var(--s6);padding:0 var(--s3);border-radius:999px;border:1px solid var(--input-line);background:var(--surface)}
.sbar:focus-within{border-color:var(--link);box-shadow:0 0 0 1px var(--link)}
.sbar svg.i{color:var(--text-2)}
.sbar input[type=search]{flex:1;min-width:0;margin:0;padding:var(--s2) 0;border:0;border-radius:0;background:transparent}
.sbar input[type=search]:focus-visible{box-shadow:none;border:0;outline:2px solid transparent}  /* 枠はバー全体に出す。強制カラーでは、透明の outline が見える */
.sbar input::placeholder{color:var(--text-2)}
.sconds{display:flex;flex-direction:column;align-items:flex-start;gap:var(--s2);padding:var(--s2) var(--s3) 0}  /* 条件は1行に1種類。行頭の見出し（.slead）の幅をそろえて、選択肢の左端をそろえる */
#scount{margin-top:var(--s4);padding:0 var(--s3)}  /* 件数は結果の情報。条件から離して、一覧のすぐ上に置く */
.skind{border:0;margin:0;padding:0;display:flex;flex-wrap:wrap;align-items:center;gap:var(--s2) var(--s3)}
.skind[hidden]{display:none}
.slead{flex:none;width:var(--s6);color:var(--text);font-weight:700}  /* 行の見出し。選択肢より弱くしない（薄く小さくすると、どこまでが1組か分からない） */
/* Issue の状態は、つながった切り替えの形にして、種別（丸いラジオ）と見分ける。中身はラジオのまま（矢印キーで選べる） */
.seg{display:flex;border:1px solid var(--input-line);border-radius:var(--r-base);background:var(--surface)}
.skind .seg label{position:relative;justify-content:center;padding:0 var(--s3)}
.seg label+label{border-left:1px solid var(--input-line)}
.seg label:first-child{border-radius:var(--r-base) 0 0 var(--r-base)}
.seg label:last-child{border-radius:0 var(--r-base) var(--r-base) 0}
.seg input{position:absolute;inset:0;width:100%;height:100%;margin:0;opacity:0;cursor:pointer}
.seg label:has(input:checked){background:var(--accent-bg);font-weight:700}
.seg label:has(input:focus-visible){z-index:1;box-shadow:0 0 0 1px var(--ring-gap),0 0 0 3px var(--link),0 0 0 4px var(--ring-gap)}
@media (forced-colors:active){.seg label:has(input:checked){forced-color-adjust:none;background:Highlight;color:HighlightText}}
.skind label{display:inline-flex;align-items:center;gap:var(--s1);min-height:var(--control);cursor:pointer}
.skind label[hidden]{display:none}
.skind input{accent-color:var(--link)}
input[type=url][aria-invalid=true]{background:var(--danger-bg)}  /* 形が違う URL の欄は、薄い赤にする（下の文と合わせて知らせる） */
input[type=url]:disabled,input[type=text]:disabled{background:var(--section);border-color:var(--border)}  /* 使えない欄は、背景も灰色にして、使える欄との違いをはっきりさせる */

/* 結果の表示（role=status） */
.msg{white-space:pre-wrap;margin-top:var(--s2)}
.msg:empty{display:none}
#gmsg:not(:empty){margin:var(--s3) 0}  /* 「こたえる」の上の結果の帯は、見出しと、下のカードから離す */
.req{display:inline-block;margin-left:var(--s1);padding:0 var(--s1);border:1px solid var(--danger);border-radius:4px;color:var(--danger);font-size:12px;font-weight:700}
.msg.info{color:var(--text-2)}
/* 成功の表示: 失敗と同じ形（アイコン・枠・薄い背景）。緑の薄い背景に、文字は本文色 */
/* 知らせ（成功・失敗・案内）は、左の太い線で種類を示す。ボタン（枠で囲んだ形）と同じ形・同じ地の色にしない（要約の注記 .malert と同じ形） */
.msg.ok{display:flex;gap:var(--s2);align-items:flex-start;padding:var(--s2) var(--s3);border:0;border-left:4px solid var(--ok);border-radius:0 var(--r-base) var(--r-base) 0;background:var(--accent-bg);color:var(--text);font-weight:700}
.msg.ok[hidden]{display:none}
/* 受け付けの知らせ: 見出し（太字）→ 受け付けたもの（1行に1つ）→ このあとの流れ（1文ずつ）。太字は見出しだけ */
.done-body{min-width:0;overflow-wrap:anywhere}
.done-body ul{margin:var(--s1) 0 var(--s2);padding-left:var(--s4);font-weight:400}
.done-body p{margin:0;font-weight:400}
.msg.ok::before{content:"";flex:none;width:20px;height:20px;background:var(--ok);-webkit-mask:var(--icon-check) center/contain no-repeat;mask:var(--icon-check) center/contain no-repeat}
/* 失敗の表示: 色だけに頼らず、アイコン・枠・薄い赤の背景の領域にする（文字は --danger on --danger-bg で AA） */
.msg.err{display:flex;gap:var(--s2);align-items:flex-start;padding:var(--s2) var(--s3);border:0;border-left:4px solid var(--danger);border-radius:0 var(--r-base) var(--r-base) 0;background:var(--danger-bg);color:var(--danger);font-weight:700}
.msg.err[hidden]{display:none}
.freason{margin-top:var(--s1);color:var(--text);font-weight:400;overflow-wrap:anywhere}
.msg.err::before{content:"";flex:none;width:20px;height:20px;background:currentColor;-webkit-mask:var(--icon-alert) center/contain no-repeat;mask:var(--icon-alert) center/contain no-repeat}
/* お知らせ（トースト）: 右下に出て、しばらくしたら消える。残したい情報（失敗・要対応）は、ここに出さず、その場の欄に残す */
.toasts{position:fixed;right:var(--s3);bottom:var(--s3);z-index:40;display:flex;flex-direction:column;gap:var(--s2);align-items:flex-end;max-width:min(360px,calc(100vw - 2 * var(--s3)));pointer-events:none}
/* トーストは、画面と反対の明るさの、色味のないカード（緑の地やカードに埋もれないように）。ライトでは濃い灰に白い字、ダークでは白に濃い字 */
.toast{--surface:#262626;--section:#404040;--text:#FFFFFF;--text-2:#C7C7C7;--border:#404040;--link:#FFFFFF;--ring-gap:#262626;color-scheme:dark;color:var(--text)}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]) .toast{--surface:#FFFFFF;--section:#EDEDED;--text:#1F1F1F;--text-2:#5F5F5F;--border:#D8D8D8;--link:#1F1F1F;--ring-gap:#FFFFFF;color-scheme:light}}
:root[data-theme=dark] .toast{--surface:#FFFFFF;--section:#EDEDED;--text:#1F1F1F;--text-2:#5F5F5F;--border:#D8D8D8;--link:#1F1F1F;--ring-gap:#FFFFFF;color-scheme:light}
.toast{pointer-events:auto;display:flex;align-items:center;gap:var(--s2);padding:var(--s2) var(--s2) var(--s2) var(--s3);background:var(--surface);border:1px solid var(--border);border-radius:var(--r-base);box-shadow:var(--shadow-float)}
.toast .tbody{flex:1;min-width:0}
.toast p{margin:0}
.toast .ttl{font-weight:700}
.toast ul{margin:var(--s1) 0 0;padding-left:var(--s3)}
.toast li{overflow-wrap:anywhere}
.toast .tnote{margin-top:var(--s2);color:var(--text-2);font-size:12px}
.toast .iconbtn{flex:none;align-self:flex-start}  /* 1行の知らせは上下中央にそろい、長い知らせは右上に残る */

/* メッセージ欄（Vibes: MessageBlock。枠と薄い背景、角丸 8px、余白 16px） */
.mblock{display:flex;gap:var(--s2);align-items:flex-start;margin-top:var(--s3);padding:var(--s3);border-radius:0 var(--r-base) var(--r-base) 0;border:0;border-left:4px solid var(--border);background:var(--subtle)}
.mblock.notice{border-left-color:var(--attn-line);background:var(--attn-bg);color:var(--attn);font-weight:700}
.mblock.notice svg{color:var(--attn)}
.mblock[hidden],.btn[hidden]{display:none}
.cardbox+.cardbox{margin-top:var(--s3)}
.mblock .usage{flex:1;min-width:0}
/* 利用費は補足。枠と地の色をやめ、薄い線で区切ったカードの最後の行として、12px・控えめな色にする（ファイル一覧より目立たせない） */
.mblock.use{padding:var(--s3) 0 0;border:0;border-top:1px solid var(--border-subtle);border-radius:0;background:none;font-size:12px;color:var(--text-2)}
.mblock.use .usage .ttl{font-weight:400;color:var(--text-2)}
.mblock .usage summary{cursor:pointer;list-style:none;display:flex;align-items:center;gap:var(--s2)}
.chev{flex:none;width:20px;height:20px;margin-left:-7px;transition:transform .15s}  /* 開閉する部品の印は、どれもこの大きさの「＞」（開くと下向き）。線は枠の左から約7px 入って始まるので、その分を左に出し、線を見出し・文字の左端にそろえる */
details[open]>summary .chev{transform:rotate(90deg)}
.mblock .usage .ttl{font-weight:700;color:var(--text)}
@media (prefers-reduced-motion:reduce){.chev{transition:none}}
.mblock .usage summary::-webkit-details-marker,.dfiles>summary::-webkit-details-marker{display:none}
.drop[aria-disabled=true]{opacity:.5;cursor:not-allowed;pointer-events:none;background:var(--section);border-color:var(--border);color:var(--text-2)}
.mblock .ulist{margin:var(--s1) 0 0;padding-left:var(--s4)}

/* メニューのカード */
.modes{border:0;margin:0 0 var(--s5);padding:0;display:flex;flex-direction:column;align-items:flex-start;gap:var(--s2)}  /* 取り込み方は4つあるので、縦に並べる。押せる範囲は、丸と文字だけ */
.modes legend{padding:0;margin-bottom:var(--s2);font-weight:700}
.modes label{display:inline-flex;align-items:center;gap:var(--s1);cursor:pointer}
#pane-pdf[hidden]{display:none}

/* 本・号のカード */
.book{background:var(--surface);border-radius:var(--r-card);box-shadow:var(--shadow-card);padding:var(--s3) var(--s4);margin:0 0 var(--s2)}  /* 上下は --s3、左右は --s4（上下を詰めて、カードの高さを抑える） */
.bhead{display:flex;flex-wrap:wrap;align-items:center;gap:var(--s2) var(--s3)}
.bname{font-size:16px;margin-right:auto;word-break:break-word}
/* 「よむ」の、まとめて閉じる選択。カードの左端の帯（幅 --s6・見出しの高さと上下の余白）をまるごと押せて、箱は上下の中央 */
.pick{flex:none;display:flex;align-items:center;justify-content:flex-start;padding-left:var(--s2);width:var(--s6);min-height:var(--s6);align-self:stretch;margin:calc(-1 * var(--s3)) 0 calc(-1 * var(--s3)) calc(-1 * var(--s3));border-radius:var(--r-base);cursor:pointer}
.pick:hover{background:var(--subtle)}
.pick.none{background:none;cursor:auto}
.pick:has(input:disabled){background:none;cursor:not-allowed}
.pick input,.bulk input{width:20px;height:20px;margin:0;accent-color:var(--primary);cursor:pointer}
.bhead:has(.pick)+.bbody{margin-left:var(--s6)}  /* 中の開閉の印を、タイトルの印にそろえる（帯の幅 − 左にはみ出す --s3 + 間隔 --s3） */
@media (max-width:767px){.bhead .pick~.bttl:has(~.cissue){flex-basis:calc(100% - var(--s6))} .bhead .pick~.bttl~.cissue{margin-left:calc(var(--s6) + var(--s4) + var(--s1) - 7px - var(--s2))}}  /* 狭い幅でも、チェックはタイトルの横 */
.bulk{display:flex;flex-direction:column;align-items:flex-start;gap:var(--s2);margin-bottom:var(--s3)}  /* 1段目は選ぶ、2段目は選んだものへの操作 */
.bulk[hidden],.bulk .btn[hidden]{display:none}
.bsel{display:flex;flex-wrap:wrap;align-items:center;gap:var(--s2) var(--s3)}
.bulk label{display:inline-flex;align-items:center;gap:var(--s2);min-height:var(--control);cursor:pointer}
.bacts{display:flex;flex-wrap:wrap;align-items:center;gap:var(--s2)}
.bacts.none{visibility:hidden}  /* 選ぶまで出さない。高さは空けておく（選んだとたんに一覧が下がって、次のチェックを押し損ねないように） */
/* 「まとめる」は、状態を変える操作（閉じる・再オープン）と性質が違う（次の画面で新しい Issue を作る）ので、線と余白で分ける */
.bmg{display:inline-flex;align-items:center;gap:var(--s1);margin-left:var(--s2);padding-left:var(--s3);border-left:1px solid var(--border)}
.bulk label,.bacts{padding-left:var(--s3)}  /* 下のカードのチェックと、縦にそろえる */
@media (max-width:767px){.bmg{flex-basis:100%;margin-left:0;padding:var(--s2) 0 0;border-left:0;border-top:1px solid var(--border)}}  /* 狭い幅では折り返すので、縦線でなく横線で分ける */
/* 説明の吹き出し: アイコンの右上に重ねて出す（下の一覧を動かさない）。--shift は、はみ出すときに左へ寄せる量 */
.tipwrap{position:relative;display:inline-flex}
.tip{position:absolute;z-index:20;bottom:calc(100% + var(--s2));left:var(--shift,0px);width:max-content;max-width:min(280px,calc(100vw - 2 * var(--s3)));margin:0;padding:var(--s2) var(--s3);background:var(--inverse);color:var(--on-inverse);border-radius:var(--r-base);box-shadow:var(--shadow-float);font-size:12px;text-align:left;white-space:normal}
.tip::after{content:"";position:absolute;top:100%;left:calc(var(--s3) - var(--shift,0px));border:var(--s1) solid transparent;border-top-color:var(--inverse)}
.bulk .msg{align-self:stretch;margin:0}
.bulk .msg:empty{display:none}
.bttl{flex:1;min-width:0;display:flex;flex-direction:column;align-items:flex-start;gap:var(--s1)}
.bttl .bname{align-self:stretch;margin:0;display:flex;align-items:flex-start;gap:var(--s1)}
.bmeta{display:flex;align-items:center;flex-wrap:wrap;gap:var(--s1) var(--s2)}  /* 出どころのバッジと回数は、同じ行に並べる（.bttl は縦並びなので、ひとまとめにする） */
.bttl .moved{color:var(--text-2);font-size:12px}
.bttl .fold:not(.bare)+.bmeta,.bttl .fold:not(.bare)~.bfam,.bttl .fold:not(.bare)~.moved{margin-left:calc(var(--s4) + var(--s1) - 7px)}  /* 開閉の印のボタンの幅（左に7px 出したぶんを引く）を飛ばして、タイトルの文字の左端にそろえる */
.bttl .chev{margin:0}  /* 印はほかの開閉と同じ大きさ。左に出すのはボタンのほう（押せる幅 24px を保ったまま、印の線を、下の「要約」などの印と同じ位置にそろえる） */
.ctoggle{display:flex;align-items:center;gap:var(--s2);min-width:var(--s4);min-height:var(--control);margin-left:-7px;padding:0;border:0;background:none;color:inherit;font:inherit;text-align:left;cursor:pointer}
.ctoggle:not([aria-label]){flex:1;min-width:0}
/* 「よむ」のカードの見出しは、押す場所が3つ。左のチェック（.pick）／タイトルの帯（.tlink が帯ぜんぶに広がり、詳細のページへ）／右のサマリー Issue（.cissue）。どれも、ポインターを載せると、その場所だけに地色が付く。タイトルは、リンクの見た目（色・下線）にしない。
   開閉の印（.ctoggle）は、帯の上に重ねて、別に押せる */
.bhead .bttl:has(.tlink){position:relative;padding:var(--s1) var(--s2);margin:calc(-1 * var(--s1)) calc(-1 * var(--s2));border-radius:var(--r-base)}
.tlink{align-self:center;min-width:0;color:inherit;text-decoration:none}
.fold .tlink,.fold .tplain,.fold .ctoggle>span{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}  /* 長いタイトルは、幅に収まらないところから「…」にする（全文は、ポインターを載せたときに出る）。押す場所の重ね（::after）は、ここでは切られない */
.bname.fold{min-width:0}
/* 「よむ」は、広い幅（1024px 以上）で1行に2枚。3枚にはしない。開いたカードは、中身が読めるよう、1行ぜんぶを使う */
@media (min-width:1024px){
  #list:has(>.book .fold){display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:var(--s2);align-items:start}
  #list:has(>.book .fold)>.book{margin:0}
  #list:has(>.book .fold)>.book:has(.ctoggle[aria-expanded=true]),#list:has(>.book .fold)>:not(.book){grid-column:1/-1}
}
/* ポインターを載せて色が付く範囲（チェック・タイトルの帯・Issue）は、上下の高さと、カードの端からの余白（--s1）をそろえる */
.bhead:has(.pick) .pick,.bhead:has(.pick) .bttl:has(.tlink),.bhead:has(.pick) .cissue,.bhead:has(.pick) .cpin{align-self:stretch;margin-top:calc(var(--s1) - var(--s3));margin-bottom:calc(var(--s1) - var(--s3))}
.bhead .pick{margin-left:calc(var(--s1) - var(--s4));padding-left:calc(var(--s3) - var(--s1));width:calc(var(--s6) + var(--s1))}
.bhead:has(.pick) .bttl:has(.tlink){padding-top:calc(var(--s3) - var(--s1));padding-bottom:calc(var(--s3) - var(--s1))}
.bhead:has(.pick) .bttl:has(.tlink):last-child{margin-right:calc(var(--s1) - var(--s4))}
.bhead:has(.pick) .cissue,.bhead:has(.pick) .cpin:last-child{margin-right:calc(var(--s1) - var(--s4))}
@media (max-width:767px){.bhead:has(.pick) .cissue{margin-top:0;margin-bottom:0}.bhead .pick~.bttl:has(~.cpin):has(~.cissue){flex-basis:calc(100% - 2 * var(--s6))}}  /* 狭い幅では、Issue は下の段に折り返す */
.tlink::after{content:"";position:absolute;inset:0;border-radius:var(--r-base)}  /* 帯ぜんぶ（タイトル・出どころ・余白）を押せる場所にする */
.bhead .bttl:has(.tlink:hover){background:var(--subtle)}
.tlink:focus-visible{box-shadow:none}
.bhead .bttl:has(.tlink:focus-visible){box-shadow:0 0 0 1px var(--ring-gap),0 0 0 3px var(--link),0 0 0 4px var(--ring-gap)}  /* 見えるのは帯ぜんぶ（押せる場所と同じ） */
.bhead .bttl .ctoggle[aria-label]{position:relative;z-index:1;border-radius:var(--r-base)}
.bhead .bttl .ctoggle[aria-label]:hover{background:var(--subtle)}
.bhead .cissue{padding:0 var(--s2);margin-right:calc(-1 * var(--s3));border-radius:var(--r-base)}  /* Issue の右の余白は、左のチェックの余白（カードの端から --s3）と同じ。押せる場所の余白 --s2 のぶん、右へ出す */
.bhead .cissue:hover{background:var(--subtle)}
/* ピン止め（#216）。一覧の上の帯（.pinbar）と、カードの右端のボタン（.cpin）。色は、--accent-bg の上の文字・アイコンと、--surface の上のアイコン */
.cpin{flex:none;position:relative;display:inline-flex;align-items:center;justify-content:center;width:var(--s6);min-height:var(--s6);padding:0;border:0;border-radius:var(--r-base);background:none;color:var(--text-2);font:inherit;cursor:pointer}
.cpin:hover{background:var(--subtle)}
.cpin[aria-pressed=true]{color:var(--primary)}
.cpin[aria-pressed=true] svg.i,.pinhead svg.i,.pinrow>svg.i{fill:currentColor}
.cpin[aria-disabled=true]{cursor:not-allowed}
.cpin .tip{display:none;bottom:calc(100% + var(--s1));left:auto;right:0;pointer-events:none}
.cpin .tip::after{left:auto;right:var(--s3)}
.cpin:hover .tip,.cpin:focus-visible .tip{display:block}
.cpin.nohint .tip{display:none}
.pinbar{background:var(--accent-bg);border-radius:var(--r-card);padding:var(--s2) var(--s3);margin-bottom:var(--s3)}
.pinbar[hidden]{display:none}
.pinhead{display:flex;align-items:center;gap:var(--s2);margin:0;font-size:14px;font-weight:700;color:var(--text)}
.pinhead svg.i{color:var(--primary)}
.pinhead .pinn{margin-left:auto;font-weight:400}
.pinlist{list-style:none;margin:var(--s2) 0 0;padding:0;display:grid;grid-template-columns:minmax(0,1fr);gap:var(--s1) var(--s2)}
@media (min-width:1024px){.pinlist{grid-template-columns:repeat(2,minmax(0,1fr))}}
.pinrow{display:flex;align-items:center;gap:var(--s2);min-height:var(--control);padding:0 var(--s1) 0 var(--s2);background:var(--surface);border-radius:var(--r-base)}  /* 行は白地（カードと同じ）。帯の緑の上で、1行ずつ区別する */
.pinrow>svg.i{color:var(--primary);width:16px;height:16px}
.pinrow .pinttl{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--link);text-decoration:underline}
.pinrow .pinttl.plain{text-decoration:none}  /* リンクの無いタイトルも、文字は同じ緑。下線だけ付けない（押せると思わせない） */
.pinrow .iconbtn{width:var(--control);color:var(--text)}
.pinrow .iconbtn:hover{background:var(--subtle)}
.pinrow .iconbtn svg.i{width:16px;height:16px}
.pinmsg{display:flex;flex-wrap:wrap;align-items:center;gap:var(--s2);margin-bottom:var(--s3)}
.pinmsg:empty{display:none}
.ctoggle[aria-expanded=true] .chev{transform:rotate(90deg)}
.bbody{margin-top:var(--s3)}
.bbody[hidden]{display:none}
.detail{margin-top:var(--s3)}
.phase:first-child>.section-title{margin-top:0}  /* 1つ目のまとまりは、ページの説明のすぐ下に */
a.btn{text-decoration:none}
.deliver{margin-top:var(--s3);padding-top:var(--s3);border-top:1px solid var(--border-subtle)}
/* 見出し（成果物）→ 事実（合計・期限）→ zip のボタン → ファイル一覧を、同じ左端で縦に積む。
   ボタンは「成果物」の中身なので、見出しと横に並べず、見出しの下に入れる（見出しと同格に見せない） */
.deliver .dhead{display:flex;flex-direction:column;align-items:flex-start;gap:var(--s2)}
.dsum{display:flex;flex-direction:column;gap:var(--s1);min-width:0}
.dtitle{margin:0;font-size:14px}
.extlink{display:inline-flex;align-items:center;gap:var(--s1)}  /* 新しいタブで開くリンク: 文字のあとに、開く印（アイコン）を添える */
.extlink svg.i{width:16px;height:16px}
.dfacts{display:flex;flex-wrap:wrap;gap:var(--s1) var(--s4);margin:0;font-size:12px}  /* 合計と、期限（ローカルは完了の日）を、項目名と値の組で1行に */
.dfacts>div{display:flex;gap:0 var(--s2);min-width:0}
.dfacts dt{white-space:nowrap;color:var(--text-2)}
.dfacts dd{margin:0;min-width:0;font-variant-numeric:tabular-nums}
.dfacts .v{white-space:nowrap}
.dacts{display:flex;flex-wrap:wrap;gap:var(--s2)}
.deliver .dhead:has(.dacts)+.dfiles{margin-top:var(--s4)}  /* zip のボタンと、ファイル一覧の開閉の間を空け、押し間違えないようにする */
@media (hover:none) and (pointer:coarse){.dacts{display:none} .deliver .dhead:has(.dacts)+.dfiles{margin-top:var(--s2)}}  /* スマホ（指で操作する端末）では、zip を開きにくいので出さない。1件ずつの「開く」「ダウンロード」を使う。窓の幅ではなく端末の操作方法で見分ける（狭い PC の窓では出す） */
.dfiles{margin-top:var(--s2)}
.slist{list-style:none;margin:0;padding:0}
.sitem{padding:var(--s3) 0;border-top:1px solid var(--border-subtle);line-height:1.7;overflow-wrap:anywhere}
.stitle{margin:0 0 var(--s2);font-size:16px;line-height:1.5}  /* 見出しは、本文（14px）より一回り大きく。見出しと本文の間は詰め、章どうしの間は空ける（近接） */
.sitem p{margin:0 0 var(--s2);max-width:42em}  /* 段落の間を空け、1行を長くしすぎない */
.spoints{margin:var(--s2) 0 0;padding-left:var(--s4);max-width:42em}
.spoints li{margin:0 0 var(--s1)}
/* 要約の Markdown（GitHub の Issue と同じ記法。アラートは、左の太い線と見出しの言葉で種類を見分ける） */
.md ul,.md ol{margin:0 0 var(--s2);padding-left:var(--s4);max-width:42em}
.md li{margin:0 0 var(--s1)}
.md h5,.md h6{margin:var(--s3) 0 var(--s2);font-size:14px}
.md blockquote{margin:0 0 var(--s2);padding-left:var(--s3);border-left:4px solid var(--border);color:var(--text-2);max-width:42em}
.md blockquote p:last-child{margin-bottom:0}
.mfold{margin:0 0 var(--s2);max-width:42em;border:1px solid var(--border);border-radius:var(--r-base);padding:0 var(--s3)}
.mfold>summary{cursor:pointer;font-weight:700;padding:var(--s2) 0;color:var(--link)}
.mfold[open]>summary{border-bottom:1px solid var(--border-subtle);margin-bottom:var(--s2)}
.mfold>:last-child{margin-bottom:var(--s2)}
.mcode{overflow-x:auto;margin:0 0 var(--s2);padding:var(--s3);max-width:42em;border-radius:var(--r-base);background:var(--subtle);font-size:14px;line-height:1.5}  /* コードは折り返さず、枠の中で横にスクロール */
.mcode code{padding:0;background:none}
.mtable{overflow-x:auto;margin:0 0 var(--s2);max-width:100%}  /* 狭い幅では、表だけ横にスクロール */
.mtable table{border-collapse:collapse;font-size:14px}
.mtable th,.mtable td{border:1px solid var(--border);padding:var(--s1) var(--s2);text-align:left;vertical-align:top}
.mtable th{background:var(--subtle);font-weight:700;white-space:nowrap}
.malert{--ac:var(--text-2);margin:0 0 var(--s2);padding:var(--s2) var(--s3);border-left:4px solid var(--ac);background:var(--subtle);border-radius:0 var(--r-base) var(--r-base) 0;max-width:42em}
.malert p:last-child{margin-bottom:0}
.malert .malert-title{margin:0 0 var(--s1);font-weight:700;color:var(--ac)}
.malert-tip{--ac:var(--ok)} .malert-important{--ac:var(--link)} .malert-warning{--ac:var(--attn)} .malert-caution{--ac:var(--danger)}
.malert-warning{border-left-color:var(--attn-line)}
.rlinks{margin:0;padding-left:var(--s4)}
.rlinks li{margin:0 0 var(--s1)}
.dfiles>summary{cursor:pointer;list-style:none;display:flex;align-items:center;gap:var(--s2);font-weight:700;padding:var(--s1) 0;color:var(--link)}
.dlist{list-style:none;margin:var(--s2) 0 0;padding:0;display:grid;grid-template-columns:minmax(0,max-content) max-content max-content;justify-content:start;column-gap:var(--s3)}  /* 名前・大きさ・操作の3列。大きさと操作は、名前のすぐ右に並べる */
.dlist li{display:grid;grid-template-columns:subgrid;grid-column:1/-1;align-items:center;padding:var(--s2) 0;border-top:1px solid var(--border-subtle)}
.dlist li:first-child{border-top:0}
.dname{min-width:0;word-break:break-all}
.dsize{white-space:nowrap;font-size:12px;color:var(--text-2);font-variant-numeric:tabular-nums;justify-self:end}  /* 数字の列は右揃え */
.dacts2{display:inline-flex;gap:var(--s1)}  /* 開く・ダウンロードは、1つのまとまりとして隣どうしに */
.dacts2 .iconbtn{color:var(--link)}
.links{margin-top:var(--s3);padding-top:var(--s3);border-top:1px solid var(--border-subtle);color:var(--text-2)}


/* 動き（動きを減らす設定では止める） */
.empty.loading{background:none;box-shadow:none;padding:var(--s4) 0}  /* 読み込み中は、カードにしない（中身ができたら、その場でカードに置き換わる） */
.empty.blank{display:flex;flex-direction:column;align-items:center;gap:var(--s2);background:none;box-shadow:none;padding:var(--s5) 0}  /* 何も無いときは、カードにせず、アイコンと文言だけ */
.empty.blank svg.i{width:48px;height:48px;stroke-width:1.5}
.empty .spin{width:18px;height:18px;border-width:3px;vertical-align:-3px;margin-right:var(--s1)}
.spin{display:inline-block;width:10px;height:10px;border:2px solid currentColor;border-right-color:transparent;border-radius:50%;animation:spin .9s linear infinite}
.bar{height:2px;margin-top:var(--s3);overflow:hidden;background:var(--accent-bg)}
.bar::after{content:"";display:block;height:100%;width:30%;background:var(--link);animation:slide 1.4s ease-in-out infinite}
.bar.wait{background:repeating-linear-gradient(90deg,var(--text-2) 0 6px,transparent 6px 12px);animation:wait 2.4s ease-in-out infinite}  /* 順番待ち: 動いている帯（実線が走る）と違い、点線がゆっくり脈打つ（止まっているのではなく、待っている） */
.bar.wait::after{content:none}
@keyframes wait{0%,100%{opacity:.35}50%{opacity:.9}}
.qwhy{margin:var(--s1) 0 0}
.donegrid{display:grid;grid-template-columns:minmax(0,1fr);gap:var(--s2);margin-bottom:var(--s2)}  /* こたえるで完了を見届けるカード: 広い幅は2列（「よむ」と同じ並べ方） */
.donegrid>.book{margin:0}
@media (min-width:1024px){.donegrid{grid-template-columns:repeat(2,minmax(0,1fr))}}
.donerow{display:flex;align-items:center;gap:var(--s3)}  /* 印・名前・よむ を1段に */
.donerow .bname{flex:1;min-width:0;margin:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}  /* 長いタイトルは「…」にして、高さをそろえる */
.donerow .btn{flex:none}
.donemark{flex:none;display:inline-flex;align-items:center;gap:var(--s1);font-size:12px;font-weight:700}
.donemark svg.i{width:16px;height:16px;color:var(--link);stroke-width:3}
.book.run{position:relative}  /* 動いている・順番待ち: 左に名前、右に操作。狭い幅では、操作は下の段 */
.run .bhead{flex-wrap:nowrap}
.run .bhead .row{margin-top:0;justify-content:flex-end}
.run .bar{position:absolute;left:var(--r-card);right:var(--r-card);bottom:0;margin:0}
@media (max-width:767px){.run .bhead{flex-wrap:wrap}.run .bttl{flex-basis:100%}.run .bhead .row{justify-content:flex-start}}
@keyframes spin{to{transform:rotate(360deg)}}
@keyframes slide{0%{margin-left:-30%}100%{margin-left:100%}}
@media (prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important}}

/* 回答パネル（コメント → チェック → 作業開始OK → 保存） */
.pane{margin-top:var(--s4);padding-top:var(--s4);border-top:1px solid var(--border)}
.pane h4{font-size:14px;margin:0 0 var(--s2)}
.pane h4{margin-top:var(--s4)}
.pane .guide{margin-top:0}
.pane>.guide[hidden]+.ask[hidden]+.afold{margin-top:0}  /* 説明も質問も無いときは、見出しを線のすぐ下に（上の余白が二重にならない） */
.pane .afold{margin-top:var(--s4)}
.afold[hidden]{display:none}  /* 回答の欄。送り終えたら閉じて、状況だけ見えるようにする（開閉は、人が決められる） */
.afold>summary h4{margin:0}
.afold>summary .asent{font-weight:400}
.afold>.aguide{margin-top:var(--s2)}
/* 取りやめ: 元に戻せない操作なので、カードの最後に離して置く（主の操作の近くに並べない） */
.cancel{margin-top:var(--s4)}
.answer+.cancel{padding-top:var(--s3);border-top:1px solid var(--border-subtle)}
.cancel .row{margin-top:0}
.chint{margin-top:var(--s2)}
.ghrow{display:flex;flex-wrap:wrap;align-items:center;gap:var(--s2);margin-top:var(--s2);color:var(--text-2)}
.ask{margin-top:var(--s3);padding:var(--s3);border-radius:var(--r-base);border:1px solid var(--attn-line);background:var(--surface)}
.ask h4{margin-top:0}
.actions{margin-top:var(--s4);display:flex;flex-wrap:wrap;gap:var(--s2);align-items:center}
.actions .hint{flex-basis:100%}
.actions .remain{color:var(--text);font-weight:700}
.actions .remain:empty{display:none}
.thread{list-style:none;margin:var(--s2) 0 var(--s3);padding:var(--s2);display:flex;flex-direction:column;gap:var(--s2);position:relative;
  max-height:min(60vh,640px);overflow-y:auto;overscroll-behavior:contain;  /* チャットと同じく、長いやり取りは、この欄の中だけでスクロールする（返事の欄は近くに残る） */
  border:1px solid var(--border-subtle);border-radius:var(--r-card);background:var(--subtle)}
.thread:empty{display:none}
.thread>li.old{flex:none}
.thread>li.old>.dfiles{margin:0}
.thread .olds{list-style:none;margin:var(--s2) 0 0;padding:0;display:flex;flex-direction:column;gap:var(--s2)}
.thread>li:not(.old),.thread .olds>li{flex:none;padding:var(--s2) var(--s3);border-radius:var(--r-base);overflow-wrap:anywhere;line-height:1.7;border:1px solid var(--border-subtle);background:var(--surface)}
.thread>li.claude,.thread .olds>li.claude{background:var(--attn-bg);border-color:var(--attn-line)}
.thread .w{display:block;font-size:12px;font-weight:700;color:var(--text-2);margin-bottom:var(--s1)}
.thread li.claude .w{color:var(--attn)}
.thread .md p{margin:0 0 var(--s2)}
.thread .md h3,.thread .md h4{margin:var(--s3) 0 var(--s2);font-size:14px}
.thread .md>:first-child{margin-top:0}
.thread .md>:last-child{margin-bottom:0}
.thread .mtable table{background:var(--surface)}
.flabel{display:block;font-size:12px;font-weight:700;margin-top:var(--s2)}
/* 入力欄の焦点の輪は、外側に広げず、枠線の内側に重ねる（下の説明文に被らない） */
textarea:focus-visible,input[type=url]:focus-visible,input[type=text]:focus-visible,input[type=search]:focus-visible{box-shadow:inset 0 0 0 1px var(--link);border-color:var(--link);border-radius:var(--r-base);outline:2px solid transparent}  /* 強制カラーでは、透明の outline が見える */
textarea+.hint{margin-top:var(--s2)}
textarea{margin-bottom:0}
textarea{display:block;width:100%;min-height:5em;margin-top:var(--s1);font:inherit;padding:var(--s2);border-radius:var(--r-base);border:1px solid var(--input-line);background:var(--surface);color:var(--text)}
.form{margin-top:var(--s2);border:1px solid var(--border-subtle);border-radius:var(--r-base);padding:0 var(--s3) var(--s2)}
.fgroup{font-size:16px;margin:var(--s4) calc(-1 * var(--s3)) var(--s1);padding:var(--s2) var(--s3);background:var(--subtle);border-top:1px solid var(--border-subtle)}
.form .fgroup:first-child{margin-top:0;border-top:0;border-radius:var(--r-base) var(--r-base) 0 0}
.fsub{font-size:16px;font-weight:700;color:var(--text);margin:var(--s4) 0 var(--s1)}  /* 設問の見出しは、選択肢（14px・標準の太さ・薄め）より一回り大きく、目立たせる。上は空け、選択肢には近づける */
.fgroup+.fsub{margin-top:var(--s3)}
.fchk{display:flex;gap:var(--s2);align-items:flex-start;padding:var(--s1) 0;cursor:pointer}
.notehead{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:var(--s2);margin-top:var(--s3)}
.notehead .flabel{margin:0}
.fchk.vchg{background:var(--accent-bg);border-radius:4px;padding-left:var(--s1);padding-right:var(--s1)}
.fchk>span{color:var(--text-2)}  /* 選択肢は、見出しより軽く。選んだものだけ、濃くする */
.fchk input:checked+span{color:var(--text)}
.fchk input{flex:none;width:16px;height:16px;margin:2px 0 0;accent-color:var(--link)}
/* 「分け方を変えたい」は、章や読み方の選択とは別のもの（回答の道を切り替える）。余白で離し、チェックではなくスイッチにする。オンの間は、後ろの設問を出さない */
.fswitch{align-items:center;margin-top:var(--s4);padding:var(--s1) 0;font-weight:700}
.fswitch>span,.fswitch input:checked+span{color:var(--text)}
.fswitch input{appearance:none;width:36px;height:20px;margin:0;border:1px solid var(--input-line);border-radius:999px;background:radial-gradient(circle closest-side,var(--input-line) 70%,transparent 75%) left center/18px 18px no-repeat var(--surface);cursor:pointer}
.fswitch input:checked{border-color:var(--link);background:radial-gradient(circle closest-side,var(--surface) 70%,transparent 75%) right center/18px 18px no-repeat var(--link)}
.fswitch input:disabled{opacity:.5;cursor:not-allowed}
.form:has(.fswitch input:checked) .fswitch~*{display:none}
.fchild{font-size:12px;color:var(--text-2);padding-left:calc(16px + var(--s2))}  /* チェックボックス（16px）と間隔のぶん下げ、選択肢の文字の左端にそろえる */
.fchild::before{content:"・"}
.miss[hidden]{display:none}
.transbox{flex-basis:100%}  /* 確定ボタンのすぐ上の「全文の和訳も作る」 */
.transbox[hidden]{display:none}
.transbox .fswitch{width:fit-content;margin-top:0}
.transbox .hint{margin:0}
.src{flex:none;display:inline-flex;align-items:center;height:20px;padding:0 var(--s2);border-radius:999px;font-size:12px;font-weight:700;color:var(--text-2);border:1px solid var(--border-subtle);background:var(--subtle)}  /* 出どころのバッジ。色は下の .src-* */
.vis{flex:none;display:inline-flex;align-items:center;gap:var(--s1);height:20px;font-size:12px;color:var(--text-2)}  /* 詳細を開いた回数。出どころのバッジの右 */
.vis svg.i,.fam svg.i{width:16px;height:16px}
.fam{position:relative;z-index:1;flex:none;display:inline-flex;align-items:center;gap:var(--s1);height:20px;font-size:12px;color:var(--text-2)}  /* つながり（親・続き）。バッジと回数の間 */
.src-pdf{color:var(--k-pdf);background:var(--k-pdf-bg);border-color:currentColor}
.src-url{color:var(--k-url);background:var(--k-url-bg);border-color:currentColor}
.src-video{color:var(--k-video);background:var(--k-video-bg);border-color:currentColor}
.src-text{color:var(--k-text);background:var(--k-text-bg);border-color:currentColor}
.rec,.miss{display:inline-flex;align-items:center;height:20px;margin-left:var(--s1);padding:0 var(--s2);border-radius:999px;font-size:12px;font-weight:700;color:var(--attn);border:1px solid var(--attn-line);background:var(--attn-bg)}
.rec{color:var(--link);border-color:var(--link);background:var(--accent-bg)}  /* 「推奨」（提案）は緑、「未回答」（要対応）は琥珀。同じ色にしない */

/* わたす */
.urlform{margin-top:var(--s3)}
.urlform label{display:block;font-weight:700;margin-top:var(--s2)}
.urlrow[hidden]{display:none}
#pane-text .drop{display:flex;min-height:72px;margin-top:var(--s4)}  /* .urlform label の block を上書きして、2行を中央に積む */
#pane-text textarea:disabled{background:var(--section);opacity:.5;cursor:not-allowed}
#pane-text label[for=textname]{margin-top:var(--s4)}
.hint.over{color:var(--danger);font-weight:700}
.refbox label:not(.fchk){display:block;font-weight:700;margin-top:var(--s2)}
.urlbad:empty,.urlfail:empty{margin:0}  /* 誤りが無いときは、場所を取らない（読み上げのため、要素は残す） */
.hint.over:empty{display:none}
.srcurls{margin:var(--s2) 0;padding-left:var(--s4);overflow-wrap:anywhere}
.urlfilebox{margin-bottom:var(--s4)}
.urlform .fswitch{display:flex;width:fit-content;margin-top:0}  /* .urlform label の block を上書き。押せる範囲は、スイッチと文字だけ */
.urlfilebox .drop{min-height:72px;margin-top:var(--s2)}
.urlfilebox .ulist{margin:var(--s1) 0 0;padding-left:var(--s4);color:var(--text-2)}
/* 「この URL を消す」は、組の見出しの右端に置く。下の「URLを1つ追加」の近くに置くと、続けて押すときに間違えるため */
.urlhead{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:var(--s2)}
.urlform .urlhead label{margin-top:0}
.urlrow~.urlrow{margin-top:var(--s4)}  /* 組と組のあいだは、組の中（ラベルと入力欄）より広く空ける */
.urlform .urlmerge{display:flex;width:fit-content;align-items:center;gap:var(--s2);margin-top:var(--s4);font-weight:400}  /* .urlform label の block を上書き。チェックと文字の間を空け、上下中央にそろえる。width:fit-content で、押せる範囲を、チェックと文字のまわりだけにする（行全体にしない） */
.urlform .urlmerge input{margin:0}
input[type=url],input[type=text],input[type=search]{display:block;width:100%;margin-top:var(--s1);font:inherit;padding:var(--s2);border-radius:var(--r-base);border:1px solid var(--input-line);background:var(--surface);color:var(--text)}
.drop{display:flex;flex-direction:column;align-items:center;justify-content:center;min-height:120px;text-align:center;padding:var(--s4) var(--s3);border:1px dashed var(--input-line);border-radius:var(--r-base);cursor:pointer;background:var(--subtle);font-weight:400;color:var(--link)}
.drop:hover,.drop.over{background:var(--accent-bg);border-color:var(--primary-pressed)}
.drop:focus-within{box-shadow:0 0 0 1px var(--ring-gap),0 0 0 3px var(--link),0 0 0 4px var(--ring-gap)}
.drop+.hint{margin-top:var(--s2)}
.drop .d{font-weight:400;color:var(--text-2);font-size:12px;margin-top:var(--s1)}
.warnbox{margin-top:var(--s3);padding:var(--s3);border-radius:var(--r-base);background:var(--attn-bg);border:1px solid var(--attn-line)}
.dlg{margin:auto;width:min(34rem,calc(100vw - 2*var(--s4)));padding:var(--s4);border:1px solid var(--attn-line);border-radius:var(--r-base);background:var(--surface);color:var(--text)}
.dlg::backdrop{background:rgb(0 0 0/.5)}
.dlg h2{display:flex;gap:var(--s2);align-items:flex-start;font-size:14px;color:var(--attn)}
.dlg p{white-space:pre-line;margin:var(--s3) 0}
.dlg .row{justify-content:flex-end}
.warnbox h2{font-size:14px;color:var(--attn)}
.warnbox p{white-space:pre-wrap;margin-top:var(--s2)}
.staged{margin-top:var(--s3)}
#parentbox,#linkbox{margin-bottom:var(--s4)}  /* 「続き」「つなぐ」の案内と、下の「取り込み方」の間は、まとまりの間隔（--s4）あける */
#parentbox .hint,#linkbox .hint{margin-top:var(--s1)}
.stagedlist{list-style:none;margin:var(--s1) 0 0;padding:0}
.stagedlist li{display:flex;gap:var(--s3);padding:var(--s1) 0;border-top:1px solid var(--border-subtle)}
.nextstep{margin-top:var(--s3)}  /* いま必要な次の一歩だけを、1行で。無いときは出さない */
.nextstep:empty{display:none}

/* トップ（メニュー）の見出し。背景はトークンの inverse、名前の大きさはトークンの display（50px）を上限にする */
.hero{color:var(--text);padding:var(--s4) 0 var(--s5)}  /* カードにしない: ホームのまとまりはこれ1つで、区切る相手が無い */
@media (max-width:767px){.hero{padding:var(--s3) 0 var(--s4)}}
.hero .net{display:block;width:100%;max-width:880px;height:auto;margin:0 auto}
.hero .net .ln{stroke:var(--border);stroke-width:2;fill:none}
.hero .net .dt{fill:var(--link)}
.hero .net .wt{fill:var(--surface);stroke:var(--border);stroke-width:1.5}
.hero .net .wi{stroke:var(--text);fill:none;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.hero .net .ci{stroke:#1E3932;fill:none;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.hero .net .hi{stroke:#fff;fill:none;stroke-width:3;stroke-linecap:round;stroke-linejoin:round}
@media (prefers-reduced-motion:no-preference){.hero .net .fl{animation:fl 6s ease-in-out infinite}.hero .net .fl.b{animation-delay:-2s}.hero .net .fl.c{animation-delay:-4s}}
@keyframes fl{0%,100%{transform:translateY(0)}50%{transform:translateY(-6px)}}
.hero h1{font-size:clamp(20px,5.5vw,56px);line-height:1.2;letter-spacing:-0.02em;margin:var(--s2) 0 var(--s3)}  /* 例外: トップの名前だけは、トークンの display を上限に大きくする */
/* 手順: 枠で囲まず、番号の丸だけ。幅によらず縦1列で、番号の位置（先頭）を左端に揃える */
.hero .flow{list-style:none;counter-reset:f;display:grid;justify-content:start;justify-items:start;gap:var(--s3);margin:var(--s4) 0 0;padding:0}
.hero .flow>li{counter-increment:f;display:grid;grid-template-columns:24px 1fr;column-gap:var(--s2);color:var(--text);font-size:14px}
.hero .flow>li::before{content:counter(f);grid-row:1 / span 3;display:inline-flex;align-items:center;justify-content:center;width:24px;height:24px;border-radius:50%;background:var(--primary);color:var(--on-primary);font-size:12px;font-weight:700}
.hero .flow>li>*{grid-column:2}
.hero .flow strong{line-height:24px}
.hero dl{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:var(--s3) var(--s4);margin:var(--s5) 0 0;padding-top:var(--s4);border-top:1px solid var(--border-subtle)}
.hero .cta{margin-top:var(--s4)}
.hero .cta .btn{height:44px;padding:0 var(--s4);font-size:16px}  /* 画面で一番の操作なので、ほかのボタンより一回り大きく（高さは指で押しやすい 44px） */
.hero dt{font-size:16px;font-weight:700;color:var(--text);margin-bottom:var(--s1)}
.hero dd{margin:0}
/* 色の見出し: ラベルの列と説明の列に分け、どちらも左で先頭を揃える */
.legend{list-style:none;margin:var(--s2) 0 0;padding:0;display:grid;grid-template-columns:max-content 1fr;gap:var(--s2) var(--s3)}
.legend li{display:grid;grid-column:1 / -1;grid-template-columns:subgrid;align-items:start}
.legend mark{justify-self:start;white-space:nowrap;padding:0 var(--s2);border-radius:4px;color:#1E3932;font-weight:700}

/* フッター */
footer{max-width:1120px;margin:0 auto;padding:var(--s3) var(--s4) var(--s5);border-top:1px solid var(--border);color:var(--text-2);font-size:12px;display:flex;flex-wrap:wrap;gap:var(--s2) var(--s4);align-items:center;justify-content:space-between}
footer:has(#monerr[hidden]){display:none}  /* 出すものが無いときは、線と余白だけを残さない */
/* 設定（歯車）: めったに触らないもの（テーマ・通知）は、見出し帯の歯車の下に開くパネルにまとめる */
.gear{position:relative}
.gear .dot{position:absolute;top:var(--s1);right:var(--s1);width:var(--s2);height:var(--s2);border-radius:50%;background:var(--attn-line)}  /* 通知が未設定の印 */
.gear .dot[hidden]{display:none}
.setpanel{position:fixed;inset:auto;top:56px;right:max(var(--s3),calc((100% - 1120px)/2 + var(--s4)));margin:0;width:min(320px,calc(100% - 2 * var(--s3)));padding:var(--s3);border:1px solid var(--border);border-radius:var(--r-card);background:var(--surface);color:var(--text);box-shadow:var(--shadow-float)}
.settitle{font-size:16px;font-weight:700}
.setrow{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:var(--s2) var(--s3);min-height:var(--control);margin-top:var(--s3)}
.theme[aria-disabled=true]{opacity:.5;cursor:not-allowed}
#notify-hint{margin-top:var(--s1)}

/* 強制カラー（Windows のハイコントラスト） */
@media (forced-colors:active){
.book,.btn,.cardbox,.mblock{border:1px solid CanvasText}
.theme[aria-checked=false] .sun,.theme[aria-checked=true] .moon{forced-color-adjust:none;background:Highlight;color:HighlightText}
.gear .dot{forced-color-adjust:none;background:Highlight}
.fswitch input{appearance:auto;width:16px;height:16px}  /* 描いたスイッチは状態が見えなくなるので、標準のチェックボックスに戻す */
:focus-visible{outline:2px solid Highlight}
}
""".replace("DARKVARS", DARK_VARS)

ICON_NAV = {
    "/new": '<svg class="i navi" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 16V4M7 9l5-5 5 5M4 16v4h16v-4"/></svg>',
    "/progress": '<svg class="i navi" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 4.5H6V21h12V4.5h-3M9 3h6v3H9zM8.5 11.5l1.5 1.5 2.5-2.5M14 12h2M8.5 17h7"/></svg>',
    "/library": '<svg class="i navi" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 6c-2-1.5-5-2-8-2v14c3 0 6 .5 8 2 2-1.5 5-2 8-2V4c-3 0-6 .5-8 2zM12 6v14"/></svg>',
}
ICON_MENU = '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h16"/></svg>'
ICON_CLOSE = '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>'

ICON_GEAR = (
    '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="3"/>'
    '<path d="M10.3 3h3.4l.5 2.6 1.7 1 2.5-.9 1.7 3-2 1.7v2l2 1.7-1.7 3-2.5-.9-1.7 1-.5 2.6h-3.4l-.5-2.6-1.7-1-2.5.9-1.7-3 2-1.7v-2l-2-1.7 1.7-3 2.5.9 1.7-1z"/></svg>'
)
ICON_BELL = '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M18 16V11a6 6 0 00-12 0v5l-1.5 2h15zM10 21h4"/></svg>'
ICON_BELL_OFF = ICON_BELL.replace("</svg>", '<path d="M4 4l16 16"/></svg>')
# 一覧の「今すぐ更新」: 時計回りの矢印だけのボタン（名前は、読み上げとツールチップに残す）
UPDATE_BUTTON = (
    '<button id="updnow" class="iconbtn" type="button" aria-label="今すぐ更新" title="今すぐ更新">'
    '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M20 12a8 8 0 11-2.34-5.66L20 8.5"/><path d="M20 4v4.5h-4.5"/></svg></button>'
)
ICON_SUN = '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M5.6 18.4L7 17M17 7l1.4-1.4"/></svg>'
ICON_MOON = (
    '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M20 14.5A8 8 0 019.5 4a8 8 0 1010.5 10.5z"/></svg>'
)

NAV = [
    ("/new", "わたす"),
    ("/progress", "こたえる"),
    ("/library", "よむ"),
]

# 保存したテーマを、描画の前に反映する（ちらつき防止）。無ければ OS の設定に従う
THEME_INIT = "try{var t=localStorage.getItem('theme');if(t==='light'||t==='dark')document.documentElement.dataset.theme=t}catch(e){}"

JS_COMMON = """
const $=s=>document.querySelector(s), esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const ICON_CHECK='<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>';
const ICON_INFO='<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>';
const ICON_ALERT='<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3.5l9.5 16.5h-19z"/><path d="M12 10v4.5M12 17.5v.01"/></svg>';
const GROUPS={
  new:['取り込み中','変換できません','分け方の案を作成中'],
  progress:['回答待ち','質問あり','順番待ち','分け方を確認中','作業中','参考文献を確認中','中断','仕上げ中','未着手'],
  library:['完了']};
// ライト／ダークの切り替え（保存した選択が無ければ、OS の設定に従う）
(function(){
  const b=$('#theme'), mq=matchMedia('(prefers-color-scheme:dark)');
  const dark=()=>{const t=document.documentElement.dataset.theme; return t?t==='dark':mq.matches;};
  const sync=()=>b.setAttribute('aria-checked',dark());
  b.onclick=()=>{const t=dark()?'light':'dark'; document.documentElement.dataset.theme=t; try{localStorage.setItem('theme',t);}catch(e){} sync();};
  mq.addEventListener('change',sync); sync();
})();
// 通信は、必ず成功・失敗・時間切れのどれかに行き着かせる。JSON でない応答（ログインの画面・502 など）も失敗にする。
// 失敗は、人が分かる言葉の Error にして投げる（例外の文字をそのまま画面に出さない）。中止（AbortError）だけは、そのまま投げる
let FRESH='';  // 取り直した合言葉。サーバーが立ち上がり直すと、開いたままの画面の TOKEN は使えなくなる
async function freshToken(){  // このページを取り直して、いまの合言葉を読む（同じオリジンからしか読めない）。取れなければ空
  try{return ((await (await fetch(location.href,{cache:'no-store',signal:AbortSignal.timeout(10000)})).text()).match(/const TOKEN="([^"]+)"/)||[])[1]||'';}
  catch(e){console.warn(e); return '';}
}
async function getJSON(url,opt={}){
  if(FRESH&&opt.headers&&opt.headers['X-Token']) opt={...opt,headers:{...opt.headers,'X-Token':FRESH}};
  const t=AbortSignal.timeout(opt.timeout||20000), signal=opt.signal?AbortSignal.any([opt.signal,t]):t;
  let r;
  try{r=await fetch(url,{...opt,signal});}
  catch(e){if(e.name==='AbortError'&&!t.aborted) throw e; console.warn(url,e); throw new Error(t.aborted||e.name==='TimeoutError'?'時間がかかりすぎました':'サーバーにつながりませんでした');}
  let j;
  try{j=await r.json();}
  catch(e){console.warn(url,r.status,e); throw Object.assign(new Error(r.status===401||r.status===403?'ログインの期限が切れた可能性があります。画面を開き直してください':'サーバーから正しい応答がありませんでした'),{fatal:r.status===401||r.status===403});}
  if(r.status===403&&!j.ok&&!opt.retried&&opt.headers&&opt.headers['X-Token']){  // 断られた書き込みは何もしていないので、合言葉を取り直して、1回だけ送り直せる
    const token=await freshToken();
    if(token&&token!==opt.headers['X-Token']){FRESH=token; return getJSON(url,{...opt,retried:true});}
  }
  if(r.status===403&&!j.ok) j.fatal=true;  // 合言葉の期限切れなど。やり直しても直らない
  j.httpStatus=r.status; return j;
}
const why=e=>e&&e.message?e.message:'原因が分かりません';
async function post(url,obj,timeout=60000,opt){  // 画面からの書き込み。合言葉（TOKEN）を付ける。Issue の読み書きを含むので、待つのは長め
  return getJSON(url,{method:'POST',headers:{'Content-Type':'application/json','X-Token':TOKEN},body:JSON.stringify(obj||{}),timeout,...opt});
}
const md=t=>String(t).split('`').map((p,i)=>i%2?'<code>'+esc(p)+'</code>':esc(p)).join('').replace(' ← 推奨',' <span class="rec">推奨</span>');
const key=s=>'k'+[...String(s)].map(c=>c.codePointAt(0).toString(36)).join('-');  // 名前から、HTML の id に使える文字列
const ICON_TOCLOSE='<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M8 12.5l3 3 5-6"/></svg>';
const ICON_TOOPEN='<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M20.5 12a8.5 8.5 0 1 1-2.6-6.1"/><path d="M19 2.5v4h-4"/><path d="M12 12v.01"/></svg>';
const ICON_SUB='<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 8v8M8 12h8"/></svg>';  // 丸に＋（サブIssueを足す）
const ICON_LINK='<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1 1"/><path d="M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1-1"/></svg>';  // 鎖（つながりの印）
const ICON_NOTE='<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h16v11H9l-5 4z"/></svg>';  // 吹き出し（チャットで残したコメントの印）
const ICON_EYE='<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>';  // 目（見た回数の印）
const ICON_PIN='<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 3.5h6l-.8 5.5 3 3.2V14H6.8v-1.8L9.8 9zM12 14v6.5"/></svg>';  // ピン（線だけ。付いているときは、CSS で塗る）
const MAXPIN=5;
const ICON_X='<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>';
// 右下に出して、10秒で消える知らせ。マウスやキーボードが載っている間は消さない。「×」でも閉じられる。title は1行、items は箇条書き、notes は補足（行ごと）。link は {url,text,label}（新しいタブで開く）。戻り値は、知らせを閉じる関数
function toast(title,items,notes,link){
  const box=$('#toasts'); if(!box) return;
  const el=document.createElement('div'); el.className='toast';
  el.innerHTML=`<div class="tbody"><p class="ttl">${esc(title)}</p>${items&&items.length?`<ul>${items.map(x=>`<li>${esc(x)}</li>`).join('')}</ul>`:''}${(notes||[]).map(n=>`<p class="tnote">${esc(n)}</p>`).join('')}${link?`<p><a class="extlink" href="${esc(link.url)}" target="_blank" rel="noopener noreferrer" aria-label="${esc(link.label)}">${esc(link.text)}${ICON_OPEN}</a></p>`:''}</div><button class="iconbtn" type="button" aria-label="お知らせを閉じる">${ICON_X}</button>`;
  let timer; const stop=()=>clearTimeout(timer), close=()=>{stop(); el.remove();}, arm=()=>{stop(); timer=setTimeout(close,10000);};
  el.addEventListener('mouseenter',stop); el.addEventListener('mouseleave',arm); el.addEventListener('focusin',stop); el.addEventListener('focusout',arm);
  el.querySelector('.iconbtn').onclick=close;
  box.append(el); arm();
  return close;
}
const ISSUE_VERB={closed:'閉じました',open:'再オープンしました'};
// サマリー Issue を閉じる・再オープンする。成功は右下のお知らせに出し、失敗だけを box に残す（閉じるのは、逆のボタンで戻せるので、確認は挟まない）。
// お知らせには、フォーカスを移さない。押したボタンが消えてフォーカスを失ったときだけ、back() の要素に移す
let closeIssueToast=null;  // 前の操作の知らせは、次の操作で消す
let STATEBUSY=false;  // 閉じる・再オープンの実行中。この間は、ほかの操作を押せなくする（詳細のページへのリンクは、使える）
async function setIssueState(names,state,box,after,back){
  if(STATEBUSY) return null;
  if(closeIssueToast){closeIssueToast(); closeIssueToast=null;}
  const refocus=()=>{const a=document.activeElement, el=back(); if(el&&(!a||a===document.body||!a.getClientRects().length)) el.focus();};
  say(box,'info',state==='closed'?'Issueを閉じています…':'Issueを再オープンしています…');
  let j;
  STATEBUSY=true; syncPick();
  const done=()=>{STATEBUSY=false; syncPick();};
  // keepalive: 詳細のページなどへ移っても、送った操作は途中で打ち切らない
  try{j=await post('/api/issue-state',{names,state},180000,{keepalive:true}); if(!j.ok) throw new Error(j.error||'失敗しました');}
  catch(e){
    done();
    say(box,'err',`${state==='closed'?'閉じられません':'再オープンできません'}でした（${why(e)}）。少し待って、もう一度押してください。`); refocus(); return null;
  }
  try{await after(j.done);}finally{done();}
  const n=j.done.length, bad=j.failed.length;
  say(box,bad?'err':'',bad?`${bad}件は変えられませんでした。少し待って、もう一度押してください。`:'');
  if(n) closeIssueToast=toast(`${n}件のIssueを${ISSUE_VERB[state]}`);
  refocus();
  return j;
}
function say(el,kind,text){el.classList.remove('ok','err','info'); if(kind) el.classList.add(kind); el.textContent=text; el.dataset.wait=text.includes('質問の用意ができると')?'1':'';}  // role=status の欄に、結果を出す（ほかのクラスは残す）
const ASK_NOTES=['質問の用意ができると、上の「こたえる」に件数が出ます（数分かかります）。'];  // 受け付けの知らせの、共通の1文
const mergedDone=n=>'1件を受け付けました（'+n+'つの URL を1つにまとめる）';  // まとめたときは、見出しと名前だけ
function sayDone(el,title,names,notes){  // 受け付けの知らせ。1つの長い文にせず、見出し・一覧・このあとの流れに分ける（名前は textContent で入れる）
  const node=(tag,text)=>{const x=document.createElement(tag); if(text) x.textContent=text; return x;};
  const body=node('div'); body.className='done-body'; body.append(node('strong',title));
  if(names.length){const ul=node('ul'); ul.append(...names.map(n=>node('li',n))); body.append(ul);}
  body.append(...notes.map(t=>node('p',t)));
  say(el,'ok',''); el.append(body); el.dataset.wait='1';
}
const ASK=['回答待ち','質問あり','順番待ち','分け方を確認中'];
const MY_TURN=['回答待ち','質問あり'];  // あなたの答えを待っているもの（ナビの件数と通知は、これを数える）
const WORKING=['順番待ち','作業中','仕上げ中','参考文献を確認中','中断'];  // 回答を送ったあとのもの。「こたえる」では「作業中」にまとめ、カードは小さくする
const IN_WORK=['作業中','仕上げ中','参考文献を確認中'];  // 動いている間は、進みのバーだけで伝える
const CONFIRM_MS=8000;  // 2回押しの確認の待ち時間（「中断」も「取りやめる」も同じ）
const ICON_ARROW='<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6"/></svg>';
const ICON_CHEV='<svg class="i chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 5.5l7 6.5-7 6.5"/></svg>';
const KINDJP={import:'取り込み',change:'分け方の確認',work:'作業'};
function usageLine(b){  // Claude の使用量（取り込み・作業の合計）。完了したときに、すぐ分かるように
  const u=b.usage; if(!u) return '';
  const dur=s=>s>=3600?Math.floor(s/3600)+'時間'+Math.round(s%3600/60)+'分':s>=60?Math.floor(s/60)+'分'+(s%60)+'秒':s+'秒';
  const t=dur(u.seconds);
  const runs=Object.entries(u.runs).map(([k,v])=>(KINDJP[k]||k)+' '+dur((u.seconds_by_kind||{})[k]||0)+(v>1?'（'+v+'回）':'')).join('・');
  const items=[`所要時間: ${t}（${runs}）`];
  if(u.cost_usd>0) items.push('費用: 約$'+u.cost_usd.toFixed(2)+'（換算した目安です。サブスクリプションなら、請求はありません）');
  if(u.partial) items.push('途中で止まった分は概算です');
  const id=key(b.name)+'-use';  // 閉じている間は見出しだけの1行（補足なので、数字は開いた中に）。開閉は、描き直しても保つ
  return `<div class="mblock use"><details class="usage" data-fo="${id}"${FOPEN[id]?' open':''}><summary>${ICON_CHEV}<span class="ttl">Claude の利用費の目安</span></summary><ul class="ulist">${items.map(x=>`<li>${esc(x)}</li>`).join('')}</ul></details></div>`;
}
const ICON_DOWNLOAD='<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v11"/><path d="M7.5 11l4.5 4.5 4.5-4.5"/><path d="M5 19.5h14"/></svg>';
const ICON_OPEN='<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M14 4.5h5.5V10"/><path d="M19.5 4.5L11 13"/><path d="M18 14v5.5H4.5V6H10"/></svg>';  // 新しいタブで開く
const fmtSize=n=>n>=1048576?(n/1048576).toFixed(1)+' MB':n>=1024?Math.round(n/1024)+' KB':n+' B';
const fmtDay=iso=>new Date(iso).toLocaleDateString('ja-JP',{month:'long',day:'numeric'});
const fmtTime=iso=>new Date(iso).toLocaleString('ja-JP',{month:'long',day:'numeric',hour:'2-digit',minute:'2-digit'});  // 例: 11月27日 20:00
const FOPEN={};  // 人が開閉したものの記録
document.addEventListener('toggle',e=>{const d=e.target; if(d.dataset&&d.dataset.fo) FOPEN[d.dataset.fo]=d.open;},true);
function files(b){  // 仕上がりのマーカー付き PDF のダウンロード（まとめて zip・1件ずつ・いつまで取れるか）
  if(b.output==='issue') return '';  // 「サマリーIssueのみ」: PDF は無い。成果のサマリー Issue へのリンクは、カードの見出しの行にある
  if(!b.files||!b.files.length)  // 保存期間のある環境で、完了なのに1件も無いときは、欄ごと黙って消さず、理由を書く
    return b.label==='完了'&&b.retention_days?`<div class="mblock notice">${ICON_ALERT}<p>マーカー付きPDFは、保存期間を過ぎたため削除されました。必要なら、「わたす」から、もう一度送ってください。</p></div>`:'';
  const id=key(b.name)+'-dl', total=b.files.reduce((s,f)=>s+f.size,0);
  const facts=[['合計',`<span class="v">${fmtSize(total)}</span>`]];  // 事実は1か所に、項目名と値の組で
  // 自動で消えるとき（クラウド）は期限だけ。完了の日は期限から分かり、「何日後に消えるか」はページの説明に1回だけ書く。消えないとき（ローカル）は完了の日
  if(b.expires_at) facts.push(['ダウンロード期限',`<span class="v">${esc(fmtTime(b.expires_at))}</span>`]);
  else if(b.done_at) facts.push(['完了',`<span class="v">${esc(fmtDay(b.done_at))}</span>`]);
  const dl=`<dl class="dfacts">${facts.map(([k,v])=>`<div><dt>${k}</dt><dd>${v}</dd></div>`).join('')}</dl>`;
  const zip=b.zip?`<a class="btn primary" href="${esc(b.zip.url)}" download>${ICON_DOWNLOAD}まとめてダウンロード（zip）</a>`:'';
  const rows=b.files.map(f=>`<li><span class="dname">${esc(f.name)}</span><span class="dsize">${fmtSize(f.size)}</span><span class="dacts2">`
    +`<a class="iconbtn" href="${esc(f.url)}?inline=1" target="_blank" rel="noopener" aria-label="${esc(f.name)} を開く（新しいタブ）" title="開く（新しいタブ）">${ICON_OPEN}</a>`
    +`<a class="iconbtn" href="${esc(f.url)}" download aria-label="${esc(f.name)} をダウンロード" title="ダウンロード">${ICON_DOWNLOAD}</a></span></li>`).join('');
  const open=(FOPEN[id]!==undefined?FOPEN[id]:!!b.latest)?' open':'';  // いちばん新しい完了だけ開く。ほかは閉じる（人が開閉したら、描き直しても保つ）
  return `<section class="deliver" aria-labelledby="${id}"><div class="dhead"><div class="dsum"><h3 class="dtitle" id="${id}">成果物</h3>${dl}</div>${zip?`<div class="dacts">${zip}</div>`:''}</div>
    <details class="dfiles" data-fo="${id}"${open}><summary>${ICON_CHEV}ファイル一覧（${b.files.length}件）</summary><ul class="dlist" aria-label="マーカー付きPDF">${rows}</ul></details></section>`;
}
function references(b,h='h4'){  // 章ごとの参考文献（確認できたリンクだけ。Issue のコメントと同じもの）。h は章の見出しの段（置く場所に合わせる）
  if(!b.references||!b.references.length) return '';
  const id=key(b.name)+'-rf', open=FOPEN[id]?' open':'';
  const total=b.references.reduce((n,x)=>n+x.links.length,0);
  const rows=b.references.map(x=>`<li class="sitem"><${h} class="stitle">${esc(x.title)}</${h}><ul class="rlinks">${x.links.map(l=>`<li><a href="${esc(l.url)}" target="_blank" rel="noopener noreferrer" aria-label="${esc(l.title)}（新しいタブ）">${esc(l.title)}</a>${l.kind?`<span class="rkind">（${esc(l.kind)}）</span>`:''}${l.summary?`<span class="rsum"> — ${esc(l.summary)}</span>`:''}</li>`).join('')}</ul></li>`).join('');
  return `<section class="summ" aria-label="参考文献"><details class="dfiles" data-fo="${id}"${open}><summary>${ICON_CHEV}参考文献（${total}件）</summary><ul class="slist">${rows}</ul></details></section>`;
}
const SRCKIND={'PDF':'pdf','URL':'url','動画':'video','テキスト':'text'};  // 出どころの表示名 → 色分けのクラス
function failure(b){  // 取り込めなかったもの: 何が起きたか（太字）→ 理由 → 試した日時、の順に行を分ける
  const f=b.failure;
  const urls=f&&f.urls&&f.urls.length?`<p class="freason">${f.urls.length>1?'URL（まとめた '+f.urls.length+' 本）: ':'URL: '}${f.urls.map(esc).join('、')}</p>`:'';  // どの URL か（複数送ったときの見分け）
  return f?`<div class="msg err"><div><p>${esc(f.what)}</p>${urls}<p class="freason">${esc(f.reason)}</p><p class="freason">${esc(f.when)}</p></div></div>`:'';
}
let PINS=[], PINBUSY=false;  // ピン止めした資料の名前（付けた順）。サーバーが正（保存は output/pins.json）
function pinButton(b,id,n){  // カードの右端。aria-pressed で状態を伝える。5件のときは、付いていないカードだけ押せなくする（aria-disabled。フォーカスは外さない）
  const pinned=PINS.includes(b.name), full=!pinned&&PINS.length>=MAXPIN, label=(pinned?'Unpin: ':'Pin: ')+(b.title||b.name);
  return `<button type="button" class="cpin" data-fk="pin:${n}" data-name="${n}" aria-pressed="${pinned}" aria-label="${esc(label)}"${full?` aria-disabled="true" aria-describedby="${id}-pt"`:''} onclick="togglePin(this.dataset.name)">${ICON_PIN}<span class="tip" id="${id}-pt"${full?'':' aria-hidden="true"'}>${full?'ピンは5件まで':esc(label)}</span></button>`;
}
function card(b,level){
  const H=level==='h3'?'h3':'h2';  // map(card) の2つ目の引数（番号）は、h2 のまま
  const stalled=!!b.stalled;  // 取り込みの処理が止まっている（回る印と進みのバーは、動いているときだけ出す）
  const live=!stalled&&!b.queued&&((b.working&&b.label!=='順番待ち')||b.label==='取り込み中'), ask=b.issue_url&&ASK.includes(b.label), id=key(b.name), n=esc(b.name);
  const act=ask?`<div class="answer" data-name="${n}" data-label="${esc(b.label)}" data-working="${b.working?1:''}" data-issue="${b.issue}" data-url="${esc(b.issue_url)}"></div>`
    :(b.issue_url&&b.label!=='完了'?`<p class="links"><a href="${esc(b.issue_url)}" target="_blank" rel="noopener">Issue #${b.issue}<span class="sr-only">（新しいタブ）</span></a>（進み具合は、コメントでお知らせします）</p>`:'');
  const cancel=b.cancelable?`<div class="cancel"><div class="row"><button class="btn danger" data-fk="cancel:${n}" data-name="${n}" data-note="${esc(b.cancel_note||'')}" data-label="${esc(b.cancel_label||CANCEL_LABEL)}" data-api="${esc(b.cancel_api||'/api/cancel')}" onclick="cancelBook(this)">${esc(b.cancel_label||CANCEL_LABEL)}</button></div>${b.cancel_note?`<p class="hint chint">${cancelNote(b)}</p>`:''}</div>`:'';
  const btn=(cls,fk,on,label)=>`<button class="btn ${cls}" data-fk="${fk}:${n}" data-name="${n}" onclick="${on}(this)">${label}</button>`;
  const btns=[stalled?btn('primary','resumeimp','resumeImport','取り込みを再開')
    :b.stoppable?`<button class="btn quiet" data-fk="stop:${n}" data-name="${n}" data-label="${esc(b.stop_label||'作業を中断')}" onclick="stopWork(this)">${esc(b.stop_label||'作業を中断')}</button>`
    :(b.label==='中断'?btn('primary','resume','resumeWork','再開'):'')];
  if(b.reopenable&&b.label==='中断') btns.push(btn('quiet','reopen','reopenAnswers','回答を選び直す'));  // 回答（章・読み方）を選ぶ段階へ戻る。動いている間は「中断」だけ（どちらも作業が止まるため）
  const ctl=btns.some(Boolean)?`<div class="row">${btns.join('')}</div>`:'';
  const s=SMSG[b.name];
  // 状況は、説明文（detail）と、動いているときの進みのバーで伝える（工程の図も、右上の名前のタグも出さない）。data-label は、画面に出ない目印（テスト用）
  const fin=b.label==='完了', title=esc(b.title||b.name);
  // 続きの資料: 親があれば「『親の題』の続き」（親の詳細へ）、続きがあれば「続き N件」（詳細の「つながり」へ）。親子は GitHub が正
  // 一覧では文字を出さず、出どころのバッジと回数の間に、つながりの印（鎖のアイコン）だけを置く。題は title と読み上げの名前に持たせる
  const par=b.parent?(()=>{const t=`『${b.parent.title}』の続き`, ext=!b.parent.name, h=ext?b.parent.url:`/chat?name=${encodeURIComponent(b.parent.name)}`;
    return `<a class="fam" href="${esc(h)}"${ext?' target="_blank" rel="noopener noreferrer"':''} title="${esc(t)}${ext?'（新しいタブ）':''}" aria-label="${esc(t)}${ext?'（新しいタブ）':''}">${ICON_LINK}</a>`;})():'';
  const kids=b.children?(b.chat?`<a class="fam" href="/chat?name=${esc(encodeURIComponent(b.name))}#cfamily" title="続き ${b.children}件" aria-label="続き ${b.children}件">${ICON_LINK}<span aria-hidden="true">${b.children}</span></a>`:`<span class="fam" title="続き ${b.children}件" role="img" aria-label="続き ${b.children}件">${ICON_LINK}<span aria-hidden="true">${b.children}</span></span>`):'';
  const fam=fin?par+kids:'';
  // 出どころのバッジの右に、詳細のページを開いた回数（目のアイコン＋数字。0回も出す）
  const meta=(b.source?`<span class="src src-${SRCKIND[b.source]||'other'}">${esc(b.source)}</span>`:'')+fam+(fin&&b.visits!=null?`<span class="vis" title="アクセス：${b.visits}回">${ICON_EYE}<span aria-hidden="true">${b.visits}</span><span class="sr-only">アクセス：${b.visits}回</span></span>`:'')+(fin&&b.notes!=null?`<span class="vis" title="残したコメント：${b.notes}件">${ICON_NOTE}<span aria-hidden="true">${b.notes}</span><span class="sr-only">残したコメント：${b.notes}件</span></span>`:''), src=meta?`<span class="bmeta">${meta}</span>`:'';
  // 完了（よむ）は、タイトルと出どころだけを出し、ほかは「＞」で開く。開閉は、描き直しても保つ。
  // 要約か重要箇所があるもの（b.chat）は、タイトルが、詳細を確認するページ（要約と「質問して確かめる」）へのリンク（開閉は「＞」だけ）。無いものは、タイトルを押しても開く
  // 詳細のページがある資料は、一覧では開かない（要約・参考文献・PDF・利用費は、そのページで見る）。無い資料だけ、ここで開く
  const bk=id+'-bk', open=!!FOPEN[bk];
  const inner=fin&&!b.chat?`${files(b)}${usageLine(b)}`:'';
  const body=fin&&!b.chat&&!!(b.detail||inner||b.notice);
  const name=b.chat?`<a class="tlink" id="${id}" title="${title}" data-fk="title:${n}" href="/chat?name=${esc(encodeURIComponent(b.name))}">${title}</a>`
    :body?`<button class="ctoggle" type="button" aria-expanded="${open}" aria-controls="${bk}" data-fk="open:${n}" data-fo="${bk}" onclick="toggleBook(this)">${ICON_CHEV}<span id="${id}" title="${title}">${title}</span></button>`
    :`<span class="tplain" id="${id}" title="${title}">${title}</span>`;
  // サマリー Issue のリンクは、詳細のページが無い資料（保存期間を過ぎたものなど）にだけ、見出しの行の右に置く。ある資料は、詳細のページから開く
  const issueLink=b.digest_url&&!b.chat?`<a class="extlink cissue" data-fk="issue:${n}" href="${esc(b.digest_url)}" target="_blank" rel="noopener noreferrer" aria-label="サマリー Issue: ${title}（新しいタブ）">Issue${ICON_OPEN}</a>`:'';
  // 閉じる・再オープンの対象を選ぶ欄（状態が分かるサマリー Issue だけ）
  const pick=b.issue_state?`<label class="pick"><input type="checkbox" class="pickbox" data-fk="pick:${n}" data-name="${n}"><span class="sr-only">${title} を選ぶ</span></label>`:'<span class="pick none" aria-hidden="true"></span>';  // 選べないカードも、同じ幅を空けて、タイトルをそろえる
  const moved=fin&&STAY.has(b.name)&&!inState(b)?`<span class="moved">${b.issue_state==='closed'?'クローズしました':'再オープンしました'}</span>`:'';  // いまの条件と違う状態の資料には、印を付ける
  const head=fin?`<div class="bhead">${pick}<div class="bttl"><h2 class="bname fold${body?'':' bare'}">${name}</h2>${src}${moved}</div>${pinButton(b,id,n)}${issueLink}</div>${body?`
    <div class="bbody" id="${bk}"${open?'':' hidden'}>`:''}`
    :`<div class="bhead"><div class="bttl"><${H} class="bname" id="${id}">${title}</${H}>${src}</div></div>`;  // 出どころは、タイトルのすぐ下（工程より、タイトル寄り）
  const slim=WORKING.includes(b.label), quiet=IN_WORK.includes(b.label)&&b.stoppable;  // 回答を送ったあとは、URL は出さない
  const waiting=b.label==='順番待ち';  // 動いている帯（実線）とは別の、待機中の帯（点線）を出す
  const msg=`<p class="msg ${s?s.kind:''}" role="status">${s?esc(s.text):''}</p>`, bar=live?'<div class="bar" aria-hidden="true"></div>':(waiting&&!stalled?'<div class="bar wait" aria-hidden="true"></div>':'');
  const notice=b.notice?`<div class="mblock notice">${ICON_ALERT}<p>${esc(b.notice)}</p></div>`:'';
  // 動いている・順番待ちのカードは、人がすることが無いので、タイトルと操作だけの1段にする（出どころ・Issue・回答の欄は出さない）。進みのバーは、下の縁
  if(!stalled&&(waiting||quiet)) return `<article class="book run" aria-labelledby="${id}" data-label="${esc(b.label)}">
    <div class="bhead"><div class="bttl"><${H} class="bname" id="${id}">${title}</${H}>${waiting?`<p class="hint qtag">順番待ち</p>${b.detail?`<p class="hint qwhy">${esc(b.detail)}</p>`:''}`:''}</div>${ctl}</div>${bar}${notice}${msg}</article>`;
  return `<article class="book" aria-labelledby="${id}" data-label="${esc(stalled?'取り込みが止まっています':b.label)}">
    ${head}
    ${b.detail?`<p class="detail">${esc(b.detail)}</p>`:''}${failure(b)}${slim?'':urlList(b)}${bar}${notice}
    ${inner}${ctl}${msg}${act}${cancel}${body?'</div>':''}</article>`;
}
function toggleBook(btn){
  const open=btn.getAttribute('aria-expanded')!=='true';
  FOPEN[btn.dataset.fo]=open; btn.setAttribute('aria-expanded',open);
  document.getElementById(btn.getAttribute('aria-controls')).hidden=!open;
}
function urlList(b){  // 対象の URL。複数あるときも、リンクの文字は付けず、URL そのものを箇条書きにする
  if(!b.urls||!b.urls.length||b.label==='完了') return '';
  return `<ul class="ulist srcurls" aria-label="対象の URL">${b.urls.map(u=>`<li><a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${esc(u)}<span class="sr-only">（新しいタブ）</span></a></li>`).join('')}</ul>`;
}
// 「こたえる」で見ていた資料が完了したときは、その場で「完了」を見せる（カードが突然消えないように）。開き直すと出ない。次の行き先は、その資料の詳細のページ（無い資料は、「よむ」の一覧の、そのカード）
function doneCard(b){
  const id=key(b.name), go=b.chat?'/chat?name='+encodeURIComponent(b.name):bookURL(b.name,'完了');
  return `<article class="book" aria-labelledby="${id}" data-label="完了"><div class="donerow"><span class="donemark">${ICON_CHECK}完了</span><h2 class="bname" id="${id}" title="${esc(b.title||b.name)}">${esc(b.title||b.name)}</h2><a class="btn" href="${esc(go)}" aria-describedby="${id}">よむ${ICON_ARROW}</a></div></article>`;  // 次の画面への入口は副ボタン（わたすの「こたえる」と同じ。主ボタンは、答える・送るほうに残す）
}
function cancelNote(b){  // 「Issue#NN」だけ、リンクにする
  const t=esc(b.cancel_note), tag='Issue #'+b.issue;
  return b.issue_url&&t.includes(tag)?t.replace(tag,`<a href="${esc(b.issue_url)}" target="_blank" rel="noopener">${tag}<span class="sr-only">（新しいタブ）</span></a>`):t;
}
const CANCEL_LABEL='取りやめる';
const SMSG={};  // 資料ごとの「中断」「再開」の結果
async function stopWork(btn){  // 1回目は確認に変えるだけ。もう一度押すと中断する（続きから再開できる操作なので、赤にしない）
  if(!btn.dataset.armed){btn.dataset.armed='1';btn.classList.add('armed');btn.textContent=btn.dataset.label==='順番待ちをやめる'?'もう一度押すと順番待ちをやめます':'もう一度押すと作業を中断します';
    setTimeout(()=>{if(btn.isConnected){delete btn.dataset.armed;btn.classList.remove('armed');btn.textContent=btn.dataset.label||'作業を中断';}},CONFIRM_MS);return;}
  btn.disabled=true; btn.textContent='止めています…';
  await control('/api/stop',btn.dataset.name);
}
async function cancelBook(btn){  // 取りやめ（Issue を閉じ、PDF などを片づける）。元に戻せないので、1回目は確認に変えるだけ。もう一度押すと取りやめる
  const name=btn.dataset.name, msg=$('#gmsg')||btn.closest('article').querySelector('.msg'), api=btn.dataset.api||'/api/cancel', pending=api!=='/api/cancel', label=btn.dataset.label||CANCEL_LABEL;
  if(!btn.dataset.armed){
    btn.dataset.armed='1'; btn.classList.add('armed'); btn.textContent='もう一度押すと、'+label;
    say(msg,'info',name+(label==='表示を消す'?' の失敗の表示を消します。':' を取りやめます。')+btn.dataset.note+' 元には戻せません。もう一度取り込むときは、「わたす」から送ってください。');
    setTimeout(()=>{if(btn.isConnected){delete btn.dataset.armed;btn.classList.remove('armed');btn.textContent=label;}},CONFIRM_MS);return;}
  btn.disabled=true; btn.textContent='処理しています…';
  try{const j=await post(api,{name}); say(msg,j.ok?'ok':'err',j.ok?j.message:(j.problems||[j.error||'失敗しました']).join(' '));}
  catch(e){say(msg,'err','取りやめられませんでした（'+why(e)+'）。少し待って、もう一度押してください');}
  btn.disabled=false; delete btn.dataset.armed; btn.classList.remove('armed'); btn.textContent=label;  // 失敗しても押せるように戻す（成功なら、描き直しで消える）
  refresh();
}
async function reopenAnswers(btn){  // 回答を選ぶ段階へ戻す。確定を外すので、1回目は確認に変えるだけ（回答を確定し直せば、続きから進める）
  if(!btn.dataset.armed){btn.dataset.armed='1';btn.classList.add('armed');btn.textContent='もう一度押すと、回答を選び直します';
    setTimeout(()=>{if(btn.isConnected){delete btn.dataset.armed;btn.classList.remove('armed');btn.textContent='回答を選び直す';}},CONFIRM_MS);return;}
  btn.disabled=true; btn.textContent='戻しています…';
  await control('/api/reopen',btn.dataset.name);
  document.querySelectorAll('[data-fk="reopen:'+CSS.escape(btn.dataset.name)+'"]').forEach(b=>{b.disabled=false; delete b.dataset.armed; b.classList.remove('armed'); b.textContent='回答を選び直す';});  // 失敗したときも、押せるように戻す（成功なら、描き直しで消える）
}
async function resumeWork(btn){btn.disabled=true; await control('/api/resume',btn.dataset.name);}
async function resumeImport(btn){btn.disabled=true; btn.textContent='始めています…'; await control('/api/resume-import',btn.dataset.name);}  // 止まった取り込みを、続きから始め直す（失敗したら、control が押せる状態に戻す）
async function control(url,name){
  try{const j=await post(url,{name}); SMSG[name]=j.ok?{kind:'ok',text:j.message||''}:{kind:'err',text:(j.problems||[j.error||'失敗しました']).join('\\n')};}
  catch(e){SMSG[name]={kind:'err',text:'送れませんでした（'+why(e)+'）。少し待って、もう一度押してください'};}
  await refresh();
  document.querySelectorAll('[data-fk$=":'+CSS.escape(name)+'"]').forEach(b=>{if(b.disabled&&SMSG[name].kind==='err'){b.disabled=false; if(b.dataset.fk.startsWith('stop:')){delete b.dataset.armed; b.classList.remove('armed'); b.textContent='中断';} else if(b.dataset.fk.startsWith('resumeimp:')) b.textContent='取り込みを再開';}});  // 失敗で状態が変わらず描き直されなかったときも、押せるように戻す
}
// 回答パネル。5秒ごとの描き直しで入力が消えないよう、カードの外で持ち、描き直したあとに差し込む
// 並び: いまの状態の説明 → （質問があるときだけ）Claude からの質問と返事 → 回答 → 補足 → 確定
const GUIDE={
  '質問あり':'返事を送ると、Claude が読み直します（作業はまだ始まりません）。回答を直したいときは、「回答を直す」を押して、回答を変えてから確定してください。',
  '分け方を確認中':'Claude が、「分け方を変えたい」の内容を確かめています。終わるまで、回答は変えられません。'};
// 順番待ちの説明は、ここに書かない（カードの説明文「ほかの資料の作業が終わり次第、自動で始めます」と同じ事になるため）
const PANELS={};
function panel(name){
  if(PANELS[name]) return PANELS[name];
  const k=key(name), el=document.createElement('section'); el.className='pane'; el.dataset.name=name; el.setAttribute('aria-label','回答');
  el.innerHTML=`<div class="mblock guide">${ICON_INFO}<p class="gtext"></p></div>
    <section class="ask" hidden aria-labelledby="${k}-q"><h4 id="${k}-q">Claude からの質問</h4><ol class="thread qthread" tabindex="0" aria-labelledby="${k}-q"></ol>
      <label class="flabel" for="${k}-ans">返事</label><textarea class="ans" id="${k}-ans" rows="3" maxlength="4000"></textarea>
      <div class="row"><button class="btn primary reply">返事を送る（Claude が読み直します）</button><button class="btn quiet editans" type="button" aria-expanded="false" aria-controls="${k}-fold">回答を直す</button></div></section>
    <details class="dfiles afold" id="${k}-fold" open><summary>${ICON_CHEV}<h4>回答</h4><span class="asent hint"></span></summary><p class="hint aguide">章の分け方・対象・読み方を選んでください。（★と推奨は、Claude 選定）</p>
    <label class="flabel" for="${k}-title">サマリー Issue のタイトル</label>
    <input class="ttl" id="${k}-title" type="text" maxlength="100" autocomplete="off">
    <div class="form"><p class="hint">読み込み中…</p></div>
    <div class="past" hidden><h4 id="${k}-p">これまでのコメント</h4><ol class="thread nthread" tabindex="0" aria-labelledby="${k}-p"></ol></div>
    <div class="notehead"><label class="flabel notelabel" for="${k}-note">補足（任意）</label><button class="btn small mic" type="button" aria-pressed="false" hidden>音声で入力する</button></div>
    <textarea class="note" id="${k}-note" rows="3" maxlength="4000" aria-describedby="${k}-nh"></textarea>
    <p class="hint" id="${k}-nh">例: 「AとBとDは同じPDFにまとめてほしい」「Aの特集のファイル名は、『AWSのロギング』にして」。確定すると、コメントとして残り、重要箇所を選ぶときの参考になります。</p>
    <div class="actions"><p class="hint remain" id="${k}-rm" role="status"></p>
      <div class="transbox" hidden><label class="fchk fswitch"><input class="trans" type="checkbox" role="switch" autocomplete="off" aria-describedby="${k}-th"><span>全文の和訳も作る</span></label><p class="hint" id="${k}-th">英語の原文をすべて日本語に訳し、「よむ」で要約と切り替えて読めるようにします。作業の時間と、Claude の使用量が増えます。要らなければ、オフにしてください。</p></div>
      <button class="btn primary go" aria-describedby="${k}-rm">回答を確定して作業を始める</button>
      <p class="hint ghint"></p></div>
    <p class="msg pmsg" role="status"></p></details>`;
  el.querySelector('.go').onclick=()=>saveForm(el);
  el.querySelector('.editans').onclick=()=>{if(el.dataset.edit) delete el.dataset.edit; else el.dataset.edit='1'; arrange(el);};  // 質問に答えている間は、回答の欄は隠す（返事と、回答の確定を取り違えないように）。直したいときだけ開く
  el.querySelector('.form').addEventListener('change',()=>arrange(el));  // チェックを変えたら、未回答・ボタンの名前を更新する
  el.querySelector('.note').addEventListener('input',()=>progress(el));
  el.querySelector('.ttl').addEventListener('input',e=>{e.target.dataset.dirty='1';});  // 打ち込んだタイトルは、描き直しで消さない
  el.querySelector('.reply').onclick=()=>sendReply(el);
  el.addEventListener('scroll',e=>{const t=e.target; if(t.classList.contains('thread')&&t.offsetParent) t.dataset.y=t.scrollTop;},true);
  setupVoice(el);
  PANELS[name]=el; return el;
}
const VOICE_ERR={'not-allowed':'マイクの使用が許可されていません。アドレスバーのマイクの印から、許可してください','service-not-allowed':'このブラウザでは、音声入力を使えません。文章で書いてください','no-speech':'声が聞き取れませんでした。もう一度、話してください','audio-capture':'マイクが見つかりません。つながっているか確かめてください','network':'音声を文字にするための通信に失敗しました。ネットワークを確かめて、もう一度試してください'};
const SR=window.SpeechRecognition||window.webkitSpeechRecognition;  // 無いブラウザでは、音声のボタンを出さない（文章で書くのは使える）
function setupVoice(el){  // 補足の音声入力（ブラウザの音声認識。無いブラウザでは、ボタンを出さない）
  const mic=el.querySelector('.mic'), nt=el.querySelector('.note'), msg=el.querySelector('.pmsg');
  if(!SR) return;
  mic.hidden=false; let rec=null;
  mic.onclick=()=>{
    if(rec){rec.stop();return;}
    rec=new SR(); rec.lang='ja-JP'; rec.continuous=true; rec.interimResults=false;
    const base=nt.value.trim();
    rec.onresult=e=>{let t='';for(let i=0;i<e.results.length;i++) t+=e.results[i][0].transcript; nt.value=(base?base+'\\n':'')+t;};
    rec.onerror=e=>{console.warn('音声入力',e.error); say(msg,'err',VOICE_ERR[e.error]||'音声入力に失敗しました。文章で書くか、もう一度試してください');};
    rec.onend=()=>{rec=null; mic.setAttribute('aria-pressed','false'); mic.textContent='音声で入力する'; if(nt.value.trim()) say(msg,'info','音声入力を止めました。内容を確かめてください');};
    rec.start(); mic.setAttribute('aria-pressed','true'); mic.textContent='音声入力を止める'; say(msg,'info','聞いています…');
  };
}
const pmsg=(el,kind,text)=>say(el.querySelector('.pmsg'),kind,text);
const comment=c=>`<li class="${c.who}"><span class="w">${c.who==='claude'?'Claude':'あなた'}・<time>${esc(c.created_at.replace('T',' ').slice(0,16))}</time></span><div class="md">${c.html}</div></li>`;  // c.html は、サーバーが Markdown から作った（HTML は通さず、文字にしてある）
function talkHTML(list){  // 返事をしたところまで（最後の自分のコメントまで）は、済んだ話として畳み、そのあとの Claude のコメントだけを開いて出す
  const cut=list.map(c=>c.who).lastIndexOf('human')+1;
  const old=cut?`<li class="old"><details class="dfiles"><summary>${ICON_CHEV}返事済みのやり取り（${cut}件）</summary><ol class="olds">${list.slice(0,cut).map(comment).join('')}</ol></details></li>`:'';
  return old+list.slice(cut).map(comment).join('');
}
function keepThread(el){  // やり取りの欄の位置: 新しい内容は、最後のコメントの頭から。描き直し（差し込み直し）では、読んでいた位置に戻す
  el.querySelectorAll('.thread').forEach(t=>{
    const last=t.lastElementChild; if(!last||!t.offsetParent) return;
    if(t.dataset.y===undefined) t.dataset.y=last.offsetTop-parseFloat(getComputedStyle(t).paddingTop);
    t.scrollTop=+t.dataset.y;
  });
}
async function loadPanel(el){
  if(el.dataset.loading) return;  // 読み込み中に重ねて呼ばない
  el.dataset.loading='1';
  try{
    const j=await getJSON('/api/issue?name='+encodeURIComponent(el.dataset.name));
    if(!j.ok){loadFailed(el,'質問を読み込めませんでした（'+(j.error||'原因が分かりません')+'）',j.fatal||j.retry===false);return;}
    el.dataset.version=j.version; el.dataset.started=j.started?'1':'';
    const ttl=el.querySelector('.ttl'); if(!ttl.dataset.dirty&&document.activeElement!==ttl) ttl.value=j.title||el.dataset.name;
    // 人が付け外ししたチェック（まだ確定していないもの）。描き直しても消さない。Issue 側で同じ項目が変わっていたら、Issue 側を優先して知らせる
    const kk=cb=>cb.dataset.line+'|'+cb.dataset.text, mine={};
    el.querySelectorAll('.form input').forEach(cb=>{if(cb.checked!==!!cb.dataset.def) mine[kk(cb)]={checked:cb.checked,orig:!!cb.dataset.orig};});  // 最初に見せた状態（Issue のチェックと、最初から選んだ推奨）から変えたもの
    const editable=el.dataset.working!=='1'&&!el.dataset.confirmed;  // 作業中・確定済みの回答には、推奨を足さない（選んでいないものが選んだように見えるため）
    el.querySelector('.form').innerHTML=formHTML(j.form,key(el.dataset.name),editable)||'<p class="hint">チェックボックスが見つかりません</p>';
    let lost=0;
    el.querySelectorAll('.form input').forEach((cb,i)=>{
      cb.dataset.text=j.form.filter(x=>x.kind==='check')[i].text;
      const m=mine[kk(cb)]; if(!m) return;
      if(!!cb.dataset.orig===m.orig) cb.checked=m.checked; else lost++;
    });
    const tr=el.querySelector('.trans'), t=j.translate;  // 書きかけの切り替えは、描き直しても残す。Issue 側で変わっていたら、Issue 側に合わせる
    if(!t){tr.checked=false; delete tr.dataset.line;}
    else{
      const known=tr.dataset.line!==undefined, orig=t.checked?'1':'', touched=known&&tr.checked!==!!tr.dataset.orig;
      if(!touched) tr.checked=t.checked; else if(tr.dataset.orig!==orig){tr.checked=t.checked; lost++;}
      tr.dataset.line=t.line; tr.dataset.text=t.text; tr.dataset.orig=orig;
    }
    const talk=talkHTML(j.thread);
    el.querySelectorAll('.thread').forEach(t=>{if(t.dataset.html!==talk){t.dataset.html=talk; t.innerHTML=talk; delete t.dataset.y;}});  // 変わったときだけ描き直す
    el.querySelector('.past').dataset.has=j.thread.length?'1':'';
    el.dataset.loaded='1'; delete el.dataset.tries;
    if(lost) pmsg(el,'info','GitHub の Issue 側で変わった項目が '+lost+' 件あり、そちらに合わせました。確かめてから確定してください');
    else if(el.dataset.stale) pmsg(el,'','');
    delete el.dataset.stale;
    arrange(el); keepThread(el);
  }catch(e){loadFailed(el,'質問を読み込めませんでした（'+why(e)+'）',e.fatal);}
  finally{delete el.dataset.loading;}
}
// 回答フォーム。「（1つ）」の群は、1つしか選べない丸（ラジオ）にする（Issue へは、今までどおりチェックで写す）。
// 必須の群（対象・目的・使う色）が、まだ答えられていなければ「未回答」を出す。章の ID（内部の名前）は出さない
const SINGLE='（1つ）', NEED={target:'対象の章',purpose:'目的',color:'使う色'};
const formText=t=>{const a=t.indexOf('（`'), b=a<0?-1:t.indexOf('` ',a); return (b<0?t:t.slice(0,a+1)+t.slice(b+2)).replace('（コメントに書く）','');};
// 「← 推奨」は、その設問にチェックが1つも付いていないときだけ、最初から選んだ状態で見せる（入力を省くため）。
// Issue は、確定を押すまで変わらない。すでに付いているチェックは、そのまま使う（推奨で上書きしない）
const REC=' ← 推奨', isRec=x=>x.text.trimEnd().endsWith(REC.trim());
function groupsOf(items){  // 設問ごとのチェック項目
  const groups=[]; let cur=null;
  for(const it of items){
    if(it.kind==='h2'||it.kind==='h3'){cur=[]; groups.push(cur);}
    else if(it.kind==='check'&&cur) cur.push(it);
  }
  return groups;
}
function defaultsOn(items){
  const on=new Set();
  for(const g of groupsOf(items)){
    const recs=g.filter(isRec);
    if(g.some(x=>x.checked)||!recs.length) continue;
    const single=g.some(x=>x.single);
    (single?recs.slice(0,1):recs).forEach(x=>on.add(x.line));
  }
  return on;
}
// 「（1つ）」の設問で、推奨のほかにもチェックがあるとき（Issue でチェックを付け足した）は、付け足したほうを選んだ答えとして見せる（read_answers.py と同じ読み方）
function dropRecWhenChanged(items){
  for(const g of groupsOf(items)){
    const on=g.filter(x=>x.checked);
    if(g.some(x=>x.single)&&on.length>1&&on.some(x=>!isRec(x))) on.filter(isRec).forEach(x=>{x.checked=false;});
  }
}
function formHTML(items,k,withDefaults){
  let out='', grp='', single=false, gi=0, name='', open=false;
  // 「（1つ）」の設問では、推奨が複数あっても1つだけ選ぶ（丸は1つしか選べないため）
  let sg=false; for(const it of items){if(it.kind==='h2') sg=false; else if(it.kind==='h3') sg=it.text.endsWith(SINGLE); else if(it.kind==='check') it.single=sg;}
  dropRecWhenChanged(items);
  const on=withDefaults?defaultsOn(items):new Set();
  const close=()=>{if(open){out+='</div>';open=false;}}, miss=g=>g in NEED?`<span class="miss" data-for="${g}" hidden>未回答</span>`:'';
  for(const it of items){
    if(it.kind==='h2'){close(); single=false; gi++; grp=it.text.startsWith('1.')?'target':''; out+=`<h5 class="fgroup">${md(it.text)}${miss(grp)}</h5>`;}
    else if(it.kind==='h3'){
      close(); gi++; name=k+'-g'+gi; single=it.text.endsWith(SINGLE);
      grp=it.text.startsWith('目的')?'purpose':it.text.startsWith('使う色')?'color':it.text.startsWith('仕上がり')?'output':'';
      out+=`<h6 class="fsub" id="${name}">${md(it.text)}${miss(grp)}</h6>`;
      if(single){out+=`<div role="radiogroup" aria-labelledby="${name}">`; open=true;}
    }else if(it.kind==='check'){
      const change=grp==='target'&&it.text.startsWith('分け方を変えたい'), def=it.checked||on.has(it.line);
      out+=`<label class="fchk${change?' fswitch':''}"><input type="${single?'radio':'checkbox'}"${change?' role="switch"':''}${single?` name="${name}"`:''} data-line="${it.line}" data-orig="${it.checked?1:''}" data-def="${def?1:''}" data-rec="${isRec(it)?1:''}" data-grp="${change?'change':grp}"${change?' data-change="1"':''}${def?' checked':''}><span>${md(formText(it.text))}</span></label>`;
    }else out+=`<div class="fchild">${md(it.text)}</div>`;
  }
  close(); return out;
}
const isChanging=el=>[...el.querySelectorAll('.form input[data-change]')].some(cb=>cb.checked);  // 「分け方を変えたい」が付いている
// 仕上がりが「サマリーIssueのみ」のときは、PDF にマーカーを付けないので、「使う色」は選べなくする（どれも選ばない）。
// ほかの仕上がりに戻したら、選べるようにして、推奨の色を選び直す。サマリーIssueのみなら true
function syncColor(el){
  const form=el.querySelector('.form'), outs=[...form.querySelectorAll('input[data-grp="output"]')], cols=[...form.querySelectorAll('input[data-grp="color"]')];
  if(!outs.length||!cols.length) return false;
  const picked=outs.find(b=>b.checked), only=!!picked&&picked.parentElement.textContent.trim().startsWith('サマリーIssueのみ');
  const locked=el.dataset.working==='1'||!!el.dataset.confirmed||el.dataset.label==='順番待ち';
  if(only) cols.forEach(b=>{b.checked=false; b.disabled=true;});
  else{
    cols.forEach(b=>{b.disabled=locked;});
    if(!locked&&!cols.some(b=>b.checked)){const r=cols.find(b=>b.dataset.rec); if(r) r.checked=true;}
  }
  return only;
}
function progress(el){  // 未回答の群に「未回答」を出し、確定ボタンの上に、足りない項目を出す。足りなければ、ボタンは押せない（そろっていれば、何も出さず、押せる）
  const form=el.querySelector('.form'), changing=isChanging(el), r=el.querySelector('.remain'), go=el.querySelector('.go'), left=[], only=syncColor(el);
  for(const g of Object.keys(NEED)){
    const boxes=[...form.querySelectorAll(`input[data-grp="${g}"]`)]; if(!boxes.length) continue;
    const none=!changing&&!boxes.some(b=>b.checked)&&!(g==='color'&&only), tag=form.querySelector(`.miss[data-for="${g}"]`);
    if(tag) tag.hidden=!none;
    if(none) left.push(NEED[g]);
  }
  const loaded=!!form.querySelector('input');
  const text=!loaded||changing?'':left.length?`未回答の項目があります: ${left.map(x=>'「'+x+'」').join('')}。選ぶと、確定できます。`:'';
  r.textContent=text;
  el.querySelector('.notelabel').textContent=changing?'希望する分け方':'補足（任意）';
  el.querySelector('.note').required=changing;
  go.disabled=el.dataset.working==='1'||!!el.dataset.confirmed||!loaded||!!text||(changing&&!el.querySelector('.note').value.trim());  // 作業中・確定済み・読み込み前・足りないとき
}
function loadFailed(el,text,fatal){  // 読み込めなかったとき。「読み込み中…」のままにせず、理由を出す。直る見込みがあれば、間を空けてやり直す
  const f=el.querySelector('.form'), tries=+(el.dataset.tries||0), shown=!!f.querySelector('input');
  const next=fatal?'更新のボタン（時計回りの矢印）で、最新の状況を確かめてください。':'自動でやり直します。';
  if(shown){el.dataset.stale='1'; pmsg(el,'err',text+'。表示は前に読み込んだときのままです。'+next);}  // 前の回答欄は残す（書きかけのチェックを消さない）
  else{
    delete el.dataset.loaded;
    f.innerHTML='<p class="hint" role="status">'+esc(text+'。'+next)+'</p>'+(fatal?'<div class="row"><button class="btn small" type="button">もう一度読み込む</button></div>':'');
    if(fatal) f.querySelector('button').onclick=()=>loadPanel(el);
  }
  if(fatal) return;  // やり直しても直らない（Issue が閉じられた・ログインの期限切れ）
  el.dataset.tries=tries+1;
  setTimeout(()=>loadPanel(el),Math.min(30000,5000*2**tries));  // 5秒 → 10秒 → … 上限30秒
}
function arrange(el){  // 状態に合わせて、説明・質問の欄・ボタンの使える・使えないを切り替える
  const label=el.dataset.label, busy=el.dataset.working==='1', asking=label==='質問あり';
  const sent=!!el.dataset.confirmed;  // 確定を送ったあと、見張りが作業を始めるまで（二重に確定させない）
  const queued=label==='順番待ち', waiting=sent||queued;  // waiting: 回答を送り終えて、作業の開始を待っている
  const gt=el.querySelector('.gtext'); gt.textContent=(sent&&!busy?(queued?'':'確定を受け付けました。まもなく作業が始まります。この画面は、1分ごとに自動で更新します。')
    :(GUIDE[label]||'')+(el.dataset.started&&!busy&&!queued?' GitHub で「作業開始OK」が付いているので、回答が揃えば、作業が始まります。':'')).trim();
  gt.closest('.guide').hidden=!gt.textContent;
  el.querySelector('.ask').hidden=!asking;
  if(!asking) delete el.dataset.edit;
  const edit=el.querySelector('.editans'); edit.setAttribute('aria-expanded',!!el.dataset.edit); edit.textContent=el.dataset.edit?'回答を閉じる':'回答を直す';
  el.querySelector('.afold').hidden=asking&&!el.dataset.edit;
  el.querySelector('.past').hidden=asking||!el.querySelector('.past').dataset.has;
  el.querySelectorAll('.go,.reply,.mic').forEach(b=>b.disabled=busy||sent);
  el.querySelectorAll('.form input').forEach(cb=>cb.disabled=busy||sent);
  const tr=el.querySelector('.trans'); tr.disabled=busy||waiting;
  tr.closest('.transbox').hidden=tr.dataset.line===undefined||isChanging(el);  // 選べない資料と、作業が始まらない「分け方を変えたい」の間は、出さない
  el.querySelectorAll('.go').forEach(b=>b.classList.toggle('primary',!asking));
  const changing=isChanging(el);  // 「分け方を変えたい」を選ぶと、作業は始まらず、分け方の確認になる。ボタンの名前も、そのとおりにする
  el.querySelectorAll('.go').forEach(b=>b.textContent=waiting?'確定しました（作業の開始待ち）':changing?'分け方の変更を伝える':'回答を確定して作業を始める');  // 送った直後も、順番待ちになってからも、同じ名前
  el.querySelector('.ghint').hidden=waiting||!changing;  // 補足を出すのは、「分け方を変えたい」を選んだときだけ（ふだんの「確定すると…開始します」は、ボタンの名前が言っているので出さない）
  el.querySelector('.ghint').textContent=changing?'分け方の変更を、Claude に伝えます。作業は始まりません。Claude が内容を確かめて、分け方を直したら、もう一度、確認をお願いします。':'';
  // 回答を送り終えたら（または、Claude が分け方を確かめている間は）回答の欄を閉じて、状況だけ見えるようにする。
  // 開閉は、状態が変わったときにだけ決める（人が開いたものを、5秒ごとの描き直しで閉じない）
  const fold=waiting||label==='分け方を確認中', ctl=el.querySelector('.afold');
  if(el.dataset.fold!==(fold?'1':'0')){ctl.open=!fold; el.dataset.fold=fold?'1':'0';}
  el.querySelector('.asent').textContent=fold?'（送信済み）':'';
  progress(el);
}
function showResult(el,j,okText){
  if(j.ok){pmsg(el,'',''); toast(j.message||okText);}  // 成功は右下のお知らせに出す（状況は、カードの説明文が言う。ここに残すと、同じことを2回言う）
  else pmsg(el,'err',(j.problems||[j.error||'失敗しました']).map((p,i)=>i||j.conflict?'・'+p:p).join('\\n'));
}
async function postNote(el,ta){  // 書きかけの補足や返事を、Issue にコメントする。失敗したら false
  if(!ta.value.trim()) return true;
  pmsg(el,'info','コメントを送っています…');
  const c=await post('/api/comment',{name:el.dataset.name,body:ta.value});
  if(!c.posted){showResult(el,c,''); return false;}
  ta.value=''; return c;
}
async function saveForm(el){
  if(isChanging(el)&&!el.querySelector('.note').value.trim()){pmsg(el,'err','希望する分け方を書いてから、もう一度押してください。'); el.querySelector('.note').focus(); return;}
  const title=el.querySelector('.ttl').value;  // 足りないものは、何かを送る前に確かめる
  if(!title.trim()){pmsg(el,'err','タイトルが空です。入れてください（変えたくないときは、もとの題のままにします）。'); el.querySelector('.ttl').focus(); return;}
  const btns=el.querySelectorAll('.go'); btns.forEach(b=>b.disabled=true);
  try{
    if(!await postNote(el,el.querySelector('.note'))) return;
    pmsg(el,'info','回答を確かめています…');
    const changes=[...el.querySelectorAll('.form input,.trans[data-line]')].filter(cb=>cb.checked!==!!cb.dataset.orig).map(cb=>({line:+cb.dataset.line,text:cb.dataset.text,checked:cb.checked}));
    const j=await post('/api/answers',{name:el.dataset.name,version:el.dataset.version,changes,start:true,title});
    await loadPanel(el); showResult(el,j,'作業を始めました');
    if(j.ok){  // 状態が変わるまで押せなくする。変わらないまま5分たったら、押せるように戻す（見張りが拾えなかったとき）
      el.dataset.confirmed='1'; clearTimeout(el._unlock);
      el._unlock=setTimeout(()=>{delete el.dataset.confirmed; arrange(el);},300000);
    }
    arrange(el); refresh();  // 確定の印を付けてから更新する（更新の側が、この印を見て、作業が始まるまで1分ごとの自動更新に入る）
  }catch(e){pmsg(el,'err','確定を送れませんでした（'+why(e)+'）。選んだ回答はそのままです。少し待って、もう一度押してください');}
  finally{arrange(el);}
}
async function sendReply(el){
  const ta=el.querySelector('.ans');
  if(!ta.value.trim()){pmsg(el,'err','返事が空です');ta.focus();return;}
  el.querySelector('.reply').disabled=true;
  try{const j=await postNote(el,ta); if(j){await loadPanel(el); showResult(el,j,'返事を送りました'); refresh();}}
  catch(e){pmsg(el,'err','返事を送れませんでした（'+why(e)+'）。書いた返事はそのままです。少し待って、もう一度押してください');}
  finally{arrange(el);}
}
function mount(root){  // 描き直したカードに、回答パネルを差し込む
  root.querySelectorAll('.answer').forEach(slot=>{
    const el=panel(slot.dataset.name), fresh=!el.dataset.label, changed=el.dataset.label!==slot.dataset.label;
    el.dataset.working=slot.dataset.working; el.dataset.label=slot.dataset.label;
    if(changed&&!fresh){delete el.dataset.confirmed; clearTimeout(el._unlock);}  // 状態が変わった（作業が始まった）ので、確定の印は要らない
    slot.appendChild(el); arrange(el); keepThread(el);
    if(fresh||changed) loadPanel(el);
  });
}
function paint(box,html){  // 変わったときだけ描き直す。描き直しても、押そうとしていたボタンのフォーカスは保つ
  if(box.dataset.html===html) return;
  const f=document.activeElement, fk=f&&box.contains(f)&&f.dataset?f.dataset.fk:null, inPanel=f&&f.closest&&f.closest('.pane');
  box.dataset.html=html; box.innerHTML=html; mount(box);
  if(fk){const t=[...box.querySelectorAll('[data-fk]')].find(x=>x.dataset.fk===fk); if(t) t.focus();}
  else if(inPanel&&document.body.contains(f)) f.focus();
}
// 通知: 状況が「回答待ち」「質問あり」「完了」に変わったら、ブラウザの通知と音で知らせる。画面の読み上げ欄にも出す
const NOTIFY={'回答待ち':'質問ができました。画面で答えてください','質問あり':'Claude から質問があります。返事をしてください','完了':'完了しました。「よむ」で確認できます'};
let PREV=null, ACTX=null, NOTES=[]; const TITLE=document.title;
document.addEventListener('click',()=>{try{ACTX=ACTX||new AudioContext();ACTX.resume();}catch(e){}});
function beep(){try{if(!ACTX)return;const o=ACTX.createOscillator(),g=ACTX.createGain();o.frequency.value=880;g.gain.setValueAtTime(.15,ACTX.currentTime);g.gain.exponentialRampToValueAtTime(.001,ACTX.currentTime+.5);o.connect(g).connect(ACTX.destination);o.start();o.stop(ACTX.currentTime+.5);}catch(e){}}
// 通知は、状況を取った時点では出さず、順番待ちに入れる（flushNotes が、画面を描き終えて、回答の欄も読み込めてから出す）。
// 先に出すと、通知を見て開いた画面が「読み込み中…」のままで、通知と画面の順序が前後する
function notifyChanges(books){
  const now={}; books.forEach(b=>now[b.name]=b.label);
  if(PREV) books.forEach(b=>{const old=PREV[b.name];
    if(old!==b.label&&NOTIFY[b.label]&&!(old===undefined&&b.label==='完了')) NOTES.push({name:b.name,label:b.label});});
  PREV=now;
  const n=books.filter(b=>MY_TURN.includes(b.label)).length;
  document.title=(n?`(${n}) 回答をお待ちしています - `:'')+TITLE;
  notifState();
}
async function flushNotes(){
  if(!NOTES.length) return;
  const t0=Date.now();  // 回答の欄（質問の読み込み）が終わるまで待つ。読み込めなくても、5秒で通知する（通知を止めない）
  while(document.querySelector('.pane[data-loading]')&&Date.now()-t0<5000) await new Promise(r=>setTimeout(r,100));
  const list=NOTES.splice(0);
  try{
    if(notifyOn()) list.forEach(n=>{beep(); const note=new Notification(n.name+': '+n.label,{body:NOTIFY[n.label]});  // 設定がオフなら、通知も音も出さない（読み上げと、タブの件数は残す）
      note.onclick=()=>{window.focus(); note.close(); openBook(n.name,n.label);};});
    $('#sr-status').textContent=list.map(n=>n.name+': '+n.label).join('。');
  }catch(e){console.warn('通知',e);}
}
// 通知から資料を開く: 「完了」は「よむ」、ほかは「こたえる」へ ?book=資料名 で移る（Windows の通知も同じ。web.book_url）。
// 「よむ」に着いたら、詳細のページがある資料は、そのページへ進む（renderList）。無い資料と「こたえる」は、その資料のカードへ移る
const bookPath=label=>label==='完了'?'/library':'/progress';
const bookURL=(name,label)=>bookPath(label)+'?book='+encodeURIComponent(name);
let WANT=new URLSearchParams(location.search).get('book'), TOUCHED=false;  // WANT: これから見せる資料。TOUCHED: 入力欄に手を付けた
['input','change'].forEach(t=>document.addEventListener(t,e=>{const x=e.target; if(x.matches&&x.matches('input,textarea,select')&&!x.closest('#search,#setpanel')) TOUCHED=true;},true));
function openBook(name,label){
  if(label!=='完了'&&location.pathname===bookPath(label)){WANT=name; refresh(); return;}  // 同じページは、読み込み直さない（入力は残る）。「完了」は詳細へ移るので、下で、入力中かを確かめる
  if(!TOUCHED){location.href=bookURL(name,label); return;}
  toast(name+': '+label,[],['入力中の内容が消えないように、画面は切り替えていません。'],{url:bookURL(name,label),text:'この資料を開く',label:'この資料を開く（新しいタブ）'});
}
async function reveal(name){  // その資料のカードまで移って、フォーカスを置く。上のカードの回答の欄が読み込めてから（あとから位置がずれないように）
  const t0=Date.now();
  while(document.querySelector('.pane[data-loading]')&&Date.now()-t0<5000) await new Promise(r=>setTimeout(r,100));
  const el=document.getElementById(key(name)), card=el&&el.closest('article');
  if(!card){toast('通知の資料は、この一覧にありません',[name]); return;}
  card.tabIndex=-1; card.focus({preventScroll:true}); card.scrollIntoView({block:'start'});
}
// ブラウザの許可は、画面から取り消せない。オン／オフは、この画面の設定（このブラウザに保存）で持つ
const permission=()=>'Notification' in window?Notification.permission:'none';
const muted=()=>{try{return localStorage.getItem('notify')==='off';}catch(e){return false;}};
const notifyOn=()=>permission()==='granted'&&!muted();
const NOTIFY_HINT={denied:'ブロックされています。アドレスバーの左のアイコンから許可すると、オンにできます。',none:'このブラウザは通知に対応していません。'};
function notifState(){  // 通知のスイッチの状態を合わせる。未設定（まだ許可を聞いていない）のときだけ、歯車に点
  const p=permission(), sw=$('#notify-sw'), hint=NOTIFY_HINT[p]||'', h=$('#notify-hint'), unset=p==='default'&&!muted();
  sw.setAttribute('aria-checked',notifyOn()); sw.setAttribute('aria-disabled',!!hint);  // 切り替えられないときも、フォーカスして理由を読めるように（disabled にしない）
  if(h.textContent!==hint) h.textContent=hint;
  h.hidden=!hint;
  $('#gear-dot').hidden=!unset; $('#gear').setAttribute('aria-label',unset?'設定（通知が未設定）':'設定');
}
async function toggleNotify(){
  const p=permission(); if(NOTIFY_HINT[p]) return;
  const on=!notifyOn();
  try{localStorage.setItem('notify',on?'on':'off');}catch(e){}
  if(on&&p==='default'){try{await Notification.requestPermission();}catch(e){}}  // 初めてオンにするときだけ、ブラウザが許可を聞く
  notifState();
  getJSON('/api/status',{headers:notifyHeader()}).catch(e=>console.warn('通知の設定',e));  // タブをすぐ閉じても、サーバー（Windows の通知）に伝わるように
}
const notifyHeader=()=>({'X-Notify':muted()?'off':'on'});
$('#notify-sw').onclick=toggleNotify;
$('#setpanel').addEventListener('toggle',notifState);  // 開くたびに確かめる（ブラウザ側で許可を変えたとき）
notifState();
let BOOT='';
function askBadge(books){  // ナビの「こたえる」に、答えを待っているものの件数。10件以上は 9+
  const el=$('#nav-ask'); if(!el||!books) return;
  const n=books.filter(b=>MY_TURN.includes(b.label)).length, t=n>9?'9+':String(n);
  el.hidden=!n; $('#nav-ask-n').textContent=t; $('#nav-ask-sr').textContent='（答えを待っているもの '+n+' 件）';
  const m=$('#msg');  // 「質問の用意ができると件数が出ます」と出している間に件数が増えたら、案内を「できました」に変える
  if(m&&m.dataset.wait==='1'&&ASKN!==null&&n>ASKN) say(m,'ok','質問の用意ができました。上の「こたえる」を開いて、答えてください。');
  ASKN=n;
}
let ASKN=null;
function countLoading(){  // 最初の状況が届くまで、ナビの件数の場所に回る印を出す（0件と、まだ分からないを区別する）
  const el=$('#nav-ask'); if(!el||ASKN!==null||FAILS) return;
  el.hidden=false; $('#nav-ask-n').innerHTML='<span class="spin" aria-hidden="true"></span>'; $('#nav-ask-sr').textContent='（件数を確かめています）';
}
function countFailed(){  // 一度も読み込めていない: 回り続けさせず、「–」に戻す（理由は stamp が出す）
  if(ASKN!==null) return;
  const el=$('#nav-ask'); if(el) el.hidden=true;
}
async function status(){
  // 前回の一覧が手元に無いとき（初めての起動・クラウド）は、サマリー Issue の一覧を GitHub から取るので、十数秒かかる。20秒で打ち切らない
  const j=await getJSON('/api/status',{headers:notifyHeader(),timeout:60000});
  if(!j.ok&&!j.books) throw Object.assign(new Error(j.error||'状況を読み込めませんでした'),{fatal:!!j.fatal});
  if(j.boot){ if(BOOT&&BOOT!==j.boot) location.reload(); BOOT=j.boot; }  // 開発用: サーバーが立ち上がり直したら、読み込み直す
  notifyChanges(j.books);
  askBadge(j.books);
  const m=j.monitor;
  const fe=$('#monerr');  // 見張りの失敗は、背景色つきの欄に出す（同じ文のときは書き換えない。読み上げが重ならないように）
  if(fe&&m){
    const t=m.error?`${m.error}（${Math.max(1,Math.round(m.interval/60))}分ごとに確かめ直します）`:'';
    if(fe.textContent!==t) fe.textContent=t;
    fe.hidden=!t;
  }
  return j;
}
const POLL=60000, POLL_TEXT='1分', FAST=10000;
// 質問の用意ができるのを待っている間（取り込み・案づくり・送った直後）は、10秒ごとに確かめる（「こたえる」に件数が出るのを、すぐ知らせる）
const pollMs=j=>!SSE&&(Date.now()<WATCH||(j&&j.books&&j.books.some(b=>['取り込み中','分け方の案を作成中','未着手'].includes(b.label))))?FAST:POLL;
  // 取り込みも作業も数分〜十数分かかるので、1分ごとでよい。急ぐときは「今すぐ更新」、画面に戻ったときにも更新する
let AUTO=true, RUN=null, LASTOK=null, FAILS=0, RETRY=null;
// 画面の一覧を最新にする。どこから呼んでも、重ねて走らせず、失敗は画面に出して、タイマーでやり直す（投げない）
const refresh=()=>RUN?RUN():Promise.resolve();
function autoLoad(load,auto=true){  // auto=false: 開いたときの状況だけを出し、最新にするのは「今すぐ更新」だけ（こたえる。回答の入力中に画面が書き換わらない）。失敗したときだけ、自動でやり直す
  AUTO=auto; let busy=false, again=false;  // again: 読み込みの途中で呼ばれた（送った直後など）。古い状況のまま残さない
  RUN=async()=>{
    if(busy){again=true; return;} busy=true; clearTimeout(RETRY);
    try{
      const j=await load(); FAILS=0; LASTOK=new Date(); SIG=j&&j.books?sig(j.books):null; LASTJ=j;
      flushNotes();  // 画面を描き終えてから、通知を出す（待たない。通知は、回答の欄が読み込めたあとに出る）
      // 人の操作を待たずに進む資料（作業中・取り込み中など）がある間は、auto=false のページでも、1分ごとに更新する（終わったのに「作業中」のまま、を防ぐ）
      LIVE=!!(j&&j.books&&j.books.some(b=>b.working||SELF.includes(b.label)))||!!document.querySelector('.pane[data-confirmed]')||Date.now()<WATCH;  // 確定を送って、作業が始まるのを待っているときも、自動で更新する
      stamp(true); if(LIVE&&!auto) RETRY=setTimeout(RUN,pollMs(j));
    }catch(e){
      console.warn('一覧の読み込み',e);
      const wait=e.fatal?0:Math.min(30000,5000*2**FAILS); FAILS++;  // 5秒 → 10秒 → … 上限30秒。直らない失敗（ログインの期限切れ）は、やり直さない
      countFailed(); stamp(false,e,wait); if(wait) RETRY=setTimeout(RUN,wait);
    }finally{busy=false; if(again){again=false; RUN();}}
  };
  RUN();
  setTimeout(countLoading,500);  // すぐ届くときは、印を出さない（ページを移るたびに、ちらつかないように）
  if(auto) setInterval(RUN,POLL);
  // 進んでいる資料が一覧に無い間（質問の用意ができるまでの合間、別のページを開いたまま）も、状況だけを確かめる。件数（ナビ）は更新し、資料の状態が変わっていたら一覧も更新する
  const check=async force=>{
    if(document.hidden||busy||SIG===null||(LIVE&&!force)) return;
    if(!force){if(Date.now()-LASTCHK<pollMs(LASTJ)-500) return; LASTCHK=Date.now();}  // 確かめる間隔は、待っているものがあるときだけ短くする（10秒）
    try{
      const j=await status();
      if(sig(j.books)===SIG) return;
      const a=document.activeElement;
      if(a&&a.closest&&a.closest('#list')&&/^(TEXTAREA|INPUT|SELECT)$/.test(a.tagName)) return;  // 入力中は、書き換えない（次に確かめるとき、もう一度）
      RUN();
    }catch(e){console.warn('状況の確認',e);}
  };
  if(!auto) setInterval(check,FAST);
  // ローカルは、サーバーが「変わった」と知らせてくる（SSE）。Issue ができた・仕上がった、をすぐ反映する。つながらないとき（クラウドなど）は、上のポーリングのまま
  if(window.EventSource){
    try{
      const es=new EventSource('/events');
      es.onopen=()=>{SSE=true;};
      es.addEventListener('changed',()=>{if(auto) RUN(); else check(true);});
      es.onerror=()=>{SSE=false; if(es.readyState===2) es.close();};  // 404（クラウド）は、つなぎ直さない。切れたときは、ブラウザが自動でつなぎ直す
    }catch(e){console.warn('即時の通知',e);}
  }
  document.addEventListener('visibilitychange',()=>{if(!document.hidden&&(auto||LIVE)) RUN();});  // 画面に戻ったときも、最新にする
  const b=$('#updnow'); if(b) b.onclick=async()=>{if(b.getAttribute('aria-disabled')==='true') return; b.disabled=true; b.setAttribute('aria-busy','true'); await RUN(); b.disabled=false; b.removeAttribute('aria-busy');};  // 更新している間は、矢印が回る
}
const SELF=['取り込み中','分け方の案を作成中','分け方を確認中','順番待ち','作業中','参考文献を確認中','仕上げ中'];  // 人の操作を待たずに、状態が変わっていくもの
let LIVE=false, WATCH=0, SIG=null, SSE=false, LASTJ=null, LASTCHK=0;  // SSE: サーバーからの即時の通知につながっている
const sig=books=>books.map(b=>[b.name,b.label,b.title,b.issue_state,b.notes].join(':')).join('|');  // 資料の名前・状況と、GitHub から裏で取る項目。変わったら、一覧を作り直す
const WATCH_MS=30*60000;  // 送ったあとの30分は、一覧に出ない合間（案ができて質問を作るまで）があっても、1分ごとに更新し続ける（「こたえる」の件数が古いままにならないように）
const hms=d=>[d.getHours(),d.getMinutes(),d.getSeconds()].map(x=>String(x).padStart(2,'0')).join(':');
function stamp(ok,err,wait){  // 一覧が更新されるたびに、時刻を書き換え、点を点滅させる（止まっていないことが分かる）。失敗したら、理由と、表示がいつのものかを出す
  const next=err&&err.fatal?'':wait?'自動でやり直します。':'';
  const text=ok?'':(LASTOK?'一覧を更新できませんでした（':'一覧を読み込めませんでした（')+why(err)+'）。'+(LASTOK?'表示は '+hms(LASTOK)+' のものです。':'')+next;
  const box=$('#list');
  if(!ok&&box&&box.dataset.html===undefined)  // 一度も読み込めていない: 「読み込み中…」を残さず、その場に理由を出す
    box.innerHTML='<p class="empty" role="status">'+esc('一覧を読み込めませんでした（'+why(err)+'）。'+(next||'画面を開き直してください。'))+'</p>';
  const sec=$('#importsec'); if(sec&&!ok) sec.hidden=false;  // 隠してある取り込み中の欄も、失敗の理由を出すために開く
  const h=$('#hmsg'); if(h) say(h,ok?'':'err',text);  // 一覧の無いページ（メニュー）は、ここに出す
  const t=$('#updt'), d=$('#upd'); if(!t) return;
  t.textContent=ok?'最終更新 '+hms(LASTOK)+(AUTO?'（'+POLL_TEXT+'ごとに自動で更新）':LIVE?'（進んでいる資料があるので、自動で更新）':''):text;
  d.classList.toggle('bad',!ok); d.classList.remove('tick'); void d.offsetWidth; d.classList.add('tick');
}
const SEEN=new Set();
// 「よむ」のページ送り。一覧は手元にあるので、ページを変えても取り直さない。いまのページは、更新しても保つ
const PER_PAGE=10;
// いまのページは、詳細画面から戻ったときに同じページを開けるよう、タブの中（sessionStorage）に、条件（URL）ごとに覚える
const PAGEKEY='lib-page:'+location.pathname+location.search;
const savedPage=()=>{try{return parseInt(sessionStorage.getItem(PAGEKEY),10)||1;}catch(e){return 1;}};
let PAGE=savedPage(), LIBROWS=[], ALLROWS=[];  // LIBROWS: 検索の条件に合うもの（ページ送りの対象）。ALLROWS: 完了した資料の全部
// 「よむ」の検索: タイトル・要約の部分一致（q）と、種別（kind）と、Issue の状態（issue=closed）。条件は URL に持つ（開き直し・戻る・URL の指定で、同じ表示になる）
// 状態の 'open' は「閉じていないもの」。Issue の無い資料・状態が分からない資料も含める（最初の表示から消えないように）
const QUERY=new URLSearchParams(location.search);
const FIND={q:QUERY.get('q')||'',kind:QUERY.get('kind')||'',state:QUERY.get('issue')==='closed'?'closed':'open'};
const inState=b=>(b.issue_state==='closed')===(FIND.state==='closed');
function saveFind(){  // 履歴は増やさず、いまの URL を書き換える（1文字ごとに「戻る」が増えないように）
  const p=new URLSearchParams();
  if(FIND.q) p.set('q',FIND.q);
  if(FIND.kind) p.set('kind',FIND.kind);
  if(FIND.state==='closed') p.set('issue','closed');
  try{history.replaceState(null,'',location.pathname+(p.size?'?'+p:''));}catch(e){console.warn('検索の条件を URL に書けません',e);}
}
const norm=t=>String(t).normalize('NFKC').toLowerCase();  // 全角・半角と、英字の大文字・小文字は区別しない
const plainText=h=>new DOMParser().parseFromString(h,'text/html').body.textContent;  // 要約は、画面に見える文字で探す（Markdown の記号は含めない）
const TEXTS=new WeakMap();
function searchText(b){  // 項目は改行で区切る（タイトルの末尾と要約の頭が、つながって一致しないように）
  if(!TEXTS.has(b)) TEXTS.set(b,norm([b.title||b.name,...(b.summaries||[]).flatMap(x=>[x.title,plainText(x.html),...x.points_html.map(plainText)])].join('\\n')));
  return TEXTS.get(b);
}
function findRows(){  // 条件で絞り込み、検索欄の見え方（種別の選択肢・件数）を合わせる
  const q=norm(FIND.q.trim());
  LIBROWS=ALLROWS.filter(b=>(inState(b)||STAY.has(b.name))&&(!FIND.kind||b.source===FIND.kind)&&(!q||searchText(b).includes(q)));
  const active=!!(q||FIND.kind)||LIBROWS.length!==ALLROWS.length;
  const f=$('#search'); if(!f) return;
  f.hidden=!ALLROWS.length;  // 完了した資料が無いうちは、探すものが無いので出さない
  $('#sstate').hidden=FIND.state==='open'&&!ALLROWS.some(b=>b.issue_state);  // 状態の分かる Issue が無ければ、選ぶものが無い
  f.querySelectorAll('[data-optional]').forEach(l=>{const k=l.querySelector('input').value; l.hidden=!(FIND.kind===k||ALLROWS.some(b=>b.source===k));});  // 動画・テキストは、その資料があるときだけ
  const t=active?`${LIBROWS.length} / ${ALLROWS.length} 件`:`全${ALLROWS.length}件`, c=$('#scount'); if(c.textContent!==t) c.textContent=t;
  c.classList.toggle('sr-only',active&&!LIBROWS.length);  // 0件は、下の案内が伝える。件数は画面に出さない（読み上げには残す）
}
function noHit(){  // 0件の理由と、次にやること。言葉も種別も指定していなければ、Issue の状態だけが理由
  const only=!FIND.q.trim()&&!FIND.kind;
  return blankState('library',only&&FIND.state==='open'?'オープンの資料はありません。閉じた資料は、Issue の「クローズ済み」を選ぶと見られます。'
    :only&&FIND.state==='closed'?'クローズ済みの資料はありません。Issue の「オープン」を選んでください。'
    :`条件に合う資料はありません。検索の言葉を短くするか消すか、種別を「すべて」にしてください。${FIND.state==='open'?'閉じた資料は、Issue の「クローズ済み」にあります。':'閉じていない資料は、Issue の「オープン」にあります。'}`);
}
function applyFind(){  // 条件を変えたら、1ページ目から
  saveFind();
  PAGE=1; PICKED.clear(); STAY.clear(); findRows(); paint($('#list'),pageRows().map(card).join('')||noHit()); syncPick();  // 隠れた資料を、気づかず閉じないように、選択は外す
}
// 「よむ」の、サマリー Issue をまとめて閉じる・再オープンする操作。選べるのは、いま見えているものだけ（定期の更新では保つ）
const PICKED=new Set();
const STAY=new Set();  // この画面で閉じた・再オープンした資料。すぐ戻せるように、条件を変えるまで一覧に残す
function pickedBy(state){return ALLROWS.filter(b=>PICKED.has(b.name)&&b.issue_state===state).map(b=>b.name);}
function syncPick(){
  const bar=$('#bulk'); if(!bar) return;
  bar.hidden=!ALLROWS.some(b=>b.issue_state);
  const boxes=[...$('#list').querySelectorAll('.pickbox')];
  const shown=new Set(boxes.map(c=>c.dataset.name));  // ページ送り・絞り込みで見えなくなった資料は、選んだままにしない（気づかず閉じないように）
  PICKED.forEach(n=>{if(!shown.has(n)) PICKED.delete(n);});
  boxes.forEach(c=>c.checked=PICKED.has(c.dataset.name));
  const all=$('#pickall'), on=boxes.filter(c=>c.checked).length;
  all.checked=!!boxes.length&&on===boxes.length; all.indeterminate=on>0&&on<boxes.length; all.disabled=STATEBUSY||!boxes.length;
  boxes.forEach(c=>c.disabled=STATEBUSY);
  const open=pickedBy('open').length, shut=pickedBy('closed').length;
  const t=PICKED.size?`${PICKED.size}件を選択中`:'';
  if($('#pickn').textContent!==t) $('#pickn').textContent=t;
  const c=$('#bclose'), r=$('#breopen');
  $('#bacts').classList.toggle('none',!PICKED.size);
  if(!PICKED.size) showMergeHelp(false);
  c.innerHTML=ICON_TOCLOSE+(open?`Close（${open}件）`:'Close'); c.hidden=!open&&!!shut;  // 閉じたものだけを選んでいるときは、「Reopen」だけ
  r.innerHTML=ICON_TOOPEN+`Reopen（${shut}件）`; r.hidden=!shut;
  $('#bmerge').setAttribute('aria-disabled',STATEBUSY||!(PICKED.size>=2&&PICKED.size<=5));
  [c,r,$('#updnow')].forEach(b=>b.setAttribute('aria-disabled',STATEBUSY));  // disabled にしない（押したボタンから、フォーカスが消えないように）
}
function showMergeHelp(on){  // 説明は、アイコンの右上の吹き出し。画面の右からはみ出すときは、左へ寄せる（しっぽは、アイコンの上のまま）
  const h=$('#bmerge-h'); h.hidden=!on; $('#binfo').setAttribute('aria-expanded',on);
  h.style.removeProperty('--shift');
  if(!on) return;
  const over=h.getBoundingClientRect().right-(document.documentElement.clientWidth-16);
  if(over>0) h.style.setProperty('--shift',-over+'px');
}
if($('#bulk')){
  $('#binfo').onclick=()=>showMergeHelp($('#bmerge-h').hidden);
  document.addEventListener('click',e=>{if(!$('#bmerge-h').hidden&&!e.target.closest('.tipwrap')) showMergeHelp(false);});
  document.addEventListener('keydown',e=>{if(e.key!=='Escape'||$('#bmerge-h').hidden) return; showMergeHelp(false); $('#binfo').focus();});
  $('#list').addEventListener('change',e=>{const c=e.target.closest('.pickbox'); if(!c) return; c.checked?PICKED.add(c.dataset.name):PICKED.delete(c.dataset.name); syncPick();});
  $('#pickall').onchange=e=>{$('#list').querySelectorAll('.pickbox').forEach(c=>e.target.checked?PICKED.add(c.dataset.name):PICKED.delete(c.dataset.name)); syncPick();};
  const run=async(from,to)=>{
    const names=pickedBy(from); if(!names.length) return;
    await setIssueState(names,to,$('#bmsg'),async done=>{done.forEach(n=>STAY.add(n)); await refresh();},()=>$('#pickall'));
  };
  $('#bmerge').onclick=()=>{
    if(STATEBUSY) return;
    if(PICKED.size<2||PICKED.size>5){$('#bmsg').textContent='まとめられるのは、2〜5件です。いまは '+PICKED.size+'件を選んでいます。'; return;}
    location.href='/new?'+[...PICKED].map(n=>'link='+encodeURIComponent(n)).join('&');
  };
  $('#bclose').onclick=()=>run('open','closed');
  $('#breopen').onclick=()=>run('closed','open');
}
if($('#search')){
  const f=$('#search'), box=$('#q'), kind=v=>[...f.querySelectorAll('input[name=qkind]')].find(r=>r.value===v);
  if(!kind(FIND.kind)) FIND.kind='';  // URL の知らない値は、使わない
  box.value=FIND.q; kind(FIND.kind).checked=true;
  f.querySelectorAll('input[name=qstate]').forEach(r=>{r.checked=r.value===FIND.state; r.onchange=()=>{FIND.state=r.value; applyFind();};});
  f.onsubmit=e=>e.preventDefault();
  box.oninput=()=>{FIND.q=box.value; applyFind();};
  f.querySelectorAll('input[name=qkind]').forEach(r=>r.onchange=()=>{FIND.kind=r.value; applyFind();});
}
const pageCount=()=>Math.max(1,Math.ceil(LIBROWS.length/PER_PAGE));
function pageRows(){  // いまのページの分を返し、ボタンの使える・使えないと、ページの番号を合わせる。1ページに収まるときは、ページ送りを出さない
  const last=pageCount(); PAGE=Math.min(Math.max(PAGE,1),last);  // 件数が減って、いまのページが無くなったら、最後のページ
  const nav=$('#pager');
  if(nav){
    nav.hidden=last<2;
    // disabled でなく aria-disabled: 端に着いて押せなくなっても、フォーカスが消えないように
    nav.querySelectorAll('button').forEach(b=>b.setAttribute('aria-disabled',(b.dataset.go==='first'||b.dataset.go==='prev'?PAGE===1:PAGE===last)?'true':'false'));
    const t=`${PAGE} / ${last}`, n=$('#pnum'); if(n.textContent!==t) n.textContent=t;
  }
  if(ALLROWS.length) try{sessionStorage.setItem('lib-page:'+location.pathname+location.search,String(PAGE));}catch(e){}  // 保存できなくても、ページ送り自体は使える
  return LIBROWS.slice((PAGE-1)*PER_PAGE,PAGE*PER_PAGE);
}
function goPage(go){
  const last=pageCount(), to=Math.min(Math.max({first:1,prev:PAGE-1,next:PAGE+1,last}[go],1),last);
  if(to===PAGE) return;  // 端のページ（押せない見た目のボタン）
  PAGE=to;
  const list=$('#list'); paint(list,pageRows().map(card).join('')); syncPick();
  list.focus({preventScroll:true}); window.scrollTo(0,0);  // 新しいページは、上から読む
}
if($('#pager')) $('#pager').querySelectorAll('button').forEach(b=>b.onclick=()=>goPage(b.dataset.go));
const BLANK_ICON={  // 何も無いときのアイコン（ナビと同じ絵）
  progress:'<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 4.5H6V21h12V4.5h-3M9 3h6v3H9zM8.5 11.5l1.5 1.5 2.5-2.5M14 12h2M8.5 17h7"/></svg>',
  library:'<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 6c-2-1.5-5-2-8-2v14c3 0 6 .5 8 2 2-1.5 5-2 8-2V4c-3 0-6 .5-8 2zM12 6v14"/></svg>'};
function blankState(group,html){  // カードにせず、アイコンと文言だけ。文言が無いときは、従来どおり
  return BLANK_ICON[group]&&html?`<p class="empty blank">${BLANK_ICON[group]}<span>${html}</span></p>`:`<p class="empty">${html}</p>`;
}
function phases(rows){  // 「こたえる」の並び: 完了（見出しの外）→ 作業中 → 回答受付中。空のまとまりは、見出しも出さない
  const sec=(id,name,list)=>list.length?`<section class="phase" aria-labelledby="${id}"><h2 class="section-title" id="${id}">${name}</h2>${list.map(b=>card(b,'h3')).join('')}</section>`:'';
  const rest=rows.filter(b=>b.label!=='完了');
  const done=rows.filter(b=>b.label==='完了');
  return (done.length?`<div class="donegrid">${done.map(doneCard).join('')}</div>`:'')+sec('ph-work','作業中',rest.filter(b=>WORKING.includes(b.label)))+sec('ph-ask','回答受付中',rest.filter(b=>!WORKING.includes(b.label)));
}
// 「よむ」のピン止め（#216）。付け外しは、押した直後に見た目を変え、失敗したら戻して理由を出す。ピン欄は、検索・ページ送りとは別（ALLROWS から出す）
function pinRows(){return PINS.map(n=>ALLROWS.find(b=>b.name===n)).filter(Boolean);}  // 消えた資料（名前が変わった・削除した）は出さない
function pinRow(b){
  const t=esc(b.title||b.name), n=esc(b.name), src=b.source?`<span class="src src-${SRCKIND[b.source]||'other'}">${esc(b.source)}</span>`:'';
  const link=b.chat?`<a class="pinttl" title="${t}" href="/chat?name=${esc(encodeURIComponent(b.name))}">${t}</a>`
    :b.digest_url?`<a class="pinttl" title="${t}" href="${esc(b.digest_url)}" target="_blank" rel="noopener noreferrer">${t}<span class="sr-only">（新しいタブ）</span></a>`  // 詳細のページが無い資料は、サマリー Issue を新しいタブで
    :`<span class="pinttl plain" title="${t}">${t}</span>`;
  return `<li class="pinrow">${ICON_PIN}${link}${src}<button type="button" class="iconbtn" data-fk="unpin:${n}" data-name="${n}" aria-label="Unpin: ${t}" onclick="togglePin(this.dataset.name)">${ICON_X}</button></li>`;
}
function drawPins(){
  const bar=$('#pinbar'); if(!bar) return;
  const rows=pinRows(); bar.hidden=!rows.length;  // 0件のときは、欄ごと出さない
  const t=`${rows.length} / ${MAXPIN}`; if($('#pinn').textContent!==t) $('#pinn').textContent=t;
  paint($('#pinlist'),rows.map(pinRow).join(''));
}
function drawPinned(){drawPins(); paint($('#list'),pageRows().map(card).join('')||noHit()); syncPick();}
function pinSay(kind,text,undo){  // 結果の知らせ（ピンを外したときは「元に戻す」付き。押し間違いに気づけるように）
  const m=$('#pinmsg'); if(!m) return;
  m.className='pinmsg'+(text?' msg '+kind:'');
  m.innerHTML=esc(text)+(undo?` <button type="button" class="btn small quiet" id="pinundo" data-name="${esc(undo)}">元に戻す</button>`:'');
  const u=$('#pinundo'); if(u) u.onclick=()=>togglePin(u.dataset.name);
}
async function togglePin(name){
  if(PINBUSY) return;
  const to=!PINS.includes(name), b=ALLROWS.find(x=>x.name===name), t=b?(b.title||b.name):name;
  if(to&&PINS.length>=MAXPIN){pinSay('err','ピンは'+MAXPIN+'件までです。ほかのピンを外してから付けてください'); return;}  // 自動では入れ替えない
  const before=PINS, f=document.activeElement, idx=f&&f.dataset&&f.dataset.fk==='unpin:'+name?pinRows().findIndex(x=>x.name===name):-1;
  PINS=to?[...PINS,name]:PINS.filter(n=>n!==name); PINBUSY=true; pinSay('','');
  drawPinned();
  if(idx>=0){const bs=[...$('#pinlist').querySelectorAll('.iconbtn')]; (bs[idx]||bs[bs.length-1]||$('#q')).focus();}  // 押した「×」は消えるので、次の行へ
  let again=false;
  try{
    const j=await post('/api/pin',{name,pinned:to},15000);
    if(!j.ok){again=j.httpStatus===409; throw new Error(j.error||'ピンを保存できませんでした');}
    PINS=j.pins; pinSay(to?'ok':'info',(to?'ピン止めしました: ':'ピンを外しました: ')+t,to?'':name);
  }catch(e){
    PINS=before; pinSay('err',(to?'ピン止めできませんでした（':'ピンを外せませんでした（')+why(e)+'）。元の状態に戻しました');
  }finally{PINBUSY=false; drawPinned();}
  if(again) refresh();  // 別のタブ・端末で付けたぶんを、読み直す
}
document.addEventListener('keydown',e=>{if(e.key==='Escape') document.querySelectorAll('.cpin').forEach(b=>b.classList.add('nohint'));});  // 吹き出しは、Esc で閉じられる
document.addEventListener('mouseover',e=>{const b=e.target.closest&&e.target.closest('.cpin'); if(b) b.classList.remove('nohint');});
document.addEventListener('focusin',e=>{const b=e.target.closest&&e.target.closest('.cpin'); if(b) b.classList.remove('nohint');});
async function renderList(group,empty){  // empty: 空のときの文言（HTML）。状況 j を受け取って、理由と次にやることを返す
  const j=await status();
  if(group==='progress') j.books.forEach(b=>{if(GROUPS.progress.includes(b.label)) SEEN.add(b.name);});  // この画面で見ていた資料
  const rows=j.books.filter(b=>GROUPS[group].includes(b.label)||(group==='progress'&&b.label==='完了'&&SEEN.has(b.name)));
  if(group==='library'){  // 答えた順の新しいものが上。いちばん新しいものだけ、ファイル一覧を開いておく
    // 基準は、答えた日時。PDF を作らない仕上がり（サマリー Issue のみ）にも付く。無い古い本は、完了日時（PDF の更新日時）。どちらも無いものは、いちばん下
    const at=b=>String(b.answered_at||b.done_at||'');
    rows.sort((a,b)=>at(b).localeCompare(at(a)));
    if(rows[0]) rows[0].latest=true;
    const r=rows.find(b=>b.retention_days), k=$('#keep');  // どのカードでも同じ保存日数は、カードごとに繰り返さず、ページの説明に1回だけ
    const note=(r?`完了から${r.retention_days}日後に、PDFなどの作業データは自動で削除されます（サマリー Issue は残ります）。`:'')
      +(j.state_error?'サマリー Issue の状態を取得できないため、一部の資料は、閉じる操作を出していません。少し待って、更新のボタン（時計回りの矢印）を押してください。':'')
      +(j.archive_error?'削除された資料のサマリー Issue の一覧を、取得できませんでした。少し待って、更新のボタン（時計回りの矢印）を押してください。':'');
    if(k&&k.textContent!==note) k.textContent=note;
  }
  const want=group==='new'?null:WANT;
  if(want){
    WANT=null;  // 読み込み直しや次の更新で、もう一度移らないように、URL の book だけを消す（検索の条件は残す）
    const u=new URL(location.href); u.searchParams.delete('book'); history.replaceState(null,'',u.pathname+u.search);
    // 通知のあとに完了したものは、「よむ」で見せる
    if(group==='progress'&&!rows.some(b=>b.name===want)&&j.books.some(b=>b.name===want&&b.label==='完了')){location.replace(bookURL(want,'完了')); return j;}
  }
  let shown=rows;
  if(group==='library'){
    if(want&&rows.some(b=>b.name===want&&b.chat)){location.replace('/chat?name='+encodeURIComponent(want)); return j;}  // 通知の資料に詳細のページがあれば、一覧でなく、そのページ
    if(!PINBUSY) PINS=j.pins||[];  // 付け外しの途中は、見た目を上書きしない
    ALLROWS=rows; findRows();
    if(want&&rows.some(b=>b.name===want)){  // 絞り込みで隠れていれば条件を消し、その資料のあるページを開いて、中身を出す
      if(!LIBROWS.some(b=>b.name===want)){
        FIND.q=''; FIND.kind=''; $('#q').value=''; $('#search input[name=qkind][value=""]').checked=true;
        const w=rows.find(b=>b.name===want);
        if(!inState(w)){FIND.state=w.issue_state==='closed'?'closed':'open'; $(`#search input[name=qstate][value="${FIND.state}"]`).checked=true;}
        saveFind(); findRows();
      }
      PAGE=Math.floor(LIBROWS.findIndex(b=>b.name===want)/PER_PAGE)+1;
      FOPEN[key(want)+'-bk']=true;
      delete $('#list').dataset.html;  // 手で閉じたカードも、開いた状態で描き直す
    }
    shown=pageRows();
  }
  paint($('#list'),(group==='progress'?phases(shown):shown.map(card).join(''))||(group==='library'&&rows.length?noHit():blankState(group,empty(j))));
  if(group==='library'){syncPick(); drawPins();}
  if(want) reveal(want);
  return j;
}
"""

PAGES = {
    "/": (
        "ホーム",
        """
HERO
<p id="hmsg" class="msg" role="status"></p>
""",
        """
const load=status;  // ホームは数を並べない。ナビの「こたえる」の件数と、通知のために状況だけを読む
autoLoad(load,false);
""",
    ),
    "/new": (
        "わたす",
        """
<div class="phead"><h1>わたす</h1><p>PDF、Web ページの URL、YouTube の動画の URL、テキストを送ると、章の分け方の案と質問の用意まで、自動で進みます。</p></div>
<div id="uploadbox" class="cardbox">
<p id="busyhint" class="hint lockmsg" role="status" hidden>送信中です。終わる（または中止する）まで、ほかのものは送れません。</p>
<section id="parentbox" class="staged" hidden aria-labelledby="parent-t"><div class="notehead"><p id="parent-t" class="flabel" role="status"></p><button id="unparent" class="btn small danger" type="button">続きにしない</button></div>
<p class="hint">できあがるよみものは、元のよみものの「続き」として、つながります。元の要約には、何も混ざりません。</p></section>
<section id="linkbox" class="staged" hidden aria-labelledby="link-t"><div class="notehead"><p id="link-t" class="flabel" role="status"></p><button id="unlink" class="btn small danger" type="button">つなぐのをやめる</button></div>
<ul id="linklist" class="stagedlist"></ul>
<p class="hint">できあがるサマリー Issue に、元の Issue へのリンクと作成日を書きます（元の Issue は変わりません）。作成日が離れているものは、新旧の食い違いを、古い順に書きます。</p>
<p class="hint">新しい情報（PDF・URL・動画・テキスト）を足すときは、下から、いつもどおり送ります。足さないときは、次のボタンで、元の Issue の中身だけをまとめます。</p>
<div class="row"><button id="mergeonly" class="btn" type="button">新しい情報なしで、まとめる</button></div></section>
<div id="intake">
<fieldset class="modes"><legend>取り込み方</legend>
<label><input type="radio" name="mode" value="pdf" checked> PDF</label>
<label><input type="radio" name="mode" value="url"> Web ページの URL</label>
<label><input type="radio" name="mode" value="video"> YouTube の動画</label>
<label><input type="radio" name="mode" value="text"> テキスト</label>
</fieldset>
<div id="pane-pdf">
<label id="drop" class="drop" for="file">ここに PDF をドロップ、またはクリックして選ぶ（複数可）
<input id="file" class="sr-only" type="file" accept="application/pdf,.pdf" multiple></label>
<p class="hint">選んだあと、内容を確かめてから「PDF を送る」を押します。</p>
<section id="staged" class="staged" hidden aria-labelledby="staged-t"><div class="notehead"><p id="staged-t" class="flabel" role="status"></p><button id="clearpdf" class="btn small" type="button">選び直す</button></div><ul id="stagedlist" class="stagedlist"></ul></section>
<div id="refbox" class="refbox" hidden>
<label class="fchk fswitch"><input id="refon" type="checkbox" role="switch" autocomplete="off" aria-controls="refpanel"><span>参考資料の URL を添える（任意）</span></label>
<div id="refpanel" hidden>
<p id="refh" class="hint">PDF といっしょに読む、解説記事などの URL です（3つまで）。分け方やマーカーの対象にはならず、Claude が重点を決めるときの参考にします。</p>
<label for="ref1">1つ目の URL</label><input id="ref1" type="url" inputmode="url" autocomplete="off" aria-describedby="refh refbad" placeholder="https://example.com/article">
<label for="ref2">2つ目の URL</label><input id="ref2" type="url" inputmode="url" autocomplete="off" aria-describedby="refh refbad" placeholder="https://example.com/article">
<label for="ref3">3つ目の URL</label><input id="ref3" type="url" inputmode="url" autocomplete="off" aria-describedby="refh refbad" placeholder="https://example.com/article">
<p id="refbad" class="hint over" role="status"></p>
</div>
</div>
<p id="refmulti" class="hint" hidden>参考資料の URL は、PDF を1件ずつ送るときに添えられます。</p>
</div>
<form id="urlform" class="urlform" hidden novalidate>
<div id="urlfilebox" class="urlfilebox">
<label class="fchk fswitch"><input id="urlfileon" type="checkbox" role="switch" autocomplete="off" aria-controls="urlfilepanel"><span>URL を書いたファイルで、まとめて送る（15本まで）</span></label>
<div id="urlfilepanel" hidden>
<ul id="urlfile-h" class="ulist">
<li>テキストファイル（.txt）に、1行に1つ、URL を書く</li>
<li>空行と、# で始まる行（コメント）は、読み飛ばす</li>
<li>ふつうは、1本ずつ別の資料にする</li>
<li>=== の行で区切ると、まとまりごとに1つの資料にする（1つのまとまりは、URL 3つまで）</li>
<li>「１つのよみものにまとめる」にチェックすると、ファイルの URL 全部を1つにまとめる</li>
</ul>
<label id="urlfile-l" class="drop" for="urlfile">ここに .txt をドロップ、またはクリックして選ぶ<input id="urlfile" class="sr-only" type="file" accept=".txt,text/plain" aria-describedby="urlfile-h"></label>
</div>
<section id="urlstaged" class="staged" hidden aria-labelledby="urlstaged-t"><div class="notehead"><p id="urlstaged-t" class="flabel" role="status"></p><button id="clearurlfile" class="btn small" type="button">選び直す</button></div><ul id="urlstagedlist" class="stagedlist"></ul></section>
</div>
<div id="urlfields">
<div class="urlrow">
<label id="url-l" for="url">1つ目の Web ページの URL（PDF にして取り込みます） <span class="req">必須</span></label>
<input id="url" type="url" inputmode="url" autocomplete="off" required aria-required="true" aria-describedby="url-bad url-fail urlerr" placeholder="https://example.com/article">
<p id="url-bad" class="hint over urlbad" role="status"></p>
<p id="url-fail" class="hint over urlfail" role="status"></p>
<label id="urlname-l" for="urlname">1つ目の資料の名前（空欄なら、URL から自動で付けます）</label>
<input id="urlname" type="text" autocomplete="off" aria-describedby="urlname-h">
<p id="urlname-h" class="hint">「こたえる」「よむ」の一覧の見出しと、質問（Issue）のタイトルになります。</p>
<p id="videohint" class="hint" hidden>2時間までの動画が対象です。字幕（自動字幕を含む）がある動画だけ取り込めます。自動字幕には聞き間違いがあるので、成果は、PDF ではなく、要約をまとめた Issue になります。</p>
</div>
<div class="urlrow" hidden>
<div class="urlhead"><label for="url2">2つ目の Web ページの URL <span class="req">必須</span></label><button class="btn small danger urlrm" type="button" aria-label="この URL を消す（2つ目）">この URL を消す</button></div>
<input id="url2" type="url" inputmode="url" autocomplete="off" required aria-required="true" aria-describedby="url2-bad url2-fail urlerr" placeholder="https://example.com/article">
<p id="url2-bad" class="hint over urlbad" role="status"></p>
<p id="url2-fail" class="hint over urlfail" role="status"></p>
<label for="urlname2">2つ目の資料の名前</label>
<input id="urlname2" type="text" autocomplete="off" aria-describedby="urlname-h">
</div>
<div class="urlrow" hidden>
<div class="urlhead"><label for="url3">3つ目の Web ページの URL <span class="req">必須</span></label><button class="btn small danger urlrm" type="button" aria-label="この URL を消す（3つ目）">この URL を消す</button></div>
<input id="url3" type="url" inputmode="url" autocomplete="off" required aria-required="true" aria-describedby="url3-bad url3-fail urlerr" placeholder="https://example.com/article">
<p id="url3-bad" class="hint over urlbad" role="status"></p>
<p id="url3-fail" class="hint over urlfail" role="status"></p>
<label for="urlname3">3つ目の資料の名前</label>
<input id="urlname3" type="text" autocomplete="off" aria-describedby="urlname-h">
</div>
<p class="row"><button id="addurl" class="btn small text" type="button"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg><span id="addurl-t">URLを1つ追加（あと2つ）</span></button></p>
<p id="urlmax" class="hint" hidden>一度に送れるのは3つまでです。</p>
</div>
<label class="fchk urlmerge"><input id="urlmerge" type="checkbox" aria-describedby="urlmerge-h"><span>１つのよみものにまとめる</span></label>
<p id="urlmerge-h" class="hint">チェックすると、入れた URL を、1つの資料に統合します。名前は、1つ目の資料の名前です。</p>
</form>
<div id="pane-text" class="urlform" hidden>
<p id="textreq" class="hint">本文を貼り付けるか、テキストファイルを選びます（どちらか一方）。成果は、PDF ではなく、要約をまとめた Issue になります。</p>
<label for="textbody">本文を貼り付ける（10,000字まで）</label>
<textarea id="textbody" rows="10" aria-describedby="textreq textcount urlerr"></textarea>
<p id="textcount" class="hint">0 / 10,000字</p>
<p id="textover" class="hint over" role="status"></p>
<label id="textfile-l" class="drop" for="textfile">まとめたテキストファイル（.txt・.md）をドロップ、またはクリックして選ぶ<span class="d">1MB・200,000字まで</span><input id="textfile" class="sr-only" type="file" accept=".txt,.md,text/plain,text/markdown"></label>
<section id="textstaged" class="staged" hidden aria-labelledby="textstaged-t"><div class="notehead"><p id="textstaged-t" class="flabel" role="status"></p><button id="cleartextfile" class="btn small" type="button">選び直す</button></div><ul id="textstagedlist" class="stagedlist"></ul></section>
<p id="textexcl" class="hint" role="status" hidden></p>
<label for="textname">資料の名前（空欄なら、ファイル名か本文の1行目から付けます）</label>
<input id="textname" type="text" autocomplete="off" aria-describedby="textname-h">
<p id="textname-h" class="hint">「こたえる」「よむ」の一覧の見出しと、質問（Issue）のタイトルになります。</p>
</div>
<p id="urlerr" class="msg err" role="alert" hidden></p>
<div class="row"><button id="sendgo" class="btn primary" type="button" hidden>PDF を送る</button></div>
</div>
<div class="row"><button id="abort" class="btn danger" type="button" hidden>送信を中止する</button></div>
</div>
<p id="msg" class="msg" role="status"></p>
<dialog id="replacedlg" class="dlg" aria-labelledby="replacedlg-t" aria-describedby="replacedlg-d">
<h2 id="replacedlg-t"></h2>
<p id="replacedlg-d"></p>
<div class="row"><button class="btn quiet" id="rep-no" type="button">キャンセル</button><button class="btn danger" id="rep-yes" type="button">再実行</button></div>
</dialog>
<p id="boot" class="empty loading" role="status"><span class="spin" aria-hidden="true"></span> 取り込み中のものを確かめています…</p>
<div id="importsec" hidden>
<div class="shead"><h2 class="section-title">いま取り込み中のもの</h2><p id="upd" class="hint upd"><span class="pulse" aria-hidden="true"></span><span id="updt">読み込み中…</span>UPDNOW</p></div>
<div id="list"><p class="empty loading" role="status"><span class="spin" aria-hidden="true"></span> 読み込み中…</p></div>
</div>
<p id="nextstep" class="hint nextstep" role="status"></p>
""",
        """
function askReplace(title,warning){  // 同じ名前の資料があるとき、画面の中央の警告で、取り込み直すかを聞く（Esc・キャンセルは「やめる」）。最初のフォーカスは、安全なキャンセル
  return new Promise(done=>{
    const dlg=$('#replacedlg'); let yes=false;
    $('#replacedlg-t').innerHTML=ICON_ALERT+esc(title); $('#replacedlg-d').textContent=warning;
    dlg.onclose=()=>done(yes);
    $('#rep-yes').onclick=()=>{yes=true; dlg.close();}; $('#rep-no').onclick=()=>dlg.close();
    dlg.showModal(); $('#rep-no').focus();
  });
}
// 送る前に、同じ名前の取り込み済み・取り込み待ちを、まとめて調べる。あれば、1回の警告で全部を見せ、「再実行」なら先に全部を片づけ、「キャンセル」なら1本も送らない（0か1か）
async function resolveTaken(items,msg){
  const post=(path,body)=>getJSON(path,{method:'POST',headers:{'Content-Type':'application/json','X-Token':TOKEN},body:JSON.stringify(body),signal:ABORT.signal,timeout:60000});
  const c=await post('/api/url-check',{items});
  if(!c.ok){say(msg,'err','失敗: '+c.error+'。入力は残してあります。'); return false;}
  if(c.same&&c.same.length){say(msg,'err','同じページの URL が重なっています（広告用のパラメータや末尾の / だけが違うものも、同じと見ます）: '+c.same.join('、')+'。1つにしてください。入力は残してあります。'); return false;}
  if(!c.conflicts.length) return true;
  const n=c.conflicts.length, lines=c.conflicts.map(x=>'・'+x.name+'（いまの状況: '+x.status+'）').join('\\n');
  const yes=await askReplace(n===1?'取り込み済みです: '+c.conflicts[0].name:'取り込み済みのものが '+n+' 本あります',
    (n===1?'':'次の '+n+' 本は、すでに取り込み済みか、取り込み待ちです。\\n')+lines+'\\n\\n再実行すると、これまでの分け方・回答・重要箇所・参考文献・マーカー付きPDFは使わず、最初から作り直します。これまでの作業フォルダは退避し、開いている質問（Issue）は閉じます。\\nキャンセルすると、1本も送りません（入力は残ります）。');
  if(!yes){say(msg,'info','キャンセルしました。1本も送っていません。入力は残してあります。'); return false;}
  const r=await post('/api/url-replace',{names:c.conflicts.map(x=>x.name)});
  if(!r.ok){say(msg,'err','取り込み直せませんでした: '+r.error+'。1本も送っていません。'); return false;}
  return true;
}
async function postUrl(body,path='/api/url'){  // /api/url（テキストは /api/text）に送る。同じ名前があれば、警告を出して、「再実行」のときだけ、取り込み直す指定を付けて送り直す
  const send=extra=>getJSON(path,{method:'POST',headers:{'Content-Type':'application/json','X-Token':TOKEN},body:JSON.stringify({...body,...(LINKS.length?{links:LINKS}:{}),...(PARENT?{parent:PARENT}:{}),...extra}),signal:ABORT.signal,timeout:60000});
  const j=await send({});
  if(j.ok||!j.exists) return j;
  if(!await askReplace('取り込み済みです: '+j.name,j.warning)) return {ok:false,error:'「'+j.name+'」は、取り込み直さず、やめました'};
  return await send({replace:true});
}
// 「よむ」の「選んだものをまとめる」から来たとき（/new?link=<資料の名前>&link=…）: 送るものを、それらのサマリー Issue につなぐ。やめるまで、送るものすべてに付く（上の帯で、つないでいることを見せ続ける）
let PARENT=new URLSearchParams(location.search).get('parent')||'';  // 「SubIssue」のボタンから来たとき（/new?parent=<資料の名前>）。「まとめる」とは同時に使えないので、続きを優先する
let LINKS=PARENT?[]:new URLSearchParams(location.search).getAll('link');
async function showParent(){  // 続きにする先を、上の帯で見せ続ける（送るものすべてに付く。やめられる）
  const box=$('#parentbox'); box.hidden=!PARENT;
  if(!PARENT) return;
  $('#parent-t').textContent='続きにする先を確かめています…';
  try{
    const j=await getJSON('/api/chat?name='+encodeURIComponent(PARENT)); if(!j.ok||!j.digest_url) throw new Error(j.error||'サマリー Issue がありません');
    $('#parent-t').textContent='『'+j.title+'』の続きとしてわたします。';
  }catch(e){  // 見つからないものを、親にしたまま送らせない（送る前にサーバーも確かめる）
    PARENT=''; box.hidden=true; history.replaceState(null,'','/new');
    say($('#msg'),'err','続きにする先のよみものを読み込めませんでした（'+why(e)+'）。「よむ」から、もう一度開いてください。');
  }
}
$('#unparent').onclick=()=>{PARENT=''; history.replaceState(null,'','/new'); $('#parentbox').hidden=true; $('#msg').textContent=''; $('#drop').focus();};
function showLink(){
  $('#linkbox').hidden=!LINKS.length;
  $('#link-t').textContent=LINKS.length?LINKS.length+'件のサマリー Issue につなぎます（まとめます）。':'';
  $('#linklist').innerHTML=LINKS.map(n=>`<li><span class="dname">${esc(n)}</span></li>`).join('');
  $('#mergeonly').hidden=LINKS.length<2;  // 新しい情報なしで作れるのは、2件以上まとめるとき
}
$('#unlink').onclick=()=>{LINKS=[]; history.replaceState(null,'','/new'); showLink(); $('#msg').textContent=''; $('#drop').focus();};
$('#mergeonly').onclick=async()=>{
  if(locked()||!LINKS.length) return;
  const msg=$('#msg'); ABORT=new AbortController(); setSending(true,true);
  try{
    say(msg,'info','サマリー Issue の中身を集めています…');
    const j=await postUrl({links:LINKS},'/api/merge');
    if(!j.ok){say(msg,'err','失敗: '+j.error+'。つなぎ先は残してあります。'); return;}
    sayDone(msg,'1件を受け付けました',[j.name],['章の分け方の案づくりに進みます。',...ASK_NOTES]);
    LINKS=[]; history.replaceState(null,'','/new'); showLink(); WATCH=Date.now()+WATCH_MS;
  }catch(err){say(msg,err.name==='AbortError'?'info':'err',err.name==='AbortError'?'中止しました。':'送れませんでした（'+why(err)+'）。つなぎ先は残してあります。');}
  finally{setSending(false); refresh();}
};
showLink(); showParent();
// 大きな PDF（書籍）は、前から 16MB ずつ切って送る（Cloud Run は 1 リクエスト 32 MiB まで）。サーバーがつなぎ直す
const CHUNK=16*1024*1024;
async function sendChunks(f,replace,msg,head,refs){  // head: 複数を送るときの「（2/3件目）」
  const signal=ABORT&&ABORT.signal;
  const id=Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('');
  const n=Math.max(1,Math.ceil(f.size/CHUNK));
  for(let i=0;i<n;i++){
    say(msg,'info',head+f.name+' をアップロード中… '+Math.floor(i*100/n)+'%');
    let last='';
    for(let t=0;t<3;t++){  // 通信が途切れたときは、同じ断片を送り直す（3回まで）。16MB を遅い回線で送るので、待つのは長め
      try{
        const j=await getJSON('/upload-chunk',{method:'POST',headers:{'X-Token':TOKEN,'X-Upload-Id':id,'X-Chunk-Index':String(i),'Content-Type':'application/octet-stream'},body:f.slice(i*CHUNK,(i+1)*CHUNK),signal,timeout:180000});
        if(j.ok){last='';break;} last=j.error||'送れませんでした';
        if(j.httpStatus<500) break;
      }catch(e){if(e.name==='AbortError') return {ok:false,aborted:true,error:'中止しました'}; last=why(e); if(e.fatal) break;}
    }
    if(last) return {ok:false,error:last};
  }
  say(msg,'info',head+f.name+' をつなぎ合わせています…');
  try{
    return await getJSON('/upload-finish',{method:'POST',headers:{'X-Token':TOKEN,'Content-Type':'application/json'},body:JSON.stringify({id,name:f.name,size:f.size,chunks:n,replace,refs:refs||[],links:LINKS,parent:PARENT}),signal,timeout:120000});
  }catch(e){return e.name==='AbortError'?{ok:false,aborted:true,error:'中止しました'}:{ok:false,error:why(e)+'。もう一度送ってください'};}
}
let sending=false, ABORT=null, SEND_FOCUS=null;
function setSending(on,abortable){  // 送っている間は、アップロードと URL を、押せなくする（二重送信を防ぐ）。中止できるのは、アップロードと URL の送信
  if(on) SEND_FOCUS=document.activeElement;  // 送信中は入力欄ごと隠れて、フォーカスが落ちる。終わったとき、押したボタンへ戻すために覚える
  sending=on;
  $('#busyhint').hidden=!on; $('#abort').hidden=!(on&&abortable);
  if(!on) ABORT=null;
  applyLock(); layout();
  if(!on){const f=SEND_FOCUS; SEND_FOCUS=null; if(f&&f!==document.body&&document.activeElement===document.body&&f.getClientRects().length) f.focus();}
}
// 取り込み中のものがあっても、送る欄は出したままにする（案づくりは並行して進み、超えた分は順番待ち）。
// 送っている間は、取り込み方を隠す。取り込み中のものが無いあいだは、その欄を隠す。
// 送信後の手順は全部は出さず、いま必要な次の一歩だけを1行で出す（答えを待っているときは、上の案内が次の一歩なので出さない）
let ACTIVE=false, LISTED=false, MINE=false, RUNNING=false;  // RUNNING: 取り込みが実際に動いているもの（止まっているものは含めない）
let READY=false;  // 最初の状況が分かったか。待つのは、取り込み中の欄と次の一歩だけ。送る欄は、状況に依存させない（起動直後は十数秒かかり、その間も送れる）
function layout(){
  $('#boot').hidden=READY;
  $('#intake').hidden=sending;
  $('#importsec').hidden=!LISTED;
  const next=!READY||sending||(MINE&&!ACTIVE)||(ACTIVE&&!RUNNING)?'':ACTIVE?'Claude が章の分け方の案と質問を用意しています（数分かかります）。ここで待たなくても大丈夫です。用意ができると、「こたえる」に質問が出ます。続けて、次のものも送れます。'
    :'送ると、Claude が章の分け方の案と質問を用意します（数分かかります）。用意ができたら、「こたえる」で答えます。';
  const el=$('#nextstep'); if(el.textContent!==next) el.textContent=next;
}
const locked=()=>sending;
function applyLock(){
  const off=locked();
  for(const id of ['sendgo','file','clearpdf','refon','ref1','ref2','ref3']) $('#'+id).disabled=off;
  for(const el of document.querySelectorAll('#urlform input,#urlform button')) el.disabled=off;  // URL の欄・追加・消すボタンも、まとめて
  $('#drop').setAttribute('aria-disabled',off?'true':'false'); if(off) $('#drop').classList.remove('over');
  syncText();
}
// URL は、入力欄か、ファイルの、どちらか一方から送る。スイッチが ON の間は、ファイルだけを出して使う（入力欄に入れた内容は残る）
const fileOn=()=>mode()==='url'&&!!$('#urlfileon')?.checked;
const MERGEHINT={
  typed:'チェックすると、入れた URL を、1つの資料に統合します。名前は、1つ目の資料の名前です。',
  file:'チェックすると、ファイルの URL を、1つの資料に統合します。名前は、URL から自動で付けます。'};
function syncMerge(){  // まとめる選択と説明は、まとめる相手がある（URL が2つ以上）ときだけ出す。.fchk は display:flex なので、hidden では隠れない
  const n=fileOn()?URLSTAGED.length:urlRows().filter(r=>rowUrl(r).value.trim()).length, show=mode()==='url'&&n>1&&!(fileOn()&&URLGROUPS);  // 区切りのあるファイルは、区切りを優先する
  $('#urlmerge').closest('label').style.display=show?'':'none'; $('#urlmerge-h').hidden=!show;
}
function syncUrlSource(){
  const on=fileOn();
  if($('#urlfileon')) $('#urlfilepanel').hidden=!on;
  $('#urlfields').hidden=on; $('#urlmerge-h').textContent=on?MERGEHINT.file:MERGEHINT.typed;
  showUrlStaged();
}
$('#abort').onclick=()=>{
  if(ABORT) ABORT.abort();
  const no=$('#rep-no'); if(no) no.click();  // 上書きの確認が出ているときは、それも「やめる」にする
};
async function upload(files,refs){
  if(locked()) return;
  ABORT=new AbortController(); setSending(true,true);
  try{await uploadAll(files,refs);}finally{setSending(false);}
}
async function uploadAll(files,refs){
  const msg=$('#msg'), list=[...files], done=[], skipped=[];
  // 複数のときは、何件目かを出し、途中で止まったら、どこまで受け付けたかを書く（前の結果を、次の表示で消さない）
  const head=i=>list.length>1?'（'+(i+1)+'/'+list.length+'件目）':'';
  const sofar=()=>(done.length?' 受け付けたもの: '+done.join('、')+'。':'')+(skipped.length?' 取り込み直さなかったもの: '+skipped.join('、')+'。':'');
  const stop=(kind,text)=>{say(msg,kind,text+sofar()); refresh();};
  for(const [i,f] of list.entries()){
    if(ABORT.signal.aborted) return stop('info','送信を中止しました。');
    let c;
    try{c=await getJSON('/api/upload-check?name='+encodeURIComponent(f.name),{signal:ABORT.signal});}
    catch(e){return e.name==='AbortError'?stop('info','送信を中止しました。'):stop('err',head(i)+f.name+' を送れませんでした（'+why(e)+'）。もう一度送ってください。');}
    if(!c.ok) return stop('err',head(i)+f.name+' を送れませんでした（'+(c.error||'原因が分かりません')+'）。');
    let replace=false;
    if(c.exists){
      say(msg,'info','');
      if(!await askReplace('同じ名前の PDF があります: '+f.name,c.warning)){skipped.push(f.name); say(msg,'info',f.name+' は取り込み直しませんでした。'); continue;}
      replace=true;
    }
    if(c.max_mb && f.size>c.max_mb*1048576) return stop('err',head(i)+f.name+' は大きすぎるので、送れません（'+c.max_mb+'MBまで）。');
    const j=await sendChunks(f,replace,msg,head(i),refs);
    if(!j.ok) return j.aborted?stop('info','送信を中止しました。送りきれていない PDF は取り込まれません。'):stop('err',head(i)+f.name+' を送れませんでした（'+j.error+'）。');
    done.push(f.name+(replace?'（取り込み直し）':''));
  }
  if(done.length){  // 受け取ったことは、一覧に出るので、残さない（右下のお知らせで、しばらく見せる）
    sayDone(msg,done.length+'件を受け取りました',done,['取り込みを始めます。',...ASK_NOTES,...(skipped.length?['取り込み直さなかったもの: '+skipped.join('、')]:[])]);
  }
  if(done.length) WATCH=Date.now()+WATCH_MS;
  refresh();
}
const mode=()=>document.querySelector('input[name=mode]:checked').value;  // pdf / url / video / text
// 動画のときは、URL の欄を1つだけ使う（まとめる・追加は出さない）。欄の名前と案内も、動画に合わせる
function syncMode(){
  const m=mode(), video=m==='video';
  $('#pane-pdf').hidden=m!=='pdf'; $('#urlform').hidden=m!=='url'&&!video; $('#pane-text').hidden=m!=='text';
  $('#urlerr').hidden=true;
  $('#url-l').firstChild.textContent=video?'YouTube の動画の URL（字幕を取り込みます） ':'1つ目の Web ページの URL（PDF にして取り込みます） ';
  $('#url').placeholder=video?'https://www.youtube.com/watch?v=…':'https://example.com/article';
  $('#urlname-l').textContent=video?'資料の名前（空欄なら、動画のタイトルから自動で付けます）':'1つ目の資料の名前（空欄なら、URL から自動で付けます）';
  $('#videohint').hidden=!video;
  const fb=$('#urlfilebox'); if(fb) fb.hidden=video;  // クラウド版では、ファイルの入口ごと無い
  for(const id of ['addurl','urlmax']) if(video) $('#'+id).hidden=true;
  for(const r of urlRows().slice(1)) if(video) r.hidden=true;
  if(!video) syncUrlRows();
  syncUrlSource();
}
// テキスト: 貼り付けか、ファイルの、どちらか一方を送る。上限は、サーバー（text_to_pdf.py）と同じ値。超えても切り詰めず、知らせる
const MAXPASTE=10000, MAXTEXTFILE=200000, MAXTEXTBYTES=1048576;
let TEXTFILE=null;  // 選んだファイル {name, text, chars}
const textChars=s=>Array.from(s.replace(/\\r\\n?/g,'\\n').trim()).length;
const num=n=>n.toLocaleString('ja-JP');
function syncText(){
  const off=locked(), typed=!!$('#textbody').value.trim(), n=textChars($('#textbody').value), over=n>MAXPASTE;
  $('#textbody').disabled=off||!!TEXTFILE; $('#textname').disabled=off; $('#cleartextfile').disabled=off;
  $('#textfile').disabled=off||typed; $('#textfile-l').setAttribute('aria-disabled',off||typed?'true':'false'); if(off||typed) $('#textfile-l').classList.remove('over');
  $('#textcount').textContent=num(n)+' / '+num(MAXPASTE)+'字'+(over?'（'+num(n-MAXPASTE)+'字オーバー）':'');
  $('#textcount').classList.toggle('over',over); $('#textbody').setAttribute('aria-invalid',over?'true':'false');
  const warn=over?'貼り付けは'+num(MAXPASTE)+'字までです。長いものは、テキストファイル（.txt・.md）にして送ってください。':'';
  if($('#textover').textContent!==warn) $('#textover').textContent=warn;  // 読み上げは、超えた・戻ったときだけ
  $('#textstaged').hidden=!TEXTFILE;
  $('#textstaged-t').textContent=TEXTFILE?'送るファイル。まだ送っていません。':'';
  $('#textstagedlist').innerHTML=TEXTFILE?`<li><span class="dname">${esc(TEXTFILE.name)}</span><span class="dsize">${num(TEXTFILE.chars)}字</span></li>`:'';
  $('#textexcl').hidden=!(TEXTFILE||typed);
  $('#textexcl').textContent=TEXTFILE?'ファイルを選んでいるので、貼り付ける欄は使えません。貼り付けたいときは、「選び直す」でファイルを外します。':'本文を貼り付けているので、ファイルは選べません。ファイルにしたいときは、本文の欄を空にします。';
}
function decodeText(buf){  // UTF-8、だめなら Shift_JIS（Windows で作ったファイル）。どちらでもなければ null
  for(const enc of ['utf-8','shift_jis']){try{const s=new TextDecoder(enc,{fatal:true}).decode(buf); return s.includes('\\u0000')?null:s;}catch(e){}}
  return null;
}
async function readTextFile(f){
  if(!f||locked()||$('#textbody').value.trim()) return;
  const ue=$('#urlerr'); ue.hidden=true;
  const bad=t=>{ue.textContent=f.name+': '+t; ue.hidden=false;};
  if(!/[.](txt|md)$/i.test(f.name)) return bad('テキストファイル（.txt・.md）を選んでください');
  if(f.size>MAXTEXTBYTES) return bad('大きすぎます（1MBまで）。分けて送ってください');
  let text;
  try{text=decodeText(await f.arrayBuffer());}catch(e){return bad('読めませんでした。もう一度選んでください');}
  if(text===null) return bad('文字を読み取れません。UTF-8 か Shift_JIS のテキストファイルにしてください');
  const chars=textChars(text);
  if(!chars) return bad('中身が空です');
  if(chars>MAXTEXTFILE) return bad('長すぎます（'+num(chars)+'字。'+num(MAXTEXTFILE)+'字まで）。分けて送ってください');
  TEXTFILE={name:f.name,text,chars}; syncText(); $('#sendgo').focus();
}
$('#textbody').oninput=()=>{$('#urlerr').hidden=true; syncText();};
$('#textfile').onchange=e=>{const f=e.target.files[0]; e.target.value=''; readTextFile(f);};
for(const ev of ['dragover','dragenter']) $('#textfile-l').addEventListener(ev,e=>{e.preventDefault(); if($('#textfile').disabled){e.dataTransfer.dropEffect='none';return;} $('#textfile-l').classList.add('over');});
for(const ev of ['dragleave','drop']) $('#textfile-l').addEventListener(ev,e=>{e.preventDefault(); $('#textfile-l').classList.remove('over');});
$('#textfile-l').addEventListener('drop',e=>readTextFile(e.dataTransfer.files[0]));
$('#cleartextfile').onclick=()=>{TEXTFILE=null; $('#urlerr').hidden=true; syncText(); $('#textfile').focus();};
async function sendText(){
  const msg=$('#msg'), ue=$('#urlerr'); ue.hidden=true;
  const bad=t=>{ue.textContent=t; ue.hidden=false;};
  const file=TEXTFILE, typed=$('#textbody').value;
  if(!file&&!typed.trim()) return bad('本文を貼り付けるか、テキストファイルを選んでください');
  if(!file&&textChars(typed)>MAXPASTE) return bad('本文が長すぎます（'+num(MAXPASTE)+'字まで）。テキストファイルにして送ってください');
  const body={text:file?file.text:typed,from:file?'file':'paste',filename:file?file.name:'',name:$('#textname').value.trim()};
  let ok=false; ABORT=new AbortController(); setSending(true,true);
  try{
    say(msg,'info','テキストの取り込みを依頼しています…');
    const j=await postUrl(body,'/api/text');
    if(!j.ok){say(msg,'err','失敗: '+j.error+'。入力は残してあります。'); return;}
    ok=true; TEXTFILE=null; $('#textbody').value=''; $('#textname').value='';
    sayDone(msg,'1件を受け付けました',[j.name],['章の分け方の案づくりに進みます。',...ASK_NOTES]);
  }catch(err){
    const stopped=err.name==='AbortError';
    say(msg,stopped?'info':'err',(stopped?'中止しました。':'送れませんでした（'+why(err)+'）。もう一度送ってください。')+'入力は残してあります。すでにサーバーが受け付けていた場合は、下の一覧に出ます。');
  }finally{
    setSending(false);
    if(ok) WATCH=Date.now()+WATCH_MS;
    refresh();
  }
}
for(const r of document.querySelectorAll('input[name=mode]')) r.onchange=()=>{
  syncMode(); say($('#msg'),'info',''); syncSend();
};
// 戻る・進むでは、ブラウザが選択と入力を戻すが、change は起きない。表示のたびに、欄と送るボタンを合わせ直す
addEventListener('pageshow',()=>{syncMode(); syncSend(); syncText();});
// 送るボタンは、どの取り込み方でも同じ1つ。名前だけ、取り込み方に合わせる（PDF は、選んだものがあるときだけ出す）
function syncSend(){
  const m=mode(), b=$('#sendgo');
  b.textContent=m==='video'?'動画を送る':m==='url'?'URL を送る':m==='text'?'テキストを送る':'PDF を送る'; b.hidden=m==='pdf'&&!STAGED.length;
}
$('#sendgo').onclick=()=>{
  if(locked()) return;
  if(mode()==='text') return sendText();
  if(mode()!=='pdf') return $('#urlform').requestSubmit();
  if(!STAGED.length) return;
  const refs=refList(); if(refs===null) return;  // URL の形が違うときは、送らない（PDF の選びは、そのまま）
  const list=STAGED; STAGED=[]; showStaged(); upload(list,refs); clearRefs();
};
$('#urlform').addEventListener('input',()=>{$('#urlerr').hidden=true; syncMerge();});
$('#urlform').addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.tagName==='INPUT'){e.preventDefault(); $('#sendgo').click();}});
// URL は、1度に3つまで。2つ目・3つ目の欄は、「URLを1つ追加」で出し、「この URL を消す」で戻せる（出している欄は、どれも URL が必須）
const MAXURL=3;
const urlRows=()=>[...document.querySelectorAll('#urlform .urlrow')];
const rowUrl=r=>r.querySelector('input[type=url]'), rowName=r=>r.querySelector('input[type=text]');
function syncUrlRows(){
  const left=MAXURL-urlRows().filter(r=>!r.hidden).length;
  $('#addurl').hidden=left<=0; $('#addurl-t').textContent='URLを1つ追加（あと'+left+'つ）'; $('#urlmax').hidden=left>0;  // 文字だけを書き換える（先頭の「＋」アイコンを残す）
  syncMerge();
}
function setFail(r,text){  // 取り込めなかった URL の欄に、理由を出す（入力は残す）。text が空なら消す
  const p=r.querySelector('.urlfail'); p.textContent=text||'';
  if(text){r.dataset.fail='1'; rowUrl(r).setAttribute('aria-invalid','true');} else {delete r.dataset.fail; if(!rowUrl(r).closest('.urlrow').querySelector('.urlbad').textContent) rowUrl(r).removeAttribute('aria-invalid');}
}
const emptyRow=r=>{setFail(r,''); rowUrl(r).value=''; rowName(r).value='';};
function compactRows(){  // 空いた欄（受け付けて消えたもの）を詰めて、残った URL を上から並べ直す（1つ目の欄を、空のままにしない）
  const rows=urlRows(), keep=rows.filter(r=>rowUrl(r).value.trim()).map(r=>({u:rowUrl(r).value,n:rowName(r).value,f:r.querySelector('.urlfail').textContent}));
  rows.forEach((r,i)=>{
    const k=keep[i]; rowUrl(r).value=k?k.u:''; rowName(r).value=k?k.n:''; setFail(r,k?k.f:'');
    r.hidden=i>0&&!k;
  });
  syncUrlRows();
}
function clearRow(r){setFail(r,''); rowUrl(r).value=''; rowName(r).value=''; showUrlBad(rowUrl(r),false); if(r!==urlRows()[0]) r.hidden=true; syncUrlRows();}
$('#addurl').onclick=()=>{const r=urlRows().find(x=>x.hidden); if(!r||locked()) return; r.hidden=false; syncUrlRows(); rowUrl(r).focus();};
for(const b of document.querySelectorAll('.urlrm')) b.onclick=()=>{clearRow(b.closest('.urlrow')); compactRows(); layout(); $('#addurl').focus();};
// URL の欄から離れたとき、URL の形でなければ、欄のすぐ下に知らせる（空欄は、送るときに確かめる）。直し始めたら消す
const isUrl=s=>{if(!/^https?:[/][/]/i.test(s)) return false; try{return !!new URL(s).hostname;}catch(e){return false;}};
function showUrlBad(input,bad){
  $('#'+input.id+'-bad').textContent=bad?'URL の形になっていません。http:// または https:// で始まる URL を入れてください':'';
  if(bad) input.setAttribute('aria-invalid','true'); else input.removeAttribute('aria-invalid');
}
// 押している途中で文を足すと、下のボタンがずれて、クリックが効かなくなる。ボタンを離してから出す
let PRESSING=false;
addEventListener('pointerdown',()=>{PRESSING=true;},true);
for(const ev of ['pointerup','pointercancel']) addEventListener(ev,()=>{PRESSING=false;},true);
for(const input of urlRows().map(rowUrl)){
  const check=()=>{const v=input.value.trim(); showUrlBad(input,document.activeElement!==input&&!!v&&!isUrl(v));};
  input.addEventListener('blur',()=>{
    if(!PRESSING) return check();
    const later=()=>{removeEventListener('pointerup',later); removeEventListener('pointercancel',later); setTimeout(check);};
    addEventListener('pointerup',later); addEventListener('pointercancel',later);
  });
  input.addEventListener('input',()=>showUrlBad(input,false));
}
// PDF は、選ぶ（ドロップする）と送る一覧に入り、「PDF を送る」を押したときだけ送る（URL と同じく、送る前に確かめられる）
let STAGED=[];
const isPdf=f=>/[.]pdf$/i.test(f.name)||f.type==='application/pdf';
// 参考資料の URL は、PDF が1件のときだけ添えられる（複数のときは、どれに付くかが曖昧になるため、欄を隠して理由を出す）
function refList(){
  if(STAGED.length!==1||!$('#refon').checked) return [];
  const urls=['#ref1','#ref2','#ref3'].map(id=>$(id).value.trim()).filter(Boolean);
  const bad=urls.find(u=>!isUrl(u));
  $('#refbad').textContent=bad?'URL の形になっていません: '+bad+'（http:// または https:// で始まる URL を入れてください）':'';
  return bad?null:urls;
}
function clearRefs(){for(const id of ['#ref1','#ref2','#ref3']) $(id).value=''; $('#refon').checked=false; $('#refpanel').hidden=true; $('#refbad').textContent='';}
$('#refon').onchange=()=>{$('#refpanel').hidden=!$('#refon').checked; if($('#refon').checked) $('#ref1').focus();};
function showStaged(){
  $('#refbox').hidden=STAGED.length!==1; $('#refmulti').hidden=STAGED.length<2;
  $('#staged').hidden=!STAGED.length;
  $('#staged-t').textContent=STAGED.length?'送る PDF（'+STAGED.length+'件）。まだ送っていません。':'';
  $('#stagedlist').innerHTML=STAGED.map(f=>`<li><span class="dname">${esc(f.name)}</span><span class="dsize">${fmtSize(f.size)}</span></li>`).join('');
  syncSend();
}
function stage(files){
  if(locked()) return;
  const bad=[];
  for(const f of files){
    if(!isPdf(f)){bad.push(f.name); continue;}
    if(!STAGED.some(x=>x.name===f.name&&x.size===f.size)) STAGED.push(f);
  }
  say($('#msg'),bad.length?'err':'info',bad.length?'PDF ではないので、選べません: '+bad.join('、')+'。PDF を選んでください。':'');
  showStaged(); if(STAGED.length) $('#sendgo').focus();
}
$('#clearpdf').onclick=()=>{STAGED=[]; showStaged(); $('#file').focus();};
$('#file').onchange=e=>{stage(e.target.files); e.target.value='';};
for(const ev of ['dragover','dragenter']) $('#drop').addEventListener(ev,e=>{e.preventDefault();if(locked()){e.dataTransfer.dropEffect='none';return;} $('#drop').classList.add('over')});
for(const ev of ['dragleave','drop']) $('#drop').addEventListener(ev,e=>{e.preventDefault();$('#drop').classList.remove('over')});
$('#drop').addEventListener('drop',e=>stage(e.dataTransfer.files));
// URL のファイル（1行に1つ）は、選ぶと送る一覧に入り、「URL を送る」を押したときだけ送る（PDF と同じ手順）。読み取りは、サーバーが行う（15本まで）
let URLSTAGED=[], URLGROUPS=null;  // URLGROUPS: ファイルが「===」で区切ってあるときの、まとまりごとの URL（無ければ null）
function showUrlStaged(){
  const box=$('#urlstaged'); if(!box) return syncMerge();  // クラウド版には、ファイルの入口が無い
  box.hidden=!(fileOn()&&URLSTAGED.length);
  const count=URLGROUPS?URLSTAGED.length+'本を、'+URLGROUPS.length+'件の資料にします':URLSTAGED.length+'本';
  $('#urlstaged-t').textContent=URLSTAGED.length?'送る URL（'+count+'）。まだ送っていません。':'';
  $('#urlstagedlist').innerHTML=URLGROUPS?URLGROUPS.map((g,i)=>`<li><span class="dsize">資料${i+1}</span><span class="dname">${g.map(esc).join('<br>')}</span></li>`).join('')
    :URLSTAGED.map(u=>`<li><span class="dname">${esc(u)}</span></li>`).join('');
  syncMerge();
}
if($('#urlfile')){
  $('#urlfileon').onchange=()=>{$('#urlerr').hidden=true; syncUrlSource();};
  $('#clearurlfile').onclick=()=>{URLSTAGED=[]; URLGROUPS=null; showUrlStaged(); $('#urlfile').focus();};
  const readUrlFile=async f=>{
    if(!f||locked()) return;
    const msg=$('#msg');
    if(f.size>65536) return say(msg,'err',f.name+' は大きすぎます（URL を書いたテキストファイルを選んでください）。');
    try{
      const j=await getJSON('/api/url-list',{method:'POST',headers:{'Content-Type':'application/json','X-Token':TOKEN},body:JSON.stringify({text:await f.text()}),timeout:30000});
      if(!j.ok){URLSTAGED=[]; URLGROUPS=null; showUrlStaged(); return say(msg,'err',f.name+': '+j.error);}  // 前に選んだものを、そのまま送らないように外す
      URLSTAGED=j.urls; URLGROUPS=j.groups; showUrlStaged();
      say(msg,j.skipped.length?'err':'info',j.skipped.length?'読み飛ばした行があります: '+j.skipped.map(x=>x.line+'行目（'+x.reason+'）').join('、')+'。送る前に確かめてください。':'');
      $('#sendgo').focus();
    }catch(err){say(msg,'err',f.name+' を読めませんでした（'+why(err)+'）。');}
  };
  $('#urlfile').onchange=e=>{const f=e.target.files[0]; e.target.value=''; readUrlFile(f);};
  for(const ev of ['dragover','dragenter']) $('#urlfile-l').addEventListener(ev,e=>{e.preventDefault(); if(locked()){e.dataTransfer.dropEffect='none';return;} $('#urlfile-l').classList.add('over');});
  for(const ev of ['dragleave','drop']) $('#urlfile-l').addEventListener(ev,e=>{e.preventDefault(); $('#urlfile-l').classList.remove('over');});
  $('#urlfile-l').addEventListener('drop',e=>readUrlFile(e.dataTransfer.files[0]));
}
$('#urlform').onsubmit=async e=>{
  e.preventDefault();
  if(locked()) return;
  const msg=$('#msg'), ue=$('#urlerr'); ue.hidden=true; ue.textContent='';
  const bad=t=>{ue.textContent=t; ue.hidden=false;};  // 入力欄にフォーカスしない（キーボードが出て、画面が狭くなるため）。ボタンの上に出す
  if(fileOn()) return URLSTAGED.length?sendStaged(msg):bad('URL を書いたファイルを選んでください');
  const list=urlRows().filter(r=>!r.hidden).map(r=>({r,url:rowUrl(r).value.trim(),name:rowName(r).value.trim()}));  // 出している欄は、どれも URL が必須（要らない欄は「この URL を消す」）
  const blank=list.findIndex(x=>!x.url);
  if(blank>=0) return bad(list.length>1?(blank+1)+'つ目の URL を入れてください'+(blank>0?'（要らないときは、「この URL を消す」で消します）':''):'URL を入れてください');
  if(new Set(list.map(x=>x.url)).size<list.length) return bad('同じ URL が2つあります。1つにしてください');
  // 1つずつ順に送る。複数のときは、何件目かを出し、止まったら、どこまで受け付けたかを書く（受け付けた欄だけ消し、残りの入力は残す）
  const head=i=>list.length>1?'（'+(i+1)+'/'+list.length+'件目）':'';
  const done=[], sofar=()=>done.length?' 受け付けたもの: '+done.join('、')+'。':'';
  const rest=()=>list.length>done.length?' 受け付けていない URL は、入力に残してあります。':'';
  const video=mode()==='video';  // 動画は、1本ずつ（URL の欄は1つ）。送る前に、長さ・字幕の有無をサーバーが確かめる
  const merge=!video&&$('#urlmerge').checked&&list.length>1;  // まとめるときは、全部の URL を1回で送り、1つの資料にする
  for(const x of list) setFail(x.r,'');  // 前に出した失敗の理由は、送り直すときに消す
  ABORT=new AbortController(); setSending(true,true);
  try{
    if(!video&&!await resolveTaken(merge?[{url:list[0].url,name:list[0].name}]:list.map(x=>({url:x.url,name:x.name})),msg)) return;
    if(merge){
      say(msg,'info','URL の取り込みを依頼しています…');
      const j=await postUrl({url:list[0].url,urls:list.map(x=>x.url),name:list[0].name});
      if(!j.ok){say(msg,'err','失敗: '+j.error+'。入力は残してあります。'); return;}
      for(const x of list){done.push(j.name); emptyRow(x.r);}
      $('#urlmerge').checked=false;
      sayDone(msg,mergedDone(list.length),[j.name],[]);
      return;
    }
    for(const [i,x] of list.entries()){
      say(msg,'info',head(i)+(video?'動画を確かめています（長さと字幕。数秒かかります）…':'URL の取り込みを依頼しています…'));
      const j=await postUrl(video?{url:x.url,name:x.name,kind:'video'}:{url:x.url,name:x.name});
      if(!j.ok){setFail(x.r,'この URL は受け付けられませんでした: '+j.error); say(msg,'err',head(i)+x.url+' を受け付けられませんでした（'+j.error+'）。'+sofar()+rest()); break;}
      done.push(j.name); emptyRow(x.r);  // 受け付けた欄は空けて、すぐ次を入れられるようにする（変換の失敗は、下の一覧に出る）
    }
    if(done.length===list.length){  // 受け付けたことは、一覧に出るので、残さない（右下のお知らせで、しばらく見せる）
      sayDone(msg,done.length+'件を受け付けました',done,[video?'動画の字幕を取り出してから、質問の用意に進みます。':'Web ページを PDF に変換してから、章の分け方の案を作ります。',...ASK_NOTES]);
    }
  }catch(err){
    const stopped=err.name==='AbortError';
    say(msg,stopped?'info':'err',(stopped?'中止しました。すでにサーバーが受け付けていた場合は、下の一覧に出ます。':'送れませんでした（'+why(err)+'）。もう一度送ってください。すでに受け付けていた場合は、下の一覧に出ます。')+sofar()+rest());
  }
  finally{
    compactRows(); setSending(false);  // 送れていない入力だけを、上に詰めて残す
    if(done.length) WATCH=Date.now()+WATCH_MS;
    refresh();  // 「まとめる」の早い return でも、必ず通す（通さないと、一覧と「こたえる」の件数が古いまま）
  }
};
async function sendStaged(msg){
  // 送る単位（1つ = 1つの資料）。区切りのあるファイルは、まとまりごと。無ければ、1本ずつか、まとめるチェックで全部を1つ
  const grouped=!!URLGROUPS, merge=!grouped&&$('#urlmerge').checked&&URLSTAGED.length>1;
  const list=grouped?URLGROUPS:merge?[URLSTAGED]:URLSTAGED.map(u=>[u]);
  const total=URLSTAGED.length, unit=grouped?'件':'本', done=[], failed=[];
  const keep=rest=>{URLSTAGED=rest.flat(); URLGROUPS=grouped&&rest.length?rest:null; showUrlStaged();};  // 送れなかったものだけを残す
  const post=g=>postUrl({url:g[0],urls:g.length>1?g:undefined,from_file:true});
  ABORT=new AbortController(); setSending(true,true);
  try{
    if(!await resolveTaken(list.map(g=>({url:g[0],name:''})),msg)) return;
    if(merge){
      say(msg,'info','URL の取り込みを依頼しています…');
      const j=await post(list[0]);
      if(!j.ok) return say(msg,'err','失敗: '+j.error+'。送る URL は残してあります。');
      done.push(list[0]); keep([]); $('#urlmerge').checked=false;
      return sayDone(msg,mergedDone(total),[j.name],[]);
    }
    for(const [i,g] of list.entries()){  // 1件の失敗で止めない。最後に、失敗したものを書く
      say(msg,'info','（'+(i+1)+'/'+list.length+unit+'目）URL の取り込みを依頼しています…');
      const j=await post(g);
      if(j.ok) done.push(g); else failed.push({g,error:j.error});
    }
    keep(failed.map(x=>x.g));
    if(failed.length) say(msg,'err',done.length+unit+'を受け付けました。受け付けられなかったもの: '+failed.map(x=>x.g.join(' と ')+'（'+x.error+'）').join('、')+'。送る URL に残してあります。');
    else sayDone(msg,done.length+unit+'を受け付けました',[],ASK_NOTES);
  }catch(err){
    const stopped=err.name==='AbortError';
    say(msg,stopped?'info':'err',(stopped?'中止しました。':'送れませんでした（'+why(err)+'）。')+'すでにサーバーが受け付けたものは、下の一覧に出ます。受け付けたもの: '+(done.length?done.length+unit:'なし')+'。');
    keep(list.filter(g=>!done.includes(g)));
  }finally{
    setSending(false);
    if(done.length) WATCH=Date.now()+WATCH_MS;
    refresh();
  }
}
const load=async()=>{
  let j;
  try{j=await renderList('new',()=>'');}
  catch(e){if(!READY){READY=true; layout();} throw e;}  // 状況を読み込めなくても、「確かめています」で止めない（理由は、一覧の欄に出る）
  READY=true;
  const rows=j.books.filter(b=>GROUPS.new.includes(b.label));
  LISTED=rows.length>0; ACTIVE=rows.some(b=>b.label!=='変換できません'); RUNNING=rows.some(b=>b.label!=='変換できません'&&!b.stalled); MINE=j.books.some(b=>MY_TURN.includes(b.label)); layout();
  return j;
};
autoLoad(load,false);
""",
    ),
    "/progress": (
        "こたえる",
        """
<div class="phead"><h1>こたえる</h1><p>よみものを作成するために、質問に答えるフェーズです。</p><p id="upd" class="hint upd"><span class="pulse" aria-hidden="true"></span><span id="updt">読み込み中…</span>UPDNOW</p></div>
<p id="gmsg" class="msg" role="status"></p>
<div id="list"><p class="empty loading" role="status"><span class="spin" aria-hidden="true"></span> 読み込み中…</p></div>""",
        """
const load=()=>renderList('progress',j=>{  // 空の理由と、次にやること。取り込み中のものがあれば、そちらへ案内する
  const n=j.books.filter(b=>GROUPS.new.includes(b.label)).length;
  return n?`進行中のものはありません。取り込み中のものが ${n} 件あります。質問の用意ができると、ここに出ます（<a href="/new">わたす</a>で進み具合を見られます）。`
    :'対象はありません。<br><a href="/new">わたす</a>から PDF・URL・動画・テキストを送ってほしいです。';
});
autoLoad(load,false);
""",
    ),
    "/library": (
        "よむ",
        """
<div class="phead"><h1>よむ</h1><p>タイトルを押すと、要約・参考文献・PDF を確認できます。<span id="keep" role="status"></span> <a href="/find">過去の資料から探す</a></p><p id="upd" class="hint upd"><span class="pulse" aria-hidden="true"></span><span id="updt">読み込み中…</span>UPDNOW</p></div>
<section id="pinbar" class="pinbar" aria-labelledby="pinh" hidden><h2 id="pinh" class="pinhead"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 3.5h6l-.8 5.5 3 3.2V14H6.8v-1.8L9.8 9zM12 14v6.5"/></svg>Pinned<span id="pinn" class="pinn"></span></h2><ul id="pinlist" class="pinlist"></ul></section>
<div id="pinmsg" class="pinmsg" role="status"></div>
<form id="search" class="search" role="search" aria-label="完了した資料の検索" hidden>
<div class="sbar"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5L20 20"/></svg><label class="sr-only" for="q">タイトル・要約で検索</label><input id="q" type="search" placeholder="タイトル・要約で検索" autocomplete="off" aria-controls="list"></div>
<div class="sconds"><fieldset class="skind"><legend class="sr-only">種別</legend><span class="slead" aria-hidden="true">種別</span>
<label><input type="radio" name="qkind" value="" checked> すべて</label>
<label><input type="radio" name="qkind" value="PDF"> PDF</label>
<label><input type="radio" name="qkind" value="URL"> URL</label>
<label data-optional hidden><input type="radio" name="qkind" value="動画"> 動画</label>
<label data-optional hidden><input type="radio" name="qkind" value="テキスト"> テキスト</label>
</fieldset>
<fieldset id="sstate" class="skind"><legend class="sr-only">Issue の状態</legend><span class="slead" aria-hidden="true">Issue</span>
<div class="seg">
<label><input type="radio" name="qstate" value="open" checked> オープン</label>
<label><input type="radio" name="qstate" value="closed"> クローズ済み</label>
</div></fieldset>
</div>
<p id="scount" class="hint" role="status"></p>
</form>
<div id="bulk" class="bulk" role="group" aria-label="サマリー Issue をまとめて操作" hidden>
<div class="bsel"><label><input type="checkbox" id="pickall"> このページをすべて選ぶ</label><span id="pickn" class="hint" role="status"></span></div>
<div id="bacts" class="bacts none">
<button id="bclose" class="btn toclose" type="button">Close</button>
<button id="breopen" class="btn toopen" type="button" hidden>Reopen</button>
<span class="bmg"><button id="bmerge" class="btn" type="button" aria-disabled="true" aria-describedby="bmerge-h">選んだものをまとめる</button><span class="tipwrap"><button id="binfo" class="iconbtn" type="button" aria-label="まとめる機能の説明" aria-expanded="false" aria-controls="bmerge-h"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg></button><span id="bmerge-h" class="tip" hidden>2〜5件を選ぶと、1つのサマリー Issue にまとめられます（元の Issue は変わりません）。</span></span></span>
</div>
<p id="bmsg" class="msg" role="status"></p>
</div>
PAGER
<div id="list" role="region" aria-label="完了した資料" tabindex="-1"><p class="empty loading" role="status"><span class="spin" aria-hidden="true"></span> 読み込み中…</p></div>""",
        """
const load=()=>renderList('library',j=>{
  const n=j.books.filter(b=>GROUPS.progress.includes(b.label)).length;
  return n?`完了したものはまだありません。進行中のものが ${n} 件あります（<a href="/progress">こたえる</a>で進み具合を見られます）。`
    :'完了したものはまだありません。<a href="/new">わたす</a>から PDF・URL・動画・テキストを送ると、仕上がったものがここに出ます。';
});
autoLoad(load,false);
""",
    ),
}


# トップの見出し。マーカーの色は apply_highlights.GROUPS（唯一の定義）から作る
LEGEND = "".join(
    f'<li><mark style="background:#{"".join(f"{round(c * 255):02X}" for c in g.color)}">{escape(g.label)}</mark>'
    f"<span>{escape(g.description)}</span></li>"
    for g in GROUPS.values()
)
HERO = f"""<section class="hero" aria-labelledby="hero-title">
<svg class="net" viewBox="0 0 960 300" aria-hidden="true" focusable="false"><defs><linearGradient id="gc" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#00754A"/><stop offset="1" stop-color="#1E3932"/></linearGradient><filter id="sh" x="-30%" y="-30%" width="160%" height="170%"><feDropShadow dx="0" dy="6" stdDeviation="7" flood-color="#1E3932" flood-opacity=".22"/></filter></defs><path class="ln" d="M130 150H830"/><path class="ln" d="M360 150L300 70H270M360 150L300 230H270M600 150L660 70H690M600 150L660 230H690"/><circle class="dt" cx="300" cy="70" r="4.5"/><circle class="dt" cx="300" cy="230" r="4.5"/><circle class="dt" cx="660" cy="70" r="4.5"/><circle class="dt" cx="660" cy="230" r="4.5"/><g class="fl"><rect x="30" y="100" width="100" height="100" rx="28" class="wt" filter="url(#sh)"/><g class="wi" transform="translate(55.0 125.0) scale(2.083)"><path d="M7 3h7l4 4v14H7z"/><path d="M14 3v4h4"/><path d="M9.5 12.5h5M9.5 16.5h5"/></g></g><g class="fl b"><rect x="190" y="30" width="80" height="80" rx="22" class="wt" filter="url(#sh)"/><g class="wi" transform="translate(210.0 50.0) scale(1.667)"><path d="M10 14a4 4 0 005.7 0l3-3a4 4 0 00-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 00-5.7 0l-3 3a4 4 0 005.7 5.7l1-1"/></g></g><g class="fl c"><rect x="190" y="190" width="80" height="80" rx="22" fill="#D4E9E2" filter="url(#sh)"/><g class="ci" transform="translate(210.0 210.0) scale(1.667)"><circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M20 4L8.1 15.9M14.5 14.5L20 20M8.1 8.1L12 12"/></g></g><g class="fl"><rect x="410" y="90" width="120" height="120" rx="34" fill="url(#gc)" filter="url(#sh)"/><rect x="442" y="106" width="56" height="88" rx="7" fill="#fff"/><rect x="450" y="118" width="40" height="10" rx="2.5" fill="#8CD1FF"/><rect x="450" y="135" width="26" height="4" rx="2" fill="#C9D3CF"/><rect x="450" y="145" width="40" height="10" rx="2.5" fill="#99E680"/><rect x="450" y="162" width="32" height="4" rx="2" fill="#C9D3CF"/><rect x="450" y="171" width="40" height="10" rx="2.5" fill="#FF8080"/></g><g class="fl c"><rect x="690" y="30" width="80" height="80" rx="22" fill="#8CD1FF" filter="url(#sh)"/><g class="ci" transform="translate(710.0 50.0) scale(1.667)"><path d="M5 11V8.5A2.5 2.5 0 017.5 6H8M5 11h4.5v5.5H5zM14 11V8.5A2.5 2.5 0 0116.5 6H17M14 11h4.5v5.5H14z"/></g></g><g class="fl b"><rect x="690" y="190" width="80" height="80" rx="22" fill="#99E680" filter="url(#sh)"/><g class="ci" transform="translate(710.0 210.0) scale(1.667)"><circle cx="12" cy="12" r="9"/><path d="M8 12.5l3 3 5-6"/></g></g><g class="fl"><rect x="830" y="100" width="100" height="100" rx="28" class="wt" filter="url(#sh)"/><g class="wi" transform="translate(855.0 125.0) scale(2.083)"><rect x="6.5" y="2.5" width="11" height="19" rx="2.5"/><path d="M9.5 7h5v3.2h-5zM9.5 12.2h5v3.2h-5z"/></g></g></svg>
<h1 id="hero-title">ポイントだけ先に押さえたい！</h1>
<ol class="flow" aria-label="できること">
<li><strong>PDF・URL・動画・テキストをわたす</strong><p>雑誌・書籍の PDF、Web ページの URL、YouTube の動画の URL、テキストを送信</p></li>
<li><strong>必要な章・記事を選ぶ</strong><p>読みたい章・記事だけを選択</p></li>
<li><strong>重要箇所にマーカー</strong><p>Claude が、3色マーカーPDFか Issue を作成</p><ul class="legend" aria-label="マーカーの色">{LEGEND}</ul></li>
<li><strong>成果物を確認</strong><p>PDFはダウンロードもOK</p></li>
</ol>
<p class="cta"><a class="btn primary" href="/new">PDF・URL・動画・テキストをわたす</a></p>
<dl>
<div><dt>どぱがき とは</dt><dd>「ドーパミン」と「ガキ」を合わせたネットスラング。短い刺激に慣れて、長い文章に集中しにくい状態を、自虐を込めた言い方。</dd></div>
<div><dt>リソースの有効利用</dt><dd>文章を頭からお尻まで読むのは大変。負荷少なく、ポイント流し読みで全体をサクッと把握したい。</dd></div>
</dl>
</section>"""


def _pager_button(go: str, label: str, path: str) -> str:
    return (
        f'<button class="iconbtn" type="button" data-go="{go}" aria-label="{label}" title="{label}" aria-controls="list">'
        f'<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="{path}"/></svg></button>'
    )


PAGER = (
    '<nav id="pager" class="pager" aria-label="一覧のページ送り" hidden>'
    + _pager_button("first", "最初へ", "M12 6l-6 6 6 6M18 6l-6 6 6 6")
    + _pager_button("prev", "前へ", "M15 6l-6 6 6 6")
    + '<span id="pnum" class="pnum" role="status"></span>'
    + _pager_button("next", "次へ", "M9 6l6 6-6 6")
    + _pager_button("last", "最後へ", "M6 6l6 6-6 6M12 6l6 6-6 6")
    + "</nav>"
)


PAGES = {path: (t, body.replace("UPDNOW", UPDATE_BUTTON), s) for path, (t, body, s) in PAGES.items()}

# 資料の詳細を確認するページ（要約と「質問して確かめる」。#143）。中身は chat_page.py にまとめ、ここでは登録だけをする
CSS += chat_page.CSS + related_page.CSS
PAGES["/chat"] = chat_page.PAGE
PAGES["/find"] = related_page.PAGE  # 過去の Issue を言葉で探すページ（#173）


# メモ（外すときは、この4行と ui/memo*.py を消す。docs/workflow.md の「メモ帳」）
NAV.insert(0, memo_page.NAV_ITEM)
ICON_NAV["/memo"] = memo_page.ICON
PAGES["/memo"] = memo_page.PAGE
CSS += memo_page.CSS


def render_page(path: str, token: str = "") -> str | None:
    """メニュー・わたす・こたえる・よむの各ページ。共通の枠（ヘッダー・メニュー）の中に、本文を入れる。"""
    if path not in PAGES:
        return None
    title, body, script = PAGES[path]
    body = body.replace("HERO", HERO).replace("PAGER", PAGER)
    if repo_guard.is_remote():  # クラウド版は、YouTube に取得元の IP を断られるので、動画の入口を出さない
        body = related_page.without_sessions(
            without_video(body).replace(URLFILE_BLOCK, "")
        )  # URL のファイルは、PC で動かす版だけ
    return frame(
        "/library" if path in ("/chat", "/find") else path, title, body, script, token
    )  # 詳細（チャット）は「よむ」の中のページ


URLFILE_BLOCK = '<div id="urlfilebox" class="urlfilebox">\n<label class="fchk fswitch"><input id="urlfileon" type="checkbox" role="switch" autocomplete="off" aria-controls="urlfilepanel"><span>URL を書いたファイルで、まとめて送る（15本まで）</span></label>\n<div id="urlfilepanel" hidden>\n<ul id="urlfile-h" class="ulist">\n<li>テキストファイル（.txt）に、1行に1つ、URL を書く</li>\n<li>空行と、# で始まる行（コメント）は、読み飛ばす</li>\n<li>ふつうは、1本ずつ別の資料にする</li>\n<li>=== の行で区切ると、まとまりごとに1つの資料にする（1つのまとまりは、URL 3つまで）</li>\n<li>「１つのよみものにまとめる」にチェックすると、ファイルの URL 全部を1つにまとめる</li>\n</ul>\n<label id="urlfile-l" class="drop" for="urlfile">ここに .txt をドロップ、またはクリックして選ぶ<input id="urlfile" class="sr-only" type="file" accept=".txt,text/plain" aria-describedby="urlfile-h"></label>\n</div>\n<section id="urlstaged" class="staged" hidden aria-labelledby="urlstaged-t"><div class="notehead"><p id="urlstaged-t" class="flabel" role="status"></p><button id="clearurlfile" class="btn small" type="button">選び直す</button></div><ul id="urlstagedlist" class="stagedlist"></ul></section>\n</div>\n'


VIDEO_RADIO = '<label><input type="radio" name="mode" value="video"> YouTube の動画</label>\n'


def without_video(body: str) -> str:
    """動画（YouTube）の入口の文言を、取り除く（ラジオボタンと、説明の中の言及）。"""
    return (
        body.replace(VIDEO_RADIO, "")
        .replace(
            "PDF、Web ページの URL、YouTube の動画の URL、テキストを送ると", "PDF、Web ページの URL、テキストを送ると"
        )
        .replace("PDF・URL・動画・テキスト", "PDF・URL・テキスト")
        .replace("Web ページの URL、YouTube の動画の URL、テキストを送信", "Web ページの URL、テキストを送信")
    )


def frame(path: str, title: str, body: str, script: str, token: str = "") -> str:
    """共通の枠（ヘッダー・メニュー・設定）。path は、メニューで「いまのページ」にする場所。"""

    def links() -> str:
        badge = (
            '<span id="nav-ask" class="badge" hidden><span id="nav-ask-n" aria-hidden="true"></span>'
            '<span id="nav-ask-sr" class="sr-only"></span></span>'
        )
        return "".join(
            f'<a href="{href}"{" aria-current=page" if href == path else ""}>'
            f'{ICON_NAV[href]}<span class="navt">{name}</span>{badge if href == "/progress" else ""}</a>'
            for href, name in NAV
        )

    return (
        '<!doctype html>\n<html lang="ja"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="light dark">'
        f"<title>{title} - {PRODUCT}</title><style>{CSS}</style>"
        f"<script>{THEME_INIT}</script></head><body>"
        '<a class="skip" href="#main">本文へ移動</a>'
        '<header class="top"><div class="top-in">'
        f'<a class="brand" href="/"{" aria-current=page" if path == "/" else ""}><span>{PRODUCT}</span></a>'
        f'<nav class="tabs" aria-label="ページ">{links()}</nav>'
        '<button id="gear" class="iconbtn gear" type="button" popovertarget="setpanel" aria-label="設定">'
        f'{ICON_GEAR}<span id="gear-dot" class="dot" aria-hidden="true" hidden></span></button>'
        '<div id="setpanel" class="setpanel" popover role="dialog" aria-labelledby="set-h">'
        '<p id="set-h" class="settitle">設定</p>'
        '<div class="setrow"><span aria-hidden="true">ダークモード</span>'
        '<button id="theme" class="theme" type="button" role="switch" aria-checked="false" aria-label="ダークモード">'
        f'<span class="opt sun">{ICON_SUN}</span><span class="opt moon">{ICON_MOON}</span></button></div>'
        '<div class="setrow"><span aria-hidden="true">通知</span>'
        '<button id="notify-sw" class="theme" type="button" role="switch" aria-checked="false" aria-label="通知" aria-describedby="notify-hint">'
        f'<span class="opt sun">{ICON_BELL_OFF}</span><span class="opt moon">{ICON_BELL}</span></button></div>'
        '<p id="notify-hint" class="hint" hidden></p>'
        "</div></div></header>"
        f'<main id="main" tabindex="-1">{body}</main>'
        "<footer><div id='monerr' class='msg err' role='alert' hidden></div></footer>"
        '<div id="sr-status" class="sr-only" role="status" aria-live="polite"></div>'
        '<div id="toasts" class="toasts" role="status" aria-live="polite"></div>'
        f"<script>const TOKEN={json.dumps(token)};{JS_COMMON}{script}</script></body></html>"
    )
