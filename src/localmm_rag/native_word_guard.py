"""Original OOXML structure witnesses independent of the Pandoc AST producer."""
from collections import Counter
import base64
import hashlib
import posixpath
from pathlib import PurePosixPath
import unicodedata
from xml.etree import ElementTree as ET

from .native_math_guard import omml_witness,tex_witness

W='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
M='{http://schemas.openxmlformats.org/officeDocument/2006/math}'
A='{http://schemas.openxmlformats.org/drawingml/2006/main}'
R='{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'


def _compact(text):return ''.join(unicodedata.normalize('NFC',text).split())
def _nodes(value,tag):
    found=[]
    if isinstance(value,list):
        for child in value:found.extend(_nodes(child,tag))
    elif isinstance(value,dict):
        if value.get('t')==tag:found.append(value)
        for child in value.values():found.extend(_nodes(child,tag))
    return found


def source_structure(archive):
    names=set(archive.namelist());images=[];tables=[];equations=[]
    for part in ('word/document.xml','word/footnotes.xml','word/endnotes.xml'):
        if part not in names:continue
        root=ET.fromstring(archive.read(part));relationships={}
        rels=posixpath.join(posixpath.dirname(part),'_rels',posixpath.basename(part)+'.rels')
        if rels in names:
            for item in ET.fromstring(archive.read(rels)):
                relationships[item.attrib.get('Id')]=item.attrib
        def picture_refs(node):
            result=[]
            for picture in node.iter(A+'blip'):
                relation=relationships.get(picture.attrib.get(R+'embed'))
                if relation is None or relation.get('TargetMode')=='External' or not relation.get('Type','').endswith('/image'):
                    raise ValueError('Unresolved original picture relationship; convert to PDF')
                target=relation.get('Target','')
                member=posixpath.normpath(target.lstrip('/') if target.startswith('/') else posixpath.join(posixpath.dirname(part),target))
                if member not in names or not member.startswith('word/media/'):
                    raise ValueError('Original image member missing or unsupported')
                result.append({'member':member,'sha256':hashlib.sha256(archive.read(member)).hexdigest()})
            return result
        images.extend(picture_refs(root))
        equations.extend(omml_witness(math) for math in root.iter(M+'oMath'))
        for table in root.iter(W+'tbl'):
            rows=[]
            for row in table.findall(W+'tr'):
                cells=[]
                for cell in row.findall(W+'tc'):
                    if cell.find('.//'+W+'tbl') is not None:raise ValueError('Nested original table requires a preservation adapter; convert to PDF')
                    cells.append({'text_runs':[''.join(t.itertext()) for t in cell.iter(W+'t')],
                        'equations':[omml_witness(math) for math in cell.iter(M+'oMath')],
                        'image_count':len(picture_refs(cell)),
                        'note_count':sum(n.tag in (W+'footnoteReference',W+'endnoteReference') for n in cell.iter())})
                rows.append(cells)
            tables.append(rows)
    return {'original_images':images,'original_tables':tables,'original_equations':equations}


def validate_structure(check,ast,text_reader):
    """Reject omissions/flattening/content changes in the supported subset."""
    expected_math=Counter(check['original_equations'])
    actual_math=Counter(tex_witness(node['c'][1]) for node in _nodes(ast,'Math'))
    if actual_math!=expected_math:raise ValueError('Native formula structure/content differs from original OMML')
    by_name={PurePosixPath(item['member']).name:item['sha256'] for item in check['original_images']}
    actual_images=[]
    for image in _nodes(ast,'Image'):
        target=image['c'][2][0]
        if target.startswith('data:image/'):
            digest=hashlib.sha256(base64.b64decode(target.split(',',1)[1],validate=True)).hexdigest()
        else:
            digest=by_name.get(PurePosixPath(target).name)
            if digest is None:raise ValueError('Native picture is not an original referenced image')
        actual_images.append(digest)
    if Counter(actual_images)!=Counter(item['sha256'] for item in check['original_images']):
        raise ValueError('Native image references differ from original Word objects')
    actual_tables=[]
    for table in _nodes(ast,'Table'):
        c=table['c']
        if len(c)!=6:raise ValueError('Untested native table schema')
        rows=list(c[3][1])
        for body in c[4]:rows.extend(body[2]);rows.extend(body[3])
        rows.extend(c[5][1]);actual=[]
        for row in rows:
            actual.append([{'text':text_reader(cell[4],math=True,notes=True),
                'equations':[tex_witness(math['c'][1]) for math in _nodes(cell[4],'Math')],
                'image_count':len(_nodes(cell[4],'Image')),'note_count':len(_nodes(cell[4],'Note'))} for cell in row[1]])
        actual_tables.append(actual)
    if len(actual_tables)!=len(check['original_tables']):raise ValueError('Native table count differs from original Word tables')
    def matches(expected,actual):
        if len(expected)!=len(actual):return False
        for source_row,actual_row in zip(expected,actual):
            if len(source_row)!=len(actual_row):return False
            for source_cell,actual_cell in zip(source_row,actual_row):
                if any(source_cell[key]!=actual_cell[key] for key in ('image_count','note_count')):return False
                if Counter(source_cell['equations'])!=Counter(actual_cell['equations']):return False
                text=_compact(actual_cell['text']);offset=0
                for run in source_cell['text_runs']:
                    run=_compact(run)
                    if not run:continue
                    position=text.find(run,offset)
                    if position<0:return False
                    offset=position+len(run)
        return True
    remaining=list(actual_tables)
    for expected in check['original_tables']:
        matched=next((i for i,actual in enumerate(remaining) if matches(expected,actual)),None)
        if matched is None:raise ValueError('Native Word table cells/roles differ from original')
        remaining.pop(matched)
