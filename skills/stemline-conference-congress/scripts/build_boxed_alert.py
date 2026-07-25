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

TEAL="224870"; GREYBAR="EDEDED"; GOLD="FFF5D9"; GRID="BFBFBF"; WHITE="FFFFFF"; BLACK="000000"
GREEN="00B050"; RED="C00000"; BLUE="0070C0"; LINKT="467886"; GREYTX="333333"; FONT="Arial"; BASE=11; CW=10440
HDR=os.path.join(os.path.dirname(os.path.abspath(__file__)),"assets","news_flash_header.jpeg")
if not os.path.exists(HDR): HDR=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),"assets","news_flash_header.jpeg")
# #12 masthead: prefer a full-width PNG (news_flash_header_wide.png) so the banner bleeds to the page edge;
# fall back to the inset JPEG. BANNER_W_IN widens to full page width only when the wide PNG is supplied.
_WIDE=os.path.join(os.path.dirname(HDR),"news_flash_header_wide.png")
BANNER_IMG=_WIDE if os.path.exists(_WIDE) else HDR
BANNER_W_IN=9.3 if os.path.exists(_WIDE) else 7.25
LRX=re.compile(r'\[\[(.+?)\|(.+?)\]\]'); BLD=re.compile(r'\*\*(.+?)\*\*'); ITX=re.compile(r'\*(.+?)\*'); HLX=re.compile(r'==(.+?)==')

def shade(cell,fill):
    tcPr=cell._tc.get_or_add_tcPr(); s=OxmlElement('w:shd'); s.set(qn('w:val'),'clear'); s.set(qn('w:color'),'auto'); s.set(qn('w:fill'),fill); tcPr.append(s)
def cmar(cell,t=60,b=60,l=120,r=120):
    tcPr=cell._tc.get_or_add_tcPr(); m=OxmlElement('w:tcMar')
    for tag,v in (('top',t),('bottom',b),('left',l),('right',r)):
        e=OxmlElement('w:'+tag); e.set(qn('w:w'),str(v)); e.set(qn('w:type'),'dxa'); m.append(e)
    tcPr.append(m)
def borders(tbl,color=GRID,sz='4'):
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
def tight(p,bf=2,af=2):
    pf=p.paragraph_format; pf.space_before=Pt(bf); pf.space_after=Pt(af); pf.line_spacing=1.05
def mkrun(text,color=BLACK,bold=False,italic=False,underline=False,size=BASE,hl=False,font=FONT):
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
            parts=m.group(2).split('|'); url=parts[0]; lc=parts[1] if len(parts)>1 else LINKT
            runs+=parse(m.group(1),dict(ctx,link=url,color=lc,underline=True))
        else:
            key={'bold':'bold','hl':'hl','ital':'italic'}[kind]; runs+=parse(m.group(1),dict(ctx,**{key:True}))
        i=m.end()
    return [r for r in runs if r.get('text')]
def emit(p,text,*,color=BLACK,bold=False,italic=False,size=BASE):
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
            for g in grp: h.append(mkrun(g['text'],color=g.get('color',LINKT),bold=g.get('bold',False),italic=g.get('italic',False),underline=True,size=g.get('size',size),hl=g.get('hl',False)))
            p._p.append(h); i=j
        else:
            p._p.append(mkrun(r['text'],color=r.get('color',color),bold=r.get('bold',False),italic=r.get('italic',False),size=r.get('size',size),hl=r.get('hl',False))); i+=1
MK={0:"▪  ",1:"      •  ",2:"           o  ",3:"                ▸  "}
def block(cell,blk,first=False):
    p=cell.paragraphs[0] if (first and not cell.paragraphs[0].runs) else cell.add_paragraph(); tight(p)
    lvl=max(0,min(int(blk.get("lvl",0)),3)); color=blk.get("color",BLACK); bold=blk.get("bold",False); ital=blk.get("italic",False); marker=blk.get("marker",True)
    if marker: p._p.append(mkrun(MK[lvl],color=color,size=BASE))
    elif lvl: p._p.append(mkrun("     "*lvl,size=BASE))
    if blk.get("label"): p._p.append(mkrun(blk["label"]+" ",color=color,bold=True,size=BASE))
    if blk.get("text"): emit(p,blk["text"],color=color,bold=bold,italic=ital,size=BASE)

def _assert_font(path):
    """R8 hard gate: every text run must be Arial 11 pt (22 half-points)."""
    import zipfile
    from lxml import etree as _ET
    W='http://schemas.openxmlformats.org/wordprocessingml/2006/main'
    doc=_ET.fromstring(zipfile.ZipFile(path).read('word/document.xml'))
    bad=set()
    for sz in doc.iter('{%s}sz'%W):
        v=sz.get('{%s}val'%W)
        if v and v!='22': bad.add(v)
    if bad:
        raise RuntimeError("FONT check FAILED: run sizes present other than 11pt/22hp: %s" % sorted(bad))
    return True


# ---- Background reverse-chronological auto-sort (fixes the gold's jumbled order; #0d) ----
_MONTHS={m:i for i,m in enumerate(
    ['jan','feb','mar','apr','may','jun','jul','aug','sep','oct','nov','dec'],1)}
_DATE_RE=re.compile(
    r'(?:\b(?P<d1>\d{1,2})\s+(?P<mon1>[A-Za-z]{3,9})\.?\s+(?P<y1>(?:19|20)\d{2})\b)'
    r'|(?:\b(?P<mon2>[A-Za-z]{3,9})\.?\s+(?P<d2>\d{1,2}),?\s+(?P<y2>(?:19|20)\d{2})\b)'
    r'|(?:\b(?P<mon3>[A-Za-z]{3,9})\.?\s+(?P<y3>(?:19|20)\d{2})\b)'
    r'|(?:\b(?P<y4>(?:19|20)\d{2})\b)'
)
def _clean_text(t):
    if not t: return ""
    t=re.sub(r'\[\[(.+?)\|.+?\]\]', r'\1', t)
    t=re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', t)
    t=re.sub(r'NCT\d+', ' ', t)
    return t.replace('**','').replace('==','').replace('*','')
def _block_date(blk):
    s=_clean_text((blk.get('label') or '')+' '+(blk.get('text') or ''))
    m=_DATE_RE.search(s)
    if not m: return None
    mon=(m.group('mon1') or m.group('mon2') or m.group('mon3') or '')[:3].lower()
    y=m.group('y1') or m.group('y2') or m.group('y3') or m.group('y4')
    d=m.group('d1') or m.group('d2') or '1'
    try: return (int(y), _MONTHS.get(mon,1), int(d))
    except Exception: return None
def _sort_background(spec):
    """Reverse-chron the run of dated milestones that follows a 'Background:' header."""
    d=spec.get('detailed') or []
    bg=None
    for i,b in enumerate(d):
        if _clean_text(b.get('text','')).strip().rstrip(':').lower()=='background':
            bg=i; break
    if bg is None: return
    items=[]; i=bg+1; tail_start=len(d)
    while i<len(d):
        head=d[i]; hl=int(head.get('lvl',0) or 0)
        if hl==0 and _block_date(head) is None:
            tail_start=i; break
        grp=[head]; j=i+1
        while j<len(d) and int(d[j].get('lvl',0) or 0)>hl:
            grp.append(d[j]); j+=1
        items.append((_block_date(head) or (0,0,0), grp)); i=j
    if len(items)<2: return
    before=[it[0] for it in items]
    items.sort(key=lambda it: it[0], reverse=True)
    after=[it[0] for it in items]
    spec['detailed']=d[:bg+1]+[b for _,grp in items for b in grp]+d[tail_start:]
    if before!=after:
        print("Background auto-sorted (reverse-chron): %s -> %s" % (before, after))

# ---- Trial-details presence WARNING (non-blocking) ----
# ---- P0-2 + P1-3 regulatory lints (non-blocking warnings) ----
def _warn_regulatory(spec):
    det=spec.get('detailed') or []
    # P0-2: a newsid on the Source line that is also used as another block's footprint
    src=[b for b in det if str(b.get('text','')).strip().lower().startswith('source')]
    other=" ".join((b.get('label') or '')+' '+(b.get('text') or '') for b in det if b not in src)+           " ".join((c.get('text') or '') for c in (spec.get('cis') or []))
    for b in src:
        for nid in set(re.findall(r'newsid=\d+', b.get('text',''))):
            if nid in other:
                print("WARNING (P0-2): Source line carries %s which is also a footprint link elsewhere "
                      "— the Source line must be THIS event's regulator + same-geography newsletter only." % nid)
    # P1-3: PCD slot holding a congress/readout token instead of a date
    for b in det:
        t=(b.get('text') or '')
        if 'Trial details' in t or 'PCD:' in t:
            m=re.search(r'PCD:\s*([^;|]+)', t)
            if m and re.search(r'(SABCS|ASCO|ESMO|AACR|ESMO Breast)', m.group(1), re.I):
                print("WARNING (P1-3): PCD slot looks like a congress/readout date ('%s'). PCD must be the "
                      "trial's Primary Completion Date, not a presentation date." % m.group(1).strip())

def _warn_trial_details(spec):
    PROG_NCT='NCT05596409'
    blob=' '.join((b.get('label') or '')+' '+(b.get('text') or '')
                  for b in (spec.get('cis') or [])+(spec.get('detailed') or []))
    ncts=set(re.findall(r'NCT\d{6,8}', blob))-{PROG_NCT}
    if ncts and not re.search(r'[Tt]rial\s+details', blob):
        print("WARNING: pivotal trial(s) %s referenced but NO 'Trial details:' line found. "
              "Add the 9-field line: Phase; NCT; n=; status; ALL arms (incl. combo); comparator; "
              "population & line; primary endpoint; PCD; location." % sorted(ncts))


def build(spec,out):
    _cat=(spec.get("category") or "").strip()
    if not _cat:
        raise RuntimeError("Category (teal banner) is MANDATORY for boxed alerts — set spec['category'] (e.g., 'Regulatory Approvals & Designations'). Never replace the banner with a priority letter or stray character.")
    spec["category"]=_cat
    _sort_background(spec)      # reverse-chron Background before rendering
    _warn_trial_details(spec)   # loud, non-blocking trial-details check
    _warn_regulatory(spec)      # P0-2 source-scope + P1-3 PCD lints (non-blocking)
    doc=Document(); st=doc.styles['Normal']; st.font.name=FONT; st.font.size=Pt(BASE)
    s=doc.sections[0]; s.page_width=Inches(8.5); s.page_height=Inches(11); s.left_margin=s.right_margin=Inches(0.6); s.top_margin=Inches(0.45); s.bottom_margin=Inches(0.5)
    if spec.get("banner",True) and os.path.exists(HDR):
        p=doc.add_paragraph(); tight(p,0,3); p.add_run().add_picture(BANNER_IMG,width=Inches(BANNER_W_IN))
    tbl=doc.add_table(rows=0,cols=1); borders(tbl); full(tbl)
    def addrow(fill=None):
        r=tbl.add_row(); c=r.cells[0]; 
        if fill: shade(c,fill)
        cmar(c); return c
    bid=[10]
    # Index
    c=addrow(GREYBAR); pp=c.paragraphs[0]; tight(pp); add_bookmark(pp,"top",bid[0]); bid[0]+=1; pp._p.append(mkrun("Index",color=BLACK,bold=True,size=BASE))
    # Program
    c=addrow(GOLD); pp=c.paragraphs[0]; tight(pp); pp._p.append(mkrun("Stemline’s Program: ",color=GREEN,bold=True,size=BASE)); emit(pp,spec.get("program",""),color=GREEN,bold=False,size=BASE)
    # Category banner
    if spec.get("category"):
        c=addrow(TEAL); pp=c.paragraphs[0]; tight(pp); pp._p.append(mkrun(spec["category"],color=WHITE,bold=True,size=BASE))
    # Headline + CIS Summary
    c=addrow(); hp=c.paragraphs[0]; tight(hp)
    if spec.get("headline",{}).get("red"): hp._p.append(mkrun(spec["headline"]["red"]+" ",color=RED,bold=True,size=BASE))
    emit(hp,spec.get("headline",{}).get("rest",""),color=BLACK,bold=True,size=BASE)
    if spec.get("headline",{}).get("click"): hp._p.append(mkrun(" ",size=BASE)); emit(hp,"[[(Click for details)|#detailed]]",color=LINKT,size=BASE)
    lp=c.add_paragraph(); tight(lp,4,2); lp._p.append(mkrun(spec.get("cis_label","CIS Summary:"),color=BLUE,bold=True,italic=True,size=BASE))
    for b in spec.get("cis",[]): block(c,b)
    # Detailed News bar
    c=addrow(GREYBAR); pp=c.paragraphs[0]; tight(pp); add_bookmark(pp,"detailed",bid[0]); bid[0]+=1; pp._p.append(mkrun("Detailed News",color=BLACK,bold=True,size=BASE))
    # Detailed content
    c=addrow()
    for j,b in enumerate(spec.get("detailed",[])): block(c,b,first=(j==0))
    doc.save(out+".docx")
    _assert_font(out+".docx"); print("FONT OK: Arial 11pt throughout"); return out+".docx"
def to_pdf(p):
    d=os.path.dirname(os.path.abspath(p)) or "."
    subprocess.run(["libreoffice","--headless","--convert-to","pdf","--outdir",d,p],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL); return os.path.splitext(p)[0]+".pdf"
if __name__=="__main__":
    spec=json.load(open(sys.argv[1],encoding="utf-8")); base=sys.argv[2] if len(sys.argv)>2 else os.path.splitext(sys.argv[1])[0]
    d=build(spec,base); print("DOCX:",d)
    try: print("PDF :",to_pdf(d))
    except Exception as e: print("PDF failed:",e)
