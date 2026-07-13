#!/usr/bin/env python3
"""Menarini Stemline Oncology - NEWS FLASH builder (client-ready email-alert format).
Exports .docx and .pdf.  Usage: python3 build_newsflash.py <spec.json> [out_base]

Flat mode (default): flat paragraph stream (news-flash / investor / social).
Framed mode ("framed": true): boxed one-panel layout for Earnings Call Summary,
with native `table` and `figure` primitives. Gated so flat skills are untouched.

Markup inside text fields:
  **bold**   *italic*   ==yellow highlight==   [[anchor text|https://url]]   [[text|#detailed]] (internal)
Optional link colour: [[text|https://url|0070C0]]
"""
import sys, json, os, re, subprocess
import docx
from docx import Document
from docx.shared import Pt, RGBColor, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.opc.constants import RELATIONSHIP_TYPE as RT

# ---- colour system (extracted from real published PDFs) ----
GREEN="00B050"; RED="C00000"; BLUE="0070C0"; LINK="467886"; BLACK="000000"; WHITE="FFFFFF"
BAR_GREY="EDEDED"; GOLD="FFF5D9"; FONT="Arial"; BASE=11
_HERE=os.path.dirname(os.path.abspath(__file__))
def _find(*names):
    dirs=(os.path.join(_HERE,"assets"), os.path.join(os.path.dirname(_HERE),"assets"), _HERE)
    for d in dirs:
        for n in names:
            c=os.path.join(d,n)
            if os.path.exists(c): return c
    return os.path.join(os.path.dirname(_HERE),"assets",names[0])
HEADER_IMG=_find("news_flash_header.jpeg")
# Earnings Call Summary masthead (falls back to the news-flash banner if the asset is missing)
EARN_HEADER=_find("earnings_call_summary_header.png","earnings_call_summary_header.jpeg","news_flash_header.jpeg")

# ---- low level ----
def make_run(text, color=BLACK, bold=False, italic=False, underline=False,
             highlight=False, size=BASE, font=FONT):
    r=OxmlElement('w:r'); rPr=OxmlElement('w:rPr')
    rf=OxmlElement('w:rFonts')
    for k in ('w:ascii','w:hAnsi','w:cs'): rf.set(qn(k),font)
    rPr.append(rf)
    if bold: rPr.append(OxmlElement('w:b'))
    if italic: rPr.append(OxmlElement('w:i'))
    if underline: u=OxmlElement('w:u'); u.set(qn('w:val'),'single'); rPr.append(u)
    c=OxmlElement('w:color'); c.set(qn('w:val'),color); rPr.append(c)
    sz=OxmlElement('w:sz'); sz.set(qn('w:val'),str(int(size*2))); rPr.append(sz)
    if highlight: h=OxmlElement('w:highlight'); h.set(qn('w:val'),'yellow'); rPr.append(h)
    r.append(rPr)
    t=OxmlElement('w:t'); t.set(qn('xml:space'),'preserve'); t.text=text; r.append(t)
    return r

def shade_para(p, fill):
    pPr=p._p.get_or_add_pPr(); shd=OxmlElement('w:shd')
    shd.set(qn('w:val'),'clear'); shd.set(qn('w:color'),'auto'); shd.set(qn('w:fill'),fill); pPr.append(shd)

def add_bookmark(p, name, bid):
    s=OxmlElement('w:bookmarkStart'); s.set(qn('w:id'),str(bid)); s.set(qn('w:name'),name)
    e=OxmlElement('w:bookmarkEnd'); e.set(qn('w:id'),str(bid))
    p._p.insert(0,s); p._p.append(e)

def tightp(p, before=2, after=2):
    pf=p.paragraph_format; pf.space_before=Pt(before); pf.space_after=Pt(after); pf.line_spacing=1.05

# ---- table/cell helpers (framed mode) ----
def _cmar(cell,l=108,r=108,t=0,b=0):
    tcPr=cell._tc.get_or_add_tcPr(); m=OxmlElement('w:tcMar')
    for tag,v in (('w:top',t),('w:left',l),('w:bottom',b),('w:right',r)):
        e=OxmlElement(tag); e.set(qn('w:w'),str(v)); e.set(qn('w:type'),'dxa'); m.append(e)
    tcPr.append(m)
def _fill(cell,f):
    tcPr=cell._tc.get_or_add_tcPr(); s=OxmlElement('w:shd')
    s.set(qn('w:val'),'clear'); s.set(qn('w:color'),'auto'); s.set(qn('w:fill'),f); tcPr.append(s)
def _valign(cell,v):
    tcPr=cell._tc.get_or_add_tcPr(); e=OxmlElement('w:vAlign'); e.set(qn('w:val'),v); tcPr.append(e)
def _tblborders(tbl,sz='8',color='000000',inside=False):
    pr=tbl._tbl.tblPr; b=OxmlElement('w:tblBorders')
    for edge in ('top','left','bottom','right','insideH','insideV'):
        e=OxmlElement('w:'+edge)
        if edge in ('top','left','bottom','right') or inside:
            e.set(qn('w:val'),'single'); e.set(qn('w:sz'),sz); e.set(qn('w:space'),'0'); e.set(qn('w:color'),color)
        else: e.set(qn('w:val'),'nil')
        b.append(e)
    pr.append(b)
def _fixed(tbl,total,colw):
    pr=tbl._tbl.tblPr
    lay=OxmlElement('w:tblLayout'); lay.set(qn('w:type'),'fixed'); pr.append(lay)
    tw=OxmlElement('w:tblW'); tw.set(qn('w:w'),str(total)); tw.set(qn('w:type'),'dxa'); pr.append(tw)
    grid=tbl._tbl.find(qn('w:tblGrid'))
    for gc,w in zip(grid.findall(qn('w:gridCol')),colw): gc.set(qn('w:w'),str(w))
def _clear(cell):
    for p in list(cell.paragraphs): p._p.getparent().remove(p._p)

# ---- markup parser -> run dicts ----
PAT=[('link',re.compile(r'\[\[(.+?)\|(.+?)\]\]',re.S)),
     ('bold',re.compile(r'\*\*(.+?)\*\*',re.S)),
     ('hl',  re.compile(r'==(.+?)==',re.S)),
     ('ital',re.compile(r'\*(.+?)\*',re.S))]
_MDLINK=re.compile(r'(?<!\!)\[([^\]\[]+)\]\((https?://[^)\s]+|#[^)\s]+)\)')
def _md2wiki(t):
    return _MDLINK.sub(r'[[\1|\2]]', t) if t else t
def parse(text, ctx):
    text=_md2wiki(text)
    runs=[]; i=0
    while i < len(text):
        best=None
        for kind,pat in PAT:
            m=pat.search(text,i)
            if m and (best is None or m.start()<best[2].start()):
                best=(kind,pat,m)
        if best is None:
            runs.append(dict(ctx,text=text[i:])); break
        kind,pat,m=best
        if m.start()>i: runs.append(dict(ctx,text=text[i:m.start()]))
        if kind=='link':
            inner=m.group(1); parts=m.group(2).split('|')
            url=parts[0]; lc=parts[1] if len(parts)>1 else LINK
            nctx=dict(ctx,link=url,color=lc,underline=True)
            runs+=parse(inner,nctx)
        else:
            key={'bold':'bold','hl':'highlight','ital':'italic'}[kind]
            nctx=dict(ctx); nctx[key]=True
            runs+=parse(m.group(1),nctx)
        i=m.end()
    return [r for r in runs if r.get('text')]

def emit(paragraph, runs):
    """append run dicts to paragraph, wrapping linked runs in w:hyperlink."""
    part=paragraph.part; i=0
    while i < len(runs):
        r=runs[i]; link=r.get('link')
        if link:
            grp=[r]; j=i+1
            while j<len(runs) and runs[j].get('link')==link: grp.append(runs[j]); j+=1
            hl=OxmlElement('w:hyperlink')
            if link.startswith('#'): hl.set(qn('w:anchor'),link[1:])
            else:
                rid=part.relate_to(link, RT.HYPERLINK, is_external=True); hl.set(qn('r:id'),rid)
            for g in grp:
                hl.append(make_run(g['text'],color=g.get('color',LINK),bold=g.get('bold',False),
                          italic=g.get('italic',False),underline=g.get('underline',True),
                          highlight=g.get('highlight',False),size=g.get('size',BASE)))
            paragraph._p.append(hl); i=j
        else:
            paragraph._p.append(make_run(r['text'],color=r.get('color',BLACK),bold=r.get('bold',False),
                      italic=r.get('italic',False),underline=r.get('underline',False),
                      highlight=r.get('highlight',False),size=r.get('size',BASE))); i+=1

def ctx(color=BLACK,bold=False,italic=False):
    return dict(color=color,bold=bold,italic=italic,underline=False,highlight=False,link=None,size=BASE)

MARK={0:"▪",1:"•",2:"o",3:"▸"}   # square bullet dot triangle
def bullet(container, lvl, marker_color):
    lvl=max(0,min(int(lvl),3))
    p=container.add_paragraph(); tightp(p)
    pf=p.paragraph_format; pf.left_indent=Inches(0.25*(lvl+1)); pf.first_line_indent=Inches(-0.2)
    p._p.append(make_run(MARK[lvl]+"  ",color=marker_color,size=BASE,
                         font=('Symbol' if lvl==1 else FONT)))
    return p

# ---- native table + figure primitives (framed mode) ----
def render_table(container, blk):
    rows=blk["rows"]; colw=blk["colw"]; n=len(colw)
    tbl=container.add_table(rows=len(rows),cols=n); tbl.alignment=WD_TABLE_ALIGNMENT.LEFT
    _fixed(tbl,sum(colw),colw); _tblborders(tbl,'8','auto',inside=True)
    hdr_fill=blk.get("header_fill"); green_pct=blk.get("green_pct",False)
    for ri,row in enumerate(rows):
        for ci,txt in enumerate(row):
            c=tbl.cell(ri,ci); c.width=Inches(colw[ci]/1440); _cmar(c); _clear(c)
            p=c.add_paragraph(); tightp(p,1,1); is_h=(ri==0); col=BLACK
            if is_h and hdr_fill:
                _fill(c,hdr_fill); col="FFFFFF" if hdr_fill in ("224870","1F3864","002060","0070C0") else BLACK
            if (not is_h) and green_pct and ci==n-1 and str(txt) not in ("","-","nm"): col=GREEN
            emit(p, parse(str(txt), ctx(color=col,bold=is_h)))
    container.add_paragraph()

def render_figure(container, blk):
    w=blk.get("width",7.36)
    tbl=container.add_table(rows=1,cols=1); tbl.alignment=WD_TABLE_ALIGNMENT.LEFT
    _fixed(tbl,int(w*1440),[int(w*1440)]); _tblborders(tbl,'8','auto',inside=False)
    c=tbl.cell(0,0); _cmar(c); _clear(c); p=c.add_paragraph(); tightp(p,2,2)
    p.add_run().add_picture(blk["path"], width=Inches(w))
    if blk.get("caption"):
        cp=c.add_paragraph(); tightp(cp,1,2); emit(cp, parse(blk["caption"], ctx(color=BLACK,italic=True)))
    container.add_paragraph()

# ---- per-block renderer (content blocks; container = doc OR a table _Cell) ----
def render_block(container, blk, bid):
    t=blk["type"]
    if t=="headline":
        p=container.add_paragraph(); tightp(p,4,2)
        if blk.get("red"):
            p._p.append(make_run(blk["red"]+" ",color=RED,bold=True,size=BASE))
        emit(p, parse(blk.get("rest",""), ctx(color=BLACK,bold=True)))
        if blk.get("click"):
            p._p.append(make_run(" ",color=BLACK))
            emit(p, parse("[[(Click for details)|#detailed]]", ctx(color=LINK)))
    elif t=="label":
        p=container.add_paragraph(); tightp(p,4,2)
        p._p.append(make_run(blk.get("text",""),color=blk.get("color",BLUE),bold=True,italic=True,size=BASE))
    elif t=="cbullet":
        p=bullet(container, blk.get("lvl",0), BLUE)
        emit(p, parse(blk.get("text",""), ctx(color=BLUE,italic=True)))
    elif t=="drugline":
        p=container.add_paragraph(); tightp(p,4,2)
        p._p.append(make_run(blk.get("text",""),color=RED,bold=True,size=BASE))
    elif t=="datehead":
        p=container.add_paragraph(); tightp(p,2,2)
        p._p.append(make_run(blk.get("date",""),color=BLUE,bold=True,size=BASE))
        p._p.append(make_run(": ",color=BLACK,bold=True,size=BASE))
        emit(p, parse(blk.get("rest",""), ctx(color=BLACK,bold=True)))
    elif t=="dbullet":
        p=bullet(container, blk.get("lvl",0), BLACK)
        emit(p, parse(blk.get("text",""), ctx(color=BLACK)))
    elif t=="quote":
        p=container.add_paragraph(); tightp(p,2,2)
        emit(p, parse(blk.get("text",""), ctx(color=BLUE,italic=True)))
    elif t=="plain":
        p=container.add_paragraph(); tightp(p,2,2)
        emit(p, parse(blk.get("text",""), ctx(color=blk.get("color",BLACK),bold=blk.get("bold",False),
                                       italic=blk.get("italic",False))))
    elif t=="table":
        render_table(container, blk)
    elif t=="figure":
        render_figure(container, blk)
    elif t=="source":
        p=container.add_paragraph(); tightp(p,4,2)
        p._p.append(make_run(blk.get("label","Source: "),color=BLACK,bold=True,size=BASE))
        emit(p, parse(blk.get("text",""), ctx(color=BLACK)))
    elif t=="backtop":
        p=container.add_paragraph(); tightp(p,2,2); p.alignment=WD_ALIGN_PARAGRAPH.RIGHT
        emit(p, parse("[[(↑ Back to top)|#top]]", ctx(color=LINK)))

# ---- flat renderer (default: news-flash / investor / social) ----
def render(doc, spec):
    blocks=spec["blocks"]; bid=[10]
    for blk in blocks:
        t=blk["type"]
        if t=="header":
            p=doc.add_paragraph(); tightp(p,0,4); p.alignment=WD_ALIGN_PARAGRAPH.LEFT
            p.add_run().add_picture(HEADER_IMG, width=Inches(7.5)); continue
        if t=="bar":
            p=doc.add_paragraph(); tightp(p,4,2); shade_para(p,BAR_GREY)
            if blk.get("bookmark"): add_bookmark(p,blk["bookmark"],bid[0]); bid[0]+=1
            p._p.append(make_run(blk.get("text",""),color=BLACK,bold=True,size=BASE)); continue
        if t=="program":
            p=doc.add_paragraph(); tightp(p,2,2); shade_para(p,GOLD)
            emit(p, parse(blk.get("text",""), ctx(color=GREEN,bold=True))); continue
        if t=="spacer":
            p=doc.add_paragraph(); tightp(p,1,1); continue
        render_block(doc, blk, bid)

# ---- framed renderer (Earnings Call Summary one-panel) ----
def render_framed(doc, spec):
    blocks=spec["blocks"]; bid=[10]
    tbl=doc.add_table(rows=0,cols=1); tbl.alignment=WD_TABLE_ALIGNMENT.LEFT
    _fixed(tbl,13250,[13250]); _tblborders(tbl,'8','000000',inside=False)   # 1pt black box, no inner rules
    state={"cell":None}
    def barrow(fill=None,va="center"):
        c=tbl.add_row().cells[0]; _cmar(c)
        if fill:_fill(c,fill)
        _valign(c,va); _clear(c); state["cell"]=None; return c
    def content():
        if state["cell"] is None:
            c=tbl.add_row().cells[0]; _cmar(c); _fill(c,"FFFFFF"); _valign(c,"top"); _clear(c); state["cell"]=c
        return state["cell"]
    for blk in blocks:
        t=blk["type"]
        if t=="header":
            c=barrow(); p=c.add_paragraph(); tightp(p,0,0); p.add_run().add_picture(EARN_HEADER,width=Inches(9.2))
        elif t=="bar":
            c=barrow(BAR_GREY); p=c.add_paragraph(); tightp(p,2,2)
            if blk.get("bookmark"): add_bookmark(p,blk["bookmark"],bid[0]); bid[0]+=1
            p._p.append(make_run(blk.get("text",""),color=BLACK,bold=True,size=BASE))
        elif t=="program":
            c=barrow(GOLD); p=c.add_paragraph(); tightp(p,2,2)
            emit(p, parse(blk.get("text",""), ctx(color=GREEN,bold=True)))
        elif t=="spacer":
            c=barrow("FFFFFF"); p=c.add_paragraph(); tightp(p,1,1)
        else:
            render_block(content(), blk, bid)

def _assert_font(doc):
    bad=0
    for r in doc.element.iter(qn('w:r')):
        rf=r.find(qn('w:rPr/'+'{http://schemas.openxmlformats.org/wordprocessingml/2006/main}rFonts')) if False else None
    # light gate: count runs whose ascii font is not Arial
    W='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
    for r in doc.element.iter(W+'r'):
        rpr=r.find(W+'rPr')
        if rpr is None: continue
        rf=rpr.find(W+'rFonts')
        if rf is None: continue
        asc=rf.get(qn('w:ascii'))
        if asc not in (None, FONT, 'Symbol'): bad+=1
    if bad: print("  [font-gate] %d run(s) not Arial/Symbol"%bad)
    return bad

def build(spec, out_base):
    doc=Document(); st=doc.styles['Normal']; st.font.name=FONT; st.font.size=Pt(BASE)
    sec=doc.sections[0]
    if spec.get("framed"):
        sec.page_width=Inches(15309/1440); sec.page_height=Inches(22680/1440)      # 10.63 x 15.75 one-panel
        sec.left_margin=sec.right_margin=sec.top_margin=sec.bottom_margin=Inches(0.5)
        sec.header_distance=Inches(709/1440); sec.footer_distance=Inches(709/1440)
        render_framed(doc, spec)
    else:
        sec.page_width=Inches(8.5); sec.page_height=Inches(11)
        sec.left_margin=sec.right_margin=Inches(0.5); sec.top_margin=Inches(0.4); sec.bottom_margin=Inches(0.5)
        render(doc, spec)
    _assert_font(doc)
    path=out_base+".docx"; doc.save(path); return path

def to_pdf(p):
    d=os.path.dirname(os.path.abspath(p)) or "."
    subprocess.run(["libreoffice","--headless","--convert-to","pdf","--outdir",d,p],
                   check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    return os.path.splitext(p)[0]+".pdf"

if __name__=="__main__":
    spec=json.load(open(sys.argv[1],encoding="utf-8"))
    base=sys.argv[2] if len(sys.argv)>2 else os.path.splitext(sys.argv[1])[0]
    d=build(spec,base); print("DOCX:",d)
    try: print("PDF :",to_pdf(d))
    except Exception as e: print("PDF failed:",e)
