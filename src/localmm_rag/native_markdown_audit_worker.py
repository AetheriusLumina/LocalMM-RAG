"""Independent original Markdown witness using the already-installed parser.

No AST/PDF is supplied to this process, so a lossy producer cannot redefine the
expected objects. Dollar math and footnote adapters are bounded syntax guards;
ambiguous/unsupported cases pause import rather than claiming universal support.
"""
import base64
import hashlib
import importlib.metadata
import json
import re
import sys

from markdown_it import MarkdownIt

REF=re.compile(r'(?<!\\)\[\^([^\]\s]+)\]')
DEF=re.compile(r'^ {0,3}\[\^([^\]\s]+)\]:[ \t]*(.*)$')


def sha(value):return hashlib.sha256(value).hexdigest()


def masked_code(source,parser):
    chars=list(source);lines=source.splitlines(keepends=True);starts=[0]
    for line in lines:starts.append(starts[-1]+len(line))
    for token in parser.parse(source):
        if token.type in ('fence','code_block') and token.map:
            for i in range(starts[token.map[0]],starts[token.map[1]]):
                if chars[i]!='\n':chars[i]=' '
    masked=''.join(chars)
    for match in re.finditer(r'(?<!`)(`+)(?!`)(.*?)\1(?!`)',masked,re.S):
        for i in range(match.start(),match.end()):
            if chars[i]!='\n':chars[i]=' '
    return ''.join(chars)


def math_spans(source,parser):
    text=masked_code(source,parser);spans=[];i=0
    def escaped(pos):
        count=0;pos-=1
        while pos>=0 and text[pos]=='\\':count+=1;pos-=1
        return count%2==1
    while i<len(text):
        if text[i]!='$' or escaped(i):i+=1;continue
        delimiter='$$' if text.startswith('$$',i) else '$';width=len(delimiter)
        if width==1 and (i+1==len(text) or text[i+1].isspace()):i+=1;continue
        j=i+width;end=None
        while True:
            j=text.find(delimiter,j)
            if j<0:break
            exact=width==2 or ((j==0 or text[j-1]!='$') and (j+1==len(text) or text[j+1]!='$'))
            if not escaped(j) and exact and (width==2 or (not text[j-1].isspace() and (j+1==len(text) or not text[j+1].isdigit()))):
                end=j;break
            j+=width
        if end is None:
            if width==2:raise ValueError('Unclosed display math; supply supported Markdown or PDF')
            i+=1;continue
        payload=source[i+width:end].strip()
        if not payload:raise ValueError('Empty/ambiguous dollar math is unsupported')
        spans.append((i,end+width,payload));i=end+width
    return spans


def audit(raw):
    version=importlib.metadata.version('markdown-it-py')
    if version!='4.2.0':raise ValueError('Unvalidated independent Markdown parser version')
    source=raw.decode('utf-8-sig');parser=MarkdownIt('commonmark').enable('table')
    spans=math_spans(source,parser);markers={};prefix='LMMNATIVE'+sha(raw)[:24]+'MATH'
    if prefix in source:raise ValueError('Source collides with audit marker namespace')
    pieces=[];cursor=0
    for number,(start,end,value) in enumerate(spans):
        marker=prefix+str(number)+'END';markers[marker]=value
        pieces.extend((source[cursor:start],marker));cursor=end
    pieces.append(source[cursor:]);prepared=''.join(pieces)
    definitions={};body=[];lines=prepared.splitlines(keepends=True);i=0
    while i<len(lines):
        match=DEF.match(lines[i].rstrip('\r\n'))
        if not match:body.append(lines[i]);i+=1;continue
        label=match.group(1)
        if label in definitions:raise ValueError('Duplicate original footnote definition')
        content=[match.group(2)];i+=1
        while i<len(lines) and (lines[i].startswith('    ') or lines[i].startswith('\t')):
            content.append(lines[i][4:] if lines[i].startswith('    ') else lines[i][1:]);i+=1
        definitions[label]='\n'.join(content);body.append('\n')
    body=''.join(body);references=REF.findall(masked_code(body,parser))
    if any(label not in definitions for label in references):raise ValueError('Unresolved original Markdown footnote')
    if set(definitions)-set(references):raise ValueError('Unreferenced footnote cannot be preserved by this native subset; use PDF')
    texts=[];tables=[];images=[];codes=[]
    marker_pattern=re.compile('|'.join(map(re.escape,markers))) if markers else None
    def restore(value):
        for marker,latex in markers.items():value=value.replace(marker,latex)
        return value
    def runs(value,*,restore_math=False):
        if restore_math:value=restore(value)
        else:
            if marker_pattern:value=marker_pattern.sub('\x00',value)
        return [part for part in REF.sub('\x00',value).split('\x00') if part.strip()]
    def plain(children):
        result=[]
        for token in children or []:
            if token.type in ('text','code_inline'):result.append(token.content)
            elif token.type in ('softbreak','hardbreak'):result.append('\n')
            elif token.type=='image':
                target=token.attrGet('src') or ''
                if not target.startswith(('data:image/png;base64,','data:image/jpeg;base64,','data:image/jpg;base64,')):
                    raise ValueError('Original Markdown image is not an embedded supported asset')
                payload=base64.b64decode(target.split(',',1)[1],validate=True)
                images.append({'target_sha256':sha(target.encode()),'sha256':sha(payload)})
                result.append(token.content)
            elif token.type in ('html_inline','html_block'):raise ValueError('Raw markup requires another preservation policy')
            elif token.children:result.append(plain(token.children))
        return ''.join(result)
    def collect(text,*,note=False):
        local=[];table=None;row=None;in_cell=False
        for token in parser.parse(text):
            if token.type=='html_block':raise ValueError('Raw block is unsupported')
            if token.type=='table_open':table=[]
            elif token.type=='tr_open':row=[]
            elif token.type in ('th_open','td_open'):in_cell=True
            elif token.type=='inline':
                value=plain(token.children)
                if table is not None and in_cell:row.append({'segments':runs(value,restore_math=True)})
                else:local.extend(runs(value,restore_math=note))
            elif token.type in ('th_close','td_close'):in_cell=False
            elif token.type=='tr_close' and table is not None:table.append(row)
            elif token.type=='table_close':tables.append(table);table=None
            elif token.type in ('fence','code_block'):
                value=token.content.rstrip('\n');codes.append(value);local.append(value)
        return local
    texts.extend(collect(body));notes=[]
    for label in references:
        content=definitions[label]
        if REF.search(content):raise ValueError('Nested footnote references require a separate preservation policy')
        notes.append({'label':label,'segments':collect(content,note=True)})
    return {'schema_version':'localmm.original-markdown-audit.v1','source_sha256':sha(raw),
        'parser':'markdown-it-py','parser_version':version,'body_segments':texts,'tables':tables,
        'images':images,'math':[value for start,end,value in spans],'notes':notes,'code_blocks':codes,
        'scope':'bounded original structure/content witness; not rendered layout or scientific truth'}


if __name__=='__main__':
    raw=sys.stdin.buffer.read(32*1024*1024+1)
    if not 0<len(raw)<=32*1024*1024:raise ValueError('Original Markdown exceeds source audit budget')
    sys.stdout.buffer.write(json.dumps(audit(raw),ensure_ascii=True).encode('utf-8'))
