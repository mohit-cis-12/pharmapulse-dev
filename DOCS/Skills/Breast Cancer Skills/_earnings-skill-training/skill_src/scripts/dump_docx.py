import sys, zipfile, re
from xml.etree import ElementTree as ET

NS = {
 'w':'http://schemas.openxmlformats.org/wordprocessingml/2006/main',
 'r':'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
}
def q(tag):
    p,l = tag.split(':'); return '{%s}%s' % (NS[p], l)

def run_text(run):
    out=[]
    for n in run.iter():
        if n.tag==q('w:t'): out.append(n.text or '')
        elif n.tag==q('w:tab'): out.append('\t')
        elif n.tag==q('w:br'): out.append(' ')
    return ''.join(out)

def run_style(run):
    rpr = run.find(q('w:rPr'))
    b=False; color=None; hl=None; ital=False
    if rpr is not None:
        b = rpr.find(q('w:b')) is not None
        ital = rpr.find(q('w:i')) is not None
        c = rpr.find(q('w:color'))
        if c is not None: color = c.get(q('w:val'))
        h = rpr.find(q('w:highlight'))
        if h is not None: hl = h.get(q('w:val'))
        sh = rpr.find(q('w:shd'))
        if sh is not None and hl is None:
            fill = sh.get(q('w:fill'))
            if fill and fill!='auto': hl='shd:'+fill
    return b,ital,color,hl

def para_text(p, rels):
    parts=[]
    ppr=p.find(q('w:pPr'))
    parashade=None; ilvl=None; numid=None
    if ppr is not None:
        sh=ppr.find(q('w:shd'))
        if sh is not None: parashade=sh.get(q('w:fill'))
        npr=ppr.find(q('w:numPr'))
        if npr is not None:
            il=npr.find(q('w:ilvl'));
            if il is not None: ilvl=il.get(q('w:val'))
    for child in p:
        if child.tag==q('w:hyperlink'):
            rid=child.get(q('r:id')); url=rels.get(rid,'?')
            txt=''.join(run_text(r) for r in child.findall(q('w:r')))
            if txt.strip(): parts.append('[%s](%s)'%(txt,url))
        elif child.tag==q('w:r'):
            txt=run_text(child)
            if not txt: continue
            b,ital,color,hl=run_style(child)
            pre='';post=''
            if hl and ('yellow' in (hl or '').lower() or 'FFFF00' in (hl or '')): pre='=='+pre; post=post+'=='
            if b: pre=pre+'**'; post='**'+post
            tag=''
            if color and color not in ('000000','auto'): tag='{%s}'%color
            parts.append('%s%s%s%s'%(pre,txt,post,tag))
    line=''.join(parts)
    prefix=''
    if ilvl is not None:
        try: prefix='  '*int(ilvl)+'- '
        except: prefix='- '
    if parashade and parashade not in ('auto','FFFFFF',None):
        prefix='[BAR:%s] '%parashade+prefix
    return prefix+line

def walk(elem, rels, out):
    for child in elem:
        if child.tag==q('w:p'):
            out.append(para_text(child, rels))
        elif child.tag==q('w:tbl'):
            for row in child.findall(q('w:tr')):
                for cell in row.findall(q('w:tc')):
                    walk(cell, rels, out)
        elif child.tag==q('w:sdt'):
            cont=child.find(q('w:sdtContent'))
            if cont is not None: walk(cont, rels, out)

def main(path):
    z=zipfile.ZipFile(path)
    rels={}
    try:
        rx=ET.fromstring(z.read('word/_rels/document.xml.rels'))
        for rel in rx: rels[rel.get('Id')]=rel.get('Target')
    except KeyError: pass
    doc=ET.fromstring(z.read('word/document.xml'))
    body=doc.find(q('w:body'))
    out=[]; walk(body, rels, out)
    text='\n'.join(out)
    text=re.sub(r'\n{3,}','\n\n',text)
    print(text)

if __name__=='__main__':
    main(sys.argv[1])
