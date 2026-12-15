# ruff: noqa: E501  CSS・JS・HTML の文字列が長い
"""対応図（書類の抜粋を横に並べ、対応する所を枠と線でつなぐ画面）を、1920x836 の画像にする部品。

場面ごとに Board を作り、パネル（書類の抜粋）・枠（mark）・線（link）・吹き出し（call）を置く。
frame(keys, cur) で、keys に入っているものを描き、cur 以外は薄く、吹き出しは cur のものだけ出す。
shoot() で、場面ごとの画像（dpr 1 で 1920x836。動画に原寸で映る）を撮る。書き方は ../SKILL.md の「対応図」。
"""

import html
import json

esc = html.escape
W, H = 1920, 836
COL = {"o": "#D9480F", "b": "#1864AB", "g": "#2B8A3E", "p": "#862E9C", "r": "#C92A2A", "k": "#495057"}

CSS = """
*{box-sizing:border-box;margin:0;padding:0}
body{width:1920px;height:836px;overflow:hidden;background:#EFEBE2;font-family:"BIZ UDPGothic","BIZ UDGothic","Yu Gothic UI","Meiryo",sans-serif;color:#1d2a26}
.pn{position:absolute;background:#fff;border:2px solid #b9b2a2;border-radius:10px;box-shadow:0 3px 0 rgba(0,0,0,.06);overflow:hidden}
.pn>h3{font-size:30px;font-weight:700;background:#24382F;color:#fff;padding:6px 16px;line-height:1.3;white-space:nowrap}
.pn>h3 small{font-size:24px;font-weight:400;opacity:.85;margin-left:10px}
.pn .in{padding:8px 12px}
table{border-collapse:collapse;width:100%;font-size:28px;line-height:1.25}
th{font-size:24px;font-weight:700;color:#3b4a44;background:#E8E4DA;padding:3px 8px;text-align:center;white-space:nowrap}
td{padding:5px 5px;border-bottom:1px solid #ddd6c8;white-space:nowrap}
td.n{text-align:right;font-variant-numeric:tabular-nums;font-feature-settings:"tnum"}
td.c{text-align:center}
td.m{color:#5b665f;font-size:24px}
tr.t td{font-weight:700;background:#F5F2EA;border-top:2px solid #8f887a}
tr.d td{color:#8a8a8a;text-align:center;padding:0;line-height:1;font-size:24px}
.big td{font-size:34px;padding:10px 10px}
.box{position:absolute;border-radius:10px;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;font-size:30px;font-weight:700;line-height:1.3;border:3px solid #24382F;background:#fff}
.box small{display:block;font-size:26px;font-weight:400;margin-top:4px}
.call{position:absolute;background:#fff;border:5px solid;border-radius:16px;font-size:36px;font-weight:700;line-height:1.4;padding:12px 22px;box-shadow:0 8px 22px rgba(0,0,0,.25);z-index:5}
.call .no{display:inline-block;min-width:44px;height:44px;border-radius:22px;color:#fff;text-align:center;line-height:44px;font-size:30px;margin-right:10px;vertical-align:2px;padding:0 8px}
.x{color:#C92A2A;font-weight:700}
.ok{color:#2B8A3E;font-weight:700}
s{color:#C92A2A;text-decoration-thickness:4px}
.wrong{background:#FFE3E3 !important}
svg{position:absolute;left:0;top:0;width:1920px;height:836px;pointer-events:none;z-index:4;overflow:visible}
"""

JS = r"""
const COL=%COL%;
function rectOf(ids){
  let r=null;
  for(const id of ids){const el=document.getElementById(id); if(!el) throw new Error('no id '+id);
    const b=el.getBoundingClientRect(); r=r?{l:Math.min(r.l,b.left),t:Math.min(r.t,b.top),r:Math.max(r.r,b.right),b:Math.max(r.b,b.bottom)}:{l:b.left,t:b.top,r:b.right,b:b.bottom};}
  return r;
}
function frame(keys,cur){
  const on=k=>keys.includes(k), now=k=>cur.includes(k);
  document.querySelectorAll('[data-k]').forEach(el=>{const k=el.dataset.k; el.style.visibility=on(k)?'visible':'hidden';
    if(el.classList.contains('call')) el.style.display=now(k)?'block':'none';});
  const svg=document.getElementById('ov'); let s='';
  const op=k=>now(k)?1:0.32;
  for(const m of MARKS){ if(!on(m.k)) continue; const r=rectOf(m.ids), p=m.pad??5, c=COL[m.c];
    s+=`<rect x="${r.l-p}" y="${r.t-p}" width="${r.r-r.l+2*p}" height="${r.b-r.t+2*p}" rx="8" fill="${m.fill?c:'none'}" fill-opacity="${m.fill?0.10:0}" stroke="${c}" stroke-width="5" opacity="${op(m.k)}" ${m.dash?'stroke-dasharray="14 9"':''}/>`;
    if(m.no){const bx=r.l-p, by=r.t-p; s+=`<g opacity="${op(m.k)}"><circle cx="${bx}" cy="${by}" r="20" fill="${c}"/><text x="${bx}" y="${by+9}" font-size="26" font-weight="700" fill="#fff" text-anchor="middle">${m.no}</text></g>`;}
  }
  for(const l of LINKS){ if(!on(l.k)) continue; const a=rectOf(l.a), b=rectOf(l.b), c=COL[l.c], p=7;
    let x1,y1,x2,y2,h=true;
    const ov=Math.min(a.r,b.r)-Math.max(a.l,b.l);
    if(l.dir==='v' || (l.dir!=='h' && ov>20)){h=false; x1=(a.l+a.r)/2; x2=(b.l+b.r)/2; if(b.t>a.b){y1=a.b+p;y2=b.t-p;}else{y1=a.t-p;y2=b.b+p;}}
    else{ y1=(a.t+a.b)/2; y2=(b.t+b.b)/2; if(b.l>a.r){x1=a.r+p;x2=b.l-p;}else{x1=a.l-p;x2=b.r+p;} }
    if(l.ay!=null) y1=a.t+(a.b-a.t)*l.ay; if(l.by!=null) y2=b.t+(b.b-b.t)*l.by;
    const d=h?`M${x1},${y1} C${(x1+x2)/2},${y1} ${(x1+x2)/2},${y2} ${x2},${y2}`:`M${x1},${y1} C${x1},${(y1+y2)/2} ${x2},${(y1+y2)/2} ${x2},${y2}`;
    s+=`<g opacity="${op(l.k)}"><path d="${d}" fill="none" stroke="#fff" stroke-width="11"/><path d="${d}" fill="none" stroke="${c}" stroke-width="5" ${l.dash?'stroke-dasharray="14 9"':''} marker-end="url(#ah_${l.c})"/>`;
    if(l.t&&now(l.k)){const mx=(x1+x2)/2+(l.tx||0), my=(y1+y2)/2+(l.ty||0), w=l.t.length*27+30;
      s+=`<rect x="${mx-w/2}" y="${my-24}" width="${w}" height="48" rx="24" fill="${c}"/><text x="${mx}" y="${my+10}" font-size="28" font-weight="700" fill="#fff" text-anchor="middle">${l.t}</text>`;}
    s+='</g>';
  }
  let defs='<defs>'+Object.entries(COL).map(([k,c])=>`<marker id="ah_${k}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="${c}"/></marker>`).join('')+'</defs>';
  svg.innerHTML=defs+s;
}
"""


def cell(v, id=None, cls=None, k=None, span=None):
    return {"v": v, "id": id, "cls": cls, "k": k, "span": span}


def table(head, rows, widths=None, cls=""):
    """rows: セルのリスト。セルは文字列か cell()。行頭に "t:" / "d:" の印を付けた文字列のリストで行の種類を変える。"""
    out = [f'<table class="{cls}">']
    if widths:
        out.append("<colgroup>" + "".join(f'<col style="width:{w}px">' for w in widths) + "</colgroup>")
    if head:
        out.append("<tr>" + "".join(f"<th>{h}</th>" for h in head) + "</tr>")
    for r in rows:
        rc, rid, rk = "", None, None
        if isinstance(r, dict):
            rc, rid, rk, r = r.get("cls", ""), r.get("id"), r.get("k"), r["cells"]
        tds = []
        for c in r:
            if not isinstance(c, dict):
                c = cell(c)
            v = c["v"]
            cl = c["cls"] or (
                "n" if isinstance(v, int) or (isinstance(v, str) and v[:1].isdigit() and "," in v) else ""
            )
            if isinstance(v, int):
                v = f"{v:,}"
            a = (
                (f' id="{c["id"]}"' if c["id"] else "")
                + (f' class="{cl}"' if cl else "")
                + (f' data-k="{c["k"]}"' if c["k"] else "")
                + (f' colspan="{c["span"]}"' if c["span"] else "")
            )
            tds.append(f"<td{a}>{v}</td>")
        out.append(
            f"<tr{f' id={rid}' if rid else ''}{f' class={rc}' if rc else ''}{f' data-k={rk}' if rk else ''}>"
            + "".join(tds)
            + "</tr>"
        )
    out.append("</table>")
    return "".join(out)


class Board:
    def __init__(self, name):
        self.name, self.parts, self.marks, self.links = name, [], [], []

    def panel(self, x, y, w, h, title, inner, sub=None, k=None, id=None):
        self.parts.append(
            f'<div class="pn"{f" id={id}" if id else ""}{f" data-k={k}" if k else ""} style="left:{x}px;top:{y}px;width:{w}px;{f"height:{h}px;" if h else ""}">'
            f'<h3>{title}{f"<small>{sub}</small>" if sub else ""}</h3><div class="in">{inner}</div></div>'
        )

    def box(self, x, y, w, h, text, id=None, k=None, style=""):
        self.parts.append(
            f'<div class="box"{f" id={id}" if id else ""}{f" data-k={k}" if k else ""} style="left:{x}px;top:{y}px;width:{w}px;height:{h}px;{style}">{text}</div>'
        )

    def html(self, raw):
        self.parts.append(raw)

    def call(self, k, x, y, text, c="o", no=None, w=None):
        n = f'<span class="no" style="background:{COL[c]}">{no}</span>' if no else ""
        self.parts.append(
            f'<div class="call" data-k="{k}" style="left:{x}px;top:{y}px;border-color:{COL[c]};{f"width:{w}px;" if w else ""}">{n}{text}</div>'
        )

    def mark(self, k, ids, c="o", no=None, pad=5, fill=False, dash=False):
        self.marks.append(
            {
                "k": k,
                "ids": ids if isinstance(ids, list) else [ids],
                "c": c,
                "no": no,
                "pad": pad,
                "fill": fill,
                "dash": dash,
            }
        )

    def link(self, k, a, b, c="o", t=None, **kw):
        self.links.append(
            {
                "k": k,
                "a": a if isinstance(a, list) else [a],
                "b": b if isinstance(b, list) else [b],
                "c": c,
                "t": t,
                **kw,
            }
        )

    def page(self):
        js = JS.replace("%COL%", json.dumps(COL))
        return (
            f'<!doctype html><html lang="ja"><meta charset="utf-8"><style>{CSS}</style><body>{"".join(self.parts)}'
            f'<svg id="ov"></svg><script>const MARKS={json.dumps(self.marks, ensure_ascii=False)};const LINKS={json.dumps(self.links, ensure_ascii=False)};{js}</script></body></html>'
        )


def shoot(boards, out_dir, rel="shots"):
    """boards: [(Board, [frame])]。frame は {"keys": [...], "cur": [...]} を含む dict。
    撮った画像のパス（out_dir からの相対）を、frame["img"] に入れて返す。"""
    import os

    from playwright.sync_api import sync_playwright

    os.makedirs(os.path.join(out_dir, rel), exist_ok=True)
    with sync_playwright() as p:
        br = p.chromium.launch()
        for bd, frames in boards:
            # 場面ごとにページを作り直す（set_content を続けて使うと、前の場面の const が残って描けない）
            pg = br.new_page(viewport={"width": W, "height": H})
            errors = []
            pg.on("pageerror", lambda e, errors=errors: errors.append(str(e)))
            pg.set_content(bd.page())
            pg.evaluate("document.fonts.ready")
            for i, f in enumerate(frames):
                pg.evaluate("([k,c])=>frame(k,c)", [f["keys"], f["cur"]])
                f["img"] = f"{rel}/{bd.name}_{i}.png"
                pg.screenshot(path=os.path.join(out_dir, f["img"]))
            # パネルからはみ出した表（列が足りない）を知らせる
            over = pg.evaluate(
                "[...document.querySelectorAll('.pn')].filter(p=>{const t=p.querySelector('table');return t&&t.offsetWidth>p.clientWidth-24}).map(p=>p.querySelector('h3').textContent)"
            )
            for o in over:
                print(f"{bd.name}: 表がパネルからはみ出しています（{o}）")
            for e in errors:
                print(f"{bd.name}: {e}")
            pg.close()
        br.close()
    return boards
