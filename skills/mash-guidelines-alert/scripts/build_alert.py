#!/usr/bin/env python3
"""
build_alert.py  -  Render a MASH Regulatory CI Alert (.docx) from a JSON spec,
cloning the branded Boehringer Ingelheim template.

Usage:  python build_alert.py alert_spec.json output.docx [template.docx]

JSON spec schema (see SKILL.md for full guidance):
{
  "date": "7th Apr 2026",
  "headline": "Kayshild (semaglutide) receives European approval ...",
  "summary":   [ <block>, ... ],
  "insights":  [ <block>, ... ],
  "details":   [ <block>, ... ],
  "background":[ <block>, ... ],
  "references":[ {"text":"EC Decision","url":"https://..."}, ... ]
}

A <block> is either:
  - a paragraph:  {"runs":[<seg>,...], "bullet": null|0|1, "before":0, "after":0}
  - a table:      {"table":{"header":[...], "rows":[[...],[...]], "spacer_col": <int|null>}}
A <seg> is either:
  - {"t":"plain text"}                      normal run
  - {"t":"bold lead-in","b":true}           bold run
  - {"t":"italic","i":true}                 italic run
  - {"link":"anchor text","url":"https://"} inline hyperlink (blue, 10pt)
Header/row cells in a table are plain strings (use "X% vs. Y%" etc.).
"""
import sys, os, json, zipfile, shutil, re, html

NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
FONT = 'Boehringer Forward Text'
GREEN_HDR = "00E47C"   # data-table header fill
TEAL      = "08312A"   # masthead + headline
GREY_LBL  = "F6F5F3"   # section label rows
LINK_BLUE = "0070C0"
BULLET_NUMID = "50"    # • at ilvl0, o at ilvl1 (present in template numbering.xml)

def esc(t): return html.escape(t, quote=False)

# ---------- run / paragraph helpers (match BI template exactly: Forward 10pt = sz20) ----------
def run(text, color="000000", bold=False, italic=False):
    b = "<w:b/><w:bCs/>" if bold else ""
    i = "<w:i/><w:iCs/>" if italic else ""
    return (f'<w:r><w:rPr><w:rFonts w:ascii="{FONT}" w:eastAsia="{FONT}" w:hAnsi="{FONT}" '
            f'w:cs="Times New Roman"/>{b}{i}<w:color w:val="{color}"/>'
            f'<w:sz w:val="20"/><w:szCs w:val="20"/></w:rPr>'
            f'<w:t xml:space="preserve">{esc(text)}</w:t></w:r>')

def hlink(rid, text):
    return (f'<w:hyperlink r:id="{rid}" w:history="1"><w:r><w:rPr>'
            f'<w:rStyle w:val="Hyperlink"/><w:rFonts w:ascii="{FONT}" w:eastAsia="Times New Roman" '
            f'w:hAnsi="{FONT}" w:cs="Times New Roman"/><w:sz w:val="20"/><w:szCs w:val="20"/></w:rPr>'
            f'<w:t xml:space="preserve">{esc(text)}</w:t></w:r></w:hyperlink>')

def para(children_xml, num_id=None, ilvl=0, before=0, after=0, align=None):
    spacing = f'<w:spacing w:before="{before}" w:after="{after}" w:line="240" w:lineRule="auto"/>'
    numpr = (f'<w:numPr><w:ilvl w:val="{ilvl}"/><w:numId w:val="{num_id}"/></w:numPr>' if num_id else "")
    style = '<w:pStyle w:val="ListParagraph"/>' if num_id else ""
    ctx   = '<w:contextualSpacing w:val="0"/>' if num_id else ""
    jc    = f'<w:jc w:val="{align}"/>' if align else ""
    rpr   = (f'<w:rPr><w:rFonts w:ascii="{FONT}" w:eastAsia="{FONT}" w:hAnsi="{FONT}" '
             f'w:cs="Times New Roman"/><w:sz w:val="20"/><w:szCs w:val="20"/></w:rPr>')
    return f'<w:p><w:pPr>{style}{numpr}{spacing}{jc}{ctx}{rpr}</w:pPr>{children_xml}</w:p>'

# ---------- table rows ----------
def label_row(text):
    return ('<w:tr><w:trPr><w:trHeight w:val="57"/><w:jc w:val="center"/></w:trPr>'
            f'<w:tc><w:tcPr><w:tcW w:w="9350" w:type="dxa"/>'
            f'<w:shd w:val="clear" w:color="auto" w:fill="{GREY_LBL}"/>'
            '<w:tcMar><w:top w:w="72" w:type="dxa"/><w:left w:w="72" w:type="dxa"/>'
            '<w:bottom w:w="72" w:type="dxa"/><w:right w:w="72" w:type="dxa"/></w:tcMar>'
            '<w:vAlign w:val="center"/></w:tcPr>'
            '<w:p><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/>'
            f'<w:rPr><w:rFonts w:ascii="{FONT}" w:hAnsi="{FONT}" w:cs="Aptos"/>'
            '<w:b/><w:bCs/><w:color w:val="000000"/><w:sz w:val="20"/><w:szCs w:val="20"/></w:rPr></w:pPr>'
            f'<w:r><w:rPr><w:rFonts w:ascii="{FONT}" w:hAnsi="{FONT}" w:cs="Aptos"/>'
            f'<w:b/><w:bCs/><w:color w:val="000000"/><w:sz w:val="20"/><w:szCs w:val="20"/></w:rPr>'
            f'<w:t>{esc(text)}</w:t></w:r></w:p></w:tc></w:tr>')

def headline_row(text):
    return ('<w:tr><w:trPr><w:jc w:val="center"/></w:trPr>'
            f'<w:tc><w:tcPr><w:tcW w:w="9350" w:type="dxa"/>'
            f'<w:shd w:val="clear" w:color="auto" w:fill="{TEAL}"/>'
            '<w:tcMar><w:top w:w="72" w:type="dxa"/><w:left w:w="72" w:type="dxa"/>'
            '<w:bottom w:w="72" w:type="dxa"/><w:right w:w="72" w:type="dxa"/></w:tcMar></w:tcPr>'
            '<w:p><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr>'
            f'<w:r><w:rPr><w:rFonts w:ascii="{FONT}" w:eastAsia="{FONT}" w:hAnsi="{FONT}" '
            f'w:cs="Times New Roman"/><w:b/><w:bCs/><w:color w:val="FFFFFF"/>'
            f'<w:sz w:val="20"/><w:szCs w:val="20"/></w:rPr><w:t xml:space="preserve">{esc(text)}</w:t></w:r>'
            '</w:p></w:tc></w:tr>')

def content_row(paras_xml, fill="FFFFFF", top_margin=216):
    fill_x = f'<w:shd w:val="clear" w:color="auto" w:fill="{fill}"/>' if fill != "FFFFFF" else ""
    return ('<w:tr><w:trPr><w:jc w:val="center"/></w:trPr>'
            f'<w:tc><w:tcPr><w:tcW w:w="9350" w:type="dxa"/>{fill_x}'
            f'<w:tcMar><w:top w:w="{top_margin}" w:type="dxa"/><w:left w:w="72" w:type="dxa"/>'
            '<w:bottom w:w="72" w:type="dxa"/><w:right w:w="72" w:type="dxa"/></w:tcMar>'
            f'</w:tcPr>{paras_xml}</w:tc></w:tr>')

# ---------- embedded data table (green header) ----------
def data_table(header, rows, spacer_col=None):
    ncol = len(header)
    grid = ''.join(f'<w:gridCol w:w="{int(9000/ncol)}"/>' for _ in range(ncol))
    def cell(text, fill=None, bold=False, center=True):
        shd = f'<w:shd w:val="clear" w:color="auto" w:fill="{fill}"/>' if fill else ""
        al = 'center' if center else None
        return (f'<w:tc><w:tcPr><w:tcW w:w="{int(9000/ncol)}" w:type="dxa"/>{shd}</w:tcPr>'
                f'{para(run(text, bold=bold), align=al)}</w:tc>')
    out = [f'<w:tbl><w:tblPr><w:tblW w:w="9000" w:type="dxa"/><w:jc w:val="center"/>'
           '<w:tblBorders><w:top w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
           '<w:left w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
           '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
           '<w:right w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
           '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
           '<w:insideV w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/></w:tblBorders>'
           f'<w:tblLook w:val="04A0"/></w:tblPr><w:tblGrid>{grid}</w:tblGrid>']
    # header
    hcells = ''.join(cell(h, fill=(None if (spacer_col is not None and c==spacer_col) else GREEN_HDR),
                           bold=True) for c,h in enumerate(header))
    out.append(f'<w:tr>{hcells}</w:tr>')
    for r in rows:
        rc = ''.join(cell(str(v), fill=(None if (spacer_col is not None and c==spacer_col) else None),
                          bold=False, center=(c!=0)) for c,v in enumerate(r))
        out.append(f'<w:tr>{rc}</w:tr>')
    out.append('</w:tbl>')
    # a trailing empty paragraph so the cell is valid after a table
    return ''.join(out) + para(run(""))

# ---------- spec rendering ----------
class RelBag:
    def __init__(self, start): self.n=start; self.items=[]
    def add(self, url):
        self.n+=1; rid=f"rId{self.n}"
        self.items.append((rid,url)); return rid

def render_segments(segs, rels):
    out=[]
    for s in segs:
        if "link" in s:
            rid=rels.add(s["url"]); out.append(hlink(rid, s["link"]))
        else:
            out.append(run(s["t"], bold=s.get("b",False), italic=s.get("i",False)))
    return ''.join(out)

def render_blocks(blocks, rels):
    """Return XML of paragraphs/tables for one section's content cell."""
    out=[]
    for blk in blocks:
        if "table" in blk:
            t=blk["table"]; out.append(data_table(t["header"], t["rows"], t.get("spacer_col")))
        else:
            num=BULLET_NUMID if (blk.get("bullet") is not None) else None
            ilvl=blk.get("bullet") or 0
            out.append(para(render_segments(blk["runs"], rels),
                            num_id=num, ilvl=ilvl,
                            before=blk.get("before",0), after=blk.get("after",0)))
    return ''.join(out)

def build(spec, template, output):
    work="/tmp/_mash_build"; 
    if os.path.exists(work): shutil.rmtree(work)
    os.makedirs(work)
    with zipfile.ZipFile(template) as z: z.extractall(work)
    docp=os.path.join(work,"word","document.xml")
    xml=open(docp,encoding="utf-8").read()

    # 1) date
    xml=xml.replace("{{ALERT_DATE}}", esc(spec["date"]))

    # 2) find max existing rId for rels numbering
    relp=os.path.join(work,"word","_rels","document.xml.rels")
    rels_xml=open(relp,encoding="utf-8").read()
    maxid=max(int(m) for m in re.findall(r'Id="rId(\d+)"', rels_xml))
    rels=RelBag(maxid)

    # 3) build new rows
    rows=[]
    rows.append(headline_row(spec["headline"]))
    rows.append(content_row(para(run("")), fill="FFFFFF"))             # spacer row
    if spec.get("sections"):
        # category-agnostic: ordered list of {"label","blocks"}
        for sec in spec["sections"]:
            blocks = sec.get("blocks") or []
            if not blocks: continue
            rows.append(label_row(sec["label"]))
            rows.append(content_row(render_blocks(blocks, rels)))
    else:
        for label,key in [("Summary","summary"),("Insights","insights"),
                          ("Details","details"),("Background","background")]:
            if spec.get(key):
                rows.append(label_row(label))
                rows.append(content_row(render_blocks(spec[key], rels)))
    # references
    if spec.get("references"):
        rows.append(label_row(spec.get("reference_label","Reference")))
        segs=[]
        for i,ref in enumerate(spec["references"]):
            if i: segs.append({"t":", "})
            if ref.get("url"): segs.append({"link":ref["text"],"url":ref["url"]})
            else: segs.append({"t":ref["text"]})
            if ref.get("note"): segs.append({"t":" "+ref["note"]})
        rows.append(content_row(para(render_segments(segs, rels))))

    new_rows="".join(rows)

    # 4) splice: keep through the 'Detailed News' row, then our rows, then close table
    marker=">Detailed</w:t>"  # 'Detailed News' is split as Detail|ed| News in template
    # robust: find 'Detailed News' row end = first </w:tr> after the literal text 'News'
    pos=xml.find("News</w:t>")
    if pos<0: pos=xml.find("Detailed")
    row_end=xml.find("</w:tr>",pos)+len("</w:tr>")
    tbl_close=xml.find("</w:tbl>", row_end)
    new_xml=xml[:row_end]+new_rows+"</w:tbl>"+xml[tbl_close+len("</w:tbl>"):]

    # 5) inject hyperlink rels
    add="".join(f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target="{html.escape(url,quote=True)}" TargetMode="External"/>' for rid,url in rels.items)
    rels_xml=rels_xml.replace("</Relationships>", add+"</Relationships>")
    open(relp,"w",encoding="utf-8").write(rels_xml)
    open(docp,"w",encoding="utf-8").write(new_xml)

    # 6) repack
    if os.path.exists(output): 
        try: os.remove(output)
        except: pass
    tmpout="/tmp/_mash_out.docx"
    if os.path.exists(tmpout): os.remove(tmpout)
    parts=[]
    for r,_,fs in os.walk(work):
        for f in fs:
            p=os.path.relpath(os.path.join(r,f),work).replace("\\","/"); parts.append(p)
    parts.sort(key=lambda p:(p!="[Content_Types].xml",p))
    with zipfile.ZipFile(tmpout,"w",zipfile.ZIP_DEFLATED) as z:
        for p in parts: z.write(os.path.join(work,p), p)
    shutil.copyfile(tmpout, output)
    return output

if __name__=="__main__":
    spec=json.load(open(sys.argv[1],encoding="utf-8"))
    output=sys.argv[2] if len(sys.argv)>2 else "alert.docx"
    template=sys.argv[3] if len(sys.argv)>3 else os.path.join(os.path.dirname(__file__),"..","templates","ci-alert-template.docx")
    build(spec, template, output)
    print("wrote", output)
