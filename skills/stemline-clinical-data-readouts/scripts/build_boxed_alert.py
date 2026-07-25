#!/usr/bin/env python3
"""Stemline BOXED CI Alert (category-aware). One engine, category is a field
(Partnerships & Deals, Regulatory Approvals & Designations, Pipeline & Clinical, ...).
Banner + bordered single-column body: Index / Program / Category / [Headline + CIS Summary] /
Detailed News / [Detailed content]. Insight-first. .docx + .pdf.
Usage: python3 build_boxed_alert.py spec.json out_base
Markup: **bold** *italic* ==highlight== [[anchor|url]] ; internal [[(Click for details)|#detailed]] [[(↑ Back to top)|#top]]
"""
import sys, json, os, re, subprocess
from docx import Document
from docx.shared import Pt, RGBColor, Inches, Twips
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.opc.constants import RELATIONSHIP_TYPE as RT

TEAL="224870"; GREYBAR="EDEDED"; GOLD="FFF5D9"; GRID="000000"; WHITE="FFFFFF"; BLACK="000000"
GREEN="00B050"; RED="C00000"; BLUE="0070C0"; LINKT="467886"; HLINK="0563C1"; GREYTX="333333"; FONT="Arial"; CW=9029
HDR=os.path.join(os.path.dirname(os.path.abspath(__file__)),"assets","news_flash_header.jpeg")
if not os.path.exists(HDR): HDR=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),"assets","news_flash_header.jpeg")
LRX=re.compile(r'\[\[(.+?)\|(.+?)\]\]'); BLD=re.compile(r'\*\*(.+?)\*\*'); ITX=re.compile(r'\*(.+?)\*'); HLX=re.compile(r'==(.+?)==')

def shade(cell,fill):
    tcPr=cell._tc.get_or_add_tcPr(); s=OxmlElement('w:shd'); s.set(qn('w:val'),'clear'); s.set(qn('w:color'),'auto'); s.set(qn('w:fill'),fill); tcPr.append(s)
def cmar(cell,t=0,b=0,l=108,r=108):
    tcPr=cell._tc.get_or_add_tcPr(); m=OxmlElement('w:tcMar')
    for tag,v in (('top',t),('bottom',b),('left',l),('right',r)):
        e=OxmlElement('w:'+tag); e.set(qn('w:w'),str(v)); e.set(qn('w:type'),'dxa'); m.append(e)
    tcPr.append(m)
def borders(tbl,color=GRID,sz='8'):
    b=OxmlElement('w:tblBorders')
    for edge in ('top','left','bottom','right','insideH','insideV'):
        e=OxmlElement('w:'+edge); e.set(qn('w:val'),'single'); e.set(qn('w:sz'),sz); e.set(qn('w:space'),'0'); e.set(qn('w:color'),color); b.append(e)
    tbl._tbl.tblPr.append(b)
def full(tbl,w=CW):
    tbl.alignment=WD_TABLE_ALIGNMENT.CENTER; pr=tbl._tbl.tblPr
    tw=OxmlElement('w:tblW'); tw.set(qn('w:w'),str(w)); tw.set(qn('w:type'),'dxa'); pr.append(tw)
    lay=OxmlElement('w:tblLayout'); lay.set(qn('w:type'),'fixed'); pr.append(lay)
    for row in tbl.rows:
        for c in row.cells: c.width=Twips(w)
def tight(p,bf=0,af=0):
    pf=p.paragraph_format; pf.space_before=Pt(bf); pf.space_after=Pt(af); pf.line_spacing=1.05
def mkrun(text,color=BLACK,bold=False,italic=False,underline=False,size=11,hl=False,font=FONT):
    r=OxmlElement('w:r'); rPr=OxmlElement('w:rPr'); rf=OxmlElement('w:rFonts')
    for k in ('w:ascii','w:hAnsi','w:cs'): rf.set(qn(k),font)
    rPr.append(rf)
    if bold: rPr.append(OxmlElement('w:b'))
    if italic: rPr.append(OxmlElement('w:i'))
    if underline: u=OxmlElement('w:u'); u.set(qn('w:val'),'single'); rPr.append(u)
    c=OxmlElement('w:color'); c.set(qn('w:val'),color); rPr.append(c)
    sz=OxmlElement('w:sz'); sz.set(qn('w:val'),str(int(size*2))); rPr.append(sz)
    if hl: h=OxmlElement('w:highlight'); h.set(qn('w:val'),'yellow'); rPr.append(h)
    r.append(rPr); t=OxmlElement('w:t'); t.set(qn('xml:space'),'preserve'); t.text=text; r.append(t); return r
def add_bookmark(p,name,bid):
    s=OxmlElement('w:bookmarkStart'); s.set(qn('w:id'),str(bid)); s.set(qn('w:name'),name)
    e=OxmlElement('w:bookmarkEnd'); e.set(qn('w:id'),str(bid)); p._p.insert(0,s); p._p.append(e)
_MDLINK=re.compile(r'(?<!\!)\[([^\]\[]+)\]\((https?://[^)\s]+|#[^)\s]+)\)')
def _md2wiki(t):
    return _MDLINK.sub(r'[[\1|\2]]', t) if t else t
def parse(text,ctx):
    text=_md2wiki(text)
    runs=[]; i=0; pats=[('link',LRX),('bold',BLD),('hl',HLX),('ital',ITX)]
    while i<len(text):
        best=None
        for kind,pat in pats:
            m=pat.search(text,i)
            if m and (best is None or m.start()<best[2].start()): best=(kind,pat,m)
        if best is None: runs.append(dict(ctx,text=text[i:])); break
        kind,pat,m=best
        if m.start()>i: runs.append(dict(ctx,text=text[i:m.start()]))
        if kind=='link':
            parts=m.group(2).split('|'); url=parts[0]; lc=parts[1] if len(parts)>1 else HLINK
            runs+=parse(m.group(1),dict(ctx,link=url,color=lc,underline=True))
        else:
            key={'bold':'bold','hl':'hl','ital':'italic'}[kind]; runs+=parse(m.group(1),dict(ctx,**{key:True}))
        i=m.end()
    return [r for r in runs if r.get('text')]
def emit(p,text,*,color=BLACK,bold=False,italic=False,size=10):
    base=dict(color=color,bold=bold,italic=italic,underline=False,hl=False,link=None,size=size)
    runs=parse(text,base); i=0; part=p.part
    while i<len(runs):
        r=runs[i]; lk=r.get('link')
        if lk:
            grp=[r]; j=i+1
            while j<len(runs) and runs[j].get('link')==lk: grp.append(runs[j]); j+=1
            h=OxmlElement('w:hyperlink')
            if lk.startswith('#'): h.set(qn('w:anchor'),lk[1:])
            else: h.set(qn('r:id'), part.relate_to(lk,RT.HYPERLINK,is_external=True))
            for g in grp: h.append(mkrun(g['text'],color=g.get('color',HLINK),bold=g.get('bold',False),italic=g.get('italic',False),underline=True,size=g.get('size',size),hl=g.get('hl',False)))
            p._p.append(h); i=j
        else:
            p._p.append(mkrun(r['text'],color=r.get('color',color),bold=r.get('bold',False),italic=r.get('italic',False),size=r.get('size',size),hl=r.get('hl',False))); i+=1
BUL_SYM="\uf0b7"; BUL_WD="\uf0a7"
def _numbering(doc):
    """Create abstractNum defs: 90 = round bullet (Symbol) / o (Courier) / square (Wingdings);
       91 = square-first (Wingdings) for design & 'Upcoming data' bullets."""
    npart=doc.part.numbering_part; nel=npart.element
    def lvl(i,txt,font,left,hang=360):
        l=OxmlElement('w:lvl'); l.set(qn('w:ilvl'),str(i))
        for tag,val in (('w:start','1'),('w:numFmt','bullet'),('w:lvlText',txt),('w:lvlJc','left')):
            e=OxmlElement(tag); e.set(qn('w:val'),val); l.append(e)
        ppr=OxmlElement('w:pPr'); ind=OxmlElement('w:ind')
        ind.set(qn('w:left'),str(left)); ind.set(qn('w:hanging'),str(hang)); ppr.append(ind); l.append(ppr)
        rpr=OxmlElement('w:rPr'); rf=OxmlElement('w:rFonts')
        rf.set(qn('w:ascii'),font); rf.set(qn('w:hAnsi'),font); rf.set(qn('w:hint'),'default')
        rpr.append(rf); l.append(rpr)
        return l
    specs={90:[(0,BUL_SYM,'Symbol',714),(1,'o','Courier New',1434),(2,BUL_WD,'Wingdings',2154)],
           91:[(0,BUL_WD,'Wingdings',714),(1,'o','Courier New',1434),(2,BUL_SYM,'Symbol',2154)]}
    for aid,lv in specs.items():
        an=OxmlElement('w:abstractNum'); an.set(qn('w:abstractNumId'),str(aid))
        mlt=OxmlElement('w:multiLevelType'); mlt.set(qn('w:val'),'hybridMultilevel'); an.append(mlt)
        for i,txt,font,left in lv: an.append(lvl(i,txt,font,left))
        nel.insert(0,an)
    for aid in specs:
        n=OxmlElement('w:num'); n.set(qn('w:numId'),str(aid))
        a=OxmlElement('w:abstractNumId'); a.set(qn('w:val'),str(aid)); n.append(a); nel.append(n)
    return {"round":90,"square":91}
def _numpr(p,numid,ilvl):
    pPr=p._p.get_or_add_pPr(); np=OxmlElement('w:numPr')
    il=OxmlElement('w:ilvl'); il.set(qn('w:val'),str(ilvl)); np.append(il)
    ni=OxmlElement('w:numId'); ni.set(qn('w:val'),str(numid)); np.append(ni)
    pPr.append(np)
    try: p.style=p.part.document.styles['List Paragraph']
    except Exception: pass
NAVY="002060"
def _tcborders(cell,sz='8',color='000000'):
    tcPr=cell._tc.get_or_add_tcPr(); b=OxmlElement('w:tcBorders')
    for edge in ('top','left','bottom','right'):
        e=OxmlElement('w:'+edge); e.set(qn('w:val'),'single'); e.set(qn('w:sz'),sz)
        e.set(qn('w:space'),'0'); e.set(qn('w:color'),color); b.append(e)
    tcPr.append(b)
def _vmerge(cell,val=None):
    tcPr=cell._tc.get_or_add_tcPr(); v=OxmlElement('w:vMerge')
    if val: v.set(qn('w:val'),val)
    tcPr.append(v)
def render_table(cell,blk):
    """Abstract/data table. rows: list of lists; a None cell = vertically merged with the cell above."""
    rows=blk["rows"]; colw=blk.get("colw",[794,1560,6512,1871]); n=len(colw)
    # gold's colw (7.46in) overflows its own 1in margins; scale to the text column so nothing clips
    avail=CW-216
    if sum(colw)>avail:
        f=avail/float(sum(colw)); colw=[max(400,int(w*f)) for w in colw]
    hdr_fill=blk.get("header_fill",NAVY); size=blk.get("size",10)
    t=cell.add_table(rows=len(rows),cols=n)
    tg=t._tbl.find(qn('w:tblGrid'))
    for gc,w in zip(tg.findall(qn('w:gridCol')),colw): gc.set(qn('w:w'),str(w))
    lay=OxmlElement('w:tblLayout'); lay.set(qn('w:type'),'fixed'); t._tbl.tblPr.append(lay)
    tw=OxmlElement('w:tblW'); tw.set(qn('w:w'),str(sum(colw))); tw.set(qn('w:type'),'dxa'); t._tbl.tblPr.append(tw)
    for ri,row in enumerate(rows):
        for ci in range(n):
            c=t.cell(ri,ci); c.width=Inches(colw[ci]/1440.0)
            _tcborders(c); cmar(c)
            val=row[ci] if ci < len(row) else ""
            if val is None:
                _vmerge(c)                      # continue merge from the cell above
                continue
            nxt = rows[ri+1][ci] if (ri+1 < len(rows) and ci < len(rows[ri+1])) else "x"
            if nxt is None: _vmerge(c,"restart")
            is_h = (ri==0)
            if is_h: shade(c,hdr_fill)
            p=c.paragraphs[0]; tight(p,1,1)
            emit(p,str(val),color=(WHITE if is_h else BLACK),bold=is_h,size=size)
    cell.add_paragraph()
MK={0:"▪  ",1:"      •  ",2:"           o  ",3:"                ▸  "}
def block(cell,blk,first=False):
    if blk.get("type")=="table" or blk.get("rows"):
        render_table(cell,blk); return
    p=cell.paragraphs[0] if (first and not cell.paragraphs[0].runs) else cell.add_paragraph()
    tight(p, blk.get("before",0), blk.get("after",0))
    lvl=max(0,min(int(blk.get("lvl",0)),3)); color=blk.get("color",BLACK)
    bold=blk.get("bold",False); ital=blk.get("italic",False); marker=blk.get("marker",True)
    size=blk.get("size",11)
    if marker:
        # native Word list: round • by default; square ▪ when blk["sq"] (design / "Upcoming data" bullets)
        _numpr(p, 91 if blk.get("sq") else 90, lvl)
    if blk.get("label"):
        p._p.append(mkrun(blk["label"]+" ", color=blk.get("label_color",color),
                          bold=blk.get("label_bold",True), size=size))
    if blk.get("text"): emit(p,blk["text"],color=color,bold=bold,italic=ital,size=size)

def build(spec,out):
    doc=Document(); st=doc.styles['Normal']; st.font.name=FONT; st.font.size=Pt(11)
    _numbering(doc)
    s=doc.sections[0]; s.page_width=Inches(8.27); s.page_height=Inches(11.69)
    s.left_margin=s.right_margin=s.top_margin=s.bottom_margin=Inches(1.0)   # gold: 1in all sides
    tbl=doc.add_table(rows=0,cols=1); borders(tbl); full(tbl)
    def addrow(fill=None,va=None):
        r=tbl.add_row(); c=r.cells[0]
        if fill: shade(c,fill)
        if va:
            tcPr=c._tc.get_or_add_tcPr(); e=OxmlElement('w:vAlign'); e.set(qn('w:val'),va); tcPr.append(e)
        cmar(c); return c
    bid=[10]
    # Banner INSIDE the box as row 0 (bordered, vAlign center)
    if spec.get("banner",True) and os.path.exists(HDR):
        c=addrow(va="center"); pp=c.paragraphs[0]; tight(pp,0,0)
        pp.add_run().add_picture(HDR, width=Inches(6.27))
    # Index  (12pt — one size larger than every other bar, per the gold)
    c=addrow(GREYBAR); pp=c.paragraphs[0]; tight(pp)
    add_bookmark(pp,"_top",bid[0]); bid[0]+=1
    add_bookmark(pp,"top",bid[0]); bid[0]+=1
    pp._p.append(mkrun("Index",color=BLACK,bold=True,size=12))
    # Program  (11pt; label + body BOTH bold, green)
    c=addrow(GOLD); pp=c.paragraphs[0]; tight(pp)
    pp._p.append(mkrun("Stemline’s Program: ",color=GREEN,bold=True,size=11))
    emit(pp,spec.get("program",""),color=GREEN,bold=True,size=11)
    if spec.get("category"):
        c=addrow(TEAL); pp=c.paragraphs[0]; tight(pp); pp._p.append(mkrun(spec["category"],color=WHITE,bold=True,size=11))
    # Headline + CIS
    c=addrow(va="bottom"); hp=c.paragraphs[0]; tight(hp)
    hd=spec.get("headline",{})
    if hd.get("red"): hp._p.append(mkrun(hd["red"]+" ",color=RED,bold=True,size=11))
    emit(hp,hd.get("rest",""),color=BLACK,bold=True,size=11)
    if hd.get("click"):
        hp._p.append(mkrun(" ",size=11))
        emit(hp,"[[(Click for details)|%s]]"%hd.get("click_target","#drug"),color=HLINK,size=11)
    lp=c.add_paragraph(); tight(lp,4,2)
    lp._p.append(mkrun(spec.get("cis_label","CIS Commentary:"),color=BLUE,bold=True,italic=True,size=11))
    for b in spec.get("cis",[]): block(c,b)
    # Detailed News bar (11pt)
    c=addrow(GREYBAR); pp=c.paragraphs[0]; tight(pp)
    add_bookmark(pp,"detailed",bid[0]); bid[0]+=1
    pp._p.append(mkrun("Detailed News",color=BLACK,bold=True,size=11))
    # Detailed content
    c=addrow()
    for j,b in enumerate(spec.get("detailed",[])):
        block(c,b,first=(j==0))
        if j==0 and b.get("bookmark","drug")=="drug":
            add_bookmark(c.paragraphs[0],"drug",bid[0]); bid[0]+=1
    doc.save(out+".docx"); return out+".docx"
def to_pdf(p):
    d=os.path.dirname(os.path.abspath(p)) or "."
    subprocess.run(["libreoffice","--headless","--convert-to","pdf","--outdir",d,p],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL); return os.path.splitext(p)[0]+".pdf"
if __name__=="__main__":
    spec=json.load(open(sys.argv[1],encoding="utf-8")); base=sys.argv[2] if len(sys.argv)>2 else os.path.splitext(sys.argv[1])[0]
    d=build(spec,base); print("DOCX:",d)
    try: print("PDF :",to_pdf(d))
    except Exception as e: print("PDF failed:",e)
