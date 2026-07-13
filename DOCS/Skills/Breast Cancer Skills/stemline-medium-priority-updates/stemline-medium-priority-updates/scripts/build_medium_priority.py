#!/usr/bin/env python3
"""Menarini Stemline Oncology — MEDIUM PRIORITY UPDATES (weekly table digest).
Wider banner + disease-area sections, each a navy-header table
(S.no | Molecule / Highest Phase | Company | News/Update | Sources). .docx + .pdf.
Usage: python3 build_medium_priority.py spec.json out_base
News/Update & molecule text support **bold**, ==highlight==, [[anchor|url]]; lines starting
'- ' = • bullet, 'o ' = o sub-bullet. Sources = list of {"text","url"}.
"""
import sys, json, os, re, subprocess
from docx import Document
from docx.shared import Pt, RGBColor, Inches, Twips
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.opc.constants import RELATIONSHIP_TYPE as RT

NAVY="002060"; GOLD="FFF2CC"; GRID="BFBFBF"; WHITE="FFFFFF"; BLACK="000000"; BLUE="0070C0"; LINKT="467886"
FONT="Arial"
HDR=os.path.join(os.path.dirname(os.path.abspath(__file__)),"assets","medium_priority_header.jpeg")
if not os.path.exists(HDR):
    HDR=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),"assets","medium_priority_header.jpeg")
COLS=[580,2280,1640,5060,1300]  # twips ~ 7.54"
LRX=re.compile(r'\[\[(.+?)\|(.+?)\]\]'); BLD=re.compile(r'\*\*(.+?)\*\*'); HLX=re.compile(r'==(.+?)==')

def shade(cell,fill):
    tcPr=cell._tc.get_or_add_tcPr(); s=OxmlElement('w:shd'); s.set(qn('w:val'),'clear'); s.set(qn('w:color'),'auto'); s.set(qn('w:fill'),fill); tcPr.append(s)
def cmar(cell,t=40,b=40,l=80,r=80):
    tcPr=cell._tc.get_or_add_tcPr(); m=OxmlElement('w:tcMar')
    for tag,v in (('top',t),('bottom',b),('left',l),('right',r)):
        e=OxmlElement('w:'+tag); e.set(qn('w:w'),str(v)); e.set(qn('w:type'),'dxa'); m.append(e)
    tcPr.append(m)
def borders(tbl,color=GRID,sz='4'):
    b=OxmlElement('w:tblBorders')
    for edge in ('top','left','bottom','right','insideH','insideV'):
        e=OxmlElement('w:'+edge); e.set(qn('w:val'),'single'); e.set(qn('w:sz'),sz); e.set(qn('w:space'),'0'); e.set(qn('w:color'),color); b.append(e)
    tbl._tbl.tblPr.append(b)
def setcols(tbl):
    tbl.alignment=WD_TABLE_ALIGNMENT.CENTER; pr=tbl._tbl.tblPr
    tw=OxmlElement('w:tblW'); tw.set(qn('w:w'),str(sum(COLS))); tw.set(qn('w:type'),'dxa'); pr.append(tw)
    lay=OxmlElement('w:tblLayout'); lay.set(qn('w:type'),'fixed'); pr.append(lay)
    grid=tbl._tbl.find(qn('w:tblGrid'))
    if grid is None:
        grid=OxmlElement('w:tblGrid'); tbl._tbl.insert(0,grid)
    for g in list(grid): grid.remove(g)
    for w in COLS:
        gc=OxmlElement('w:gridCol'); gc.set(qn('w:w'),str(w)); grid.append(gc)
    for row in tbl.rows:
        for i,c in enumerate(row.cells): c.width=Twips(COLS[i])
def tight(p,bf=1,af=1):
    pf=p.paragraph_format; pf.space_before=Pt(bf); pf.space_after=Pt(af); pf.line_spacing=1.03
def addrun(p,text,*,size=8.5,color=BLACK,bold=False,italic=False,underline=False,hl=False):
    r=p.add_run(text); r.font.name=FONT; r.font.size=Pt(size); r.bold=bold; r.italic=italic; r.underline=underline
    r.font.color.rgb=RGBColor.from_string(color)
    rPr=r._r.get_or_add_rPr(); rf=rPr.find(qn('w:rFonts'))
    if rf is None: rf=OxmlElement('w:rFonts'); rPr.append(rf)
    for k in ('w:ascii','w:hAnsi','w:cs'): rf.set(qn(k),FONT)
    if hl: h=OxmlElement('w:highlight'); h.set(qn('w:val'),'yellow'); rPr.append(h)
    return r
def hyper(p,text,url,*,size=8.5):
    rid=p.part.relate_to(url,RT.HYPERLINK,is_external=True); h=OxmlElement('w:hyperlink'); h.set(qn('r:id'),rid)
    r=OxmlElement('w:r'); rpr=OxmlElement('w:rPr'); rf=OxmlElement('w:rFonts')
    for k in ('w:ascii','w:hAnsi','w:cs'): rf.set(qn(k),FONT)
    rpr.append(rf)
    c=OxmlElement('w:color'); c.set(qn('w:val'),LINKT); rpr.append(c)
    u=OxmlElement('w:u'); u.set(qn('w:val'),'single'); rpr.append(u)
    sz=OxmlElement('w:sz'); sz.set(qn('w:val'),str(int(size*2))); rpr.append(sz)
    r.append(rpr); t=OxmlElement('w:t'); t.set(qn('xml:space'),'preserve'); t.text=text; r.append(t); h.append(r); p._p.append(h)
_MDLINK=re.compile(r'(?<!\!)\[([^\]\[]+)\]\((https?://[^)\s]+|#[^)\s]+)\)')
def _md2wiki(t):
    return _MDLINK.sub(r'[[\1|\2]]', t) if t else t
def emit(p,text,*,size=8.5,color=BLACK,bold=False):
    text=_md2wiki(text)
    # links first, then ==hl==, then **bold**
    pos=0
    for m in LRX.finditer(text):
        if m.start()>pos: _hl(p,text[pos:m.start()],size,color,bold)
        hyper(p,m.group(1),m.group(2),size=size); pos=m.end()
    if pos<len(text): _hl(p,text[pos:],size,color,bold)
def _hl(p,text,size,color,bold):
    pos=0
    for m in HLX.finditer(text):
        if m.start()>pos: _b(p,text[pos:m.start()],size,color,bold,False)
        _b(p,m.group(1),size,color,bold,True); pos=m.end()
    if pos<len(text): _b(p,text[pos:],size,color,bold,False)
def _b(p,text,size,color,bold,hl):
    pos=0
    for m in BLD.finditer(text):
        if m.start()>pos: addrun(p,text[pos:m.start()],size=size,color=color,bold=bold,hl=hl)
        addrun(p,m.group(1),size=size,color=color,bold=True,hl=hl); pos=m.end()
    if pos<len(text): addrun(p,text[pos:],size=size,color=color,bold=bold,hl=hl)

def cell_lines(cell, lines, size=8.5):
    first=True
    for ln in lines:
        p=cell.paragraphs[0] if (first and not cell.paragraphs[0].runs) else cell.add_paragraph(); tight(p); first=False
        s=ln; 
        if s.startswith('o '):
            pf=p.paragraph_format; pf.left_indent=Inches(0.28); pf.first_line_indent=Inches(-0.13); addrun(p,"o  ",size=size); emit(p,s[2:],size=size)
        elif s.startswith('- '):
            pf=p.paragraph_format; pf.left_indent=Inches(0.15); pf.first_line_indent=Inches(-0.13); addrun(p,"•  ",size=size); emit(p,s[2:],size=size)
        else:
            emit(p,s,size=size)

def build(spec,out_base):
    doc=Document(); st=doc.styles['Normal']; st.font.name=FONT; st.font.size=Pt(8.5)
    s=doc.sections[0]; s.page_width=Inches(8.5); s.page_height=Inches(11)
    s.left_margin=s.right_margin=Inches(0.45); s.top_margin=Inches(0.4); s.bottom_margin=Inches(0.45)
    p=doc.add_paragraph(); tight(p,0,4)
    if os.path.exists(HDR): p.add_run().add_picture(HDR, width=Inches(7.55))
    p=doc.add_paragraph(); tight(p,2,4); addrun(p,"News/Updates ("+str(spec.get("date_range",""))+")",size=12,bold=True)
    HEAD=["S.no","Molecule / Highest Phase","Company","News/Update","Sources"]
    for sec in spec.get("sections",[]):
        sp=doc.add_paragraph(); tight(sp,6,2); shade_para=OxmlElement('w:shd'); 
        pPr=sp._p.get_or_add_pPr(); sh=OxmlElement('w:shd'); sh.set(qn('w:val'),'clear'); sh.set(qn('w:color'),'auto'); sh.set(qn('w:fill'),GOLD); pPr.append(sh)
        addrun(sp,sec.get("area",""),size=11,bold=True,color=NAVY)
        rows=sec.get("rows",[])
        t=doc.add_table(rows=1+len(rows),cols=5); borders(t); setcols(t)
        for c,h in enumerate(HEAD):
            cell=t.rows[0].cells[c]; shade(cell,NAVY); cmar(cell); hp=cell.paragraphs[0]; tight(hp); addrun(hp,h,size=8.5,color=WHITE,bold=True)
        # repeat header on page break
        trPr=t.rows[0]._tr.get_or_add_trPr(); th=OxmlElement('w:tblHeader'); trPr.append(th)
        for ri,row in enumerate(rows,1):
            cells=t.rows[ri].cells
            for cc in cells: cmar(cc)
            ap=cells[0].paragraphs[0]; tight(ap); ap.alignment=WD_ALIGN_PARAGRAPH.CENTER; addrun(ap,str(row.get("sno",ri)),size=8.5)
            cell_lines(cells[1], str(row.get("molecule","")).split("\n"))
            cell_lines(cells[2], str(row.get("company","")).split("\n"))
            cell_lines(cells[3], row.get("news",[]))
            sp2=cells[4]; first=True
            for src in row.get("sources",[]):
                pp=sp2.paragraphs[0] if (first and not sp2.paragraphs[0].runs) else sp2.add_paragraph(); tight(pp); first=False
                if isinstance(src,dict) and src.get("url"): hyper(pp,src["text"],src["url"],size=8.5)
                else: addrun(pp,(src.get("text") if isinstance(src,dict) else str(src)),size=8.5)
    path=out_base+".docx"; doc.save(path); return path
def to_pdf(p):
    d=os.path.dirname(os.path.abspath(p)) or "."
    subprocess.run(["libreoffice","--headless","--convert-to","pdf","--outdir",d,p],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    return os.path.splitext(p)[0]+".pdf"
if __name__=="__main__":
    spec=json.load(open(sys.argv[1],encoding="utf-8")); base=sys.argv[2] if len(sys.argv)>2 else os.path.splitext(sys.argv[1])[0]
    d=build(spec,base); print("DOCX:",d)
    try: print("PDF :",to_pdf(d))
    except Exception as e: print("PDF failed:",e)
