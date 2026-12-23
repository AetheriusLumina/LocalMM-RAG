"""Native document facts with explicitly unverified converted-PDF navigation.

No renderer, network or filesystem resolver is used here. The immutable original
and complete Pandoc AST remain separate artifacts; PDF text never replaces facts.
"""
from __future__ import annotations

import hashlib
import html
import io
import json
from pathlib import PurePosixPath, PureWindowsPath
import re
import stat
import unicodedata
from xml.etree import ElementTree as ET
import zipfile

MAX_NATIVE_BYTES = 32 * 1024 * 1024
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
M = '{http://schemas.openxmlformats.org/officeDocument/2006/math}'


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _compact(text):
    return ''.join(unicodedata.normalize('NFC', text).split())


def _relative(path):
    if (not isinstance(path, str) or not path or '\\' in path or '\x00' in path
            or PurePosixPath(path).is_absolute() or PureWindowsPath(path).drive
            or any(p in ('', '.', '..') or ':' in p or p.endswith(('.', ' ')) or PureWindowsPath(p).is_reserved() for p in path.split('/'))):
        raise ValueError('Native artifact must use a contained relative path')
    return path


def preflight_native(source, kind):
    """Pause known unsupported content before handing it to a converter."""
    if not isinstance(source, bytes) or not 0 < len(source) <= MAX_NATIVE_BYTES:
        raise ValueError('Native document must be nonempty and at most 32 MiB')
    if kind == 'md':
        try:
            text = source.decode('utf-8-sig')
        except UnicodeError as error:
            raise ValueError('Markdown requires UTF-8; original retained') from error
        if '\x00' in text:
            raise ValueError('Binary content is not Markdown')
        return {'source_kind': kind, 'source_sha256': _sha(source), 'extra_text': []}
    if kind != 'docx':
        raise ValueError('This native adapter supports DOCX and Markdown; convert other Word formats to PDF')
    try:
        archive = zipfile.ZipFile(io.BytesIO(source))
    except zipfile.BadZipFile as error:
        raise ValueError('DOCX package is invalid; original retained') from error
    with archive:
        members = archive.infolist()
        names = [i.filename for i in members]
        if (len(names) != len(set(n.casefold() for n in names)) or len(names) > 4096
                or not {'[Content_Types].xml', 'word/document.xml'} <= set(names)
                or sum(i.file_size for i in members) > 128 * 1024 * 1024):
            raise ValueError('DOCX package structure/budget unsupported')
        for item in members:
            _relative(item.filename.rstrip('/'))
            mode=item.external_attr>>16
            if stat.S_ISLNK(mode) or stat.S_IFMT(mode) not in (0,stat.S_IFREG,stat.S_IFDIR) or item.compress_type not in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED):
                raise ValueError('DOCX link/special member or compression unsupported')
            if item.flag_bits & 1 or item.file_size > 32*1024*1024 or item.file_size/max(item.compress_size,1) > 200:
                raise ValueError('DOCX encrypted or expanded member unsupported')
            if item.filename.startswith('word/embeddings/') or item.filename.endswith('vbaProject.bin'):
                raise ValueError('Embedded objects/macros are not preserved; convert to PDF')
        extras, texts, math_count = [], [], 0
        for name in names:
            if not (name.startswith('word/') and name.endswith(('.xml', '.rels'))):
                continue
            payload = archive.read(name)
            try:
                node = ET.fromstring(payload)
            except ET.ParseError as error:
                raise ValueError('DOCX XML is invalid') from error
            # These objects require a separate preservation policy, not a
            # successful conversion exit code followed by silent partial ready.
            if any(n.tag in {W+'object', W+'altChunk', W+'ins', W+'del', W+'pict'} for n in node.iter()):
                raise ValueError('Unsupported embedded object or revision; accept revisions or convert to PDF')
            for n in node.iter():
                if n.tag.endswith('}graphicData') and not n.attrib.get('uri','').endswith('/picture'):
                    raise ValueError('Unsupported drawing/chart; convert to PDF')
                if n.tag.endswith('}Relationship') and n.attrib.get('TargetMode') == 'External' and n.attrib.get('Type','').endswith(('/image','/oleObject')):
                    raise ValueError('External image/object unavailable; embed it or convert to PDF')
            is_extra = bool(re.fullmatch(r'word/(?:header|footer)\d+\.xml', name))
            is_content = name in ('word/document.xml','word/footnotes.xml','word/endnotes.xml')
            if is_extra:
                if any(n.tag in {M+'oMath', W+'tbl', W+'drawing'} for n in node.iter()):
                    raise ValueError('Complex header/footer is not preserved by this adapter; convert to PDF')
                text = '\n'.join(''.join(n.itertext()) for n in node.iter(W+'t'))
                if text.strip():
                    extras.append({'part': name, 'text': text, 'part_sha256': _sha(payload)})
            elif is_content:
                texts.extend(''.join(n.itertext()) for n in node.iter(W+'t'))
                math_count += sum(n.tag == M+'oMath' for n in node.iter())
            elif name in ('word/comments.xml',) and any(n.tag == W+'t' and (n.text or '').strip() for n in node.iter()):
                raise ValueError('Comments are not current body facts; resolve them or convert to PDF')
        # Footnote content must remain a Note, not merely occur somewhere else
        # in the body. Pair source references with preserved native note bodies.
        note_maps={}
        for part,tag in (('word/footnotes.xml','footnote'),('word/endnotes.xml','endnote')):
            note_maps[tag]={}
            if part not in names:continue
            for node in ET.fromstring(archive.read(part)).iter(W+tag):
                note_maps[tag][node.attrib.get(W+'id')]=[''.join(n.itertext()) for n in node.iter(W+'t')]
        notes=[]
        for node in ET.fromstring(archive.read('word/document.xml')).iter():
            tag='footnote' if node.tag==W+'footnoteReference' else 'endnote' if node.tag==W+'endnoteReference' else None
            if tag is None:continue
            runs=note_maps[tag].get(node.attrib.get(W+'id'))
            if runs is None:raise ValueError('Original note reference is unresolved; convert to PDF')
            notes.append({'kind':tag,'id':node.attrib.get(W+'id'),'text_runs':runs})
        from .native_word_guard import source_structure
        return {'source_kind':kind,'source_sha256':_sha(source),'extra_text':extras,
                'original_text_runs':texts,'original_math_count':math_count,'original_notes':notes,**source_structure(archive)}


def _text(value, *, math=False, notes=False):
    if isinstance(value, list):
        return ''.join(_text(x, math=math, notes=notes) for x in value)
    if not isinstance(value, dict):
        return ''
    tag, content = value.get('t'), value.get('c')
    if tag == 'Str': return content
    if tag in ('Space','SoftBreak','LineBreak'): return ' '
    if tag in ('Code','CodeBlock'): return content[1]
    if tag == 'Math': return content[1] if math else ''
    if tag == 'Note': return _text(content,math=math,notes=notes) if notes else ''
    if tag == 'Image': return ''
    if tag == 'Link': return _text(content[1],math=math,notes=notes)
    if tag in ('Superscript','Subscript'):
        return ('^{' if tag=='Superscript' else '_{')+_text(content,math=math,notes=notes)+'}'
    return _text(content,math=math,notes=notes)


def _table(node):
    c = node['c']
    if len(c) != 6: raise ValueError('Unsupported native table schema')
    rows = list(c[3][1])
    for body in c[4]: rows.extend(body[2]); rows.extend(body[3])
    rows.extend(c[5][1])
    cells = [[_text(cell[4],math=True,notes=True) for cell in row[1]] for row in rows]
    markup = '<table>'+''.join('<tr>'+''.join('<td rowspan="'+str(cell[2])+'" colspan="'+str(cell[3])+'">'+html.escape(_text(cell[4],math=True,notes=True))+'</td>' for cell in row[1])+'</tr>' for row in rows)+'</table>'
    return cells, markup


def _segments(value):
    """Keep holes where the PDF draws math/footnote references between text."""
    def tokens(item):
        if isinstance(item,list):
            for child in item:yield from tokens(child)
        elif isinstance(item,dict):
            tag,content=item.get('t'),item.get('c')
            if tag in ('Math','Note','Image'):yield None
            elif tag in ('Str','Space','SoftBreak','LineBreak','Code','CodeBlock','Superscript','Subscript'):
                yield _text(item)
            elif tag=='Link':yield from tokens(content[1])
            else:yield from tokens(content)
    result=[];current=[]
    for token in list(tokens(value))+[None]:
        if token is None:
            text=''.join(current)
            if text.strip():result.append(text)
            current=[]
        else:current.append(token)
    return result


def native_atoms(ast):
    if ast.get('pandoc-api-version') != [1,23,1,2]:
        raise ValueError('Untested Pandoc AST schema; no partial ready')
    result = []
    def add(kind,node,pointer,**payload):
        result.append({'kind':kind,'ast_pointer':pointer,'node_sha256':_sha(json.dumps(node,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()),**payload})
    def visit(value,pointer='',inside=False):
        if isinstance(value,list):
            for i,item in enumerate(value):visit(item,pointer+'/'+str(i),inside)
        elif isinstance(value,dict):
            tag,content=value.get('t'),value.get('c')
            if tag in ('RawBlock','RawInline'):
                raise ValueError('Raw markup requires preservation support; convert to PDF')
            if tag=='Table':
                cells,markup=_table(value);add('table',value,pointer,cells=cells,html=markup,text='\n'.join('\t'.join(row) for row in cells))
            elif tag=='Note':add('note',value,pointer,text=_text(content,math=True,notes=True),segments=_segments(content))
            elif tag=='Math':add('math',value,pointer,text=content[1])
            elif tag=='Image':add('image',value,pointer,target=content[2][0],text=_text(content[1]))
            elif tag=='CodeBlock':add('code',value,pointer,text=content[1])
            elif tag in ('MetaInlines','MetaString'):
                # Pandoc may move a visible Word Title paragraph into meta.
                # It remains source content, not permission to lose the title.
                text=content if tag=='MetaString' else _text(content,math=True,notes=True)
                if text.strip():add('text',value,pointer,text=text,segments=[text] if tag=='MetaString' else _segments(content))
            elif tag in ('Para','Plain','Header') and not inside:
                text=_text(content[2] if tag=='Header' else content)
                if text.strip():add('text',value,pointer,text=text,segments=_segments(content[2] if tag=='Header' else content))
            for key,child in value.items():
                if key!='t':visit(child,pointer+'/'+key,inside or tag in ('Table','Note'))
    visit(ast)
    return result


def validate_original_ast(source, kind, ast):
    """Check observable original Word text/math in addition to converter hashes."""
    check = preflight_native(source,kind)
    records = native_atoms(ast)
    if kind=='docx':
        actual = _compact(' '.join(record['text'] for record in records))
        if any(_compact(run) and _compact(run) not in actual for run in check['original_text_runs']):
            raise ValueError('Native AST lost original Word text/footnote content; no ready')
        if sum(r['kind']=='math' for r in records) != check['original_math_count']:
            raise ValueError('Native AST math count differs from original OMML; no ready')
        from .native_word_guard import validate_structure
        validate_structure(check,ast,_text)
        actual_notes=[record for record in records if record['kind']=='note']
        if len(actual_notes)!=len(check['original_notes']):raise ValueError('Native AST note count differs from original references')
        remaining=list(actual_notes)
        for note in check['original_notes']:
            matched=None
            for index,candidate in enumerate(remaining):
                text=_compact(candidate['text']);offset=0
                for run in note['text_runs']:
                    run=_compact(run)
                    if not run:continue
                    found=text.find(run,offset)
                    if found<0:break
                    offset=found+len(run)
                else:matched=index;break
            if matched is None:raise ValueError('Native AST note content differs from original note')
            remaining.pop(matched)
    return check


def normalize_native(ast, *, source_kind, book_id, title, page_count, page_candidates,
                     original_path, pdf_path, ast_path, markdown_path, image_paths, extra_text=()):
    """Create navigation buckets, not assertions of exact source-page placement."""
    if source_kind not in ('docx','md') or type(page_count) is not int or not 1<=page_count<=1000:
        raise ValueError('Unsupported native source/view page count')
    for path in (original_path,pdf_path,ast_path,markdown_path):_relative(path)
    records = native_atoms(ast)
    records += [{'kind':'text','ast_pointer':'opc:'+e['part'],'node_sha256':e['part_sha256'],'text':e['text']} for e in extra_text]
    pages = [{'page_idx':i,'pdf_page':i+1,'printed_page':None,'blocks':[]} for i in range(page_count)]
    for order,record in enumerate(records):
        candidates = page_candidates.get(record['ast_pointer'],list(range(1,page_count+1)))
        if (not isinstance(candidates,list) or not candidates or len(set(map(str,candidates)))!=len(candidates)
                or any(type(p) is not int or not 1<=p<=page_count for p in candidates)):
            raise ValueError('Invalid candidate view pages')
        candidates=sorted(candidates);anchor=candidates[0];refs=[]
        if record['kind']=='image':
            relative=image_paths.get(record['target'])
            if relative is None:raise ValueError('Image is not explicitly preserved; supply it or convert to PDF')
            refs=[_relative(relative)]
        kind={'math':'equation','note':'page_footnote'}.get(record['kind'],record['kind'])
        block={'block_id':'native_b'+str(order).zfill(6),'page_idx':anchor-1,'pdf_page':anchor,'ordinal':order,
            'source_index':order,'type':kind,'bbox':None,'text':record['text'],'html':record.get('html'),
            'captions':[],'image_paths':refs,'candidate_pdf_pages':candidates,'locator_status':'candidate_only',
            'native_ast_pointer':record['ast_pointer'],'native_node_sha256':record['node_sha256']}
        if record['kind']=='table':block['native_cells']=record['cells']
        pages[anchor-1]['blocks'].append(block)
    if not records:raise ValueError('Native document has no supported preserved content')
    for page in pages:page['block_count']=len(page['blocks'])
    return {'schema_version':'localmm-rag.normalized-document.v1','book':{'book_id':book_id,'title':title},
        'segment':{'segment_id':'full','parser_name':'pandoc_native','page_count':page_count,'page_assignment_kind':'candidate_navigation_bucket'},
        'source':{'pdf':pdf_path,'markdown':markdown_path,'native':original_path,'native_ast':ast_path,
            'source_kind':source_kind,'locator_kind':'rendered_pdf_candidates','normalization_input':'native_ast_and_original_extras',
            'native_page_binding_verified':False},'statistics':{'page_count':page_count,'block_count':len(records),
            'referenced_image_count':len({p for page in pages for b in page['blocks'] for p in b['image_paths']})},'pages':pages}
