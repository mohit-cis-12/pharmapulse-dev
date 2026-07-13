#!/usr/bin/env python3
"""Render a News Flash blocks spec (JSON) to a faithful plain-text preview,
so a generated alert can be diffed against the extracted gold .docx text.
Usage: python render_spec.py spec.json"""
import sys, json, re

def inline(t):
    if t is None: return ''
    # [[anchor|url]] or [[anchor|url|color]] -> [anchor](url)
    t=re.sub(r'\[\[([^|\]]+)\|([^|\]]+)(?:\|[0-9A-Fa-f]{6})?\]\]', r'[\1](\2)', t)
    return t

BULLET={0:'▪',1:'  •',2:'    o',3:'      ▸'}

def render(spec):
    out=[]
    for b in spec.get('blocks',[]):
        ty=b.get('type')
        if ty=='header': out.append('[BANNER: News Flash]')
        elif ty=='bar': out.append('\n### %s ###'%b.get('text',''))
        elif ty=='program': out.append(inline(b.get('text','')))
        elif ty=='headline':
            red=b.get('red',''); rest=b.get('rest','')
            click=' (Click for details)' if b.get('click') else ''
            out.append('%s%s%s'%((red+' ') if red else '', rest, click))
        elif ty=='label': out.append('\n'+inline(b.get('text','')))
        elif ty=='cbullet':
            out.append('%s %s'%(BULLET.get(b.get('lvl',0),'▪'), inline(b.get('text',''))))
        elif ty=='drugline': out.append('\n'+inline(b.get('text','')))
        elif ty=='datehead':
            out.append('%s %s'%(b.get('date',''), inline(b.get('rest',''))))
        elif ty=='dbullet':
            out.append('%s %s'%(BULLET.get(b.get('lvl',0),'▪'), inline(b.get('text',''))))
        elif ty=='plain': out.append(inline(b.get('text','')))
        elif ty=='quote': out.append('  "%s"'%inline(b.get('text','')))
        elif ty=='table':
            if b.get('title'): out.append(inline(b['title']))
            hdr=b.get('header',[]); rows=b.get('rows',[])
            if hdr: out.append('  | '+' | '.join(str(h) for h in hdr)+' |')
            for r in rows: out.append('  | '+' | '.join(str(c) for c in r)+' |')
        elif ty=='source': out.append('Source: %s'%inline(b.get('text','')))
        elif ty=='backtop': out.append('(↑ Back to top)')
        else: out.append('[?%s? %s]'%(ty,inline(b.get('text',''))))
    txt='\n'.join(out)
    return re.sub(r'\n{3,}','\n\n',txt)

if __name__=='__main__':
    spec=json.load(open(sys.argv[1],encoding='utf-8'))
    print(render(spec))
