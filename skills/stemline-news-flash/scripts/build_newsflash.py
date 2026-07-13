#!/usr/bin/env python3
"""Menarini Stemline Oncology - NEWS FLASH builder (client-ready email-alert format).
Exports .docx and .pdf.  Usage: python3 build_newsflash.py <spec.json> [out_base]
Markup inside text fields:
  **bold**   *italic*   ==yellow highlight==   [[anchor text|https://url]]   [[text|#detailed]] (internal)
Optional link colour: [[text|https://url|0070C0]]
"""
import sys, json, os, re, subprocess
import docx
from docx import Document
from docx.shared import Pt, RGBColor, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.opc.constants import RELATIONSHIP_TYPE as RT
# ---- colour system (extracted from real News Flash PDFs) ----
GREEN="00B050"; RED="C00000"; BLUE="0070C0"; LINK="467886"; BLACK="000000"; WHITE="FFFFFF"
BAR_GREY="EDEDED"; GOLD="FFF5D9"; FONT="Arial"; BASE=11
_HERE=os.path.dirname(os.path.abspath(__file__))
def _find_header():
    for c in (os.path.join(_HERE,"assets","news_flash_header.jpeg"),
              os.path.join(os.path.dirname(_HERE),"assets","news_flash_header.jpeg"),
              os.path.join(_HERE,"news_flash_header.jpeg")):
        if os.path.exists(c): return c
    return os.path.join(os.path.dirname(_HERE),"assets","news_flash_header.jpeg")
HEADER_IMG=_find_header()
# ---- low level ----
def _set(el,tag,**a):
    e=OxmlElement(tag)
    for k,v in a.items(): e.set(qn(k.replace('_',':')),v)
    el.append(e); return e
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
MARK={0:"▪",1:"•",2:"o",3:"▸"}   # bullets
def bullet(doc, lvl, marker_color):
    lvl=max(0,min(int(lvl),3))
    p=doc.add_paragraph(); tightp(p)
    pf=p.paragraph_format; pf.left_indent=Inches(0.25*(lvl+1)); pf.first_line_indent=Inches(-0.2)
    p._p.append(make_run(MARK[lvl]+"  ",color=marker_color,size=BASE,
                         font=('Symbol' if lvl==1 else FONT)))
    return p
# ======================================================================
# HOUSE FRAME: the News Flash renders inside bordered boxes.
#   Box 1 = banner + Index bar + Stemline's Program + headline + CIS + NOTE
#   Box 2 = Detailed News bar + drug line + date + detail bullets + Source + Back-to-top
# A new box opens at the `header` block and at the `bar` whose bookmark=="detailed"
# (or any block carrying "newbox": true). Set BOXED=False for the old flat layout.
# ======================================================================
BOXED       = True
BOX_W_IN    = 7.46          # box (table) width in inches
BOX_BORDER  = "A6A6A6"      # frame line colour (hex)  [tune to real .docx]
BOX_SZ      = 6             # frame line weight in 1/8 pt (~0.75pt) [tune to real .docx]
CELL_PAD    = (40, 90, 40, 90)   # cell padding dxa: top,left,bottom,right [tune to real .docx]
def _tbl_borders(tbl, color=BOX_BORDER, sz=BOX_SZ):
    tblPr=tbl._tbl.tblPr
    b=OxmlElement('w:tblBorders')
    for edge in ('top','left','bottom','right','insideH','insideV'):
        e=OxmlElement('w:'+edge)
        e.set(qn('w:val'),'single'); e.set(qn('w:sz'),str(sz))
        e.set(qn('w:space'),'0'); e.set(qn('w:color'),color)
        b.append(e)
    tblPr.append(b)
def _cell_margins(cell, top=CELL_PAD[0], left=CELL_PAD[1], bottom=CELL_PAD[2], right=CELL_PAD[3]):
    tcPr=cell._tc.get_or_add_tcPr()
    m=OxmlElement('w:tcMar')
    for k,v in (('top',top),('left',left),('bottom',bottom),('right',right)):
        e=OxmlElement('w:'+k); e.set(qn('w:w'),str(v)); e.set(qn('w:type'),'dxa'); m.append(e)
    tcPr.append(m)
def _new_box(doc, rows=1, width_in=BOX_W_IN):
    tbl=doc.add_table(rows=rows, cols=1); tbl.autofit=False; tbl.allow_autofit=False
    tbl.columns[0].width=Inches(width_in)
    for r in tbl.rows: r.cells[0].width=Inches(width_in)
    _tbl_borders(tbl)
    return tbl
def _strip_leading_empty(cell):
    ps=cell.paragraphs
    if ps and not ps[0].runs and ps[0]._p.find(qn('w:r')) is None:
        ps[0]._p.getparent().remove(ps[0]._p)
# ---- single-block renderer (writes into `container` = a doc or a table cell) ----
def render_block(container, blk, bid):
    t=blk["type"]
    if t=="header":
        p=container.add_paragraph(); tightp(p,0,4); p.alignment=WD_ALIGN_PARAGRAPH.LEFT
        run=p.add_run(); run.add_picture(HEADER_IMG, width=Inches(7.5)); return
    if t=="bar":
        p=container.add_paragraph(); tightp(p,4,2); shade_para(p,BAR_GREY)
        if blk.get("bookmark"): add_bookmark(p,blk["bookmark"],bid[0]); bid[0]+=1
        p._p.append(make_run(blk.get("text",""),color=BLACK,bold=True,size=BASE)); return
    if t=="program":
        p=container.add_paragraph(); tightp(p,2,2); shade_para(p,GOLD)
        emit(p, parse(blk.get("text",""), ctx(color=GREEN,bold=True))); return
    if t=="headline":
        p=container.add_paragraph(); tightp(p,4,2)
        if blk.get("red"):
            p._p.append(make_run(blk["red"]+" ",color=RED,bold=True,size=BASE))
        emit(p, parse(blk.get("rest",""), ctx(color=BLACK,bold=True)))
        if blk.get("click"):
            p._p.append(make_run(" ",color=BLACK))
            emit(p, parse("[[(Click for details)|#detailed]]", ctx(color=LINK)))
        return
    if t=="label":
        p=container.add_paragraph(); tightp(p,4,2)
        p._p.append(make_run(blk.get("text",""),color=blk.get("color",BLUE),bold=True,italic=True,size=BASE)); return
    if t=="priority":
        lvl=str(blk.get("level","H")).upper()[:1]
        col={"H":RED,"M":"ED7D31","L":GREEN}.get(lvl,RED)
        p=container.add_paragraph(); tightp(p,4,2)
        p._p.append(make_run(lvl, color=col, bold=True, size=BASE)); return
    if t=="cbullet":
        p=bullet(container, blk.get("lvl",0), BLUE)
        emit(p, parse(blk.get("text",""), ctx(color=BLUE,italic=True))); return
    if t=="drugline":
        p=container.add_paragraph(); tightp(p,4,2)
        p._p.append(make_run(blk.get("text",""),color=RED,bold=True,size=BASE)); return
    if t=="datehead":
        p=container.add_paragraph(); tightp(p,2,2)
        p._p.append(make_run(blk.get("date",""),color=BLUE,bold=True,size=BASE))
        p._p.append(make_run(": ",color=BLACK,bold=True,size=BASE))
        emit(p, parse(blk.get("rest",""), ctx(color=BLACK,bold=True))); return
    if t=="dbullet":
        p=bullet(container, blk.get("lvl",0), BLACK)
        emit(p, parse(blk.get("text",""), ctx(color=BLACK))); return
    if t=="quote":
        p=container.add_paragraph(); tightp(p,2,2)
        emit(p, parse(blk.get("text",""), ctx(color=BLUE,italic=True))); return
    if t=="plain":
        p=container.add_paragraph(); tightp(p,2,2)
        emit(p, parse(blk.get("text",""), ctx(color=blk.get("color",BLACK),bold=blk.get("bold",False),
                                       italic=blk.get("italic",False)))); return
    if t=="source":
        p=container.add_paragraph(); tightp(p,4,2)
        p._p.append(make_run("Source: ",color=BLACK,bold=True,size=BASE))
        emit(p, parse(blk.get("text",""), ctx(color=BLACK))); return
    if t=="backtop":
        p=container.add_paragraph(); tightp(p,2,2); p.alignment=WD_ALIGN_PARAGRAPH.RIGHT
        emit(p, parse("[[(↑ Back to top)|#top]]", ctx(color=LINK))); return
# ---- block renderer (box-aware) ----
def render(doc, spec):
    blocks=spec["blocks"]; bid=[10]
    if not BOXED:
        for blk in blocks: render_block(doc, blk, bid)
        return
    cur=None; content_cells=[]; first=True
    for blk in blocks:
        t=blk["type"]
        open_new = (cur is None) or (t=="header") or (t=="bar" and blk.get("bookmark")=="detailed") or blk.get("newbox")
        if open_new:
            if not first:
                sp=doc.add_paragraph(); tightp(sp,2,2)         # gap between boxes
            first=False
            if t=="header":
                tbl=_new_box(doc, rows=2)                       # 2-row box: full-bleed banner + padded content
                bcell=tbl.rows[0].cells[0]; _cell_margins(bcell,0,0,0,0)
                ccell=tbl.rows[1].cells[0]; _cell_margins(ccell)
                p=bcell.paragraphs[0]; tightp(p,0,0); p.alignment=WD_ALIGN_PARAGRAPH.LEFT
                run=p.add_run(); run.add_picture(HEADER_IMG, width=Inches(BOX_W_IN))
                cur=ccell; content_cells.append(ccell)
                continue                                        # header consumed by the box
            tbl=_new_box(doc, rows=1)
            cur=tbl.rows[0].cells[0]; _cell_margins(cur); content_cells.append(cur)
        render_block(cur, blk, bid)
    for c in content_cells: _strip_leading_empty(c)
def _verify_output(path):
    """FM1 hard gate: the deliverable must be the branded boxed container, not flat prose."""
    import zipfile
    d=Document(path); ntables=len(d.tables)
    with zipfile.ZipFile(path) as z:
        has_banner=any(n.startswith('word/media/') for n in z.namelist())
    if ntables < 1 or not has_banner:
        raise RuntimeError(
            "House-format check FAILED (tables=%d, banner=%s): the boxed builder did not "
            "produce the branded container. Do NOT deliver flat prose. Ensure python-docx is "
            "installed and BOXED=True." % (ntables, has_banner))
    return ntables, has_banner

def build(spec, out_base):
    doc=Document(); st=doc.styles['Normal']; st.font.name=FONT; st.font.size=Pt(BASE)
    sec=doc.sections[0]; sec.page_width=Inches(8.5); sec.page_height=Inches(11)
    sec.left_margin=sec.right_margin=Inches(0.5); sec.top_margin=Inches(0.4); sec.bottom_margin=Inches(0.5)
    render(doc, spec)
    path=out_base+".docx"; doc.save(path)
    if BOXED:
        n,img=_verify_output(path)
        print("HOUSE-FORMAT OK: boxes=%d, banner=%s" % (n, img))
    return path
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
